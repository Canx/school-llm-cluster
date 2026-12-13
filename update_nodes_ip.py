#!/usr/bin/env python3
"""
update_nodes_ip.py - Descubre los nodos Ollama activos en la red local (IP fija,
mDNS/Avahi o tabla ARP por MAC), envía Wake-on-LAN a los apagados y sincroniza
los deployments en LiteLLM EN CALIENTE mediante la API (/model/new y /model/delete),
sin reiniciar el contenedor ni cortar sesiones activas.

Configuración:
  - .env       (claves, puerto LiteLLM, modelo objetivo, contexto y red WoL)
  - nodes.json (lista de nodos Ollama del clúster)
"""
import concurrent.futures
import json
import os
import socket
import subprocess
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(BASE_DIR, ".env")
NODES_FILE = os.path.join(BASE_DIR, "nodes.json")
CONFIG_FILE = os.path.join(BASE_DIR, "config.yaml")
COMPOSE_FILE = os.path.join(BASE_DIR, "docker-compose.yml")

MANAGED_ID_PREFIX = "cluster::"


def load_dotenv(path=ENV_FILE):
    """Carga variables KEY=VALUE desde .env sin sobreescribir las ya presentes en el entorno."""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            os.environ.setdefault(key, val)


def load_nodes(path=NODES_FILE):
    """Carga la lista de nodos desde nodes.json."""
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{path} debe contener una lista JSON de nodos.")
    return data


