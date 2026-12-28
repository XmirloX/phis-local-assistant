# -*- coding: utf-8 -*-
"""Valutazione vocale Phis: set di frasi -> Piper -> Whisper -> classifier -> Ollama.

Produce .runtime/voice_eval_results.json con, per frase e variante:
- trascrizione Whisper (base e small, CPU int8 come in produzione)
- WER vs testo atteso
- esito fast-path / classifier (needs_tools, bundle)
- tool previsto vs tool chiamato dal modello (chiamata reale a Ollama)

Uso: .venv/Scripts/python.exe tools/voice_eval.py [--skip-ollama] [--only-whisper]
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
import unicodedata
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
import tools  # noqa: E402
import main as phis_main  # noqa: E402

SR = 16000
OUT_DIR = config.RUNTIME_DIR / "voice_eval"
RESULTS_PATH = config.RUNTIME_DIR / "voice_eval_results.json"

# (testo, tool atteso o None per chat/fast-path, categoria)
PHRASES: list[tuple[str, str | None, str]] = [
    # --- apertura app: formulazioni diverse ---
    ("Phis, apri il blocco note", "open_application", "app"),
    ("Phis, puoi aprire la calcolatrice", "open_application", "app"),
    ("Phis, vorrei aprire Spotify", "open_application", "app"),
    ("Phis, lancia il browser", "open_application", "app"),
    ("Phis, avvia Google", "open_application", "app"),
    ("Phis, apri l'esplora file", "open_application", "app"),
    # --- web ---
    ("Phis, cerca su Google il meteo di domani", "open_url", "web"),
    ("Phis, apri youtube", "open_url", "web"),
    ("Phis, vai su google e cerca ricette di pasta", None, "web"),
    ("Phis, apri il sito di Arera", "open_url", "web"),
    # --- file ---
    ("Phis, che file ci sono nella cartella documenti", "list_dir", "files"),
    ("Phis, leggi il file notes.txt", "read_text_file", "files"),
    ("Phis, cerca il file budget", "search_local_files", "files"),
    ("Phis, cosa c'è scritto nel mio curriculum", "search_local_files", "files"),
    # --- sistema / diagnostica ---
    ("Phis, come sta la RAM", "system_diagnostics", "system"),
    ("Phis, mostrami la diagnostica del sistema", "system_diagnostics", "system"),
    ("Phis, quante finestre ho aperto", "list_open_windows", "system"),
    ("Phis, blocca il PC", "lock_computer", "system"),
    # --- appunti / contesto ---
    ("Phis, cosa ho copiato negli appunti", "read_clipboard", "system"),
    ("Phis, analizza quello che ho copiato", None, "system"),
    # --- schermo ---
    ("Phis, cosa vedi sullo schermo", None, "screen"),
    ("Phis, che finestre sono aperte", "list_open_windows", "screen"),
    # --- digitazione / scrittura ---
    ("Phis, scrivi 'buongiorno' nel documento", "type_text", "write"),
    ("Phis, crea un file di testo chiamato lista della spesa", "write_text_file", "write"),
    # --- domande generali / chat ---
    ("Phis, chi sei", None, "chat"),
    ("Phis, come stai", None, "chat"),
    ("Phis, che ore sono", None, "chat"),
    ("Phis, dimmi una curiosità sulla luna", None, "chat"),
    ("Phis, cos'è l'intelligenza artificiale", None, "chat"),
    ("Phis, spiegami la differenza tra RAM e disco", None, "chat"),
    ("Phis, che tempo fa domani a Milano", None, "chat"),
    ("Phis, traduci buongiorno in inglese", None, "chat"),
    ("Phis, cosa puoi fare", None, "chat"),
    ("Phis, dimmi una frase motivazionale", None, "chat"),
    # --- saluti / cortesia ---
    ("Phis, ciao", None, "chat"),
    ("Phis, buonasera", None, "chat"),
    ("Phis, grazie mille", None, "chat"),
    # --- comandi ambigui / composti ---
    ("Phis, apri il blocco note e scrivici ciao", None, "compound"),
    ("Phis, cerca il file e poi leggilo", None, "compound"),
    ("Phis, dimmi cosa vedi", None, "screen"),
    ("Phis, non aprire google", None, "negation"),
    ("Phis, chiudi il blocco note", None, "close"),
    ("Phis, termina il processo chrome", None, "close"),
]


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", " ", text).strip()


def wer(ref: str, hyp: str) -> float:
    r, h = normalize(ref).split(), normalize(hyp).split()
    if not r:
        return 0.0 if not h else 1.0
    prev = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        cur = [i]
        for j, hw in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rw != hw)))
        prev = cur
    return prev[-1] / len(r)


def resample(audio, src_sr: int, dst_sr: int):
    import numpy as np
    if src_sr == dst_sr:
        return audio
    n_out = int(round(len(audio) * dst_sr / src_sr))
    if n_out <= 0:
        return audio[:0]
    xp = np.linspace(0, len(audio) - 1, len(audio))
    x = np.linspace(0, len(audio) - 1, n_out)
    return np.interp(x, xp, audio).astype(np.float32)


def synth_piper(text: str) -> "object":
    import numpy as np
    from piper_tts import PiperVoice
    voice = PiperVoice.load(str(config.PIPER_MODEL_PATH), use_cuda=False)
    chunks = [np.frombuffer(c.audio_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
              for c in voice.synthesize(text)]
    audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    return resample(audio, 22050, SR)


def add_noise(audio, snr_db: float = 18.0):
    import numpy as np
    rng = np.random.default_rng(42)
    rms = float(np.sqrt(np.mean(audio ** 2))) or 1e-6
    noise_rms = rms / (10 ** (snr_db / 20))
    return np.clip(audio + rng.normal(0, noise_rms, len(audio)).astype(np.float32), -1, 1)


def speed_change(audio, factor: float):
    """factor>1 = piu' veloce (durata /factor)."""
    import numpy as np
    n_out = max(1, int(round(len(audio) / factor)))
    xp = np.linspace(0, len(audio) - 1, len(audio))
    x = np.linspace(0, len(audio) - 1, n_out)
    return np.interp(x, xp, audio).astype(np.float32)


