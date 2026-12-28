"""PowerShell-friendly setup helpers; avoids fragile inline Python quoting."""
from __future__ import annotations

import argparse
import json

import config


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--print-settings", action="store_true")
    parser.add_argument("--warmup", action="store_true")
    args = parser.parse_args()

    if args.print_settings:
        print(json.dumps(dict(
            model=config.OLLAMA_MODEL_NAME,
            assistant=config.ASSISTANT_NAME,
            system=config.SYSTEM_PROMPT,
            candidates=config.OLLAMA_MODEL_CANDIDATES,
            context=config.OLLAMA_CONTEXT,
            tokens=config.OLLAMA_MAX_TOKENS,
        ), ensure_ascii=True))
        return 0

    if args.warmup:
        from faster_whisper import WhisperModel
        WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8",
                     download_root=str(config.MODELS_DIR / "whisper"))
        from silero_vad import load_silero_vad
        # Use the ONNX model: newer PyTorch builds may no longer expose
        # torch.jit.load, which Silero's packaged JIT model requires.
        load_silero_vad(onnx=True)
        print("Modelli audio pronti.")
        return 0

    parser.error("seleziona --print-settings o --warmup")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
