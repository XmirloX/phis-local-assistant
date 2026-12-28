# -*- coding: utf-8 -*-
"""Tuning controllato dei parametri di Phis con rollback automatico.

Legge i segnali da ``data/events.jsonl`` (stesso logger della memoria:
``metrics`` per le fasi di latenza, ``signals`` per gli errori impliciti),
sperimenta UN parametro alla volta entro i limiti fissi di
``tuning_limits.json`` (mai modificato dal sistema) e decide accept/rollback
confrontando latenza e tasso di errori impliciti con la baseline.

Ogni esperimento e' registrato in ``tuning_history.jsonl`` per il rollback
manuale. Nessuna rete (tranne localhost per /api/tags), nessun dato fuori
da PHIS_ROOT. La raccolta e' asincrona: ``tick()`` viene chiamato solo a
sessione inattiva e non fa lavoro nel percorso della risposta.
"""
from __future__ import annotations

import json
import math
import os
import statistics
import threading
import time
import unicodedata
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config
import memory_store

ROOT = config.ROOT
TUNING_PATH = ROOT / "tuning.json"
HISTORY_PATH = ROOT / "tuning_history.jsonl"
LIMITS_PATH = ROOT / "tuning_limits.json"
GOLDEN_DIR = ROOT / "tests" / "golden"

# Soglie di decisione ( configurabili in tuning.json )
_DEFAULTS = {
    "frozen": False,
    "min_interactions": 30,
    "baseline_window": 60,
    "error_tolerance": 0.05,        # errore implicito: tolleranza assoluta
    "min_latency_improvement": 0.02,  # miglioramento minimo relativo
    "cooldown_events": 20,          # eventi da raccogliere tra esperimenti
    "min_baseline_samples": 8,
}

# Flag condiviso con memory_store: la suite golden usa Ollama come il
# consolidamento memoria, quindi le due attivita' non devono sovrapporsi.
GOLDEN_RUNNING = threading.Event()
_STATE_LOCK = threading.Lock()
_LIMITS_CACHE: dict[str, Any] | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_limits() -> dict[str, Any]:
    """Legge tuning_limits.json (sola lettura per il tuner)."""
    global _LIMITS_CACHE
    if _LIMITS_CACHE is None:
        try:
            raw = json.loads(LIMITS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        _LIMITS_CACHE = {k: v for k, v in raw.items() if not k.startswith("_")}
    return _LIMITS_CACHE


def _default_state() -> dict[str, Any]:
    return {
        **_DEFAULTS,
        "offset": 0,
        "param_cursor": 0,
        "param_states": {},
        "experiment": None,
        "events_since_decision": 0,
        "recent": [],          # ultime N sintesi evento {latency,error}
        "last_decision": None,
        "last_undo": None,
        "_comparison": None,  # campioni interni, non esposti dalla UI
    }


def load_state() -> dict[str, Any]:
    state = _default_state()
    try:
        raw = json.loads(TUNING_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return state
    if isinstance(raw, dict):
        for key in state:
            if key in raw:
                state[key] = raw[key]
        for key, value in _DEFAULTS.items():
            state.setdefault(key, value)
    return state


def save_state(state: dict[str, Any]) -> None:
    TUNING_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = TUNING_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    os.replace(temporary, TUNING_PATH)


def _history(record: dict[str, Any]) -> None:
    record = {"ts": _utc_now(), **record}
    try:
        TUNING_PATH.parent.mkdir(parents=True, exist_ok=True)
        with HISTORY_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False,
                                    separators=(",", ":")) + "\n")
    except OSError:
        pass


def is_frozen() -> bool:
    return bool(load_state().get("frozen"))


def set_frozen(frozen: bool) -> None:
    state = load_state()
    state["frozen"] = bool(frozen)
    save_state(state)
    _history({"event": "freeze" if frozen else "unfreeze"})


# --- parametri ------------------------------------------------------------

def _save_settings(updates: dict[str, Any]) -> None:
    config.save_user_settings(updates)
    config.refresh_user_settings()


def get_current(name: str) -> Any:
    """Valore corrente del parametro (lettura, mai scrittura)."""
    if name == "vad_threshold":
        return round(float(config.VAD_THRESHOLD), 3)
    if name == "input_gain":
        return round(float(config.INPUT_GAIN), 2)
    if name == "followup_seconds":
        return int(config.FOLLOWUP_SECONDS)
    if name == "ollama_num_ctx":
        return int(config.OLLAMA_CONTEXT)
    if name == "whisper_model":
        return str(config.WHISPER_MODEL)
    if name == "ollama_model":
        return str(config.OLLAMA_MODEL_NAME)
    if name == "whisper_prompt":
        return str(config.USER_SETTINGS.get("asr_prompt_mode") or "default")
    return None


