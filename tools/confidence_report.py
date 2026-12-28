# -*- coding: utf-8 -*-
"""Report gate di confidenza ASR da .runtime/turn-metrics.jsonl.

Legge i turni reali (appena ne esistono) e stampa la distribuzione di
asr_avg_logprob / asr_no_speech_prob / asr_compression_ratio per esito.
Se il file non esiste o e' vuoto, esce con messaggio onesto.

Uso: .venv/Scripts/python.exe tools/confidence_report.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    i = min(len(s) - 1, max(0, int(round(p / 100 * (len(s) - 1)))))
    return s[i]


def main() -> int:
    path = config.RUNTIME_DIR / "turn-metrics.jsonl"
    if not path.exists():
        print(f"NESSUN DATO: {path} non esiste ancora.")
        print("La strumentazione (perf_log) scrive una riga per turno reale;")
        print("esegui qualche comando vocale in Phis e rilancia questo tool.")
        return 0
    turns = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            turns.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if not turns:
        print(f"NESSUN DATO: {path} e' vuoto ({len(turns)} righe parsate).")
        return 0

    def outcome(t: dict) -> str:
        status = str(t.get("status", ""))
        if status == "error":
            return "error"
        tools_called = int(t.get("tool_calls") or t.get("ollama_calls") or 0)
        if status == "cancelled" or "annull" in status:
            return "cancelled"
        return "ok" if status == "complete" else status or "?"

    groups: dict[str, list[dict]] = {}
    for t in turns:
        groups.setdefault(outcome(t), []).append(t)

    keys = ("asr_avg_logprob", "asr_no_speech_prob", "asr_compression_ratio")
    print(f"turni={len(turns)} file={path}\n")
    for name, rows in sorted(groups.items()):
        print(f"== {name} ({len(rows)} turni) ==")
        for k in keys:
            vals = [float(r[k]) for r in rows
                    if isinstance(r.get(k), (int, float))]
            if not vals:
                print(f"  {k}: nessun dato")
                continue
            print(f"  {k}: n={len(vals)} min={min(vals):.3f} p25={pct(vals,25):.3f} "
                  f"med={pct(vals,50):.3f} p75={pct(vals,75):.3f} max={max(vals):.3f}")
        print()

    # Proposta di soglia: con pochi dati la regola resta conservativa.
    ok_vals = [float(r["asr_avg_logprob"]) for r in groups.get("ok", [])
               if isinstance(r.get("asr_avg_logprob"), (int, float))]
    bad_vals = [float(r["asr_avg_logprob"]) for name, rows in groups.items() if name != "ok"
                for r in rows if isinstance(r.get("asr_avg_logprob"), (int, float))]
    if ok_vals and bad_vals:
        thr = min(ok_vals) - 0.05
        print(f"Proposta soglia avg_logprob < {thr:.2f} -> dubbio "
              f"(min ok={min(ok_vals):.2f}, max bad={max(bad_vals):.2f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
