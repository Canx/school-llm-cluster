#!/usr/bin/env python3
"""
update_nodes_ip.py - Discovers active Ollama nodes on the local network (static IP,
mDNS/Avahi, or ARP table by MAC), optionally sends Wake-on-LAN to offline nodes,
and hot-syncs LiteLLM deployments via its API (/model/new and /model/delete)
without restarting the container or interrupting active sessions.

Configuration:
  - .env       (keys, LiteLLM port, target models, context length, and WoL network)
  - nodes.json (list of Ollama nodes in the cluster)
"""
import concurrent.futures
import ipaddress
import json
import os
import re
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


def parse_dotenv(path=ENV_FILE):
    """Parse KEY=VALUE pairs from a .env file into a dictionary."""
    values = {}
    if not os.path.exists(path):
        return values
    with open(path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            values[key] = val
    return values


def load_dotenv(path=ENV_FILE, override=False):
    """Load KEY=VALUE variables from .env into os.environ."""
    for key, val in parse_dotenv(path).items():
        if override:
            os.environ[key] = val
        else:
            os.environ.setdefault(key, val)


def load_nodes(path=NODES_FILE):
    """Load the node list from nodes.json."""
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{path} must contain a JSON list of nodes.")
    return data


def save_nodes(nodes, path=NODES_FILE):
    """Save the node list to nodes.json in human-readable format."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(nodes, f, indent=2, ensure_ascii=False)
        f.write("\n")


def parse_allowed_models(raw_allowed, fallback_name="", fallback_targets=None):
    """
    Parse ALLOWED_MODELS with format:
      public1=tag1|tag2, public2=tag3
    If empty, falls back to fallback_name + fallback_targets for backward compatibility.
    Returns a list of tuples [(public_name, [tag1, tag2, ...]), ...].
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
    """Serialize [(public_name, [tags...])] into the .env ALLOWED_MODELS format."""
    return ",".join(f"{pub}={'|'.join(tags)}" for pub, tags in specs)


def reload_config(path=ENV_FILE):
    """Reload configuration globals from .env (with fallback to os.environ)."""
    global LITELLM_PORT, LITELLM_URL, LITELLM_MASTER_KEY
    global MODEL_NAME, OLLAMA_TARGET_MODELS, MODEL_SPECS
    global CONTEXT_LENGTH, MAX_OUTPUT_TOKENS, REQUEST_TIMEOUT
    global BROADCAST_IP, SSH_USER, AUTO_DISCOVER, DISCOVER_SUBNETS
    global SYNC_INTERVAL, SYNC_WOL

    env_vals = parse_dotenv(path)

    def _get(key, default=""):
        if key in env_vals:
            return env_vals[key]
        return os.environ.get(key, default)

    LITELLM_PORT = int(_get("LITELLM_PORT", "4000") or "4000")
    LITELLM_URL = _get("LITELLM_URL", f"http://127.0.0.1:{LITELLM_PORT}").rstrip("/")
    LITELLM_MASTER_KEY = _get("LITELLM_MASTER_KEY", "").strip()

    MODEL_NAME = _get("MODEL_NAME", "qwen4").strip()
    raw_targets = _get("OLLAMA_TARGET_MODELS", "").strip()
    OLLAMA_TARGET_MODELS = [m.strip() for m in raw_targets.split(",") if m.strip()]
    raw_allowed = _get("ALLOWED_MODELS", "").strip()
    MODEL_SPECS = parse_allowed_models(raw_allowed, MODEL_NAME, OLLAMA_TARGET_MODELS)

    CONTEXT_LENGTH = int(_get("CONTEXT_LENGTH", "131072") or "131072")
    MAX_OUTPUT_TOKENS = int(_get("MAX_OUTPUT_TOKENS", "16384") or "16384")
    REQUEST_TIMEOUT = int(_get("REQUEST_TIMEOUT", "600") or "600")
    BROADCAST_IP = _get("BROADCAST_IP", "255.255.255.255").strip()
    SSH_USER = _get("SSH_USER", os.environ.get("USER", "admin")).strip()
    AUTO_DISCOVER = _get("AUTO_DISCOVER", "false").strip().lower() in ("1", "true", "yes", "on")
    raw_subnets = _get("DISCOVER_SUBNET", "").strip()
    DISCOVER_SUBNETS = [s.strip() for s in raw_subnets.split(",") if s.strip()]
    SYNC_INTERVAL = int(_get("SYNC_INTERVAL", "120") or "120")
    SYNC_WOL = _get("SYNC_WOL", "false").strip().lower() in ("1", "true", "yes", "on")


load_dotenv(ENV_FILE)
NODES = load_nodes(NODES_FILE)
reload_config(ENV_FILE)

_IGNORED_IFACE_PREFIXES = ("lo", "docker", "br-", "veth", "virbr", "cni", "flannel", "tun", "tap", "wg")


def send_wol(mac_address):
    """Send a Wake-on-LAN Magic Packet via UDP broadcast on the local subnet."""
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
    """Check whether the host responds on port 11434 (Ollama) or 22 (SSH)."""
    for port in (11434, 22):
        try:
            with socket.create_connection((ip, port), timeout=1.5):
                return True
        except Exception:
            pass
    return False


def _mdns_resolve_udp(hostname, timeout=1.5):
    """Resolve a .local hostname via mDNS multicast (224.0.0.251:5353) in pure Python."""
    try:
        labels = [p.encode("ascii") for p in hostname.rstrip(".").split(".") if p]
        qname = b"".join(bytes([len(p)]) + p for p in labels) + b"\x00"
        # Standard DNS header (ID=0, Flags=0, QDCOUNT=1) + QTYPE=A(1), QCLASS=IN(1)
        query = struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0) + qname + struct.pack("!HH", 1, 1)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
            sock.settimeout(timeout)
            sock.sendto(query, ("224.0.0.251", 5353))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                data, addr = sock.recvfrom(2048)
                # Find the first A record (type=1, rdlength=4) in responses
                if len(data) < 12:
                    continue
                ancount = struct.unpack("!H", data[6:8])[0]
                if ancount == 0:
                    continue
                # Extract RDATA from the first A record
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
    """Resolve the active IP of a node via static IP, mDNS (Avahi or pure UDP), or ARP table by MAC."""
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


