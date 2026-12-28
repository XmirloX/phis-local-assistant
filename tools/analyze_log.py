# -*- coding: utf-8 -*-
"""Parse logs/phis.log into per-phase timing stats grouped by model.

Usage: .venv/Scripts/python.exe tools/analyze_log.py [logpath]
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PHASES = [
    "vad_wait_s",
    "asr_s",
    "asr_end_after_speech_s",
    "preparation_s",
    "preparation_end_after_speech_s",
    "ollama_ttft_s",
    "ollama_first_token_after_speech_s",
    "ollama_generation_s",
    "ollama_end_after_speech_s",
    "piper_first_audio_after_text_s",
    "speech_end_to_first_audio_s",
    "turn_end_after_speech_s",
]

MODEL_RE = re.compile(r"^Modello: (\S+)")
SETTING_RE = re.compile(r"^PHIS_SETTINGS:MODEL \| (\S+)")


def stats(values: list[float]) -> str:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return "-"
    n = len(vals)
    avg = sum(vals) / n
    p50 = vals[n // 2]
    mx = vals[-1]
    return f"n={n:3d} avg={avg:6.2f} p50={p50:6.2f} max={mx:6.2f}"


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("logs/phis.log")
    model = "phis-uncensored"
    groups: dict[str, list[dict]] = defaultdict(list)
    turns_meta: list[dict] = []
    pending_user: str | None = None
    pending_tools: list[str] = []

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        m = MODEL_RE.match(line)
        if m:
            model = m.group(1)
            continue
        m = SETTING_RE.match(line)
        if m:
            model = m.group(1)
            continue
        if line.startswith("Tu: "):
            pending_user = line[4:].strip()
            pending_tools = []
            continue
        if line.startswith("PHIS_TOOL | "):
            pending_tools.append(line.split("|", 1)[1].strip()[:80])
            continue
        if line.startswith("PHIS_CHAT | "):
            try:
                payload = json.loads(line.split("|", 1)[1])
                if payload.get("role") == "user":
                    pending_user = str(payload.get("text", ""))[:120]
            except json.JSONDecodeError:
                pass
            continue
        if line.startswith("PHIS_TURN_METRIC | "):
            try:
                rec = json.loads(line.split("|", 1)[1])
            except json.JSONDecodeError:
                continue
            rec["_model"] = model
            rec["_user"] = pending_user
            rec["_tools"] = list(pending_tools)
            groups[model].append(rec)
            turns_meta.append(rec)
            pending_user = None
            pending_tools = []

    print(f"Log: {path} — {len(turns_meta)} turni metricati")
    print("\n=== Tempi per fase (secondi dal fine del parlato /VAD) ===")
    header = f"{'modello':<22}" + "".join(f"{p[:14]:>15}" for p in PHASES[:8])
    print(header)
    for name, recs in groups.items():
        row = f"{name:<22}"
        for phase in PHASES[:8]:
            row += f"{stats([r.get(phase) for r in recs]):>15}"
        print(row)
        print(f"{'':<22}" + "".join(f"{'avg':>15}" for _ in PHASES[:8]))
    print("\n--- code ===")
    for name, recs in groups.items():
        row = f"{name:<22}"
        for phase in PHASES[8:]:
            row += f"{stats([r.get(phase) for r in recs]):>15}"
        print(row)

    print("\n=== Turni reali (comando -> tool -> tempi chiave) ===")
    for rec in turns_meta:
        user = (rec.get("_user") or "")[:60]
        tools_s = ",".join(t.split()[0] for t in rec.get("_tools", [])) or "-"
        key = (f"sp-aud {rec.get('speech_end_to_first_audio_s')} | "
               f"asr {rec.get('asr_s')} | ttft {rec.get('ollama_ttft_s')} | "
               f"gen {rec.get('ollama_generation_s')} | turn {rec.get('turn_end_after_speech_s')}")
        user = user.replace('"', "'")
        print(f"[{rec['_model'][:12]:<12}] {rec.get('status','?'):<10} tools={tools_s:<28} {key}  \"{user}\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
