#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BASE_DIR"

echo "=========================================="
echo " Instalador de LiteLLM + Clúster Ollama"
echo "=========================================="

# 1. Comprobar dependencias básicas
for cmd in docker python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "[!] Error: '$cmd' no está instalado. Instálalo antes de continuar."
    exit 1
  fi
done

if ! docker compose version >/dev/null 2>&1; then
  echo "[!] Error: 'docker compose' (plugin v2) no está disponible."
  exit 1
fi

gen_secret() {
  python3 -c 'import secrets; print(secrets.token_urlsafe(24))'
}

# 2. Crear .env si no existe
if [ ! -f .env ]; then
  cp .env.example .env
  MASTER_KEY="sk-litellm-$(gen_secret)"
  DB_PASS="$(gen_secret)"
  UI_PASS="$(gen_secret)"

  python3 - "$MASTER_KEY" "$DB_PASS" "$UI_PASS" <<'PY'
import sys
master_key, db_pass, ui_pass = sys.argv[1:4]
with open(".env", "r", encoding="utf-8") as f:
    txt = f.read()
txt = txt.replace("sk-change-me-generate-a-strong-key", master_key)
txt = txt.replace("change-me-db-password", db_pass)
txt = txt.replace("change-me-strong-password", ui_pass)
with open(".env", "w", encoding="utf-8") as f:
    f.write(txt)
PY
  echo "[+] Archivo .env creado con claves aleatorias."
  echo "    - LITELLM_MASTER_KEY: $MASTER_KEY"
  echo "    - UI_PASSWORD (admin): $UI_PASS"
else
  echo "[*] .env ya existe; se mantiene sin cambios."
fi

# 3. Crear nodes.json si no existe
if [ ! -f nodes.json ]; then
  cp nodes.example.json nodes.json
  echo "[+] Archivo nodes.json creado a partir de nodes.example.json."
  echo "    -> Edita nodes.json con los equipos Ollama de tu centro."
else
  echo "[*] nodes.json ya existe; se mantiene sin cambios."
fi

# 4. Crear config.yaml si no existe
if [ ! -f config.yaml ]; then
  cp config.example.yaml config.yaml
  echo "[+] Archivo config.yaml creado a partir de config.example.yaml."
else
  echo "[*] config.yaml ya existe; se mantiene sin cambios."
fi

# 5. Levantar servicios con Docker Compose
echo "[*] Levantando PostgreSQL y LiteLLM con Docker Compose..."
docker compose up -d

# 6. Preguntar si se desea autodescubrir nodos Ollama en la red local
if [ -t 0 ]; then
  read -r -p "¿Escanear ahora la red local para autodescubrir nodos Ollama? [S/n] " DISC
  DISC="${DISC:-S}"
  if [[ "$DISC" =~ ^[SsYy]$ ]]; then
    ./llmctl nodes discover --add || true
  fi
fi

# 7. Preguntar si se desea instalar el cron de descubrimiento cada 5 min
CRON_LINE="*/5 * * * * /usr/bin/python3 ${BASE_DIR}/update_nodes_ip.py >/tmp/update_nodes_ip.log 2>&1"
if [ -t 0 ]; then
  read -r -p "¿Instalar tarea cron cada 5 minutos para sincronizar nodos automáticamente? [S/n] " RESP
  RESP="${RESP:-S}"
  if [[ "$RESP" =~ ^[SsYy]$ ]]; then
    (crontab -l 2>/dev/null | grep -v "update_nodes_ip.py" || true; echo "$CRON_LINE") | crontab -
    echo "[+] Cron instalado: $CRON_LINE"
  fi
else
  echo "[*] Modo no interactivo: para activar la sincronización automática añade a crontab:"
  echo "    $CRON_LINE"
fi

echo ""
echo "[OK] Instalación completada."
echo "     API OpenAI: http://localhost:$(grep -E '^LITELLM_PORT=' .env | cut -d= -f2)/v1"
echo "     Panel Web : http://localhost:$(grep -E '^LITELLM_PORT=' .env | cut -d= -f2)/ui"
echo "     Métricas  : http://localhost:$(grep -E '^LITELLM_PORT=' .env | cut -d= -f2)/metrics/"
echo "     Gestión   : ./llmctl status"
