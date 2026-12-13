#!/usr/bin/env python3
import sys
import os
import glob
import json
import socket
import tempfile
import subprocess
import urllib.request
import urllib.error

# Reutilizar definiciones de nodos y resolución dinámica de update_nodes_ip
from update_nodes_ip import NODES, SSH_USER, resolve_ip, send_wol, BASE_DIR, CONFIG_FILE, COMPOSE_FILE

LOCAL_OLLAMA_URL = "http://127.0.0.1:11434"
MODELS_DIR = "/usr/share/ollama/.ollama/models"
REMOTE_USER = SSH_USER

def is_model_installed(host_ip, model_name):
    """Comprueba si el modelo ya está en el servicio Ollama de una IP dada."""
    try:
        with urllib.request.urlopen(f"http://{host_ip}:11434/api/tags", timeout=3) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            installed = [m.get("name") for m in data.get("models", [])]
            if model_name in installed:
                return True
            if ":" not in model_name and f"{model_name}:latest" in installed:
                return True
            if model_name.endswith(":latest") and model_name[:-7] in installed:
                return True
            return False
    except Exception:
        return False

def pull_model_from_api(host_ip, host_label, model_name):
    """Descarga el modelo usando la API de Ollama de una IP con barra de progreso."""
    print(f"\n[1/3] Descargando '{model_name}' de Internet en {host_label} ({host_ip})...")
    print("      (Solo se descarga 1 vez de Internet; luego se distribuye por cable a los demás nodos)")
    
    url = f"http://{host_ip}:11434/api/pull"
    data = json.dumps({"name": model_name, "stream": True}).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    
    try:
        with urllib.request.urlopen(req, timeout=7200) as resp:
            last_pct = -1
            for raw_line in resp:
                if not raw_line:
                    continue
                try:
                    ev = json.loads(raw_line.decode('utf-8'))
                    if "error" in ev:
                        print(f"\n[!] Error de Ollama en {host_label}: {ev['error']}")
                        return False
                    st = ev.get("status", "")
                    total = ev.get("total", 0)
                    completed = ev.get("completed", 0)
                    if total > 0:
                        pct = int((completed / total) * 100)
                        if pct != last_pct and (pct % 5 == 0 or pct == 100):
                            mb_done = completed // (1024 * 1024)
                            mb_tot = total // (1024 * 1024)
                            sys.stdout.write(f"\r      [*] {st}: {pct}% ({mb_done} MB / {mb_tot} MB)")
                            sys.stdout.flush()
                            last_pct = pct
                    elif st:
                        print(f"      [*] {st}...")
                except Exception:
                    pass
        print(f"\n[+] '{model_name}' descargado con éxito en {host_label}.")
        return True
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode('utf-8', errors='ignore')
        print(f"\n[!] Error HTTP de Ollama en {host_label} ({e.code}): {err_msg}")
        return False
    except Exception as e:
        print(f"\n[!] Error al descargar el modelo en {host_label}: {e}")
        return False

def find_model_files(model_name):
    """Localiza el manifest y blobs en /usr/share/ollama/.ollama/models/."""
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
        print(f"[!] Error leyendo manifest {manifest_path}: {e}")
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

def sync_from_server_to_node(node, files_to_sync):
    """Sincroniza los ficheros del modelo del servidor local al nodo remoto."""
    name = node["name"]
    ip = node["ip"]
    print(f"\n  [*] Sincronizando modelo con {name} ({ip}) a velocidad de LAN...")

    with tempfile.NamedTemporaryFile("w", delete=False) as tmp_f:
        tmp_f.write("\n".join(files_to_sync) + "\n")
        tmp_list_path = tmp_f.name

    try:
        rsync_cmd = [
            "rsync", "-avP", "--size-only",
            "--rsync-path=sudo rsync",
            f"--files-from={tmp_list_path}",
            f"{MODELS_DIR}/",
            f"{REMOTE_USER}@{ip}:{MODELS_DIR}/"
        ]
        res = subprocess.run(rsync_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            print(f"      [!] Error rsync en {name}: {res.stderr.strip()}")
            return False

        chown_cmd = [
            "ssh", "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes",
            f"{REMOTE_USER}@{ip}",
            f"sudo chown -R ollama:ollama {MODELS_DIR}/"
        ]
        subprocess.run(chown_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"      [+] {name}: Sincronización completada.")
        return True
    except Exception as e:
        print(f"      [!] Error en sincronización a {name}: {e}")
        return False
    finally:
        if os.path.exists(tmp_list_path):
            os.remove(tmp_list_path)

def sync_between_nodes(source_node, target_node):
    """Replica modelos entre nodos del clúster usando rsync por LAN."""
    s_ip = source_node["ip"]
    t_ip = target_node["ip"]
    print(f"  [*] Replicando por LAN de {source_node['name']} a {target_node['name']} ({t_ip})...")
    rsync_cmd = (
        f"ssh -o BatchMode=yes {REMOTE_USER}@{t_ip} "
        f"\"sudo rsync -avP --size-only {REMOTE_USER}@{s_ip}:{MODELS_DIR}/ {MODELS_DIR}/ && "
        f"sudo chown -R ollama:ollama {MODELS_DIR}/\""
    )
    res = subprocess.run(rsync_cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return res.returncode == 0

def register_model_in_litellm(model_name, synced_nodes):
    """Sincroniza config.yaml y reinicia LiteLLM ejecutando update_nodes_ip."""
    print(f"\n[3/3] Registrando '{model_name}' en el router LiteLLM...")
    try:
        subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "update_nodes_ip.py")],
            check=True
        )
        print("[+] Router LiteLLM sincronizado y actualizado con todos los modelos activos.")
    except Exception as e:
        print(f"[!] Error al actualizar LiteLLM: {e}")

