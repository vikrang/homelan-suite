#!/usr/bin/env bash
# =====================================================================
# HomeLAN Suite — 1-Click Linux Boot Auto-Start Installer (systemd)
# Starts HomeLAN Suite + any custom .py scripts in scripts/autostart_py/
# automatically at boot (even before desktop login).
# =====================================================================
set -e

if [ "$EUID" -ne 0 ]; then
  echo "Please run with sudo: sudo ./scripts/install-autostart-linux.sh"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
RUN_USER="${SUDO_USER:-$(whoami)}"
PY_BIN="$PROJECT_ROOT/.venv/bin/python"

echo "=== HomeLAN Suite Linux Boot Auto-Start Installer ==="
echo "Project: $PROJECT_ROOT  (User: $RUN_USER)"

if [ -d "$PROJECT_ROOT/.git" ] && command -v git >/dev/null 2>&1; then
  echo "[0/4] Checking GitHub for latest HomeLAN Suite files..."
  sudo -u "$RUN_USER" git -C "$PROJECT_ROOT" pull --ff-only >/dev/null 2>&1 || true
fi

if [ ! -x "$PY_BIN" ]; then
  echo "[1/4] Creating .venv and installing dependencies..."
  sudo -u "$RUN_USER" python3 -m venv "$PROJECT_ROOT/.venv"
  sudo -u "$RUN_USER" "$PY_BIN" -m pip install --upgrade pip
  sudo -u "$RUN_USER" "$PY_BIN" -m pip install -r "$PROJECT_ROOT/requirements.txt"
else
  echo "[1/4] Found .venv — verifying latest dependencies..."
  sudo -u "$RUN_USER" "$PY_BIN" -m pip install -q -r "$PROJECT_ROOT/requirements.txt" || true
fi

echo "[2/4] Opening firewall ports 8095/tcp, 8091/udp & 1900/udp DLNA (if firewall active)..."
if command -v ufw >/dev/null 2>&1; then
  ufw allow 8095/tcp >/dev/null 2>&1 || true
  ufw allow 8091/udp >/dev/null 2>&1 || true
  ufw allow 1900/udp >/dev/null 2>&1 || true
elif command -v firewall-cmd >/dev/null 2>&1; then
  firewall-cmd --permanent --add-port=8095/tcp >/dev/null 2>&1 || true
  firewall-cmd --permanent --add-port=8091/udp >/dev/null 2>&1 || true
  firewall-cmd --permanent --add-port=1900/udp >/dev/null 2>&1 || true
  firewall-cmd --reload >/dev/null 2>&1 || true
fi

echo "[3/4] Writing /etc/systemd/system/homelan-suite.service..."
cat > /etc/systemd/system/homelan-suite.service <<EOF
[Unit]
Description=HomeLAN Suite & Custom Python Boot Supervisor
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$PROJECT_ROOT
Environment=HOMELAN_NO_OPEN=1
Environment=PYTHONUNBUFFERED=1
ExecStart=$PY_BIN -m backend.boot_supervisor
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

echo "[4/4] Enabling & starting homelan-suite.service..."
systemctl daemon-reload
systemctl enable homelan-suite.service
systemctl restart homelan-suite.service

sleep 2
systemctl --no-pager status homelan-suite.service | head -n 12
echo ""
echo "Done! Drop any custom .py scripts into $PROJECT_ROOT/scripts/autostart_py/"
echo "or list paths in $PROJECT_ROOT/scripts/autostart_scripts.txt."