def transcribe_all(utterances: dict[str, "object"], models: list[str]):
    """utterances: {key: float32 audio}. Returns {key: {model: (text, stats)}}."""
    from faster_whisper import WhisperModel
    import numpy as np
    import audio_io
    initial_prompt, hotwords = audio_io.asr_prompt_options()
    out: dict[str, dict] = {k: {} for k in utterances}
    engines = {}
    for name in models:
        engines[name] = WhisperModel(
            name, device="cpu", compute_type="int8",
            download_root=str(config.MODELS_DIR / "whisper"), cpu_threads=4)
    for key, audio in utterances.items():
        for name, engine in engines.items():
            t0 = time.perf_counter()
            segments, info = engine.transcribe(
                audio, language="it", beam_size=config.WHISPER_BEAM_SIZE, best_of=1, temperature=0,
                vad_filter=False, condition_on_previous_text=False,
                initial_prompt=initial_prompt, hotwords=hotwords)
            segs = list(segments)
            text = " ".join(s.text.strip() for s in segs).strip()
            stats = {
                "avg_logprob": round(sum(float(s.avg_logprob or 0) for s in segs) / max(1, len(segs)), 3),
                "no_speech_prob": round(max((float(s.no_speech_prob or 0) for s in segs), default=0), 3),
                "compression_ratio": round(max((float(s.compression_ratio or 0) for s in segs), default=0), 3),
            }
            out[key][name] = {"text": text, "stats": stats,
                              "asr_s": round(time.perf_counter() - t0, 3)}
            print(f"  ASR {name} {key}: {out[key][name]['asr_s']}s -> {text[:70]!r}", flush=True)
    return out


def classify(command: str) -> dict:
    """Solo regex/classifier, nessuna chiamata al modello.

    _search_intent esegue davvero open_url: lo sostituiamo con uno stub
    per non aprire il browser durante la valutazione.
    """
    real_open_url = tools.open_url
    tools.open_url = lambda target, engine="auto": f"OPEN_URL({target}|{engine})"
    try:
        wake = phis_main._wake_command(command)
        body = wake if isinstance(wake, str) and wake.strip() else command
        result = {
            "wake": wake,
            "time": phis_main._time_intent(body),
            "calc": phis_main._calc_intent(body),
            "search": phis_main._search_intent(body),
            "site": phis_main._site_url_for(body),
            "google": phis_main._google_intent(body),
            "app": phis_main._application_intent(body),
            "lock": phis_main._lock_intent(body),
            "screen": phis_main._screen_look_intent(body),
            "smalltalk": phis_main._smalltalk_reply(body) is not None,
            "needs_tools": tools.needs_tools(body),
            "bundle": tools.select_bundle(body),
            "body": body,
        }
    finally:
        tools.open_url = real_open_url
    return result


