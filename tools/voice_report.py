# -*- coding: utf-8 -*-
"""Aggrega .runtime/voice_eval_results.json in tabelle per il report."""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / ".runtime" / "voice_eval_results.json"


def main() -> int:
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    phrases = data["phrases"]
    whisper_models = ["base", "small"]
    variants = ["clean", "rumore", "veloce", "lento"]

    # --- WER aggregato per modello whisper x variante ---
    print("=== WER medio per Whisper x variante ===")
    print(f"{'whisper':<8}" + "".join(f"{v:>10}" for v in variants) + f"{'TOTALE':>10}")
    for w in whisper_models:
        row = f"{w:<8}"
        all_wer = []
        for v in variants:
            wers = [p["variants"][v][w]["wer"] for p in phrases
                    if w in p["variants"].get(v, {})]
            all_wer += wers
            row += f"{sum(wers)/len(wers):>10.3f}" if wers else f"{'-':>10}"
        row += f"{sum(all_wer)/len(all_wer):>10.3f}" if all_wer else ""
        print(row)

    # ---错误i WER per frase (small, clean) ---
    print("\n=== Frasi con WER>0 o trascrizione mancante (small) ===")
    for p in phrases:
        v = p["variants"].get("clean", {}).get("small")
        if not v:
            continue
        if v["wer"] > 0 or not v["transcript"]:
            print(f"  [{p['category']:<8}] atteso: {p['phrase']}")
            print(f"             ottenuto: {v['transcript']!r}  WER={v['wer']} logprob={v.get('avg_logprob')} nsp={v.get('no_speech_prob')}")

    # --- Classifier: needs_tools/bundle corretti? ---
    print("\n=== Classifier (sulla TRASCRIZIONE small/clean) ===")
    mism = []
    for p in phrases:
        v = p["variants"].get("clean", {}).get("small")
        if not v:
            continue
        cls = v["classify"]
        body = cls.get("body") or ""
        # atteso: tool -> needs_tools True; chat -> smalltalk o needs_tools False
        if p["expected_tool"]:
            ok = cls["needs_tools"]
        else:
            ok = (not cls["needs_tools"]) or cls["smalltalk"] or cls["screen"] or cls["google"] == "cancel"
        if not ok:
            mism.append((p, v, cls))
    print(f"classifier sorgente->sbagliato: {len(mism)}/{len(phrases)}")
    for p, v, cls in mism:
        print(f"  atteso_tool={p['expected_tool']} «{p['phrase']}» -> body={cls.get('body')!r} "
              f"needs_tools={cls['needs_tools']} bundle={cls['bundle']} wake={cls['wake']!r}")

    # --- Modello: tool scelto vs atteso ---
    print("\n=== Scelta tool del modello (gt = testo atteso) ===")
    stats = defaultdict(lambda: [0, 0])  # expected -> [ok, tot]
    wrong = []
    for p in phrases:
        exp = p["expected_tool"]
        for vname, vv in p["variants"].items():
            oll = vv.get("ollama") or {}
            for wname, resp in oll.items():
                if "error" in resp:
                    continue
                calls = resp.get("tools") or []
                got = calls[0]["name"] if calls else None
                if exp is None:
                    # atteso: nessun tool (o solo lettura coerente)
                    ok = got is None
                else:
                    ok = got == exp
                stats[(exp or "chat")][1] += 1
                if ok:
                    stats[(exp or "chat")][0] += 1
                else:
                    wrong.append((p["phrase"], exp, vname, wname, got,
                                  calls[0].get("args") if calls else None,
                                  (resp.get("content") or "")[:80]))
    for exp, (ok, tot) in sorted(stats.items(), key=lambda x: str(x[0])):
        print(f"  atteso={exp or 'chat':<22} ok={ok}/{tot}")
    print(f"\n=== Casi sbagliati ({len(wrong)}) ===")
    for phrase, exp, vname, wname, got, args, content in wrong:
        print(f"  [{vname}/{wname}] «{phrase[:55]}» atteso={exp} ottenuto={got} args={json.dumps(args, ensure_ascii=False)[:80] if args else '-'}")
        if content:
            print(f"      content: {content}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
