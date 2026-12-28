"""Memoria procedurale leggera: regole derivate da errori di tool passati.

Ogni fallimento di strumento viene classificato in un tipo deterministico e
abbinato a una regola di prevenzione fissa. Le regole piu' rilevanti al
comando corrente vengono iniettate nel system prompt; il file
`.runtime/lessons.json` contiene solo metadati strutturati (mai testo libero
dell'utente, contenuti di file o output di comandi).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import config

LESSONS_FILE = config.RUNTIME_DIR / "lessons.json"
MAX_LESSONS = 30
MAX_INJECTED = 3

# (pattern, fix_rule) per tipo di errore; generati da template, non dal modello.
_RULES: dict[str, tuple[str, str]] = {
    "not_found": (
        "percorso o file non trovato",
        "Prima di leggere o scrivere un file, esegui list_dir sulla cartella genitore per verificare il nome esatto.",
    ),
    "outside_roots": (
        "percorso fuori dalle cartelle consentite",
        "Usa solo percorsi dentro Documenti, Desktop, Downloads, Immagini, Video e la cartella del progetto Phis.",
    ),
    "invalid_args": (
        "argomenti non validi per lo schema del tool",
        "Ricontrolla gli argomenti rispetto allo schema: nomi di campo esatti, tipi e campi obbligatori.",
    ),
    "permission": (
        "accesso negato o file bloccato",
        "Il file potrebbe essere in uso da un'altra app; riprova con un nome diverso o attendi che si liberi.",
    ),
    "decode": (
        "errore di codifica del file",
        "Se la lettura fallisce per codifica, il file potrebbe essere binario o cp1252: prova read_file_range o un'altra strategia.",
    ),
    "generic": (
        "errore generico dello strumento",
        "Leggi attentamente il messaggio di errore e correggi argomento o percorso prima di riprovare.",
    ),
}

_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("outside_roots", ("fuori dalle cartelle", "non consentit", "outside")),
    ("not_found", ("non esiste", "non è un file", "non e un file", "non è una cartella",
                   "non e una cartella", "non trovato", "non contiene", "no such", "not found")),
    ("invalid_args", ("argoment", "schema", "obbligator", "non valido", "non valida")),
    ("permission", ("permission", "accesso negato", "bloccato", "in uso", "denied")),
    ("decode", ("utf", "decode", "codifica", "unicode")),
)


def _classify(error_text: str) -> tuple[str, str, str]:
    """Restituisce (error_type, pattern, fix_rule) dal testo dell'errore."""
    lowered = str(error_text).casefold()
    for error_type, keywords in _KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            pattern, fix_rule = _RULES[error_type]
            return error_type, pattern, fix_rule
    pattern, fix_rule = _RULES["generic"]
    return "generic", pattern, fix_rule


_load_cache: tuple[float | None, dict[str, dict[str, Any]]] | None = None


def _load() -> dict[str, dict[str, Any]]:
    global _load_cache
    try:
        mtime = LESSONS_FILE.stat().st_mtime
    except OSError:
        mtime = None
    if _load_cache is not None and _load_cache[0] == mtime:
        return _load_cache[1]
    try:
        data = json.loads(LESSONS_FILE.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        data = {}
    _load_cache = (mtime, data)
    return data


def _save(data: dict[str, dict[str, Any]]) -> None:
    global _load_cache
    try:
        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        tmp = LESSONS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, LESSONS_FILE)
        try:
            _load_cache = (LESSONS_FILE.stat().st_mtime, data)
        except OSError:
            _load_cache = None
    except OSError:
        pass


def record_failure(tool: str, error_text: str) -> None:
    """Registra un fallimento di tool; incrementa il contatore della lezione."""
    tool = str(tool or "unknown")[:64]
    error_type, pattern, fix_rule = _classify(error_text)
    key = f"{tool}:{error_type}"
    now = time.time()
    data = _load()
    entry = data.get(key)
    if entry is None:
        entry = {"tool": tool, "error_type": error_type, "pattern": pattern,
                 "fix_rule": fix_rule, "count": 0, "last_seen": 0.0}
        data[key] = entry
    entry["count"] = int(entry.get("count", 0)) + 1
    entry["last_seen"] = now
    if len(data) > MAX_LESSONS:
        oldest = sorted(data.items(), key=lambda item: item[1].get("last_seen", 0))
        for stale_key, _ in oldest[: len(data) - MAX_LESSONS]:
            data.pop(stale_key, None)
    _save(data)
    print(f"PHIS_LESSON | {tool}: {error_type} (x{entry['count']}) — {pattern}", flush=True)


def prompt_section(command: str) -> str:
    """Sezione di regole da iniettare nel system prompt per questo comando."""
    data = _load()
    if not data:
        return ""
    cmd = str(command or "").casefold()
    scored: list[tuple[int, float, dict[str, Any]]] = []
    for entry in data.values():
        tool = str(entry.get("tool", "")).casefold()
        score = int(entry.get("count", 1))
        if tool and (tool in cmd or any(part in cmd for part in tool.split("_") if len(part) > 3)):
            score += 4
        scored.append((score, float(entry.get("last_seen", 0)), entry))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    top = scored[:MAX_INJECTED]
    rules = "\n".join(f"- {entry['fix_rule']}" for _score, _ts, entry in top)
    return ("\n\nErrori passati su strumenti (applica queste regole per non ripeterli):\n" + rules)
