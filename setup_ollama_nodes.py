#!/usr/bin/env python3
import sys
import getpass
import paramiko
from update_nodes_ip import (
    NODES,
    MODEL_NAME,
    OLLAMA_TARGET_MODELS,
    CONTEXT_LENGTH,
    SSH_USER,
    resolve_ip,
    send_wol,
)

def run_sudo(client, password, cmd):
    stdin, stdout, stderr = client.exec_command(f"echo {password} | sudo -S {cmd}", timeout=180)
    out = stdout.read().decode('utf-8', errors='ignore').strip()
    err = stderr.read().decode('utf-8', errors='ignore').strip()
    return out, err

def setup_node(node, username, password, model_to_pull=MODEL_NAME):
    name = node["name"]
    ip = resolve_ip(node)
    if not ip:
        mac = node.get("mac")
        if mac:
            send_wol(mac)
            print(f"\n[{name}] [!] Nodo no accesible en red. Magic Packet WoL enviado a {mac}.")
        else:
            print(f"\n[{name}] [!] Nodo no accesible en red.")
        return

    print(f"\n[{name}] Conectando a {ip}...")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(ip, username=username, password=password, timeout=6)
    except Exception as e:
        print(f"[{name}] [!] Error conectando por SSH: {e}")
        return

    # 1. Comprobar si Ollama está instalado
    stdin, stdout, stderr = client.exec_command("which ollama")
    if not stdout.read().decode('utf-8').strip():
        print(f"[{name}] [*] Ollama no encontrado. Instalando Ollama...")
        run_sudo(client, password, "curl -fsSL https://ollama.com/install.sh | sh")
    else:
        print(f"[{name}] [+] Ollama ya está instalado.")

    # 2. Configurar soporte Vulkan para APU Radeon 780M
    print(f"[{name}] [*] Comprobando paquetes de Vulkan (Mesa RADV)...")
    run_sudo(client, password, "apt-get update -qq && apt-get install -y -qq mesa-vulkan-drivers libvulkan1")
    
    print(f"[{name}] [*] Configurando variables de entorno con OLLAMA_VULKAN=1...")
    run_sudo(client, password, "mkdir -p /etc/systemd/system/ollama.service.d")
    override_conf = (
        '[Service]\\n'
        'Environment=\\"OLLAMA_HOST=0.0.0.0:11434\\"\\n'
        'Environment=\\"OLLAMA_KEEP_ALIVE=5m\\"\\n'
        'Environment=\\"OLLAMA_VULKAN=1\\"\\n'
        'Environment=\\"OLLAMA_IGPU_ENABLE=1\\"\\n'
        f'Environment=\\"OLLAMA_CONTEXT_LENGTH={CONTEXT_LENGTH}\\"\\n'
        'Environment=\\"OLLAMA_FLASH_ATTENTION=1\\"\\n'
        'Environment=\\"OLLAMA_KV_CACHE_TYPE=q8_0\\"\\n'
        'Nice=10\\n'
    )
    run_sudo(client, password, f"bash -c 'echo -e \"{override_conf}\" > /etc/systemd/system/ollama.service.d/override.conf'")

    # 3. Recargar y reiniciar el servicio
    print(f"[{name}] [*] Reiniciando servicio ollama...")
    run_sudo(client, password, "systemctl daemon-reload && systemctl enable --now ollama && systemctl restart ollama")

    # 4. Comprobar si responde
    stdin, stdout, stderr = client.exec_command("curl -s http://127.0.0.1:11434/api/tags")
    res = stdout.read().decode('utf-8').strip()
    if "models" in res:
        print(f"[{name}] [ÉXITO] Ollama activo y escuchando en 0.0.0.0:11434.")
        
        # 5. Descargar modelo si se indica
        if model_to_pull:
            print(f"[{name}] [*] Descargando modelo '{model_to_pull}' en segundo plano...")
            client.exec_command(f"nohup ollama pull {model_to_pull} > /tmp/ollama_pull.log 2>&1 &")
            print(f"[{name}] [+] Descarga iniciada en segundo plano.")
    else:
        print(f"[{name}] [!] Aviso: Ollama no respondió en 127.0.0.1:11434 tras el reinicio.")

    client.close()

def main():
    username = SSH_USER
    if len(sys.argv) > 1:
        password = sys.argv[1]
    else:
        password = getpass.getpass(f"Contraseña SSH/sudo para '{username}': ")

    default_pull = OLLAMA_TARGET_MODELS[0] if OLLAMA_TARGET_MODELS else MODEL_NAME
    model = sys.argv[2] if len(sys.argv) > 2 else default_pull
    print(f"[*] Iniciando aprovisionamiento de Ollama en {len(NODES)} nodos (usuario SSH: {username}, modelo: {model})...")
    for node in NODES:
        setup_node(node, username, password, model_to_pull=model)

    print("\n[+] Proceso finalizado. Puedes comprobar el estado con 'python3 update_nodes_ip.py'.")

if __name__ == "__main__":
    main()
