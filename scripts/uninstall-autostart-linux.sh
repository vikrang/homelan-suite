#!/usr/bin/env bash
set -e
if [ "$EUID" -ne 0 ]; then
  echo "Please run with sudo: sudo ./scripts/uninstall-autostart-linux.sh"
  exit 1
fi

systemctl stop homelan-suite.service 2>/dev/null || true
systemctl disable homelan-suite.service 2>/dev/null || true
rm -f /etc/systemd/system/homelan-suite.service
systemctl daemon-reload
echo "Removed homelan-suite.service."
