#!/usr/bin/env python3
import sys
import os
import glob
import json
import socket
import argparse
import tempfile
import subprocess
import urllib.request
import urllib.error

# Reuse node definitions and dynamic resolution from update_nodes_ip
from update_nodes_ip import (
    load_nodes,
    SSH_USER,
    resolve_ip,
    send_wol,
    ensure_ollama_up_to_date,
    BASE_DIR,
    CONFIG_FILE,
    COMPOSE_FILE,
)

LOCAL_OLLAMA_URL = "http://127.0.0.1:11434"
MODELS_DIR = "/usr/share/ollama/.ollama/models"
REMOTE_USER = SSH_USER


def model_matches(installed_models, model_name):
    """Return True if model_name matches an entry in installed_models (handling :latest)."""
    if not installed_models:
        return False
    if model_name in installed_models:
        return True
    if ":" not in model_name and f"{model_name}:latest" in installed_models:
        return True
    if model_name.endswith(":latest") and model_name[:-7] in installed_models:
        return True
    return False


def is_ollama_running(host_ip):
    """Return True if an Ollama server responds on host_ip:11434."""
    try:
        with urllib.request.urlopen(f"http://{host_ip}:11434/api/tags", timeout=2):
            return True
    except Exception:
        return False


def is_model_installed(host_ip, model_name):
    """Check whether the model is already installed on the Ollama service at host_ip."""
    try:
        with urllib.request.urlopen(f"http://{host_ip}:11434/api/tags", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            installed = [m.get("name") for m in data.get("models", [])]
            return model_matches(installed, model_name)
    except Exception:
        return False


def pull_model_from_api(host_ip, host_label, model_name, is_fallback=False):
    """Pull the model via Ollama's API on a given IP with progress output."""
    ensure_ollama_up_to_date(host_ip, host_label)
    if is_fallback:
        print(f"      [*] Pulling '{model_name}' via Ollama API on {host_label} ({host_ip})...")
    else:
        print(f"\n[1/3] Pulling '{model_name}' from the Internet on {host_label} ({host_ip})...")
        print("      (Downloaded only once from the Internet; then replicated over LAN to the other nodes)")

    url = f"http://{host_ip}:11434/api/pull"
    data = json.dumps({"name": model_name, "stream": True}).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})

    try:
        with urllib.request.urlopen(req, timeout=7200) as resp:
            last_pct = -1
            last_st = None
            in_progress_line = False
            for raw_line in resp:
                if not raw_line:
                    continue
                try:
                    ev = json.loads(raw_line.decode("utf-8"))
                    if "error" in ev:
                        if in_progress_line:
                            print("")
                        print(f"\n[!] Ollama error on {host_label}: {ev['error']}")
                        return False
                    st = ev.get("status", "")
                    total = ev.get("total", 0)
                    completed = ev.get("completed", 0)
                    if total > 0:
                        if st != last_st:
                            if in_progress_line:
                                print("")
                            last_st = st
                            last_pct = -1
                        pct = int((completed / total) * 100)
                        if pct != last_pct:
                            mb_done = completed // (1024 * 1024)
                            mb_tot = total // (1024 * 1024)
                            sys.stdout.write(f"\r      [*] {st}: {pct}% ({mb_done} MB / {mb_tot} MB)   ")
                            sys.stdout.flush()
                            last_pct = pct
                            in_progress_line = True
                    elif st and st != last_st:
                        if in_progress_line:
                            print("")
                            in_progress_line = False
                        print(f"      [*] {st}...")
                        last_st = st
                except Exception:
                    pass
        if in_progress_line:
            print("")
        print(f"[+] '{model_name}' downloaded successfully on {host_label}.")
        return True
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore")
        print(f"\n[!] Ollama HTTP error on {host_label} ({e.code}): {err_msg}")
        return False
    except Exception as e:
        print(f"\n[!] Error downloading model on {host_label}: {e}")
        return False


def find_model_files(model_name):
    """Locate the manifest and blobs under /usr/share/ollama/.ollama/models/."""
    if ":" in model_name:
        name_part, tag = model_name.split(":", 1)
    else:
        name_part, tag = model_name, "latest"

    pure_name = name_part.split("/")[-1]
    manifests_base = os.path.join(MODELS_DIR, "manifests")
    matches = glob.glob(f"{manifests_base}/**/{pure_name}/{tag}", recursive=True)
    if not matches:
        matches = glob.glob(f"{manifests_base}/**/{pure_name}/*", recursive=True)

    if not matches:
        return None

    manifest_path = matches[0]
    rel_manifest = os.path.relpath(manifest_path, MODELS_DIR)

    try:
        with open(manifest_path, "r") as f:
            manifest_data = json.load(f)
    except Exception as e:
        print(f"[!] Error reading manifest {manifest_path}: {e}")
        return None

    files_to_sync = [rel_manifest]
    cfg_digest = manifest_data.get("config", {}).get("digest", "")
    if cfg_digest:
        files_to_sync.append(os.path.join("blobs", cfg_digest.replace(":", "-")))

    for layer in manifest_data.get("layers", []):
        digest = layer.get("digest", "")
        if digest:
            files_to_sync.append(os.path.join("blobs", digest.replace(":", "-")))

    return files_to_sync


