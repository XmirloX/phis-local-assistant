# -*- coding: utf-8 -*-
"""Summarize Phis turn timings from the UTF-8 launcher log."""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path
from typing import Any


PREFIX = "PHIS_TURN_METRIC | "
PHASES = (
    ("vad_wait_s", "Attesa VAD"),
    ("asr_s", "Trascrizione ASR"),
    ("asr_end_after_speech_s", "Fine ASR dalla fine del parlato"),
    ("preparation_s", "Preparazione, incluso controllo GPU"),
    ("preparation_end_after_speech_s", "Preparazione completata dalla fine del parlato"),
    ("ollama_ttft_s", "Primo output Ollama dalla richiesta"),
    ("ollama_first_token_after_speech_s", "Primo output Ollama dalla fine del parlato"),
    ("ollama_generation_s", "Generazione Ollama, somma delle richieste"),
    ("ollama_end_after_speech_s", "Fine Ollama dalla fine del parlato"),
    ("piper_first_audio_after_text_s", "Primo audio Piper dal primo testo"),
    ("speech_end_to_first_audio_s", "Fine parlato → primo audio Phis"),
    ("turn_end_after_speech_s", "Fine turno dalla fine del parlato"),
)


def read_records(paths: list[Path]) -> tuple[list[dict[str, Any]], int]:
    records: list[dict[str, Any]] = []
    malformed = 0
    for path in paths:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.startswith(PREFIX):
                    continue
                try:
                    record = json.loads(line[len(PREFIX):])
                except json.JSONDecodeError:
                    malformed += 1
                    continue
                if isinstance(record, dict) and record.get("status") != "cancelled":
                    records.append(record)
    return records, malformed


def phase_values(records: list[dict[str, Any]], key: str) -> list[float]:
    values = []
    for record in records:
        value = record.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            values.append(float(value))
    return values


def percentile(values: list[float], p: float) -> float:
    """Linear interpolation between sorted observations (inclusive endpoints)."""
    if not values or not 0 <= p <= 100:
        raise ValueError("Servono valori e un percentile tra 0 e 100.")
    ordered = sorted(values)
    index = (len(ordered) - 1) * p / 100
    lower = math.floor(index)
    upper = math.ceil(index)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def grouped_event_metrics(path: Path) -> dict[tuple[str, str, bool], list[dict[str, Any]]]:
    groups: dict[tuple[str, str, bool], list[dict[str, Any]]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict) or not isinstance(event.get("metrics"), dict):
                continue
            metrics = event["metrics"]
            key = (str(event.get("via", "unknown")), str(metrics.get("route", "unknown")),
                   bool(event.get("screen")))
            groups.setdefault(key, []).append(metrics)
    return groups


def main() -> int:
    parser = argparse.ArgumentParser(description="Calcola mediana e valore peggiore delle fasi di Phis.")
    parser.add_argument(
        "logfile", nargs="?", type=Path,
        default=Path(__file__).resolve().parent / "logs",
        help="log UTF-8 o cartella log (predefinito: logs/; include phis-legacy-*.log)",
    )
    parser.add_argument("--events", type=Path,
                        help="Raggruppa le metriche da events.jsonl per ingresso, percorso e schermo.")
    args = parser.parse_args()
    if args.events:
        try:
            groups = grouped_event_metrics(args.events)
        except (OSError, UnicodeError) as exc:
            parser.error(str(exc))
        for (via, route, screen), records in sorted(groups.items()):
            print(f"{via} / {route} / schermo={screen} — {len(records)} turni")
            for key in ("vad_s", "asr_s", "preparation_s", "llm_ttft_s",
                        "llm_total_s", "first_audio_s", "turn_s"):
                values = phase_values(records, key)
                if values:
                    print(f"  {key}: mediana {statistics.median(values):.3f}s, "
                          f"P95 {percentile(values, 95):.3f}s, peggiore {max(values):.3f}s")
        return 0
    if args.logfile.is_dir():
        paths = sorted(args.logfile.glob("phis*.log"))
    elif args.logfile.is_file():
        paths = [args.logfile]
    else:
        parser.error(f"file di log non trovato: {args.logfile}")
    if not paths:
        parser.error(f"nessun file phis*.log trovato in: {args.logfile}")

    records, malformed = read_records(paths)
    if not records:
        print("Nessun turno completo con metriche trovato nel log.")
        return 0

    print(f"Turni analizzati: {len(records)} (turni annullati esclusi)")
    print(f"Log analizzati: {len(paths)} file in {args.logfile.resolve() if args.logfile.is_dir() else args.logfile.resolve()}")
    print(f"{'Fase':52} {'N':>5} {'Mediana':>12} {'P95':>12} {'Peggiore':>12}")
    print("-" * 97)
    for key, label in PHASES:
        values = phase_values(records, key)
        if not values:
            continue
        print(f"{label:52} {len(values):5d} {statistics.median(values):11.3f}s "
              f"{percentile(values, 95):11.3f}s {max(values):11.3f}s")
    if malformed:
        print(f"Righe metrica non leggibili: {malformed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
