#!/usr/bin/env python3
"""
keep_warm_nodes.py - Mantiene el modelo cargado en la RAM/VRAM de los
nodos Ollama activos para evitar timeouts por carga en frío (cold load),
pidiendo 1 token periódicamente en cada nodo.

Uso:
  python3 keep_warm_nodes.py [modelo]          # modo one-shot
  python3 keep_warm_nodes.py --daemon [modelo] # una vez cada INTERVAL_MIN min
"""
import json
import sys
import time
import urllib.error
import urllib.request

from update_nodes_ip import NODES, MODEL_NAME, OLLAMA_TARGET_MODELS, resolve_ip

DEFAULT_MODEL = OLLAMA_TARGET_MODELS[0] if OLLAMA_TARGET_MODELS else MODEL_NAME
INTERVAL_MIN = 10
REQUEST_TIMEOUT = 300


def keep_warm_node(node_name: str, host: str, model: str) -> bool:
    url = f"http://{host}:11434/api/generate"
    payload = {
        "model": model,
        "prompt": ".",
        "stream": False,
        "options": {"num_predict": 1},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            resp.read()
        print(f"[+] {node_name:12s} ({host}): modelo listo ({time.time()-t0:.1f}s)")
        return True
    except urllib.error.URLError as e:
        print(f"[x] {node_name:12s} ({host}): no accesible ({e.reason})")
        return False
    except Exception as e:
        print(f"[!] {node_name:12s} ({host}): error ({e})")
        return False


def run_once(model: str) -> None:
    print(f"[*] Manteniendo caliente '{model}' en {len(NODES)} nodos configurados...")
    results = {}
    for node in NODES:
        name = node["name"]
        ip = resolve_ip(node)
        if not ip:
            print(f"[-] {name:12s}: apagado o no accesible")
            results[name] = False
            continue
        results[name] = keep_warm_node(name, ip, model)
    ok = [n for n, r in results.items() if r]
    ko = [n for n, r in results.items() if not r]
    print(f"\n[=] OK: {', '.join(ok) or '-'} | KO: {', '.join(ko) or '-'}")


def main() -> None:
    daemon = "--daemon" in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    model = args[0] if args else DEFAULT_MODEL

    if daemon:
        print(f"[*] Daemon: warm-up de '{model}' cada {INTERVAL_MIN} min (Ctrl+C para salir)")
        try:
            while True:
                run_once(model)
                time.sleep(INTERVAL_MIN * 60)
        except KeyboardInterrupt:
            print("\n[*] Detenido por el usuario.")
    else:
        run_once(model)


if __name__ == "__main__":
    main()