def apply_value(name: str, value: Any) -> tuple[bool, str]:
    """Applica un valore gia' validato contro i limiti. Ritorna (ok, nota)."""
    try:
        if name == "vad_threshold":
            _save_settings({"vad_threshold": float(value)})
        elif name == "input_gain":
            _save_settings({"input_gain": float(value)})
        elif name == "followup_seconds":
            _save_settings({"followup_seconds": int(value)})
        elif name == "whisper_model":
            _save_settings({"whisper_model": str(value)})
        elif name == "ollama_model":
            _save_settings({"ollama_model": str(value)})
        elif name == "whisper_prompt":
            _save_settings({"asr_prompt_mode": str(value)})
        elif name == "ollama_num_ctx":
            _save_settings({"ollama_num_ctx": int(value)})
        else:
            return False, f"parametro sconosciuto: {name}"
    except Exception as exc:
        return False, str(exc)[:160]
    limit = load_limits().get(name, {})
    note = "richiede riavvio" if limit.get("requires_restart") else "attivo"
    return True, note


def _validate(name: str, value: Any) -> bool:
    """Il valore e' dentro i limiti fissi? (min/max/step mai superati)"""
    limit = load_limits().get(name)
    if not limit:
        return False
    if limit.get("type") == "choice":
        return value in limit.get("choices", [])
    if limit.get("type") == "float":
        try:
            number = float(value)
        except (TypeError, ValueError):
            return False
        lo, hi, step = float(limit["min"]), float(limit["max"]), float(limit["step"])
        if not (lo <= number <= hi):
            return False
        # il valore deve stare sulla griglia step
        k = round((number - lo) / step)
        return abs(lo + k * step - number) < 1e-6
    return False


def _grid_values(name: str) -> list[Any]:
    """Tutti i valori ammessi per il parametro, in ordine di prova."""
    limit = load_limits()[name]
    if limit.get("type") == "choice":
        return list(limit.get("choices", []))
    lo, hi, step = float(limit["min"]), float(limit["max"]), float(limit["step"])
    values = []
    value = lo
    while value <= hi + 1e-9:
        values.append(round(value, 4))
        value += step
    return values


def _ollama_models_installed() -> set[str]:
    """Modelli presenti in Ollama locale (localhost); set() se non disponibile."""
    try:
        request = urllib.request.Request(
            config.OLLAMA_BASE_URL.rstrip("/") + "/api/tags", method="GET")
        with urllib.request.urlopen(request, timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
        return {str(m.get("name", "")).strip() for m in data.get("models", [])}
    except Exception:
        return set()


def _next_candidate(state: dict[str, Any],
                    skipped: frozenset | None = None) -> tuple[str, Any] | None:
    """Sceglie il prossimo (parametro, valore) mai provato, nei limiti.

    ``skipped`` contiene le tuple (parametro, valore) scartate in questa
    chiamata (es. modello non verificabile per Ollama spento): non vanno
    in ``tried``, cosi' al prossimo giro si riprova.
    """
    skipped = set(skipped or ())
    limits = load_limits()
    names = [n for n in limits if n in PARAM_ORDER]
    cursor = int(state.get("param_cursor") or 0)
    for offset in range(len(names)):
        name = names[(cursor + offset) % len(names)]
        param_state = state.setdefault("param_states", {}).setdefault(name, {})
        tried = {str(v) for v in (param_state.get("tried") or [])}
        current = get_current(name)
        tried.add(str(current))
        grid = [v for v in _grid_values(name)
                if str(v) != str(current)
                and str(v) not in tried
                and (name, str(v)) not in skipped]
        if not grid:
            continue
        # Per i float si alterna sopra/sotto il valore corrente;
        # per le scelte si prende la prima non provata.
        if limits[name].get("type") == "float":
            above = sorted(v for v in grid if v > current)
            below = sorted((v for v in grid if v < current), reverse=True)
            direction = int(param_state.get("direction") or 1)
            seq = above + below if direction > 0 else below + above
            pick = seq[0]
            param_state["direction"] = -direction
        else:
            pick = grid[0]
        if limits[name].get("requires_installed"):
            installed = _ollama_models_installed()
            # Se Ollama non risponde non si puo' verificare il modello:
            # il candidato viene saltato (solo per questo giro), mai
            # applicato alla cieca.
            installed_names = {m.removesuffix(":latest") for m in installed}
            if str(pick).removesuffix(":latest") not in installed_names:
                skipped.add((name, str(pick)))
                return _next_candidate(state, frozenset(skipped))
        if not _validate(name, pick):
            # Valore non valido: non puo' diventare valido, provato per sempre.
            param_state["tried"] = sorted(tried | {str(pick)}, key=str)
            return _next_candidate(state, frozenset(skipped))
        return name, pick
    return None


PARAM_ORDER = (
    "vad_threshold", "input_gain", "followup_seconds",
    "ollama_num_ctx", "whisper_prompt", "ollama_model", "whisper_model",
)


# --- segnali dagli eventi ---------------------------------------------------

def _event_summary(record: dict[str, Any]) -> dict[str, Any] | None:
    """Estrae {latency, error} da un evento; None se non misurabile."""
    metrics = record.get("metrics")
    if not isinstance(metrics, dict):
        return None
    def valid(value: Any) -> bool:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and value > 0)

    latency = metrics.get("first_audio_s")
    kind = "first_audio"
    if not valid(latency):
        latency, kind = metrics.get("turn_s"), "turn"
    if not valid(latency):
        return None
    signals = record.get("signals")
    error = bool(signals) or record.get("esito") == "error"
    cohort = json.dumps([str(record.get("via") or "unknown"),
                         str(metrics.get("route") or "unknown"),
                         bool(record.get("screen")), kind], separators=(",", ":"))
    return {"latency": float(latency), "error": error, "cohort": cohort}


