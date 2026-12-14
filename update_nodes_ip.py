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
import ipaddress
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import time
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
_raw_allowed = os.environ.get("ALLOWED_MODELS", "").strip()


def parse_allowed_models(raw_allowed, fallback_name="", fallback_targets=None):
    """
    Parsea ALLOWED_MODELS con formato:
      public1=tag1|tag2, public2=tag3
    Si está vacío, usa fallback_name + fallback_targets por compatibilidad.
    Devuelve una lista de tuplas [(public_name, [tag1, tag2, ...]), ...].
    """
    specs = []
    if raw_allowed:
        for item in raw_allowed.split(","):
            item = item.strip()
            if not item:
                continue
            if "=" in item:
                pub, rhs = item.split("=", 1)
                pub = pub.strip()
                tags = [t.strip() for t in rhs.split("|") if t.strip()]
            else:
                pub = item
                tags = [item] if ":" in item else [f"{item}:latest", item]
            if pub and tags:
                specs.append((pub, tags))
        return specs

    if fallback_targets:
        pub = fallback_name or fallback_targets[0]
        specs.append((pub, list(fallback_targets)))
    return specs


def format_allowed_models(specs):
    """Serializa [(public_name, [tags...])] al formato de ALLOWED_MODELS en .env."""
    return ",".join(f"{pub}={'|'.join(tags)}" for pub, tags in specs)


MODEL_SPECS = parse_allowed_models(_raw_allowed, MODEL_NAME, OLLAMA_TARGET_MODELS)
CONTEXT_LENGTH = int(os.environ.get("CONTEXT_LENGTH", "131072"))
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "16384"))
REQUEST_TIMEOUT = int(os.environ.get("REQUEST_TIMEOUT", "600"))
BROADCAST_IP = os.environ.get("BROADCAST_IP", "255.255.255.255").strip()
SSH_USER = os.environ.get("SSH_USER", os.environ.get("USER", "admin")).strip()
AUTO_DISCOVER = os.environ.get("AUTO_DISCOVER", "false").strip().lower() in ("1", "true", "yes", "on")
_raw_subnets = os.environ.get("DISCOVER_SUBNET", "").strip()
DISCOVER_SUBNETS = [s.strip() for s in _raw_subnets.split(",") if s.strip()]
SYNC_INTERVAL = int(os.environ.get("SYNC_INTERVAL", "120"))
SYNC_WOL = os.environ.get("SYNC_WOL", "false").strip().lower() in ("1", "true", "yes", "on")

_IGNORED_IFACE_PREFIXES = ("lo", "docker", "br-", "veth", "virbr", "cni", "flannel", "tun", "tap", "wg")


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


def _mdns_resolve_udp(hostname, timeout=1.5):
    """Resuelve un nombre .local por mDNS multicast (224.0.0.251:5353) en Python puro."""
    try:
        labels = [p.encode("ascii") for p in hostname.rstrip(".").split(".") if p]
        qname = b"".join(bytes([len(p)]) + p for p in labels) + b"\x00"
        # Header DNS estándar (ID=0, Flags=0, QDCOUNT=1) + QTYPE=A(1), QCLASS=IN(1)
        query = struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0) + qname + struct.pack("!HH", 1, 1)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
            sock.settimeout(timeout)
            sock.sendto(query, ("224.0.0.251", 5353))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                data, addr = sock.recvfrom(2048)
                # Buscar el primer registro A (type=1, rdlength=4) en las respuestas
                if len(data) < 12:
                    continue
                ancount = struct.unpack("!H", data[6:8])[0]
                if ancount == 0:
                    continue
                # Devolver IP remitente si responde el propio host, o extraer RDATA del registro A
                idx = 12
                qdcount = struct.unpack("!H", data[4:6])[0]
                for _ in range(qdcount):
                    while idx < len(data) and data[idx] != 0:
                        if (data[idx] & 0xC0) == 0xC0:
                            idx += 2
                            break
                        idx += 1 + data[idx]
                    else:
                        idx += 1
                    idx += 4
                for _ in range(ancount):
                    if idx >= len(data):
                        break
                    while idx < len(data) and data[idx] != 0:
                        if (data[idx] & 0xC0) == 0xC0:
                            idx += 2
                            break
                        idx += 1 + data[idx]
                    else:
                        idx += 1
                    if idx + 10 > len(data):
                        break
                    rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", data[idx:idx + 10])
                    idx += 10
                    if rtype == 1 and rdlen == 4 and idx + 4 <= len(data):
                        return socket.inet_ntoa(data[idx:idx + 4])
                    idx += rdlen
    except Exception:
        pass
    return None