def main():
    if len(sys.argv) > 1:
        model_name = sys.argv[1].strip()
    else:
        model_name = input("Nombre del modelo a distribuir (ej. bonsai-2:27b, llama3.1:8b): ").strip()

    if not model_name:
        print("[!] No se ha especificado ningún nombre de modelo.")
        sys.exit(1)

    # 1. Detectar nodos activos en la red
    print("\n[+] Detectando nodos activos en el clúster...")
    active_nodes = []
    for node in NODES:
        ip = resolve_ip(node)
        if not ip:
            mac = node.get("mac")
            if mac:
                send_wol(mac)
                print(f"  -> {node['name']}: Apagado (Magic Packet WoL enviado)")
            else:
                print(f"  -> {node['name']}: Apagado")
            continue
        print(f"  -> {node['name']}: Activo en {ip}")
        active_nodes.append({"name": node["name"], "ip": ip})

    if not active_nodes:
        print("\n[!] Ningún nodo remoto está encendido en este momento.")
        sys.exit(0)

    # 2. Comprobar si algún nodo o el servidor local ya tiene el modelo
    source_node = None
    if is_model_installed("127.0.0.1", model_name):
        print(f"\n[*] El modelo ya está disponible localmente en el servidor.")
        source_is_local = True
    else:
        source_is_local = False
        for node in active_nodes:
            if is_model_installed(node["ip"], model_name):
                print(f"\n[*] El modelo '{model_name}' ya está instalado en {node['name']} ({node['ip']}).")
                source_node = node
                break

    # 3. Si no existe en ningún sitio, descargarlo una sola vez
    if not source_is_local and not source_node:
        # Intentar primero en el servidor local
        print(f"\n[*] El modelo no está descargado. Iniciando descarga única de Internet...")
        success = pull_model_from_api("127.0.0.1", "Servidor Local", model_name)
        if success:
            source_is_local = True
        else:
            # Si el servidor local da error (ej. versión de Ollama antigua), intentar en el nodo activo más actualizado
            print(f"[*] Intentando descarga en nodo activo {active_nodes[0]['name']} ({active_nodes[0]['ip']})...")
            success = pull_model_from_api(active_nodes[0]["ip"], active_nodes[0]["name"], model_name)
            if success:
                source_node = active_nodes[0]
            else:
                print(f"[!] No se pudo descargar '{model_name}' en ningún nodo.")
                sys.exit(1)

    # 4. Replicar por LAN a los demás nodos activos
    synced_nodes = []
    if source_is_local:
        files_to_sync = find_model_files(model_name)
        if files_to_sync:
            print(f"\n[2/3] Distribuyendo '{model_name}' desde el servidor local a los nodos activos...")
            for node in active_nodes:
                if is_model_installed(node["ip"], model_name) or sync_from_server_to_node(node, files_to_sync):
                    synced_nodes.append(node)
        else:
            print(f"[!] Archivos locales del modelo no localizados en {MODELS_DIR}.")
    elif source_node:
        synced_nodes.append(source_node)
        other_nodes = [n for n in active_nodes if n["name"] != source_node["name"]]
        if other_nodes:
            print(f"\n[2/3] Distribuyendo '{model_name}' por LAN desde {source_node['name']} al resto de nodos...")
            for target in other_nodes:
                if is_model_installed(target["ip"], model_name) or sync_between_nodes(source_node, target):
                    synced_nodes.append(target)

    # 5. Registrar en LiteLLM
    if synced_nodes:
        register_model_in_litellm(model_name, synced_nodes)
        print(f"\n🎉 ¡Proceso finalizado! El modelo '{model_name}' está listo y balanceado en: {[n['name'] for n in synced_nodes]}")
    else:
        print("\n[!] No se pudo registrar el modelo.")

if __name__ == "__main__":
    main()
