#!/usr/bin/env bash
# Provisioning script for Ubuntu (VirtualBox VM) - Topic 27 Cloud Data Processor
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "[1/5] Updating Ubuntu APT packages..."
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip curl

echo "[2/5] Creating Python virtual environment in ${PROJECT_DIR}/.venv..."
python3 -m venv "${PROJECT_DIR}/.venv"
# shellcheck disable=SC1091
source "${PROJECT_DIR}/.venv/bin/activate"

echo "[3/5] Installing Python dependencies..."
pip install --upgrade pip
pip install -r "${PROJECT_DIR}/requirements.txt"

echo "[4/5] Initializing .env configuration if missing..."
if [ ! -f "${PROJECT_DIR}/.env" ]; then
  cp "${PROJECT_DIR}/.env.example" "${PROJECT_DIR}/.env"
  echo "Created ${PROJECT_DIR}/.env from .env.example (edit it to add AWS S3 credentials)."
fi

echo "[5/5] Running quick verification test..."
pytest "${PROJECT_DIR}/tests" -q

echo ""
echo "Ubuntu setup complete! Start the server with:"
echo "  bash ${PROJECT_DIR}/ubuntu/run_server.sh"