def _median(values: list[float]) -> float | None:
    values = [v for v in values if isinstance(v, (int, float))]
    return round(statistics.median(values), 3) if values else None


def _error_rate(summaries: list[dict[str, Any]]) -> float | None:
    if not summaries:
        return None
    return round(sum(1 for s in summaries if s["error"]) / len(summaries), 3)


# --- golden suite -----------------------------------------------------------

def _golden_reply_matches(payload: Any, expected: str) -> bool:
    """Check a text answer without accepting a tool call containing the keyword."""
    message = payload.get("message") if isinstance(payload, dict) else None
    if not isinstance(message, dict) or message.get("tool_calls"):
        return False
    content = message.get("content")
    if not isinstance(content, str) or not content.strip() or not expected.strip():
        return False
    candidate = content.strip()
    if candidate.startswith("```") and candidate.endswith("```"):
        lines = candidate.splitlines()
        candidate = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(candidate) if candidate.startswith("{") else None
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict) and ("tool_calls" in parsed or "function" in parsed
                                      or ("name" in parsed and "arguments" in parsed)):
        return False

    def normalized(text: str) -> str:
        text = unicodedata.normalize("NFKD", text.lower())
        return "".join(c for c in text if not unicodedata.combining(c))

    return normalized(expected) in normalized(content)

