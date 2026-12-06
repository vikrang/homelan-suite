# HomeLAN Suite — Workspace Context (Auto-Loaded by Antigravity)

## User's Home Infrastructure
- **Main Router:** Hathway GX India (primary DHCP server, `192.168.1.x`).
- **Secondary Routers:** TP-Link Archer C64 and D-Link DIR-825 (configured in Access Point / AP Mode for a single flat LAN subnet).
- **Machines:**
  - Desktop 1 (`ryz5000`, Windows, LAN IP `192.168.1.18`, MAC `9C:6B:00:14:46:3E`)
  - Desktop 2 (Windows, LAN IP `192.168.1.204`, MAC `24:4B:FE:CD:4E:B2`)
  - 2 Laptops (mixed Windows & Linux)
  - Android mobiles + iPad
- **Design Constraints:**
  - 100% non-invasive storage: NO disk formatting, NO ZFS/OMV/RAID pooling. Keep native NTFS/ext4/exFAT partitions intact.
  - Devices are NOT on 24/7; Wake-on-LAN (WOL) + peer-to-peer zero-SPOF architecture is required.
  - Calm, low-glare Light (default) & Soft Dark UI themes (no neon blues/oranges).
- **GitHub Account:** `vikrang` — 53 private repositories synced via `scripts/sync-projects-to-github.ps1`, cloneable across PCs via `scripts/clone-all-windows.ps1` and `scripts/clone-all-linux.sh`.
- **Key Ports:** Web UI `8095` (auto-fallback if busy; `8090` may be used by `hub/hub.py`), UDP Discovery `8091`, Default Security PIN `1234`.
- **Project Layout:**
  - `backend/` — FastAPI app (`main.py`, `run.py`, `config.py`, `discovery.py`, `drives.py`, `files.py`, `archives.py`, `media.py`, `power.py`, `android.py`, `cloud.py`, `readers.py`, `runner.py`, `network_scan.py`, `setup_hub.py`)
  - `frontend/` — Offline zero-CDN SPA (`index.html`, `styles.css`, `app.js`, `icon.svg`)
  - `android-app/` — Kotlin Jetpack Compose companion app (built with Gradle 8.13 + JDK 21)
  - `scripts/` — Windows/Linux/Termux setup scripts & GitHub multi-repo clone/sync scripts
  - `docs/` — `USER-MANUAL.md`, `ROUTER-AND-NETWORK-GUIDE.md`, `HOMELAN-MASTER-CHEATSHEET.txt`, `HomeLAN-Complete-Guide.docx`
