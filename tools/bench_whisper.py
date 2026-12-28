# -*- coding: utf-8 -*-
"""Benchmark Whisper: modelli/device/compute_type su campioni sintetizzati.

Riusa gli audio in .runtime/voice_eval se esistono, altrimenti sintetizza
qualche frase con Piper. Riporta secondi di trascrizione e VRAM (se GPU).
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

SR = 16000
OUT = ROOT / ".runtime" / "whisper_bench.json"


def gpu_free_mb() -> int | None:
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        used, free = [int(x) for x in r.stdout.strip().split(",")]
        return used, free
    except Exception:
        return None


def load_samples() -> list[np.ndarray]:
    cache = ROOT / ".runtime" / "voice_eval"
    samples = []
    # Riutilizza gli audio puliti generati dalla voice eval se presenti.
    piper_wavs = sorted(cache.glob("*.wav")) if cache.is_dir() else []
    if piper_wavs:
        import wave
        for p in piper_wavs[:12]:
            with wave.open(str(p), "rb") as w:
                frames = w.readframes(w.getnframes())
            samples.append(np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0)
    if not samples:
        import importlib.util
        spec = importlib.util.spec_from_file_location("ve", ROOT / "tools" / "voice_eval.py")
        ve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ve)
        for text in ["Phis, apri il blocco note", "Phis, che file c'è in documenti",
                     "Phis, dimmi una curiosità sulla luna", "Phis, cerca il meteo"]:
            samples.append(ve.synth_piper(text))
    return samples


def bench(model_name: str, device: str, compute: str, samples: list) -> dict:
    from faster_whisper import WhisperModel
    import config
    t0 = time.perf_counter()
    engine = WhisperModel(
        model_name, device=device, compute_type=compute,
        download_root=str(config.MODELS_DIR / "whisper"),
        cpu_threads=4 if device == "cpu" else 0)
    load_s = time.perf_counter() - t0
    times = []
    texts = []
    for audio in samples:
        t1 = time.perf_counter()
        segments, _ = engine.transcribe(
            audio, language="it", beam_size=1, best_of=1, temperature=0,
            vad_filter=False, condition_on_previous_text=False,
            initial_prompt="Assistente vocale Phis. Phis, dimmi.",
            hotwords="Phis, fis, fiss")
        list(segments)
        times.append(time.perf_counter() - t1)
        texts.append(" ".join(s.text for s in segments).strip()[:60])
    audio_total = sum(len(a) for a in samples) / SR
    return {
        "model": model_name, "device": device, "compute": compute,
        "load_s": round(load_s, 2),
        "rtf": round(sum(times) / audio_total, 3),
        "avg_s": round(sum(times) / len(times), 3),
        "max_s": round(max(times), 3),
        "audio_s": round(audio_total, 1),
        "sample_text": texts[0],
    }


def main() -> int:
    samples = load_samples()
    total_audio = sum(len(a) for a in samples) / SR
    print(f"Campioni: {len(samples)}, audio totale {total_audio:.1f}s", flush=True)
    configs = [
        ("base", "cpu", "int8"),
        ("small", "cpu", "int8"),
        ("small", "cuda", "float16"),
        ("small", "cuda", "int8_float16"),
        ("base", "cuda", "float16"),
    ]
    results = []
    for model, device, compute in configs:
        before = gpu_free_mb()
        try:
            res = bench(model, device, compute, samples)
        except Exception as exc:
            res = {"model": model, "device": device, "compute": compute,
                   "error": str(exc)[:200]}
        after = gpu_free_mb()
        res["gpu_used_mb"] = after[0] if after else None
        res["gpu_free_mb"] = after[1] if after else None
        res["gpu_delta_mb"] = (before[0] - after[0]) if (before and after) else None
        results.append(res)
        print(json.dumps(res, ensure_ascii=False), flush=True)
        OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
