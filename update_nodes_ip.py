#!/usr/bin/env python3
"""
update_nodes_ip.py - Descubre los nodos Ollama activos en la red local (IP estática,
mDNS/Avahi o tabla ARP por MAC), envía Wake-on-LAN a los apagados y actualiza
automáticamente model_list en config.yaml, reiniciando LiteLLM solo si hay cambios.

Configuración:
  - .env       (parámetros de modelo, contexto, red y credenciales)
  - nodes.json (lista de nodos Ollama del clúster)
"""
import json
import os
import socket
import subprocess
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(BASE_DIR, ".env")
NODES_FILE = os.path.join(BASE_DIR, "nodes.json")
CONFIG_FILE = os.path.join(BASE_DIR, "config.yaml")
COMPOSE_FILE = os.path.join(BASE_DIR, "docker-compose.yml")


def load_dotenv(path):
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


def load_nodes(path):
    """Carga la lista de nodos desde nodes.json."""
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{path} debe contener una lista JSON de nodos.")
    return data


load_dotenv(ENV_FILE)
NODES = load_nodes(NODES_FILE)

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


def resolve_node_ollama_model(node_models):
    """Devuelve el nombre exacto del modelo objetivo instalado en el nodo, o None."""
    for candidate in OLLAMA_TARGET_MODELS:
        if candidate in node_models:
            return candidate
    return None


def _format_deployment_block(model_name, ollama_model, ip, node_name):
    return (
        f"  - model_name: {model_name}\n"
        f"    litellm_params:\n"
        f"      model: openai/{ollama_model}\n"
        f"      api_base: http://{ip}:11434/v1 # {node_name}\n"
        f"      api_key: \"ollama\"\n"
        f"      timeout: {REQUEST_TIMEOUT}\n"
        f"    model_info:\n"
        f"      max_input_tokens: {CONTEXT_LENGTH}\n"
        f"      max_output_tokens: {MAX_OUTPUT_TOKENS}\n"
        f"      max_tokens: {MAX_OUTPUT_TOKENS}"
    )


def build_model_list_yaml(active_nodes):
    blocks = []

    if OLLAMA_TARGET_MODELS:
        # Modo filtrado: exponer únicamente MODEL_NAME en nodos que tengan alguno de los tags objetivo
        for node in active_nodes:
            ollama_model = resolve_node_ollama_model(node.get("models", []))
            if not ollama_model:
                continue
            blocks.append(
                _format_deployment_block(MODEL_NAME, ollama_model, node["ip"], node["name"])
            )
    else:
        # Modo automático: exponer todos los modelos instalados en los nodos activos
        all_models = sorted({m for node in active_nodes for m in node.get("models", [])})
        for model_name in all_models:
            for node in active_nodes:
                if model_name in node.get("models", []):
                    blocks.append(
                        _format_deployment_block(model_name, model_name, node["ip"], node["name"])
                    )

    if not blocks:
        return "model_list: []"

    return "model_list:\n" + "\n\n".join(blocks)


def default_rest_part():
    return (
        "router_settings:\n"
        "  routing_strategy: \"least-busy\"\n"
        "  num_retries: 3\n"
        "  allowed_fails: 3\n"
        "  cooldown_time: 30\n"
        f"  timeout: {REQUEST_TIMEOUT}\n\n"
        "general_settings:\n"
        "  master_key: os.environ/LITELLM_MASTER_KEY\n\n"
        "litellm_settings:\n"
        "  drop_params: true\n"
        "  callbacks: [\"prometheus\"]\n"
    )


def main():
    if not NODES:
        print(f"[!] No hay nodos configurados en {NODES_FILE}. Copia nodes.example.json a nodes.json.")
        return

    print(f"[*] Comprobando IPs y estado de Ollama en {len(NODES)} nodos...")
    active_nodes = []
    for node in NODES:
        label = node.get("mdns") or node.get("ip") or node.get("mac") or "sin-direccion"
        ip = resolve_ip(node)
        if not ip:
            mac = node.get("mac")
            if mac:
                send_wol(mac)
                print(f"  -> {node['name']} ({label}): APAGADO -> Magic Packet WoL enviado a {mac}")
            else:
                print(f"  -> {node['name']} ({label}): APAGADO")
            continue

        models = get_ollama_models(ip)
        if models is not None and len(models) > 0:
            print(f"  -> {node['name']} ({label}): ACTIVO en {ip} (modelos: {', '.join(models)})")
            active_nodes.append({"name": node["name"], "ip": ip, "models": models})
        elif models is not None:
            print(f"  -> {node['name']} ({label}): ACTIVO en {ip} (Ollama activo pero sin modelos instalados)")
        else:
            print(f"  -> {node['name']} ({label}): IP {ip} pero Ollama no responde")

    current_content = ""
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            current_content = f.read()

    rest_idx = current_content.find("router_settings:")
    rest_part = current_content[rest_idx:] if rest_idx != -1 else default_rest_part()

    model_list_yaml = build_model_list_yaml(active_nodes)
    new_content = model_list_yaml + "\n\n" + rest_part

    if new_content.strip() != current_content.strip():
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            f.write(new_content)
        if model_list_yaml == "model_list: []":
            print("[!] Ningún nodo activo disponible para el modelo configurado. config.yaml actualizado con model_list: [].")
        else:
            names = [f"{n['name']} ({n['ip']})" for n in active_nodes]
            print(f"[+] config.yaml actualizado con nodos activos: {names}")
        subprocess.run(
            ["docker", "compose", "-f", COMPOSE_FILE, "restart", "litellm"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print("[+] Contenedor LiteLLM reiniciado con la nueva configuración.")
    else:
        print("[*] Todas las IPs y modelos activos ya están sincronizados en config.yaml.")


if __name__ == "__main__":
    main()