def resolve_ip(node):
    """Resuelve la IP activa de un nodo por IP fija, mDNS (Avahi o UDP puro) o tabla ARP por MAC."""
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
        ip = _mdns_resolve_udp(mdns)
        if ip and is_host_alive(ip):
            return ip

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


def get_ollama_ps_info(ip):
    """Devuelve detalles (nombre, contexto, tamaño y VRAM) de los modelos cargados en Ollama."""
    try:
        with urllib.request.urlopen(f"http://{ip}:11434/api/ps", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = []
            for m in data.get("models", []):
                name = m.get("name")
                if not name:
                    continue
                items.append({
                    "name": name,
                    "size": int(m.get("size") or 0),
                    "size_vram": int(m.get("size_vram") or 0),
                    "context_length": int(m.get("context_length") or 0),
                })
            return items
    except Exception:
        return []


def get_ollama_ps(ip):
    """Devuelve los modelos actualmente cargados en RAM/VRAM en el nodo Ollama."""
    return [m["name"] for m in get_ollama_ps_info(ip)]


def detect_local_subnets():
    """Detecta subredes IPv4 locales físicas (excluyendo bridges Docker/virtuales) y las IPs propias."""
    subnets = []
    local_ips = {"127.0.0.1"}
    try:
        out = subprocess.check_output(
            ["ip", "-4", "-o", "addr", "show", "scope", "global"], timeout=3
        ).decode("utf-8", errors="ignore")
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            iface = parts[1]
            cidr = parts[3]
            if "/" not in cidr:
                continue
            ip_str = cidr.split("/", 1)[0]
            local_ips.add(ip_str)
            if iface.startswith(_IGNORED_IFACE_PREFIXES):
                continue
            net = ipaddress.ip_network(cidr, strict=False)
            # Evitar escanear subredes gigantes (p. ej. /16) salvo configuración explícita
            if net.prefixlen >= 22:
                subnets.append(str(net))
    except Exception:
        pass
    return subnets, local_ips


def _lookup_mac(ip):
    """Obtiene la dirección MAC de una IP desde la tabla ARP del kernel."""
    try:
        out = subprocess.check_output(["ip", "neigh", "show", ip], timeout=2).decode("utf-8", errors="ignore")
        parts = out.split()
        if "lladdr" in parts:
            idx = parts.index("lladdr")
            if idx + 1 < len(parts):
                return parts[idx + 1].lower()
    except Exception:
        pass
    return None


def _lookup_mdns(ip):
    """Resuelve el hostname .local (vía Avahi) o DNS inverso para una IP."""
    try:
        out = subprocess.check_output(["avahi-resolve", "-4", "-a", ip], timeout=2).decode("utf-8", errors="ignore")
        parts = out.strip().split()
        if len(parts) >= 2 and "." in parts[1]:
            return parts[1].rstrip(".")
    except Exception:
        pass
    try:
        host, _, _ = socket.gethostbyaddr(ip)
        if host and host != ip:
            return host.rstrip(".")
    except Exception:
        pass
    return None


def _probe_ollama_ip(ip, timeout=0.35):
    """Comprueba si una IP tiene el puerto 11434 abierto y responde como servidor Ollama."""
    try:
        with socket.create_connection((ip, 11434), timeout=timeout):
            pass
    except Exception:
        return None

    models = get_ollama_models(ip)
    if models is None:
        return None

    mdns = _lookup_mdns(ip)
    mac = _lookup_mac(ip)
    if mdns:
        name = mdns.split(".")[0]
    else:
        name = f"ollama-{ip.split('.')[-1]}"

    entry = {"name": name, "ip": ip, "models": models}
    if mdns:
        entry["mdns"] = mdns
    if mac:
        entry["mac"] = mac
    return entry


def discover_ollama_nodes(subnets=None, include_local=False, timeout=0.35):
    """Escanea las subredes indicadas (o autodetectadas) buscando nodos Ollama en el puerto 11434."""
    auto_subnets, local_ips = detect_local_subnets()
    target_subnets = subnets if subnets else (DISCOVER_SUBNETS if DISCOVER_SUBNETS else auto_subnets)

    candidate_ips = []
    seen = set()
    for cidr in target_subnets:
        try:
            net = ipaddress.ip_network(cidr, strict=False)
        except ValueError:
            continue
        for host in net.hosts():
            ip = str(host)
            if not include_local and ip in local_ips:
                continue
            if ip not in seen:
                seen.add(ip)
                candidate_ips.append(ip)

    if not candidate_ips:
        return [], target_subnets

    discovered = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        for res in ex.map(lambda ip: _probe_ollama_ip(ip, timeout=timeout), candidate_ips):
            if res is not None:
                discovered.append(res)

    discovered.sort(key=lambda d: tuple(int(x) for x in d["ip"].split(".")))
    return discovered, target_subnets


def merge_discovered_nodes(discovered, path=NODES_FILE):
    """Añade a nodes.json los nodos nuevos descubiertos y enriquece mac/mdns en los existentes."""
    nodes = load_nodes(path)
    added = []
    updated = []

    for item in discovered:
        match = None
        for existing in nodes:
            if item.get("mac") and existing.get("mac") and existing["mac"].lower() == item["mac"].lower():
                match = existing
                break
            if item.get("mdns") and existing.get("mdns") and existing["mdns"].lower() == item["mdns"].lower():
                match = existing
                break
            if existing.get("ip") and existing["ip"] == item["ip"]:
                match = existing
                break
            if existing.get("name", "").lower() == item["name"].lower():
                match = existing
                break

        if match is not None:
            changed = False
            if item.get("mdns") and not match.get("mdns"):
                match["mdns"] = item["mdns"]
                changed = True
            if item.get("mac") and not match.get("mac"):
                match["mac"] = item["mac"]
                changed = True
            if changed:
                updated.append(match["name"])
        else:
            new_entry = {"name": item["name"]}
            if item.get("mdns"):
                new_entry["mdns"] = item["mdns"]
            else:
                new_entry["ip"] = item["ip"]
            if item.get("mac"):
                new_entry["mac"] = item["mac"]
            nodes.append(new_entry)
            added.append(new_entry["name"])

    if added or updated:
        save_nodes(nodes, path)
    return added, updated


def resolve_node_ollama_model(node_models, candidate_tags=None):
    """Devuelve el nombre exacto del primer tag candidato instalado en el nodo, o None."""
    tags = candidate_tags if candidate_tags is not None else OLLAMA_TARGET_MODELS
    for candidate in tags:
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

    if MODEL_SPECS:
        for node in active_nodes:
            node_models = node.get("models", [])
            for pub_name, candidate_tags in MODEL_SPECS:
                ollama_model = resolve_node_ollama_model(node_models, candidate_tags)
                if not ollama_model:
                    continue
                dep_id = f"{MANAGED_ID_PREFIX}{node['name']}::{pub_name}"
                desired[dep_id] = {
                    "model_name": pub_name,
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
    if AUTO_DISCOVER:
        discovered, scanned = discover_ollama_nodes()
        if discovered:
            added, updated = merge_discovered_nodes(discovered)
            if not quiet and (added or updated):
                print(f"[*] Auto-discovery ({', '.join(scanned)}): añadidos={added or '-'}, actualizados={updated or '-'}")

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
    daemon = "--daemon" in sys.argv
    wake = SYNC_WOL if "--no-wol" not in sys.argv else False
    if "--wol" in sys.argv:
        wake = True

    if not daemon:
        sync_nodes(wake_offline=wake, quiet=False)
        return

    stop = False

    def _handle_stop(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    print(f"[*] Servicio node-sync iniciado (intervalo={SYNC_INTERVAL}s, WoL={wake}, auto_discover={AUTO_DISCOVER}).", flush=True)
    # Esperar unos segundos al arranque inicial de LiteLLM si acaban de subir juntos
    for _ in range(15):
        if stop:
            return
        try:
            get_litellm_models()
            break
        except Exception:
            time.sleep(2)

    while not stop:
        try:
            sync_nodes(wake_offline=wake, quiet=False)
        except Exception as e:
            print(f"[!] Error en ciclo de sincronización: {e}", flush=True)
        sys.stdout.flush()
        for _ in range(SYNC_INTERVAL):
            if stop:
                break
            time.sleep(1)
    print("[*] Servicio node-sync detenido.", flush=True)


if __name__ == "__main__":
    main()
