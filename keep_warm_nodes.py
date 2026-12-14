#!/usr/bin/env python3
"""
keep_warm_nodes.py - Keeps the model loaded in RAM/VRAM across active
Ollama nodes to avoid cold-load timeouts by requesting 1 token periodically
from each node.

Usage:
  python3 keep_warm_nodes.py [model]          # one-shot mode
  python3 keep_warm_nodes.py --daemon [model] # run every INTERVAL_MIN minutes
"""
import json
import sys
import time
import urllib.error
import urllib.request

from update_nodes_ip import NODES, MODEL_NAME, MODEL_SPECS, resolve_ip

DEFAULT_MODEL = MODEL_SPECS[0][1][0] if MODEL_SPECS else MODEL_NAME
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
        print(f"[+] {node_name:12s} ({host}): model ready ({time.time()-t0:.1f}s)")
        return True
    except urllib.error.URLError as e:
        print(f"[x] {node_name:12s} ({host}): unreachable ({e.reason})")
        return False
    except Exception as e:
        print(f"[!] {node_name:12s} ({host}): error ({e})")
        return False


def run_once(model: str) -> None:
    print(f"[*] Keeping '{model}' warm across {len(NODES)} configured nodes...")
    results = {}
    for node in NODES:
        name = node["name"]
        ip = resolve_ip(node)
        if not ip:
            print(f"[-] {name:12s}: offline or unreachable")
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
        print(f"[*] Daemon: warming up '{model}' every {INTERVAL_MIN} min (Ctrl+C to stop)")
        try:
            while True:
                run_once(model)
                time.sleep(INTERVAL_MIN * 60)
        except KeyboardInterrupt:
            print("\n[*] Stopped by user.")
    else:
        run_once(model)


if __name__ == "__main__":
    main()