def sync_from_server_to_node(node, files_to_sync, force_update=False):
    """Sync model files from the local server to a remote node over LAN."""
    name = node["name"]
    ip = node["ip"]
    ensure_ollama_up_to_date(ip, name)
    print(f"\n  [*] Syncing model to {name} ({ip}) at LAN speed...")

    with tempfile.NamedTemporaryFile("w", delete=False) as tmp_f:
        tmp_f.write("\n".join(files_to_sync) + "\n")
        tmp_list_path = tmp_f.name

    try:
        rsync_flags = ["-a", "--info=progress2"] if force_update else ["-a", "--info=progress2", "--size-only"]
        rsync_cmd = [
            "rsync", *rsync_flags,
            "-e", "ssh -o StrictHostKeyChecking=no -o BatchMode=yes",
            "--rsync-path=sudo -n rsync",
            f"--files-from={tmp_list_path}",
            f"{MODELS_DIR}/",
            f"{REMOTE_USER}@{ip}:{MODELS_DIR}/",
        ]
        res = subprocess.run(rsync_cmd, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            print(f"\n      [!] rsync error on {name}: {res.stderr.strip()}")
            return False

        chown_cmd = [
            "ssh", "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes",
            f"{REMOTE_USER}@{ip}",
            f"sudo -n chown -R ollama:ollama {MODELS_DIR}/",
        ]
        subprocess.run(chown_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"      [+] {name}: Sync completed.")
        return True
    except Exception as e:
        print(f"      [!] Sync error to {name}: {e}")
        return False
    finally:
        if os.path.exists(tmp_list_path):
            os.remove(tmp_list_path)


def sync_between_nodes(source_node, target_node, force_update=False):
    """Replicate models between cluster nodes using rsync over LAN."""
    s_ip = source_node["ip"]
    t_ip = target_node["ip"]
    t_name = target_node["name"]
    ensure_ollama_up_to_date(t_ip, t_name)
    print(f"  [*] Replicating over LAN from {source_node['name']} to {t_name} ({t_ip})...")
    size_flag = "" if force_update else "--size-only "
    rsync_cmd = (
        f"ssh -o StrictHostKeyChecking=no -o BatchMode=yes {REMOTE_USER}@{t_ip} "
        f"\"sudo -n rsync -avP {size_flag}{REMOTE_USER}@{s_ip}:{MODELS_DIR}/ {MODELS_DIR}/ && "
        f"sudo -n chown -R ollama:ollama {MODELS_DIR}/\""
    )
    res = subprocess.run(rsync_cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        if err:
            first_line = err.splitlines()[-1]
            print(f"      [!] LAN rsync failed for {t_name}: {first_line}")
        else:
            print(f"      [!] LAN rsync failed for {t_name} (exit code {res.returncode}).")
        return False
    print(f"      [+] {t_name}: LAN sync completed.")
    return True


def register_model_in_litellm(model_name, synced_nodes):
    """Sync config.yaml and update LiteLLM by running update_nodes_ip."""
    print(f"\n[3/3] Registering '{model_name}' in LiteLLM router...")
    try:
        subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "update_nodes_ip.py")],
            check=True,
        )
        print("[+] LiteLLM router synced and updated with all active models.")
    except Exception as e:
        print(f"[!] Error updating LiteLLM: {e}")


