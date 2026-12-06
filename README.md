# HomeLAN Suite
**Non-Invasive Unified Storage Pool, Modern File Manager, Media Streamer & Wake-on-LAN Hub**

Designed for mixed **Windows + Linux** home networks (desktops, laptops, Android, iPad) with **zero drive formatting**, **no ZFS/OMV complexity**, and **no always-on server required**.

---

## Key Features
- **Peer-to-Peer Zero-Server Design**: Run the same portable app on each Windows/Linux PC. Whichever machine is awake acts as your live web portal, auto-discovers online peers over UDP broadcast (`8091`), and syncs known device MAC addresses so you can wake sleeping desktops anytime.
- **100% Non-Invasive Storage Pool**: Reads native NTFS, ext4, exFAT, FAT32, USB drives, and mounted SMB shares directly—no formatting, no partitioning, unplug any drive anytime.
- **Modern Web File Manager**: Responsive dark UI (Desktop, iPad, Android) with grid/list views, drag-and-drop multi-file/folder uploads with live MB/s progress, fast search, copy/move (including cross-PC LAN copy), rename, delete, and batch ZIP downloads.
- **Rich Inline Previewer**: Images (gallery navigation), Videos (HTTP Byte-Range streaming for instant seeking), Audio (persistent bottom player bar), PDFs, and inline Text/Code viewer + editor.
- **All Archive Formats**: Inspect archive contents before extracting, extract & compress `.zip`, `.tar.gz`, `.tar.xz` natively + `.7z`, `.rar`, `.iso`, and password-protected archives via auto-detected 7-Zip.
- **Drive & SMB Share Mounter**: Pin any local/USB folder into your Storage Pool or mount network SMB/CIFS shares directly on Windows (`net use`) and Linux (`gio mount` / `mount -t cifs`).
- **Wake-on-LAN & PIN-Protected Power Control**: Built-in ARP LAN scanner, 1-click WOL Magic Packet broadcaster, and PIN-protected Sleep / Shutdown / Restart.
- **Hybrid Jellyfin & Tailscale Ready**: Configure your Jellyfin URL in Settings for 1-click launch, or install Jellyfin/Tailscale via the included setup scripts.

---

## Quick Start

### Windows (Desktops & Laptops)
1. Double-click **`start-windows.bat`** (auto-creates `.venv` and launches on port `8090`).
2. *(Recommended once, as Administrator)* Run the setup helper to enable Firewall, Ethernet WOL, 7-Zip, and optional Boot Auto-Start:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1 -InstallAutoStart
   ```

### Linux (Desktops & Laptops)
1. Run **`chmod +x start-linux.sh && ./start-linux.sh`**.
2. *(Recommended once)* Run the setup helper for persistent `ethtool` WOL, `p7zip-full`, firewall, and systemd auto-start:
   ```bash
   chmod +x scripts/setup-linux.sh
   sudo ./scripts/setup-linux.sh --autostart
   ```

### Routers & Mobile Setup
See **[docs/ROUTER-AND-NETWORK-GUIDE.md](docs/ROUTER-AND-NETWORK-GUIDE.md)** for exact AP Mode steps for your **Hathway GX + TP-Link Archer C64 + D-Link DIR-825** setup, BIOS WOL settings, and iPad/Android instructions.

---

## Default Settings
- **Web Portal Port:** `8095` (`http://<your-lan-ip>:8095`, auto-picks next free port if busy)
- **Peer Discovery UDP Port:** `8091`
- **Default Power Control PIN:** `1234` *(change via the ⚙ Settings button in the top-right)*
