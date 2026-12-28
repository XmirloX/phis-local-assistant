"""Misura l'occupazione di contesto Ollama per Phis.

Per ogni modello e ogni num_ctx esegue tre chiamate /api/chat con
num_predict=1 e stream=false:
  A) solo messaggio utente
  B) system prompt + messaggio utente
  C) system prompt + tools + messaggio utente (configurazione reale)

Riporta prompt_eval_count, durata della richiesta (proxy TTFT con
num_predict=1), `ollama ps` e VRAM libera da nvidia-smi.

Uso:
  python tools/debug_tokens.py                 # modelli x ctx standard
  python tools/debug_tokens.py --ctx 4096 6144 8192 --models llama3.2:latest
  python tools/debug_tokens.py --flash         # prova FA+KV q8_0 su :11435
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
import tools as phis_tools  # noqa: E402

OLLAMA_URL = "http://localhost:11434"
FLASH_URL = "http://localhost:11435"
USER_MSG = "ciao"


def chat(host, model, messages, tools_=None, num_ctx=4096, num_predict=1):
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": "30m",
        "options": {"num_ctx": num_ctx, "num_predict": num_predict},
    }
    if tools_:
        payload["tools"] = tools_
    req = urllib.request.Request(
        f"{host}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=600) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data, time.perf_counter() - t0


def ollama_ps(host=OLLAMA_URL):
    try:
        port = host.rsplit(":", 1)[-1]
        req = urllib.request.Request(f"http://localhost:{port}/api/ps")
        with urllib.request.urlopen(req, timeout=15) as resp:
            models = json.loads(resp.read().decode("utf-8")).get("models", [])
        if not models:
            return "(nessun modello caricato)"
        lines = ["NAME".ljust(20) + "SIZE".ljust(12) + "PROCESSOR".ljust(14)
                 + "CONTEXT".ljust(10) + "UNTIL"]
        for m in models:
            size = m.get("size_vram", m.get("size", 0)) / 1e9
            lines.append(
                f"{m.get('name', '?'):<20}{size:.1f} GB".ljust(44)
                + f"{m.get('processor', '?'):<14}{m.get('context_length', '?'):<10}"
                + str(m.get("expires_at", ""))[:19]
            )
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        return f"api/ps error: {exc}"


def vram_free_mb():
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        ).stdout.strip()
        used, free = (int(x.strip()) for x in out.split(","))
        return used, free
    except Exception as exc:  # noqa: BLE001
        return None, None


def run_matrix(host, models, ctxs):
    system = [{"role": "system", "content": config.SYSTEM_PROMPT}]
    user = [{"role": "user", "content": USER_MSG}]
    schemas = phis_tools.TOOL_SCHEMAS

    for model in models:
        print(f"\n=== MODELLO {model} ===", flush=True)
        for ctx in ctxs:
            used, free = vram_free_mb()
            print(
                f"\n-- num_ctx={ctx} | VRAM prima: usati={used} liberi={free} MiB",
                flush=True,
            )
            rows = {}
            for label, msgs, tools_ in (
                ("A_user", user, None),
                ("B_system", system + user, None),
                ("C_tools", system + user, schemas),
            ):
                try:
                    data, elapsed = chat(
                        host, model, msgs, tools_=tools_, num_ctx=ctx
                    )
                except Exception as exc:  # noqa: BLE001
                    print(f"   {label}: ERRORE {exc}", flush=True)
                    continue
                rows[label] = (
                    data.get("prompt_eval_count"),
                    data.get("eval_count"),
                    elapsed,
                )
                print(
                    f"   {label}: prompt_tokens={rows[label][0]} "
                    f"eval={rows[label][1]} tempo={elapsed:.2f}s",
                    flush=True,
                )
            used, free = vram_free_mb()
            print(f"   VRAM dopo: usati={used} liberi={free} MiB", flush=True)
            print("   api/ps:\n" + indent(ollama_ps(host)), flush=True)

            a, b, c = (rows.get(k, (None,)) [0] for k in ("A_user", "B_system", "C_tools"))
            if a and b and c:
                sys_tok = b - a
                tool_tok = c - b
                print(
                    f"   >> system={sys_tok} tok | tools={tool_tok} tok | "
                    f"fisso={c} tok | libero={ctx - c} tok "
                    f"({(c / ctx) * 100:.0f}% di {ctx})",
                    flush=True,
                )


def tool_weights(model, host=OLLAMA_URL, num_ctx=4096):
    """Costo in token di ogni tool: C(single tool) - B."""
    system = [{"role": "system", "content": config.SYSTEM_PROMPT}]
    user = [{"role": "user", "content": USER_MSG}]
    base, _ = chat(host, model, system + user, num_ctx=num_ctx)
    base_tokens = base.get("prompt_eval_count") or 0
    print(f"\n=== PESI TOOL per {model} (baseline B={base_tokens} tok) ===")
    weights = []
    for schema in phis_tools.TOOL_SCHEMAS:
        name = schema.get("function", {}).get("name", "?")
        try:
            data, _ = chat(
                host,
                model,
                system + user,
                tools_=[schema],
                num_ctx=num_ctx,
            )
            tok = (data.get("prompt_eval_count") or 0) - base_tokens
        except Exception as exc:  # noqa: BLE001
            tok = -1
            print(f"   {name}: ERRORE {exc}", flush=True)
        weights.append((name, tok))
        print(f"   {name}: {tok} tok", flush=True)
    for name, tok in sorted(weights, key=lambda x: -x[1]):
        print(f"   >> {name}: {tok}", flush=True)


def simulate_long_chat(model, host=OLLAMA_URL, num_ctx=4096, turns=30):
    """Stima quando una chat lunga esaurisce il contesto."""
    system = [{"role": "system", "content": config.SYSTEM_PROMPT}]
    schemas = phis_tools.TOOL_SCHEMAS
    messages = system + [{"role": "user", "content": USER_MSG}]
    # ~30 token per turno fittizio (domanda + risposta breve)
    for i in range(turns):
        messages.append({"role": "user", "content": f"domanda di prova numero {i} con qualche parola in piu"})
        messages.append({"role": "assistant", "content": "risposta breve di prova"})
    try:
        data, _ = chat(
            host, model, messages, tools_=schemas, num_ctx=num_ctx
        )
    except Exception as exc:  # noqa: BLE001
        print(f"\n=== CHAT LUNGA {model}: ERRORE {exc} ===", flush=True)
        return
    total = data.get("prompt_eval_count") or 0
    print(
        f"\n=== CHAT LUNGA {model} num_ctx={num_ctx}: "
        f"{turns} turni -> {total} tok ({total / num_ctx * 100:.0f}%) ===",
        flush=True,
    )


def indent(text):
    return "\n".join("   " + line for line in text.splitlines())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=["llama3.2:latest", "qwen2.5-coder:3b"])
    parser.add_argument("--ctx", nargs="+", type=int, default=[4096, 6144, 8192])
    parser.add_argument("--host", default=OLLAMA_URL)
    parser.add_argument("--flash", action="store_true",
                        help="misura anche con FA+KV q8_0 sul secondo server :11435")
    parser.add_argument("--skip-tools", action="store_true")
    parser.add_argument("--skip-longchat", action="store_true")
    args = parser.parse_args()

    run_matrix(args.host, args.models, args.ctx)

    if not args.skip_tools:
        for model in args.models:
            tool_weights(model, host=args.host)

    if not args.skip_longchat:
        for model in args.models:
            simulate_long_chat(model, host=args.host, num_ctx=8192)

    if args.flash:
        print("\n########## VARIANTE FLASH ATTN + KV q8_0 su :11435 ##########")
        run_matrix(FLASH_URL, args.models, [8192])


if __name__ == "__main__":
    main()
