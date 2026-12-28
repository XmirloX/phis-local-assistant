# -*- coding: utf-8 -*-
"""Simula la logica VAD di audio_io._capture_loop su audio sintetizzato.

Misura, per diverse soglie di silenzio, quante pause interne vengono
mantenute nell'utterance e quanta attesa aggiunge il trailing silence.
"""
from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from vad_timing import release_threshold, silence_frame_limit  # noqa: E402

SR = 16000
BLOCK = 512
PRE_ROLL_S = 0.30
MIN_SPEECH_S = 0.25
MAX_UTT_S = 20.0


def load_silero():
    import torch
    torch.set_num_threads(1)
    from silero_vad import load_silero_vad
    return load_silero_vad(onnx=True), torch


def vad_probs(audio: np.ndarray, vad, torch, threshold: float) -> np.ndarray:
    n = len(audio) // BLOCK
    probs = np.zeros(n, dtype=np.float32)
    for i in range(n):
        frame = audio[i * BLOCK:(i + 1) * BLOCK]
        with torch.inference_mode():
            probs[i] = float(vad(torch.from_numpy(frame.astype(np.float32)), SR).item())
        if i % 200 == 0:
            vad.reset_states()
    return probs


def segment(probs: np.ndarray, silence_s: float) -> list[tuple[float, float, float]]:
    """Ritorna (start_s, end_s, coda_dopo_ultima_voce_s) per ogni utterance."""
    preroll_n = math.ceil(PRE_ROLL_S * SR / BLOCK)
    silence_limit = silence_frame_limit(silence_s, SR, BLOCK)
    max_blocks = int(MAX_UTT_S * SR / BLOCK)
    frame_dur = BLOCK / SR
    segs = []
    active = False
    start_idx = 0
    silent = 0
    last_voice_idx = -1
    speech_len = 0
    for i, p in enumerate(probs):
        voice = p >= (release_threshold(0.5) if active else 0.5)
        if voice:
            last_voice_idx = i
            if not active:
                active = True
                start_idx = max(0, i - preroll_n)
                speech_len = i - start_idx + 1
                silent = 0
            else:
                speech_len += 1
                silent = 0
        elif active:
            speech_len += 1
            silent += 1
        if active and (silent >= silence_limit or speech_len >= max_blocks):
            dur = speech_len * frame_dur
            if dur >= MIN_SPEECH_S and last_voice_idx >= 0:
                end_idx = i - silent + 1
                segs.append((
                    round(start_idx * frame_dur, 2),
                    round(end_idx * frame_dur, 2),
                    round((i - last_voice_idx) * frame_dur, 2),
                ))
            active = False
            silent = 0
            speech_len = 0
            last_voice_idx = -1
    if active:
        dur = speech_len * frame_dur
        if dur >= MIN_SPEECH_S:
            segs.append((round(start_idx * frame_dur, 2),
                         round((start_idx + speech_len) * frame_dur, 2), None))
    return segs


def main() -> int:
    spec = importlib.util.spec_from_file_location("ve", ROOT / "tools" / "voice_eval.py")
    ve = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ve)
    vad, torch = load_silero()

    frase1 = ve.synth_piper("Phis, apri il blocco note")
    frase2 = ve.synth_piper("e scrivici buongiorno")
    gap = lambda s: np.zeros(int(s * SR), dtype=np.float32)
    tests = {
        "pausa_0.3s": np.concatenate([frase1[: len(frase1)//2], gap(0.3), frase1[len(frase1)//2:]]),
        "pausa_0.5s": np.concatenate([frase1[: len(frase1)//2], gap(0.5), frase1[len(frase1)//2:]]),
        "pausa_0.8s": np.concatenate([frase1[: len(frase1)//2], gap(0.8), frase1[len(frase1)//2:]]),
        "due_frasi_gap0.4": np.concatenate([frase1, gap(0.4), frase2]),
        "due_frasi_gap0.6": np.concatenate([frase1, gap(0.6), frase2]),
        "due_frasi_gap1.0": np.concatenate([frase1, gap(1.0), frase2]),
    }
    for name, audio in tests.items():
        probs = vad_probs(audio, vad, torch, 0.5)
        print(f"\n== {name} (audio {len(audio)/SR:.2f}s) ==")
        for silence_s in (0.30, 0.40, 0.50, 0.70, 1.00):
            segs = segment(probs, silence_s)
            desc = " | ".join(
                f"{s:.2f}-{e:.2f}" + (f"(coda+{c:.2f})" if c is not None else "(aperto)")
                for s, e, c in segs)
            print(f"  sil={silence_s:.2f}s -> {len(segs)} utt: {desc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
