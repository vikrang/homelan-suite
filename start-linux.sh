#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "=================================================="
echo "  HomeLAN Suite - Non-Invasive Storage, Media & WOL"
echo "=================================================="

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/2] Creating Python virtual environment..."
  python3 -m venv .venv
  echo "[2/2] Installing lightweight dependencies..."
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
fi

if [ -d ".git" ] && command -v git >/dev/null 2>&1; then
  echo "Checking for updates from GitHub..."
  git pull --ff-only >/dev/null 2>&1 || true
fi

exec .venv/bin/python -m backend.run --no-open
