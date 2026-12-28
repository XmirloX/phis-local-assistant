# -*- coding: utf-8 -*-
"""Sonda di latenza Ollama: replica il payload di produzione e legge i
campi nativi del turno finale (load_duration, prompt_eval_count,
prompt_eval_cached_count, prompt_eval_duration, eval_duration).

Uso: .venv/Scripts/python.exe tools/latency_probe.py [--unload]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
import tools  # noqa: E402

URL = config.OLLAMA_BASE_URL.rstrip("/") + "/api/chat"


def chat(messages, with_tools=True, keep_alive="5m", num_ctx=None) -> dict:
    body = {
        "model": config.OLLAMA_MODEL_NAME,
        "messages": messages,
        "stream": True,
        "keep_alive": keep_alive,
        "options": {
            "num_ctx": num_ctx or config.OLLAMA_CONTEXT,
            "num_predict": config.OLLAMA_MAX_TOKENS,
            "temperature": 0.35,
            "num_thread": 4,
        },
    }
    if with_tools:
        body["tools"] = tools.TOOL_SCHEMAS
    req = urllib.request.Request(
        URL, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    t0 = time.perf_counter()
    first_token_at = None
    last = {}
    with urllib.request.urlopen(req, timeout=240) as resp:
        for raw in resp:
            if not raw.strip():
                continue
            chunk = json.loads(raw.decode("utf-8"))
            msg = chunk.get("message") or {}
            if (msg.get("content") or msg.get("tool_calls")) and first_token_at is None:
                first_token_at = time.perf_counter()
            last = chunk
    total = time.perf_counter() - t0
    ttft = (first_token_at - t0) if first_token_at else None
    return {
        "wall_s": round(total, 2),
        "ttft_s": round(ttft, 2) if ttft else None,
        "load_s": round(last.get("load_duration", 0) / 1e9, 2),
        "prompt_eval_count": last.get("prompt_eval_count"),
        "prompt_eval_cached": last.get("prompt_eval_cached_count"),
        "prompt_eval_s": round(last.get("prompt_eval_duration", 0) / 1e9, 2),
        "eval_count": last.get("eval_count"),
        "eval_s": round(last.get("eval_duration", 0) / 1e9, 2),
        "total_s": round(last.get("total_duration", 0) / 1e9, 2),
    }


def unload() -> None:
    body = {"model": config.OLLAMA_MODEL_NAME, "keep_alive": 0}
    req = urllib.request.Request(
        URL.replace("/api/chat", "/api/generate"),
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"},
        method="POST")
    try:
        urllib.request.urlopen(req, timeout=30).read()
        print("modello scaricato (keep_alive=0)")
    except Exception as exc:
        print(f"unload fallito: {exc}")


def fake_history(turns: int) -> list[dict]:
    hist = []
    for i in range(turns):
        hist.append({"role": "user", "content": f"comando di prova numero {i}: apri il blocco note"})
        hist.append({"role": "assistant", "content": f"Risposta di prova numero {i}: ho aperto il blocco note."})
    return hist


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unload", action="store_true", help="scarica il modello prima di iniziare")
    args = ap.parse_args()

    system = config.SYSTEM_PROMPT
    scenarios = []
    # prompt nudo (system + tools) senza storico
    scenarios.append(("nudo (system+tools)", [{"role": "system", "content": system},
                                             {"role": "user", "content": "che ore sono"}]))
    # storico crescente
    for turns in (5, 15, 30):
        msgs = [{"role": "system", "content": system}] + fake_history(turns) + [
            {"role": "user", "content": "che ore sono"}]
        scenarios.append((f"storico {turns} turni", msgs))
    # screen_context grande (come con OCR attivo)
    ctx = "<screen_context>\n" + ("Testo OCR di prova. " * 400)[:config.SCREEN_CONTEXT_MAX_CHARS] + "\n</screen_context>"
    msgs = [{"role": "system", "content": system}] + fake_history(10) + [
        {"role": "user", "content": ctx + "\n\nche ore sono"}]
    scenarios.append(("screen_context 4000car", msgs))
    # error_rules in coda
    msgs = [{"role": "system", "content": system}] + fake_history(10) + [
        {"role": "user", "content": "che ore sono\n\n<error_rules>" + ("regola di prova. " * 200) + "</error_rules>"}]
    scenarios.append(("error_rules grandi", msgs))

    if args.unload:
        unload()
        time.sleep(2)

    print(f"modello={config.OLLAMA_MODEL_NAME} ctx={config.OLLAMA_CONTEXT} "
          f"keep_alive={config.OLLAMA_KEEP_ALIVE}\n")
    for name, msgs in scenarios:
        try:
            r = chat(msgs)
        except Exception as exc:
            r = {"error": str(exc)[:200]}
        print(f"{name:24} {json.dumps(r, ensure_ascii=False)}", flush=True)
        time.sleep(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
