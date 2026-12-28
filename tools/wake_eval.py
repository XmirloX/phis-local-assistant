# -*- coding: utf-8 -*-
"""Valuta candidate wake word: per ogni nome, sintetizza comandi
"<nome>, <corpo>" con Piper, li passa a Whisper con il prompt di
produzione e misura il tasso di riconoscimento (la wake word deve
sopravvivere nella trascrizione perche' _wake_command la trovi).

Uso: .venv/Scripts/python.exe tools/wake_eval.py [--whisper small] [--quick]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import unicodedata
import re
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import config  # noqa: E402
import audio_io  # noqa: E402
import voice_eval as ve  # noqa: E402

# Candidate: attuale + "Lok" (richiesta) + alternative suggerite.
# Le alternative sono parole corte e frequenti in italiano: Whisper le
# tende a preservare meglio di forme inventate.
CANDIDATES = ["Phis", "Lok", "Milo", "Nilo", "Luca"]

BODIES = [
    "apri il blocco note",
    "che ore sono",
    "cerca su Google il meteo di domani",
    "come sta la RAM",
    "apri youtube",
    "scrivi buongiorno nel documento",
    "che file ci sono nella cartella documenti",
    "chiudi il blocco note",
    "dimmi una curiosita sulla luna",
    "blocca il PC",
]


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", " ", text).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--whisper", default="small")
    ap.add_argument("--quick", action="store_true", help="solo varianti clean")
    args = ap.parse_args()

    variants = {"clean": lambda a: a, "rumore": lambda a: ve.add_noise(a, 18.0)}
    if not args.quick:
        variants["veloce"] = lambda a: ve.speed_change(a, 1.18)
        variants["lento"] = lambda a: ve.speed_change(a, 0.85)

    # Sintesi: una frase per (candidato, corpo, variante base)
    print(f"[1/3] Sintesi {len(CANDIDATES)} candidati x {len(BODIES)} corpi...", flush=True)
    import numpy as np
    from piper_tts import PiperVoice
    voice = PiperVoice.load(str(config.PIPER_MODEL_PATH), use_cuda=False)

    def synth(text: str):
        chunks = [np.frombuffer(c.audio_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                  for c in voice.synthesize(text)]
        audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
        return ve.resample(audio, 22050, ve.SR)

    utterances: dict[str, object] = {}
    keys: list[tuple[str, str, str]] = []  # (candidate, body_idx, variant)
    for cand in CANDIDATES:
        for bi, body in enumerate(BODIES):
            base = synth(f"{cand}, {body}")
            for vname, fn in variants.items():
                key = f"{cand}|{bi}|{vname}"
                utterances[key] = fn(base)
                keys.append((cand, str(bi), vname))
            if (CANDIDATES.index(cand) * len(BODIES) + bi) % 20 == 0:
                print(f"  {CANDIDATES.index(cand) * len(BODIES) + bi}/{len(CANDIDATES) * len(BODIES)}", flush=True)

    # Whisper
    print(f"[2/3] Whisper {args.whisper} su {len(utterances)} utterance...", flush=True)
    asr = ve.transcribe_all(utterances, [m.strip() for m in args.whisper.split(",")])

    # Riconoscimento: la wake word normalizzata deve comparire nella
    # trascrizione (come farebbe _wake_command). Match su parola intera.
    print("[3/3] Riconoscimento...", flush=True)
    results: dict[str, dict] = {}
    for cand, bi, vname in keys:
        key = f"{cand}|{bi}|{vname}"
        text = asr[key][args.whisper.split(",")[0].strip()]["text"]
        norm = " " + normalize(text) + " "
        wake_norm = normalize(cand)
        # match parola intera
        hit = re.search(r"(?<![a-z0-9])" + re.escape(wake_norm) + r"(?![a-z0-9])", norm) is not None
        # tolleranza: forme note di "Phis" (fis, fiss, fìs) per il candidato attuale
        if not hit and cand == "Phis":
            hit = any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", norm)
                      for w in ("fis", "fiss"))
        slot = results.setdefault(cand, {"total": 0, "hits": 0, "variants": {},
                                          "miss_examples": []})
        slot["total"] += 1
        slot["hits"] += int(hit)
        vs = slot["variants"].setdefault(vname, {"total": 0, "hits": 0})
        vs["total"] += 1
        vs["hits"] += int(hit)
        if not hit and len(slot["miss_examples"]) < 6:
            slot["miss_examples"].append(text[:90])

    out = {
        "whisper": args.whisper,
        "candidates": {c: {
            "rate": round(s["hits"] / s["total"], 3),
            "hits": s["hits"], "total": s["total"],
            "variants": {v: round(d["hits"] / d["total"], 3) for v, d in s["variants"].items()},
            "miss_examples": s["miss_examples"],
        } for c, s in results.items()},
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    out_path = config.RUNTIME_DIR / "wake_eval_results.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"scritto {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
