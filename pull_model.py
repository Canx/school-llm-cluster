#!/usr/bin/env python3
"""
pull_model.py - Descarga un modelo de Ollama en un nodo concreto o en todos los nodos activos.

Uso:
  python3 pull_model.py <nodo|all> <nombre_modelo>
"""
import json
import sys
import urllib.request

from update_nodes_ip import NODES, resolve_ip


def pull_on_node(node, model_name):
    name = node["name"]
    ip = resolve_ip(node)
    if not ip:
        print(f"[-] {name}: apagado o no accesible.")
        return
    url = f"http://{ip}:11434/api/pull"
    print(f"[*] Iniciando descarga de '{model_name}' en {name} ({ip})...")
    data = json.dumps({"name": model_name, "stream": False}).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=3600):
            print(f"[+] {name}: descarga completada con éxito.")
    except Exception as e:
        print(f"[!] {name}: error al descargar ({e})")


def main():
    nodes_by_name = {n["name"].lower(): n for n in NODES}
    if len(sys.argv) < 3:
        print("Uso: python3 pull_model.py <nodo|all> <nombre_modelo>")
        print("Ejemplos:")
        print("  python3 pull_model.py aula1-pc1 qwen4:latest")
        print("  python3 pull_model.py all qwen4:latest")
        print(f"\nNodos configurados: {', '.join(nodes_by_name.keys()) or '(ninguno en nodes.json)'}")
        sys.exit(1)

    target = sys.argv[1].lower()
    model = sys.argv[2]

    if target == "all":
        for node in NODES:
            pull_on_node(node, model)
    elif target in nodes_by_name:
        pull_on_node(nodes_by_name[target], model)
    else:
        print(f"[!] Nodo '{target}' no reconocido. Disponibles: {', '.join(nodes_by_name.keys())}")
        sys.exit(1)


if __name__ == "__main__":
    main()