def distribute_model(model_name, update=False, only_installed=False):
    """Download/update a model once from the Internet and replicate it over LAN."""
    # 1. Detect active nodes on the network
    print("\n[+] Detecting active nodes in the cluster...")
    active_nodes = []
    for node in load_nodes():
        ip = resolve_ip(node)
        if not ip:
            mac = node.get("mac")
            if mac:
                send_wol(mac)
                print(f"  -> {node['name']}: Offline (WoL Magic Packet sent)")
            else:
                print(f"  -> {node['name']}: Offline")
            continue
        print(f"  -> {node['name']}: Online at {ip}")
        active_nodes.append({"name": node["name"], "ip": ip})

    if not active_nodes:
        print("\n[!] No remote nodes are currently online.")
        return []

    if only_installed:
        eligible_nodes = [n for n in active_nodes if is_model_installed(n["ip"], model_name)]
        skipped = [n["name"] for n in active_nodes if n not in eligible_nodes]
        if skipped:
            print(f"[*] Skipping nodes without '{model_name}': {', '.join(skipped)}")
        active_nodes = eligible_nodes
        if not active_nodes:
            print(f"\n[*] No active nodes currently have '{model_name}' installed.")
            return []

    # 2. Pick or refresh the source copy
    source_node = None
    source_is_local = False

    if update:
        print(f"\n[*] Update mode: forcing fresh pull of '{model_name}' from the Internet...")
        if is_ollama_running("127.0.0.1") and pull_model_from_api("127.0.0.1", "Local Server", model_name):
            source_is_local = True
        else:
            first_node = active_nodes[0]
            if pull_model_from_api(first_node["ip"], first_node["name"], model_name):
                source_node = first_node
            else:
                print(f"[!] Could not update '{model_name}' on any node.")
                return []
    else:
        if is_model_installed("127.0.0.1", model_name):
            print("\n[*] Model is already available locally on the server.")
            source_is_local = True
        else:
            missing_nodes = [n for n in active_nodes if not is_model_installed(n["ip"], model_name)]
            if missing_nodes and is_ollama_running("127.0.0.1"):
                print("\n[*] Central server Ollama cache is running; pulling once locally for LAN distribution...")
                if pull_model_from_api("127.0.0.1", "Local Server", model_name):
                    source_is_local = True

            if not source_is_local:
                for node in active_nodes:
                    if is_model_installed(node["ip"], model_name):
                        print(f"\n[*] Model '{model_name}' is already installed on {node['name']} ({node['ip']}).")
                        source_node = node
                        break

        # 3. If not found anywhere, download it once from the Internet
        if not source_is_local and not source_node:
            print("\n[*] Model not downloaded yet. Starting single Internet download...")
            if pull_model_from_api("127.0.0.1", "Local Server", model_name):
                source_is_local = True
            else:
                print(f"[*] Trying download on active node {active_nodes[0]['name']} ({active_nodes[0]['ip']})...")
                if pull_model_from_api(active_nodes[0]["ip"], active_nodes[0]["name"], model_name):
                    source_node = active_nodes[0]
                else:
                    print(f"[!] Could not download '{model_name}' on any node.")
                    return []

    # 4. Replicate over LAN to the remaining active nodes (with automatic Ollama API fallback)
    synced_nodes = []
    if source_is_local:
        files_to_sync = find_model_files(model_name)
        if files_to_sync:
            print(f"\n[2/3] Distributing '{model_name}' from the local server to active nodes...")
            for node in active_nodes:
                if not update and is_model_installed(node["ip"], model_name):
                    synced_nodes.append(node)
                elif sync_from_server_to_node(node, files_to_sync, force_update=update):
                    synced_nodes.append(node)
                else:
                    print(f"      [*] Falling back to direct Ollama API pull on {node['name']} ({node['ip']})...")
                    if pull_model_from_api(node["ip"], node["name"], model_name, is_fallback=True):
                        synced_nodes.append(node)
        else:
            print(f"[!] Local model files not found in {MODELS_DIR}.")
    elif source_node:
        synced_nodes.append(source_node)
        other_nodes = [n for n in active_nodes if n["name"] != source_node["name"]]
        if other_nodes:
            print(f"\n[2/3] Distributing '{model_name}' over LAN from {source_node['name']} to remaining nodes...")
            for target in other_nodes:
                if not update and is_model_installed(target["ip"], model_name):
                    synced_nodes.append(target)
                elif sync_between_nodes(source_node, target, force_update=update):
                    synced_nodes.append(target)
                else:
                    print(f"      [*] Falling back to direct Ollama API pull on {target['name']} ({target['ip']})...")
                    if pull_model_from_api(target["ip"], target["name"], model_name, is_fallback=True):
                        synced_nodes.append(target)

    # 5. Register in LiteLLM
    if synced_nodes:
        register_model_in_litellm(model_name, synced_nodes)
        print(f"\n[+] Done! Model '{model_name}' is ready and load-balanced on: {[n['name'] for n in synced_nodes]}")
    else:
        print("\n[!] Could not register the model.")
    return synced_nodes


def build_parser():
    p = argparse.ArgumentParser(
        description="Download an Ollama model once from the Internet and replicate it over LAN."
    )
    p.add_argument("model", nargs="?", help="Ollama model name (e.g. qwen4:latest, qwen3:8b)")
    p.add_argument(
        "--update",
        action="store_true",
        help="Force a fresh Internet pull even if already installed, then replicate updated layers over LAN",
    )
    p.add_argument(
        "--only-installed",
        action="store_true",
        help="Only target active nodes that already have this model installed",
    )
    return p


def main():
    args = build_parser().parse_args()
    model_name = args.model.strip() if args.model else input(
        "Model name to distribute (e.g. qwen4:latest, llama3.1:8b): "
    ).strip()

    if not model_name:
        print("[!] No model name specified.")
        sys.exit(1)

    synced = distribute_model(model_name, update=args.update, only_installed=args.only_installed)
    if not synced and not args.only_installed:
        sys.exit(1)


if __name__ == "__main__":
    main()