def save_nodes(nodes, path=NODES_FILE):
    """Guarda la lista de nodos en nodes.json con formato legible."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(nodes, f, indent=2, ensure_ascii=False)
        f.write("\n")


load_dotenv(ENV_FILE)
NODES = load_nodes(NODES_FILE)

LITELLM_PORT = int(os.environ.get("LITELLM_PORT", "4000"))
LITELLM_URL = os.environ.get("LITELLM_URL", f"http://127.0.0.1:{LITELLM_PORT}").rstrip("/")
LITELLM_MASTER_KEY = os.environ.get("LITELLM_MASTER_KEY", "").strip()

MODEL_NAME = os.environ.get("MODEL_NAME", "qwen4").strip()
_raw_targets = os.environ.get("OLLAMA_TARGET_MODELS", "").strip()
OLLAMA_TARGET_MODELS = [m.strip() for m in _raw_targets.split(",") if m.strip()]
CONTEXT_LENGTH = int(os.environ.get("CONTEXT_LENGTH", "131072"))
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "16384"))
REQUEST_TIMEOUT = int(os.environ.get("REQUEST_TIMEOUT", "600"))
BROADCAST_IP = os.environ.get("BROADCAST_IP", "255.255.255.255").strip()
SSH_USER = os.environ.get("SSH_USER", os.environ.get("USER", "admin")).strip()


def send_wol(mac_address):
    """Envía un Magic Packet Wake-on-LAN por broadcast UDP en la subred local."""
    if not mac_address:
        return False
    try:
        clean_mac = mac_address.replace(":", "").replace("-", "")
        if len(clean_mac) != 12:
            return False
        magic_packet = b"\xff" * 6 + bytes.fromhex(clean_mac) * 16
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for bcast in {BROADCAST_IP, "255.255.255.255"}:
                for port in (9, 7):
                    sock.sendto(magic_packet, (bcast, port))
        return True
    except Exception:
        return False


def is_host_alive(ip):
    """Comprueba si el host responde en el puerto 11434 (Ollama) o 22 (SSH)."""
    for port in (11434, 22):
        try:
            with socket.create_connection((ip, port), timeout=1.5):
                return True
        except Exception:
            pass
    return False


def resolve_ip(node):
    """Resuelve la IP activa de un nodo por IP fija, mDNS (Avahi) o tabla ARP por MAC."""
    static_ip = node.get("ip")
    if static_ip and is_host_alive(static_ip):
        return static_ip

    mdns = node.get("mdns")
    if mdns:
        try:
            out = subprocess.check_output(
                ["avahi-resolve", "-4", "-n", mdns], timeout=3
            ).decode("utf-8")
            parts = out.strip().split()
            if len(parts) >= 2 and parts[1].count(".") == 3:
                ip = parts[1]
                if is_host_alive(ip):
                    return ip
        except Exception:
            pass

    mac = node.get("mac")
    if mac:
        try:
            out = subprocess.check_output(["ip", "neigh"]).decode("utf-8")
            for line in out.splitlines():
                if mac.lower() in line.lower():
                    ip = line.split()[0]
                    if ip.count(".") == 3 and is_host_alive(ip):
                        return ip
        except Exception:
            pass

    return None


def get_ollama_models(ip):
    """Devuelve la lista de modelos instalados en el nodo Ollama."""
    try:
        with urllib.request.urlopen(f"http://{ip}:11434/api/tags", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [m.get("name") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return None


def get_ollama_ps(ip):
    """Devuelve los modelos actualmente cargados en RAM/VRAM en el nodo Ollama."""
    try:
        with urllib.request.urlopen(f"http://{ip}:11434/api/ps", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [m.get("name") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return []


def resolve_node_ollama_model(node_models):
    """Devuelve el nombre exacto del modelo objetivo instalado en el nodo, o None."""
    for candidate in OLLAMA_TARGET_MODELS:
        if candidate in node_models:
            return candidate
    return None


def litellm_api(method, path, body=None, timeout=10):
    """Realiza una llamada HTTP JSON autenticada a la API de administración de LiteLLM."""
    headers = {"Content-Type": "application/json"}
    if LITELLM_MASTER_KEY:
        headers["Authorization"] = f"Bearer {LITELLM_MASTER_KEY}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{LITELLM_URL}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def get_litellm_models():
    """Devuelve la lista de deployments registrados actualmente en LiteLLM."""
    return litellm_api("GET", "/model/info").get("data", [])


def build_desired_deployments(active_nodes):
    """Construye el diccionario {deployment_id: payload} deseado a partir de los nodos activos."""
    desired = {}

    if OLLAMA_TARGET_MODELS:
        for node in active_nodes:
            ollama_model = resolve_node_ollama_model(node.get("models", []))
            if not ollama_model:
                continue
            dep_id = f"{MANAGED_ID_PREFIX}{node['name']}::{MODEL_NAME}"
            desired[dep_id] = {
                "model_name": MODEL_NAME,
                "litellm_params": {
                    "model": f"openai/{ollama_model}",
                    "api_base": f"http://{node['ip']}:11434/v1",
                    "api_key": "ollama",
                    "timeout": REQUEST_TIMEOUT,
                },
                "model_info": {
                    "id": dep_id,
                    "max_input_tokens": CONTEXT_LENGTH,
                    "max_output_tokens": MAX_OUTPUT_TOKENS,
                    "max_tokens": MAX_OUTPUT_TOKENS,
                },
            }
    else:
        for node in active_nodes:
            for model_name in sorted(node.get("models", [])):
                dep_id = f"{MANAGED_ID_PREFIX}{node['name']}::{model_name}"
                desired[dep_id] = {
                    "model_name": model_name,
                    "litellm_params": {
                        "model": f"openai/{model_name}",
                        "api_base": f"http://{node['ip']}:11434/v1",
                        "api_key": "ollama",
                        "timeout": REQUEST_TIMEOUT,
                    },
                    "model_info": {
                        "id": dep_id,
                        "max_input_tokens": CONTEXT_LENGTH,
                        "max_output_tokens": MAX_OUTPUT_TOKENS,
                        "max_tokens": MAX_OUTPUT_TOKENS,
                    },
                }

    return desired


def probe_node(node, wake_offline=True):
    """Comprueba un nodo (IP + modelos Ollama) y opcionalmente envía WoL si está apagado."""
    ip = resolve_ip(node)
    if not ip:
        wol_sent = send_wol(node.get("mac")) if wake_offline and node.get("mac") else False
        return {"node": node, "ip": None, "models": None, "wol_sent": wol_sent}
    models = get_ollama_models(ip)
    return {"node": node, "ip": ip, "models": models, "wol_sent": False}


def sync_nodes(wake_offline=True, quiet=False):
    """Descubre nodos activos en paralelo y sincroniza LiteLLM en caliente."""
    nodes = load_nodes(NODES_FILE)
    if not nodes:
        if not quiet:
            print(f"[!] No hay nodos configurados en {NODES_FILE}. Copia nodes.example.json a nodes.json.")
        return False

    if not quiet:
        print(f"[*] Comprobando estado de Ollama en {len(nodes)} nodos...")

    active_nodes = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, len(nodes))) as ex:
        results = list(ex.map(lambda n: probe_node(n, wake_offline=wake_offline), nodes))

    for res in results:
        node = res["node"]
        ip = res["ip"]
        models = res["models"]
        label = node.get("mdns") or node.get("ip") or node.get("mac") or "sin-direccion"

        if not ip:
            if not quiet:
                if res["wol_sent"]:
                    print(f"  -> {node['name']} ({label}): APAGADO -> Magic Packet WoL enviado a {node.get('mac')}")
                else:
                    print(f"  -> {node['name']} ({label}): APAGADO")
            continue

        if models is not None and len(models) > 0:
            if not quiet:
                print(f"  -> {node['name']} ({label}): ACTIVO en {ip} (modelos: {', '.join(models)})")
            active_nodes.append({"name": node["name"], "ip": ip, "models": models})
        elif models is not None:
            if not quiet:
                print(f"  -> {node['name']} ({label}): ACTIVO en {ip} (Ollama activo pero sin modelos instalados)")
        else:
            if not quiet:
                print(f"  -> {node['name']} ({label}): IP {ip} pero Ollama no responde")

    desired = build_desired_deployments(active_nodes)

    try:
        current_list = get_litellm_models()
    except Exception as e:
        print(f"[!] No se pudo consultar LiteLLM en {LITELLM_URL}/model/info: {e}")
        return False

    current_managed = {}
    for entry in current_list:
        dep_id = entry.get("model_info", {}).get("id", "")
        if dep_id.startswith(MANAGED_ID_PREFIX):
            current_managed[dep_id] = entry

    to_delete = []
    to_add = []

    for dep_id, cur in current_managed.items():
        if dep_id not in desired:
            to_delete.append(dep_id)
            continue
        want = desired[dep_id]
        cur_params = cur.get("litellm_params", {})
        want_params = want["litellm_params"]
        if (
            cur.get("model_name") != want["model_name"]
            or cur_params.get("api_base") != want_params["api_base"]
            or cur_params.get("model") != want_params["model"]
        ):
            to_delete.append(dep_id)
            to_add.append(want)

    for dep_id, want in desired.items():
        if dep_id not in current_managed:
            to_add.append(want)

    if not to_delete and not to_add:
        if not quiet:
            print(f"[*] LiteLLM ya está sincronizado ({len(desired)} deployments activos, 0 reinicios).")
        return True

    for dep_id in to_delete:
        try:
            litellm_api("POST", "/model/delete", {"id": dep_id})
            if not quiet:
                print(f"  [-] Eliminado deployment: {dep_id}")
        except Exception as e:
            print(f"  [!] Error eliminando {dep_id}: {e}")

    for payload in to_add:
        dep_id = payload["model_info"]["id"]
        try:
            litellm_api("POST", "/model/new", payload)
            if not quiet:
                api_base = payload["litellm_params"]["api_base"]
                model_ref = payload["litellm_params"]["model"]
                print(f"  [+] Añadido deployment: {dep_id} -> {model_ref} @ {api_base}")
        except Exception as e:
            print(f"  [!] Error añadiendo {dep_id}: {e}")

    if not quiet:
        print(f"[+] Sincronización en caliente completada ({len(desired)} deployments activos, sin reiniciar LiteLLM).")
    return True


def main():
    sync_nodes(wake_offline=True, quiet=False)


if __name__ == "__main__":
    main()
