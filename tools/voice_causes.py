# -*- coding: utf-8 -*-
"""Seconda passata: esito fedele alla produzione (fast-path prima del modello)
e errori raggruppati per causa."""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import main as phis_main  # noqa: E402

RESULTS = ROOT / ".runtime" / "voice_eval_results.json"

# Attese corrette riviste: None = risposta chat/nessun tool;
# tuple = tool atteso (il primo se composti).
EXPECT = {
    "Phis, apri il blocco note": "open_application",
    "Phis, puoi aprire la calcolatrice": "open_application",
    "Phis, vorrei aprire Spotify": "open_application",
    "Phis, lancia il browser": "open_application",
    "Phis, avvia Google": "open_application",
    "Phis, apri l'esplora file": "open_application",
    "Phis, cerca su Google il meteo di domani": "open_url",
    "Phis, apri youtube": "open_url",
    "Phis, vai su google e cerca ricette di pasta": "open_url",
    "Phis, apri il sito di Arera": "open_url",
    "Phis, che file ci sono nella cartella documenti": "list_dir",
    "Phis, leggi il file notes.txt": "read_text_file",
    "Phis, cerca il file budget": "search_local_files",
    "Phis, cosa c'è scritto nel mio curriculum": "search_local_files",
    "Phis, come sta la RAM": "system_diagnostics",
    "Phis, mostrami la diagnostica del sistema": "system_diagnostics",
    "Phis, quante finestre ho aperto": "list_open_windows",
    "Phis, blocca il PC": "lock_computer",
    "Phis, cosa ho copiato negli appunti": "read_clipboard",
    "Phis, analizza quello che ho copiato": "read_clipboard",
    "Phis, cosa vedi sullo schermo": None,   # screen_context, niente tool obbligatorio
    "Phis, che finestre sono aperte": "list_open_windows",
    "Phis, scrivi 'buongiorno' nel documento": "type_text",
    "Phis, crea un file di testo chiamato lista della spesa": "write_text_file",
    "Phis, chiudi il blocco note": None,      # nessun tool diretto (serve PID)
    "Phis, termina il processo chrome": "terminate_process",
}


def fast_path(command: str) -> str | None:
    """Tool/risposta implicita dei fast-path, o None se va al modello.

    Stesso ordine di main._answer: time -> calc -> search -> site ->
    google -> lock -> app -> smalltalk.
    """
    import tools as phis_tools
    real_open_url = phis_tools.open_url
    phis_tools.open_url = lambda target, engine="auto": f"OPEN_URL({target})"
    try:
        if phis_main._time_intent(command) is not None:
            return "NONE(time)"
        if phis_main._calc_intent(command) is not None:
            return "NONE(calc)"
        if phis_main._search_intent(command) is not None:
            return "open_url"
        if phis_main._site_url_for(command) is not None:
            return "open_url"
        if phis_main._google_intent(command) == "open":
            return "open_application"
        if phis_main._google_intent(command) == "cancel":
            return "NONE(cancel)"
        if phis_main._lock_intent(command):
            return "lock_computer"
        app = phis_main._application_intent(command)
        if app:
            return "open_application"
        if phis_main._smalltalk_reply(command) is not None:
            return "NONE(smalltalk)"
    finally:
        phis_tools.open_url = real_open_url
    return None


def main() -> int:
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    causes = defaultdict(list)
    totals = defaultdict(lambda: [0, 0])

    for p in data["phrases"]:
        phrase = p["phrase"]
        expected = EXPECT.get(phrase, p["expected_tool"])
        for vname, vv in p["variants"].items():
            for wname, tr in vv.items():
                if not isinstance(tr, dict) or "transcript" not in tr:
                    continue
                transcript = tr["transcript"]
                command = tr.get("command") or transcript
                # 1) wake word mancante -> comandi ignorati
                wake = tr["classify"].get("wake")
                if wake is None:
                    totals["wake_word"] [1] += 0  # noop
                    causes["wake_word_assente"].append(
                        (phrase, vname, wname, transcript))
                    continue
                # 2) trascrizione errata ma wake ok: segnaliamo se diverge
                body = tr["classify"].get("body") or ""
                asr_bad = tr["wer"] > 0
                # 3) fast-path produce esito deterministico
                fp = fast_path(body if body else command)
                oll = (vv.get("ollama") or {}).get(wname if wname != "gt" else "gt") \
                    or (vv.get("ollama") or {}).get("gt")
                got = None
                got_args = None
                if fp and str(fp).startswith("NONE("):
                    got = None
                    via = "fastpath"
                elif fp:
                    got = fp
                    via = "fastpath"
                elif oll:
                    calls = oll.get("tools") or []
                    if calls:
                        got = calls[0]["name"]
                        got_args = calls[0].get("args")
                    via = "model"
                else:
                    via = "?"
                if via == "?":
                    continue  # nessun dato modello per questa variante
                # atteso per chat: nessun tool E nessun fast-path distruttivo
                if expected is None:
                    ok = got is None
                else:
                    ok = got == expected
                totals["tot"][1] += 1
                totals[f"w_{wname}"][1] += 1
                if ok:
                    totals["tot"][0] += 1
                    totals[f"w_{wname}"][0] += 1
                    continue
                # causa
                if asr_bad and got != expected:
                    cause = "trascrizione->scelta_tool" if got else "trascrizione->ignorato"
                elif fp and got != expected:
                    cause = "fastpath" if got is None else "fastpath"
                elif got is None and expected:
                    cause = "nessun_tool_chiamato"
                elif got and expected and got != expected:
                    cause = "scelta_tool" if not asr_bad else "trascrizione+scelta_tool"
                else:
                    cause = "classifier_extra_tool" if expected is None else "altro"
                causes[cause].append({
                    "phrase": phrase, "variant": vname, "whisper": wname,
                    "transcript": transcript, "wer": tr["wer"],
                    "expected": expected, "got": got, "via": via,
                    "args": got_args,
                })

    for k in sorted(totals):
        if k.startswith("w_"):
            o,t=totals[k]; print(f"  {k[2:]:<8} {o}/{t} = {100*o/t:.1f}%")
    tot = totals["tot"]
    wake_missing = causes.pop("wake_word_assente", [])
    print(f"Esiti corretti: {tot[0]}/{tot[1]} ({100*tot[0]/max(1,tot[1]):.1f}%)\n")
    for cause, items in sorted(causes.items(), key=lambda kv: -len(kv[1])):
        print(f"=== {cause}: {len(items)} ===")
        for it in items[:40]:
            print(f"  [{it['variant']}/{it['whisper']}] «{it['phrase'][:52]}»")
            print(f"      tr={it['transcript'][:70]!r} WER={it['wer']} atteso={it['expected']} ottenuto={it['got']} via={it['via']}")
    print(f"\n=== wake_word_assente: {len(wake_missing)} ===")
    for item in wake_missing:
        phrase, v, w, tr = item
        print(f"  [{v}/{w}] «{phrase[:50]}» -> {tr[:70]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
