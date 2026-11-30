#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROJECT_DIR}"

if [ -f ".venv/bin/activate" ]; then
  # shellcheck disable=SC1091
  source ".venv/bin/activate"
fi

echo "Starting Cloud-Based Automated Data Processing & Storage System on http://0.0.0.0:8000"
exec uvicorn backend.app:app --host "${APP_HOST:-0.0.0.0}" --port "${APP_PORT:-8000}"