def ask_model(command: str) -> dict:
    """Chiamata Ollama reale con gli stessi schemi di produzione."""
    schemas = tools.schemas_for_command(command)
    messages = [
        {"role": "system", "content": config.SYSTEM_PROMPT},
        {"role": "user", "content": command},
    ]
    t0 = time.perf_counter()
    payload = phis_main._ollama_chat(
        messages, with_tools=schemas is not None, tool_schemas=schemas)
    elapsed = time.perf_counter() - t0
    message = payload.get("message", {})
    calls = message.get("tool_calls") or []
    names = []
    for call in calls:
        fn = call.get("function", {})
        args = fn.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        names.append({"name": fn.get("name"), "args": args})
    disguised = phis_main._disguised_tool_call(message.get("content")) if not calls else None
    if disguised and disguised[0] in phis_main._TOOL_NAMES:
        names.append({"name": disguised[0], "args": disguised[1], "disguised": True})
    return {"tools": names, "content": str(message.get("content") or "")[:300],
            "elapsed_s": round(elapsed, 2), "schemas": None if schemas is None else len(schemas)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-ollama", action="store_true")
    parser.add_argument("--only-whisper", action="store_true")
    parser.add_argument("--whisper", default="base,small")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    variants = {
        "clean": lambda a: a,
        "rumore": lambda a: add_noise(a, 18.0),
        "veloce": lambda a: speed_change(a, 1.18),
        "lento": lambda a: speed_change(a, 0.85),
    }

    # 1) Sintesi
    print(f"[1/4] Sintesi Piper per {len(PHRASES)} frasi...", flush=True)
    base_audio: dict[str, object] = {}
    for i, (text, _exp, _cat) in enumerate(PHRASES):
        base_audio[f"p{i:02d}"] = synth_piper(text)
        if i % 10 == 0:
            print(f"  {i}/{len(PHRASES)}", flush=True)

    # 2) Varianti + Whisper
    print("[2/4] Whisper su varianti...", flush=True)
    utterances: dict[str, object] = {}
    keys: list[tuple[str, str]] = []  # (phrase_key, variant)
    for pk, audio in base_audio.items():
        for vname, fn in variants.items():
            utterances[f"{pk}:{vname}"] = fn(audio)
            keys.append((pk, vname))
    whisper_models = [m.strip() for m in args.whisper.split(",") if m.strip()]
    asr = transcribe_all(utterances, whisper_models)

    # 3) Classificazione testuale su ogni trascrizione
    print("[3/4] Classificazione...", flush=True)
    results = []
    for i, (text, expected, category) in enumerate(PHRASES):
        pk = f"p{i:02d}"
        entry = {"phrase": text, "expected_tool": expected, "category": category, "variants": {}}
        for vname in variants:
            key = f"{pk}:{vname}"
            vres = {"audio_s": round(len(utterances[key]) / SR, 2)}
            for wname in whisper_models:
                tr = asr[key][wname]
                command_text = tr["text"]
                cls = classify(command_text)
                # comando dopo wake word (come in produzione)
                wake = cls["wake"]
                command = wake if isinstance(wake, str) else command_text
                vres[wname] = {
                    "transcript": command_text,
                    "wer": round(wer(text, command_text), 3),
                    **tr["stats"], "asr_s": tr["asr_s"],
                    "classify": cls,
                    "command": cls.get("body") or command_text,
                }
            entry["variants"][vname] = vres
        results.append(entry)

    # 4) Modello Ollama: ground truth + trascrizioni diverse dall'atteso
    ollama_jobs: list[tuple[int, str, str, str]] = []  # (phrase_idx, variant, whisper, command)
    if not args.skip_ollama:
        print("[4/4] Chiamate Ollama...", flush=True)
        for i, (text, _e, _c) in enumerate(PHRASES):
            command = phis_main._typed_command(text)
            ollama_jobs.append((i, "gt", "-", command))
        for i, entry in enumerate(results):
            pk = f"p{i:02d}"
            for vname in ("clean", "rumore"):
                for wname in whisper_models:
                    v = entry["variants"][vname][wname]
                    cmd = v["command"]
                    if isinstance(cmd, str) and cmd.strip() and normalize(cmd) != normalize(entry["phrase"]):
                        ollama_jobs.append((i, vname, wname, cmd))
        print(f"  {len(ollama_jobs)} chiamate al modello", flush=True)
        for n, (i, vname, wname, command) in enumerate(ollama_jobs):
            try:
                resp = ask_model(command)
            except Exception as exc:
                resp = {"error": str(exc)[:200]}
            results[i]["variants"].setdefault(vname, {}).setdefault("ollama", {})[wname if wname != "-" else "gt"] = {
                "command": command, **resp}
            if n % 10 == 0:
                print(f"  {n}/{len(ollama_jobs)}", flush=True)
            RESULTS_PATH.write_text(json.dumps(
                {"phrases": results, "ollama_jobs": len(ollama_jobs)},
                ensure_ascii=False, indent=1), encoding="utf-8")

    RESULTS_PATH.write_text(json.dumps(
        {"phrases": results, "ollama_jobs": len(ollama_jobs)},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nRisultati: {RESULTS_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
