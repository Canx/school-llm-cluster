#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BASE_DIR"

echo "=========================================="
echo " LiteLLM + Ollama Cluster Installer"
echo "=========================================="

# 1. Check basic dependencies
for cmd in docker python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "[!] Error: '$cmd' is not installed. Please install it before continuing."
    exit 1
  fi
done

if ! docker compose version >/dev/null 2>&1; then
  echo "[!] Error: 'docker compose' (v2 plugin) is not available."
  exit 1
fi

gen_secret() {
  python3 -c 'import secrets; print(secrets.token_urlsafe(24))'
}

# 2. Create .env if it does not exist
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
  echo "[+] Created .env with randomly generated secrets."
  echo "    - LITELLM_MASTER_KEY: $MASTER_KEY"
  echo "    - UI_PASSWORD (admin): $UI_PASS"
else
  echo "[*] .env already exists; keeping it unchanged."
fi

# 3. Create nodes.json if it does not exist
if [ ! -f nodes.json ]; then
  cp nodes.example.json nodes.json
  echo "[+] Created nodes.json from nodes.example.json."
  echo "    -> Edit nodes.json with your school's Ollama nodes."
else
  echo "[*] nodes.json already exists; keeping it unchanged."
fi

# 4. Create config.yaml if it does not exist
if [ ! -f config.yaml ]; then
  cp config.example.yaml config.yaml
  echo "[+] Created config.yaml from config.example.yaml."
else
  echo "[*] config.yaml already exists; keeping it unchanged."
fi

# 5. Start services with Docker Compose (PostgreSQL + LiteLLM + node-sync)
echo "[*] Starting PostgreSQL, LiteLLM, and node-sync with Docker Compose..."
docker compose up -d

# 6. Ask whether to auto-discover Ollama nodes on the LAN
if [ -t 0 ]; then
  read -r -p "Scan the local network now to auto-discover Ollama nodes? [Y/n] " DISC
  DISC="${DISC:-Y}"
  if [[ "$DISC" =~ ^[YySs]$ ]]; then
    ./llmctl nodes discover --add || true
  fi
fi

echo ""
echo "[OK] Installation complete."
echo "     OpenAI API : http://localhost:$(grep -E '^LITELLM_PORT=' .env | cut -d= -f2)/v1"
echo "     Web UI     : http://localhost:$(grep -E '^LITELLM_PORT=' .env | cut -d= -f2)/ui"
echo "     Metrics    : http://localhost:$(grep -E '^LITELLM_PORT=' .env | cut -d= -f2)/metrics/"
echo "     Management : ./llmctl status"
echo "     Sync logs  : docker compose logs -f node-sync"