def run_golden_suite(chat_fn) -> dict[str, Any]:
    """Esegue tests/golden/*.jsonl: ogni riga e' {"input","expect"}.

    ``chat_fn`` riceve la lista dei messaggi e ritorna il payload Ollama.
    Ritorna {"ok": bool, "total": n, "failed": [...]}.
    """
    cases: list[dict[str, Any]] = []
    try:
        for path in sorted(GOLDEN_DIR.glob("*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    return {"ok": False, "total": len(cases), "failed": ["Caso JSON non valido."]}
                if isinstance(record, dict) and record.get("input") and record.get("expect"):
                    cases.append(record)
                else:
                    return {"ok": False, "total": len(cases), "failed": ["Caso golden incompleto."]}
    except OSError:
        return {"ok": False, "total": 0, "failed": ["Suite golden non leggibile."]}
    if not cases:
        return {"ok": False, "total": 0, "failed": ["Nessun caso golden valido."]}
    system = config.SYSTEM_PROMPT
    failed: list[str] = []
    for case in cases:
        try:
            payload = chat_fn([
                {"role": "system", "content": system},
                {"role": "user", "content": str(case["input"])}])
        except InterruptedError:
            return {"ok": False, "interrupted": True, "total": len(cases), "failed": failed[:10]}
        except Exception as exc:
            failed.append(f"{case['input'][:40]} -> errore: {str(exc)[:60]}")
            continue
        message = payload.get("message") if isinstance(payload, dict) else None
        content = str(message.get("content") or "") if isinstance(message, dict) else ""
        if not _golden_reply_matches(payload, str(case["expect"])):
            failed.append(f"{case['input'][:40]} -> «{content[:60]}»")
    return {"ok": not failed, "total": len(cases), "failed": failed[:10]}


# --- macchina a stati ---------------------------------------------------------

def tick(audio: Any = None, chat_fn=None) -> None:
    """Un passo del tuner: solo a sessione inattiva (chiamato dal watcher).

    1. ingerisce i nuovi eventi da events.jsonl (async, mai nel percorso
       della risposta);
    2. se un esperimento e' in misura e ha N interazioni -> decide;
    3. se non c'e' esperimento e sono passati abbastanza eventi -> ne
       propone uno nuovo.
    """
    state = load_state()
    # Ingestione sempre attiva (anche con tuning congelato: i dati servono
    # quando si sblocca). Mai durante il consolidamento memoria: stessa
    # fonte eventi, nessun conflitto di lock.
    try:
        events, new_offset = memory_store.read_events_since(
            int(state.get("offset") or 0))
    except Exception:
        events, new_offset = [], int(state.get("offset") or 0)
    changed = False
    recent: list[dict[str, Any]] = list(state.get("recent") or [])
    new_summaries = []
    for record in events:
        summary = _event_summary(record)
        if summary is not None:
            new_summaries.append(summary)
            recent.append(summary)
            recent = recent[-120:]
            changed = True
    if new_offset != state.get("offset"):
        state["offset"] = new_offset
        changed = True
    if changed:
        state["recent"] = recent

    experiment = state.get("experiment")
    usable_events = sum(1 for e in events if _event_summary(e) is not None)

    if experiment and experiment.get("phase") == "measuring":
        comparison = state.get("_comparison")
        if isinstance(comparison, dict) and comparison.get("cohort"):
            matching = [s for s in new_summaries if s["cohort"] == comparison["cohort"]]
            comparison.setdefault("samples", []).extend(matching)
            experiment["collected"] = len(comparison["samples"])
        else:
            # Compatibilità con un esperimento iniziato prima di questa versione.
            experiment["collected"] = int(experiment.get("collected") or 0) + usable_events
        needed = int(state.get("min_interactions") or 30)
        if experiment["collected"] >= needed:
            _decide(state, recent, chat_fn)
            changed = True
    elif not experiment and not state.get("frozen"):
        if int(state.get("events_since_decision") or 0) >= int(
                state.get("cooldown_events") or 20):
            _start_experiment(state, recent)
            changed = True

    state["events_since_decision"] = int(
        state.get("events_since_decision") or 0) + usable_events
    if changed:
        save_state(state)


def _baseline(recent: list[dict[str, Any]], state: dict[str, Any]) -> dict[str, Any] | None:
    window = int(state.get("baseline_window") or 60)
    groups: dict[str, list[dict[str, Any]]] = {}
    for sample in recent[-window:]:
        cohort = sample.get("cohort")
        if isinstance(cohort, str) and cohort:
            groups.setdefault(cohort, []).append(sample)
    if not groups:
        return None
    cohort, samples = max(groups.items(), key=lambda item: len(item[1]))
    if len(samples) < int(state.get("min_baseline_samples") or 8):
        return None
    latencies = [s["latency"] for s in samples]
    return {
        "latency_median": _median(latencies),
        "error_rate": _error_rate(samples),
        "samples": len(samples),
        "cohort": cohort,
    }


def _start_experiment(state: dict[str, Any], recent: list[dict[str, Any]]) -> None:
    """Propone e applica UN parametro; mai durante conversazione attiva
    (il watcher chiama tick solo a idle) e mai in parallelo al
    consolidamento memoria o alla golden suite."""
    if memory_store.consolidation_running() or GOLDEN_RUNNING.is_set():
        return
    candidate = _next_candidate(state)
    if candidate is None:
        _history({"event": "exhausted", "ts_note": "tutti i valori limiti provati"})
        return
    name, value = candidate
    if not _validate(name, value):  # doppia verifica: i limiti non si superano
        return
    baseline = _baseline(recent, state)
    if baseline is None:
        return
    cohort = baseline.pop("cohort")
    old_value = get_current(name)
    ok, note = apply_value(name, value)
    if not ok:
        _history({"event": "apply_error", "param": name, "value": value,
                  "error": note})
        return
    limit = load_limits().get(name, {})
    # Parametri che richiedono il riavvio (es. whisper_model): il valore e'
    # gia' in settings.json ma non e' attivo; la misura parte al prossimo
    # avvio, quando apply_pending_at_startup fa ripartire la fase.
    phase = "pending_restart" if limit.get("requires_restart") else "measuring"
    state["experiment"] = {
        "param": name,
        "old_value": old_value,
        "new_value": value,
        "apply_note": note,
        "phase": phase,
        "collected": 0,
        "baseline": baseline,
        "started_utc": _utc_now(),
    }
    state["_comparison"] = {"cohort": cohort, "samples": []}
    param_tried = state["param_states"].setdefault(name, {}).setdefault("tried", [])
    if str(value) not in {str(v) for v in param_tried}:
        param_tried.append(str(value))
    state["param_cursor"] = (int(state.get("param_cursor") or 0) + 1) % len(PARAM_ORDER)
    _history({"event": "experiment_start", "param": name,
              "old": old_value, "new": value, "note": note,
              "baseline": baseline})
    print(f"PHIS_TUNING | prova {name}: {old_value} -> {value} ({note})", flush=True)


def _decide(state: dict[str, Any], recent: list[dict[str, Any]],
            chat_fn=None) -> None:
    """Confronta l'esperimento con la baseline e accetta o ripristina."""
    experiment = state.get("experiment") or {}
    name = experiment.get("param")
    window = int(state.get("baseline_window") or 60)
    # Le ultime `collected` sintesi sono quelle dell'esperimento.
    collected = int(experiment.get("collected") or 0)
    comparison = state.get("_comparison")
    samples = (comparison.get("samples", []) if isinstance(comparison, dict)
               and comparison.get("cohort") else recent[-max(collected, 1):])
    exp_latency = _median([s["latency"] for s in samples])
    exp_errors = _error_rate(samples)
    baseline = experiment.get("baseline") or _baseline(recent, state) or {}
    base_latency = baseline.get("latency_median")
    base_errors = baseline.get("error_rate")

    latency_ok = False
    if isinstance(exp_latency, (int, float)) and isinstance(base_latency, (int, float)) \
            and base_latency > 0:
        improvement = (base_latency - exp_latency) / base_latency
        latency_ok = improvement >= float(state.get("min_latency_improvement") or 0.02)
    errors_ok = True
    if isinstance(exp_errors, (int, float)) and isinstance(base_errors, (int, float)):
        errors_ok = exp_errors <= base_errors + float(state.get("error_tolerance") or 0.05)

    decision = "rollback"
    reason = ""
    golden_report = None
    if latency_ok and errors_ok:
        # Modifiche di modello/num_ctx/prompt: prima la suite di regressione.
        limit = load_limits().get(name, {})
        if limit.get("needs_golden") and chat_fn is not None:
            GOLDEN_RUNNING.set()
            try:
                golden_report = run_golden_suite(chat_fn)
            finally:
                GOLDEN_RUNNING.clear()
            if golden_report.get("interrupted"):
                return
            if not golden_report.get("ok"):
                decision = "rollback"
                reason = "golden suite fallita"
            else:
                decision = "accept"
        elif limit.get("needs_golden") and chat_fn is None:
            decision = "rollback"
            reason = "golden suite non disponibile"
        else:
            decision = "accept"
    else:
        if not latency_ok:
            reason = "latenza non migliorata"
        if not errors_ok:
            reason = (reason + "; " if reason else "") + "errori impliciti peggiorati"

    if decision == "accept":
        state["last_decision"] = {
            "ts": _utc_now(), "param": name, "value": experiment.get("new_value"),
            "latency_before": base_latency, "latency_after": exp_latency,
            "errors_before": base_errors, "errors_after": exp_errors,
        }
        note = f"accettato: latenza {base_latency} -> {exp_latency}, errori {base_errors} -> {exp_errors}"
    else:
        ok, note_apply = apply_value(name, experiment.get("old_value"))
        reason = (reason + "; " if reason else "") + f"rollback -> {experiment.get('old_value')} ({note_apply})"
        state["last_undo"] = {"ts": _utc_now(), "param": name,
                              "restored": experiment.get("old_value")}

    _history({
        "event": "decision", "decision": decision, "param": name,
        "old": experiment.get("old_value"), "new": experiment.get("new_value"),
        "metrics": {"latency_before": base_latency, "latency_after": exp_latency,
                    "errors_before": base_errors, "errors_after": exp_errors,
                    "samples": len(samples)},
        "reason": reason, "golden": golden_report,
    })
    print(f"PHIS_TUNING | {decision} {name}: {experiment.get('old_value')} -> "
          f"{experiment.get('new_value')} ({reason})", flush=True)
    state["experiment"] = None
    state["_comparison"] = None
    state["events_since_decision"] = 0
    state["recent"] = recent[-window:]
    save_state(state)


def undo_last() -> str:
    """Ripristina il valore precedente dell'ultima modifica accettata."""
    # Cerca nell storico l'ultimo experiment_start rimasto accettato:
    # la decisione "accept" non e' seguita da un rollback/manuale.
    try:
        lines = HISTORY_PATH.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "Nessuna cronologia di tuning."
    records = []
    for line in lines:
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    # Gli accept ancora attivi: l'ultimo e' quello annullato da un
    # manual_undo; gli accept precedenti restano validi.
    accepts: list[dict[str, Any]] = []
    for record in records:
        if record.get("event") == "decision" and record.get("decision") == "accept":
            accepts.append(record)
        elif record.get("event") == "manual_undo":
            undone = record.get("param")
            for index in range(len(accepts) - 1, -1, -1):
                if accepts[index].get("param") == undone:
                    del accepts[index]
                    break
    if not accepts:
        return "Nessuna ottimizzazione da annullare."
    active = accepts[-1]
    param = active.get("param")
    old_value = active.get("old")
    if param is None or old_value is None:
        return "Storico non interpretabile."
    ok, note = apply_value(str(param), old_value)
    _history({"event": "manual_undo", "param": param, "restored": old_value,
              "ok": ok, "note": note})
    return (f"Ripristinato {param} = {old_value} ({note})." if ok
            else f"Rollback fallito per {param}: {note}")


def status_text() -> str:
    """Riepilogo per il comando vocale «stato del tuning»."""
    state = load_state()
    if state.get("frozen"):
        return "Il tuning e' congelato: nessun esperimento e' in corso."
    experiment = state.get("experiment")
    if experiment:
        return (f"Tuning attivo. Esperimento su {experiment.get('param')}: "
                f"{experiment.get('old_value')} -> {experiment.get('new_value')}, "
                f"{experiment.get('collected', 0)}/{state.get('min_interactions', 30)} interazioni.")
    last = state.get("last_decision")
    if last:
        return (f"Tuning attivo, nessun esperimento in corso. Ultima decisione: "
                f"{last.get('param')} -> {last.get('value')} "
                f"(latenza {last.get('latency_before')} -> {last.get('latency_after')}).")
    return "Tuning attivo, in attesa di dati sufficienti per il primo esperimento."


def public_state() -> dict[str, Any]:
    """Stato per il pannello UI."""
    state = load_state()
    limits = load_limits()
    history_tail: list[dict[str, Any]] = []
    try:
        lines = HISTORY_PATH.read_text(encoding="utf-8").splitlines()[-30:]
        for line in lines:
            try:
                history_tail.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except OSError:
        pass
    params = {
        name: {
            "value": get_current(name),
            "min": limits[name].get("min"),
            "max": limits[name].get("max"),
            "step": limits[name].get("step"),
            "choices": limits[name].get("choices"),
            "description": limits[name].get("description", ""),
        }
        for name in PARAM_ORDER if name in limits
    }
    return {
        "ok": True,
        "frozen": bool(state.get("frozen")),
        "experiment": state.get("experiment"),
        "last_decision": state.get("last_decision"),
        "min_interactions": state.get("min_interactions"),
        "params": params,
        "history": history_tail,
    }


def apply_pending_at_startup() -> None:
    """All'avvio: un esperimento su parametro "requires_restart" (es.
    whisper_model) ha il nuovo valore gia' in settings.json e attivo dal
    processo corrente; la fase passa a "measuring" e la raccolta riparte."""
    state = load_state()
    experiment = state.get("experiment")
    if experiment and experiment.get("phase") == "pending_restart":
        experiment["phase"] = "measuring"
        experiment["collected"] = 0
        if isinstance(state.get("_comparison"), dict):
            state["_comparison"]["samples"] = []
        experiment["started_utc"] = _utc_now()
        save_state(state)
        _history({"event": "restart_resume", "param": experiment.get("param")})
