#!/usr/bin/env bash
# Non-invasive Linux setup helper for HomeLAN Suite (Ubuntu/Debian/Fedora/Arch)
# Configures Wake-on-LAN (ethtool + persistent systemd), Firewall, 7-Zip, cifs-utils,
# optional systemd auto-start, and optional Jellyfin / Tailscale.
#
# Usage:
#   chmod +x scripts/setup-linux.sh
#   sudo ./scripts/setup-linux.sh [--autostart] [--jellyfin] [--tailscale]

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${HOMELAN_PORT:-8095}"
INSTALL_AUTOSTART=false
INSTALL_JELLYFIN=false
INSTALL_TAILSCALE=false

for arg in "$@"; do
  case "$arg" in
    --autostart) INSTALL_AUTOSTART=true ;;
    --jellyfin)  INSTALL_JELLYFIN=true ;;
    --tailscale) INSTALL_TAILSCALE=true ;;
  esac
done

echo "==============================================="
echo "  HomeLAN Suite - Linux Setup Helper"
echo "==============================================="

if [ -d "${PROJECT_ROOT}/.git" ] && command -v git >/dev/null 2>&1; then
  echo "[0/5] Checking GitHub for latest HomeLAN Suite files..."
  RUN_USER="${SUDO_USER:-$USER}"
  sudo -u "${RUN_USER}" git -C "${PROJECT_ROOT}" pull --ff-only >/dev/null 2>&1 || true
fi

# 1. Install helper packages (7z, ethtool, cifs-utils)
echo "[1/5] Installing ethtool, 7-Zip, and SMB/CIFS mounter utilities..."
if command -v apt-get >/dev/null 2>&1; then
  apt-get update -qq
  apt-get install -y ethtool p7zip-full cifs-utils python3-venv
elif command -v dnf >/dev/null 2>&1; then
  dnf install -y ethtool p7zip p7zip-plugins cifs-utils python3
elif command -v pacman >/dev/null 2>&1; then
  pacman -Sy --noconfirm ethtool p7zip cifs-utils python
else
  echo "  Unsupported package manager; please install ethtool, 7z, and cifs-utils manually."
fi

# 2. Enable persistent Wake-on-LAN on active wired Ethernet interface
echo "[2/5] Configuring persistent Wake-on-LAN on wired Ethernet..."
ETH_IFACE=$(ip -o link show | awk -F': ' '{print $2}' | grep -E '^(en|eth)' | head -n 1 || true)
if [ -n "${ETH_IFACE}" ]; then
  ethtool -s "${ETH_IFACE}" wol g || true
  cat >/etc/systemd/system/homelan-wol.service <<EOF
[Unit]
Description=Enable Wake-on-LAN on ${ETH_IFACE}
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/sbin/ethtool -s ${ETH_IFACE} wol g

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now homelan-wol.service || true
  echo "  OK: WOL enabled persistently on ${ETH_IFACE}."
else
  echo "  Note: No wired Ethernet interface (en*/eth*) detected. WOL requires wired Ethernet."
fi

# 3. Firewall rules
echo "[3/5] Opening firewall ports (TCP ${PORT} + UDP 8091, 1900 DLNA)..."
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow "${PORT}/tcp" comment "HomeLAN Suite Web UI"
  ufw allow 8091/udp comment "HomeLAN Suite Discovery"
  ufw allow 1900/udp comment "HomeLAN Suite DLNA SSDP"
elif command -v firewall-cmd >/dev/null 2>&1 && systemctl is-active --quiet firewalld; then
  firewall-cmd --permanent --add-port="${PORT}/tcp"
  firewall-cmd --permanent --add-port=8091/udp
  firewall-cmd --permanent --add-port=1900/udp
  firewall-cmd --reload
else
  echo "  No active ufw/firewalld detected."
fi

# 4. Optional systemd auto-start service
if [ "${INSTALL_AUTOSTART}" = true ]; then
  echo "[4/5] Installing systemd service for automatic startup on WOL boot..."
  RUN_USER="${SUDO_USER:-$USER}"
  sudo -u "${RUN_USER}" bash -c "cd '${PROJECT_ROOT}' && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt"
  cat >/etc/systemd/system/homelan.service <<EOF
[Unit]
Description=HomeLAN Suite (Storage Pool, Media & WOL)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${PROJECT_ROOT}
ExecStart=${PROJECT_ROOT}/.venv/bin/python -m backend.run --no-open
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now homelan.service
  echo "  OK: homelan.service enabled and running!"
else
  echo "[4/5] Tip: Re-run with --autostart to run HomeLAN automatically on boot."
fi

# 5. Optional Jellyfin / Tailscale
echo "[5/5] Optional add-ons..."
if [ "${INSTALL_JELLYFIN}" = true ]; then
  echo "  Installing Jellyfin..."
  curl -fsSL https://repo.jellyfin.org/install-debuntu.sh | bash || echo "  See https://jellyfin.org/downloads/server for your distro."
fi
if [ "${INSTALL_TAILSCALE}" = true ]; then
  echo "  Installing Tailscale..."
  curl -fsSL https://tailscale.com/install.sh | sh
fi

echo ""
echo "Done! Launch manually anytime via: ./start-linux.sh"