_LATEST_OLLAMA_VERSION_CACHE = {"checked": False, "version": None}


def parse_version_tuple(version_str):
    """Extract a numeric version tuple (e.g. 'v0.18.2-rc1' -> (0, 18, 2))."""
    if not version_str:
        return None
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(version_str))
    if not m:
        return None
    return tuple(int(x) for x in m.groups(default="0"))


def get_latest_ollama_version(timeout=5, use_cache=True):
    """Query GitHub releases API for the latest stable Ollama version string."""
    if use_cache and _LATEST_OLLAMA_VERSION_CACHE["checked"]:
        return _LATEST_OLLAMA_VERSION_CACHE["version"]

    ver = None
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/ollama/ollama/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "school-llm-cluster"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            tag = (data.get("tag_name") or "").strip()
            if tag:
                ver = tag.lstrip("vV")
    except Exception:
        ver = None

    if use_cache:
        _LATEST_OLLAMA_VERSION_CACHE["checked"] = True
        _LATEST_OLLAMA_VERSION_CACHE["version"] = ver
    return ver


def get_node_ollama_version(ip, timeout=2):
    """Return the Ollama version reported by http://<ip>:11434/api/version, or None."""
    try:
        with urllib.request.urlopen(f"http://{ip}:11434/api/version", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            ver = (data.get("version") or "").strip()
            return ver.lstrip("vV") if ver else None
    except Exception:
        return None


def is_ollama_outdated(current_ver, latest_ver):
    """Return True if current_ver is strictly older than latest_ver."""
    cur_t = parse_version_tuple(current_ver)
    lat_t = parse_version_tuple(latest_ver)
    if not cur_t or not lat_t:
        return False
    return cur_t < lat_t


def ensure_ollama_up_to_date(ip, node_name=None):
    """Check if Ollama on ip is outdated vs latest GitHub release and try to auto-upgrade."""
    label = node_name or ip
    latest = get_latest_ollama_version()
    if not latest:
        return True
    current = get_node_ollama_version(ip)
    if not current or not is_ollama_outdated(current, latest):
        return True

    print(f"[*] {label} ({ip}): Ollama {current} is outdated (latest: {latest}). Attempting auto-upgrade...")
    upgrade_remote_cmd = (
        "if [ -x /usr/local/sbin/ollama-upgrade-safe ]; then "
        "sudo -n /usr/local/sbin/ollama-upgrade-safe; "
        "else curl -fsSL https://ollama.com/install.sh | sudo -n sh; fi"
    )
    if ip in ("127.0.0.1", "localhost"):
        try:
            subprocess.run(upgrade_remote_cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
        except Exception:
            pass
    else:
        ssh_cmd = [
            "ssh", "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes",
            f"{SSH_USER}@{ip}",
            upgrade_remote_cmd,
        ]
        try:
            subprocess.run(ssh_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
        except Exception:
            pass

    time.sleep(2)
    after = get_node_ollama_version(ip)
    if after and not is_ollama_outdated(after, latest):
        print(f"[+] {label}: Ollama upgraded to {after}.")
        return True

    if ip in ("127.0.0.1", "localhost"):
        print(
            f"[!] {label}: could not auto-upgrade Ollama (still {after or current} < {latest}). "
            "Run: ./llmctl server update-ollama"
        )
    else:
        print(
            f"[!] {label}: could not auto-upgrade Ollama without sudo password (still {after or current} < {latest}). "
            f"Run: ./llmctl nodes provision {label} --upgrade-ollama --no-pull"
        )
    return False


def get_ollama_models(ip):
    """Return the list of installed models on an Ollama node."""
    try:
        with urllib.request.urlopen(f"http://{ip}:11434/api/tags", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [m.get("name") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return None


def get_ollama_ps_info(ip):
    """Return details (name, context, size, and VRAM) of models currently loaded in Ollama."""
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
    """Return the models currently loaded in RAM/VRAM on the Ollama node."""
    return [m["name"] for m in get_ollama_ps_info(ip)]


def detect_local_subnets():
    """Detect physical local IPv4 subnets (excluding Docker/virtual bridges) and local host IPs."""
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
            # Avoid scanning huge subnets (e.g. /16) unless explicitly configured
            if net.prefixlen >= 22:
                subnets.append(str(net))
    except Exception:
        pass
    return subnets, local_ips


def _lookup_mac(ip):
    """Look up the MAC address of an IP from the kernel ARP table."""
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
    """Resolve the .local hostname (via Avahi) or reverse DNS for an IP."""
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
    """Check whether an IP has port 11434 open and responds as an Ollama server."""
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
    """Scan specified (or auto-detected) subnets for Ollama nodes on port 11434."""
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
    """Add newly discovered nodes to nodes.json and enrich mac/mdns on existing entries."""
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
    """Return the exact name of the first matching candidate tag installed on the node, or None."""
    tags = candidate_tags if candidate_tags is not None else OLLAMA_TARGET_MODELS
    for candidate in tags:
        if candidate in node_models:
            return candidate
    return None


def litellm_api(method, path, body=None, timeout=10):
    """Perform an authenticated JSON HTTP call to the LiteLLM admin API."""
    headers = {"Content-Type": "application/json"}
    if LITELLM_MASTER_KEY:
        headers["Authorization"] = f"Bearer {LITELLM_MASTER_KEY}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{LITELLM_URL}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def get_litellm_models():
    """Return the list of deployments currently registered in LiteLLM."""
    return litellm_api("GET", "/model/info").get("data", [])


def build_desired_deployments(active_nodes):
    """Build the desired {deployment_id: payload} dictionary from active nodes."""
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
    """Probe a node (IP + Ollama models) and optionally send WoL if offline."""
    ip = resolve_ip(node)
    if not ip:
        wol_sent = send_wol(node.get("mac")) if wake_offline and node.get("mac") else False
        return {"node": node, "ip": None, "models": None, "wol_sent": wol_sent}
    models = get_ollama_models(ip)
    return {"node": node, "ip": ip, "models": models, "wol_sent": False}


def sync_nodes(wake_offline=True, quiet=False):
    """Discover active nodes in parallel and hot-sync LiteLLM."""
    reload_config(ENV_FILE)

    if AUTO_DISCOVER:
        discovered, scanned = discover_ollama_nodes()
        if discovered:
            added, updated = merge_discovered_nodes(discovered)
            if not quiet and (added or updated):
                print(f"[*] Auto-discovery ({', '.join(scanned)}): added={added or '-'}, updated={updated or '-'}")

    nodes = load_nodes(NODES_FILE)
    if not nodes:
        if not quiet:
            print(f"[!] No nodes configured in {NODES_FILE}. Copy nodes.example.json to nodes.json.")
        return False

    if not quiet:
        print(f"[*] Checking Ollama status on {len(nodes)} nodes...")

    active_nodes = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, len(nodes))) as ex:
        results = list(ex.map(lambda n: probe_node(n, wake_offline=wake_offline), nodes))

    for res in results:
        node = res["node"]
        ip = res["ip"]
        models = res["models"]
        label = node.get("mdns") or node.get("ip") or node.get("mac") or "no-address"

        if not ip:
            if not quiet:
                if res["wol_sent"]:
                    print(f"  -> {node['name']} ({label}): OFFLINE -> WoL Magic Packet sent to {node.get('mac')}")
                else:
                    print(f"  -> {node['name']} ({label}): OFFLINE")
            continue

        if models is not None and len(models) > 0:
            if not quiet:
                print(f"  -> {node['name']} ({label}): ONLINE at {ip} (models: {', '.join(models)})")
            active_nodes.append({"name": node["name"], "ip": ip, "models": models})
        elif models is not None:
            if not quiet:
                print(f"  -> {node['name']} ({label}): ONLINE at {ip} (Ollama running, no models installed)")
        else:
            if not quiet:
                print(f"  -> {node['name']} ({label}): IP {ip} reachable, but Ollama is not responding")

    desired = build_desired_deployments(active_nodes)

    try:
        current_list = get_litellm_models()
    except Exception as e:
        print(f"[!] Could not query LiteLLM at {LITELLM_URL}/model/info: {e}")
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
            print(f"[*] LiteLLM is already in sync ({len(desired)} active deployments, 0 restarts).")
        return True

    for dep_id in to_delete:
        try:
            litellm_api("POST", "/model/delete", {"id": dep_id})
            if not quiet:
                print(f"  [-] Removed deployment: {dep_id}")
        except Exception as e:
            print(f"  [!] Error removing {dep_id}: {e}")

    for payload in to_add:
        dep_id = payload["model_info"]["id"]
        try:
            litellm_api("POST", "/model/new", payload)
            if not quiet:
                api_base = payload["litellm_params"]["api_base"]
                model_ref = payload["litellm_params"]["model"]
                print(f"  [+] Added deployment: {dep_id} -> {model_ref} @ {api_base}")
        except Exception as e:
            print(f"  [!] Error adding {dep_id}: {e}")

    if not quiet:
        print(f"[+] Hot sync completed ({len(desired)} active deployments, zero LiteLLM restarts).")
    return True


def main():
    daemon = "--daemon" in sys.argv
    force_no_wol = "--no-wol" in sys.argv
    force_wol = "--wol" in sys.argv

    def _effective_wake():
        if force_wol:
            return True
        if force_no_wol:
            return False
        return SYNC_WOL

    if not daemon:
        sync_nodes(wake_offline=_effective_wake(), quiet=False)
        return

    stop = False

    def _handle_stop(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    print(
        f"[*] node-sync service started (interval={SYNC_INTERVAL}s, WoL={_effective_wake()}, auto_discover={AUTO_DISCOVER}).",
        flush=True,
    )
    # Wait a few seconds for LiteLLM's initial startup if launched together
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
            reload_config(ENV_FILE)
            sync_nodes(wake_offline=_effective_wake(), quiet=False)
        except Exception as e:
            print(f"[!] Sync cycle error: {e}", flush=True)
        sys.stdout.flush()
        for _ in range(SYNC_INTERVAL):
            if stop:
                break
            time.sleep(1)
    print("[*] node-sync service stopped.", flush=True)


if __name__ == "__main__":
    main()
