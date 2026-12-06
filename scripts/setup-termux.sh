#!/data/data/com.termux/files/usr/bin/bash
# =====================================================================
# HomeLAN Suite — Optional Termux Python Companion Setup (Android)
# Run inside Termux to host a lightweight always-on Python WOL & File
# node right on your Android phone/tablet alongside the native app.
# =====================================================================
set -e

echo "=== HomeLAN Suite Termux Setup ==="
pkg update -y
pkg install -y python git openssh

if [ ! -d "$HOME/storage" ]; then
  echo "Requesting Android shared storage access..."
  termux-setup-storage || true
fi

python -m pip install --upgrade pip
pip install fastapi "uvicorn[standard]" psutil python-multipart aiofiles httpx segno

echo ""
echo "Ready! To start HomeLAN Suite inside Termux:"
echo "  cd <homelan-suite-folder>"
echo "  python -m backend.run"
echo ""
echo "Tip: Run 'termux-wake-lock' to keep the phone awake as a 24/7 WOL relay."
