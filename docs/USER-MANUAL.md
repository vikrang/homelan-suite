# HomeLAN Suite — Complete User Manual

**Non-Invasive Home Storage Pool · Modern File Manager · Cloud Drives · Media & Comic Reader · Android Pairing · Wake-on-LAN**

---

## 1. Overview & Architecture
HomeLAN Suite turns all your Windows desktops, Linux laptops, Android phones, iPad, and Cloud Drives into one unified, fast, private home hub—with **zero disk formatting**, **no ZFS/OMV**, and **no always-on server required**.

- **Peer-to-Peer Mesh:** Install the same lightweight app on each Windows/Linux PC. Whichever PC is awake acts as your live web portal (`http://<PC-IP>:8095`) and automatically discovers all other PCs on your LAN via UDP `8091` + direct HTTP/SMB probes.
- **Zero-Format Storage:** All NTFS, FAT32, exFAT, ext4, USB, and network drives stay completely untouched and readable anywhere.
- **Works Offline on Pure LAN:** The web UI has zero external CDN dependencies and supports both a calm **Light Theme** (default) and a **Soft Dark Theme** (toggle via the Moon/Sun icon in the top-right bar).

---

## 2. Network Setup (3-Router Home LAN)
If you use a main ISP router (**Hathway GX**) plus secondary routers (**TP-Link Archer C64** and **D-Link DIR-825**):
1. **Put Archer C64 and DIR-825 in Access Point (AP) Mode** (disable DHCP on secondary routers; wire Ethernet from Hathway LAN). This puts every desktop, laptop, phone, and iPad on one flat `192.168.1.x` subnet so gigabit transfers, discovery, and Wake-on-LAN work seamlessly.
2. **Set DHCP Static IP Reservations** on the Hathway router for Desktop 1, Desktop 2, and your laptops.
3. **Allow Firewall Ports** on every Windows PC (run once in Admin PowerShell):
   ```powershell
   New-NetFirewallRule -DisplayName "HomeLAN Suite Web UI" -Direction Inbound -Protocol TCP -LocalPort 8095,8090 -Profile Any -Action Allow
   New-NetFirewallRule -DisplayName "HomeLAN Suite Discovery" -Direction Inbound -Protocol UDP -LocalPort 8091 -Profile Any -Action Allow
   ```
   *(Full step-by-step router & BIOS WOL instructions are in `docs/ROUTER-AND-NETWORK-GUIDE.md`.)*

---

## 3. Installing & Starting HomeLAN Suite

### On Windows Desktops & Laptops
- **Manual Start:** Double-click **`start-windows.bat`** (auto-creates `.venv`, picks port `8095` or next free port if busy, and opens `http://localhost:8095`).
- **Auto-Start on Sign-In (No Admin Needed):** Open **Install & Setup** tab → enter Security PIN (default `1234`) → click **Install Auto-Start on This PC**.
- **Full System Setup (Admin Boot Task + NIC WOL + Firewall + 7-Zip):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1 -InstallAutoStart
  ```

### On Linux Desktops & Laptops
- **Manual Start:** `chmod +x start-linux.sh && ./start-linux.sh`
- **Auto-Start (No Root Needed):** Click **Install Auto-Start on This PC** in **Install & Setup** (creates `systemd --user` service), or run `sudo ./scripts/setup-linux.sh --autostart` for system boot + persistent `ethtool` WOL + `p7zip-full`.

### On Guest PCs (How to See a Guest PC's Drives)
Web browsers cannot directly read a visiting guest computer's hard drives for security. To access a guest PC's drives in the File Manager:
1. Open `http://<Host-IP>:8095` on the guest PC → go to **Install & Setup** → click **Download Full HomeLAN Suite (.zip)** (or clone `vikrang/homelan-suite` via Git).
2. Extract and run `start-windows.bat` or `./start-linux.sh`. Both PCs auto-discover each other within ~7 seconds!
3. *(Alternative without installing)*: Use **Upload / Download** from the guest browser, or go to **Devices & WOL → Scan Home Network** to mount the guest PC's SMB share.

### On Android & iPad
- **Native Android APK:** Open **Install & Setup** → scan the **APK QR Code** (or tap **Install Android APK**) on your Android phone to install `HomeLAN-Android.apk` directly over Wi-Fi.
- **Installable Web App (PWA) for Android & iPad:** Scan the main QR code → on Android Chrome tap **Menu (⋮) → Install app**; on iPad Safari tap **Share → Add to Home Screen**.

---

## 4. File Manager & Explorer Navigation
- **LAN Machines Sidebar:** Switch between **This PC** and any online HomeLAN peer. If a remote PC goes offline, its stale drives automatically clear and a 1-click **Wake (WOL)** card appears.
- **Explorer Header Arrows:**
  - `←` **Back** (`Alt + Left`), `→` **Forward** (`Alt + Right`), `↑` **Parent Folder** (`Alt + Up`), `↻` **Refresh**.
  - **Breadcrumb Subfolder Dropdowns (`▾`):** Click `▾` next to any folder name in the address bar to jump directly to any sibling or child subfolder.
  - **Subfolder Quick-Jump Strip:** Click any subfolder pill (`Folder ▸`) or `↑ ..` right below the toolbar, and see live folder/file counts and total size.
- **File Operations:** Drag-and-drop files or folders to upload with live MB/s progress, multi-select for Copy / Move (including cross-PC LAN copy), Rename, Delete (in-app confirmation modal + quick `✕` button, clears Windows read-only attributes automatically), Search, and multi-item ZIP batch download.
- **All Archive Formats:** Click any `.zip`, `.7z`, `.rar`, `.tar.gz`, `.tar.xz`, or `.iso` to inspect contents before extracting (with password support), or select items and click **Zip / 7z** to compress. *(Install 7-Zip via `winget install 7zip.7zip` to unlock `.7z`/`.rar`/`.iso`.)*

---

## 5. Built-In Previewer, Media Hub & Readers
Click any file to open it inline—and click **`⛶ Fullscreen`** (`🗗 Restore`) to expand any preview to full screen:
- **Images:** Gallery view with `←` / `→` keyboard navigation.
- **Videos & Audio + Built-In UPnP / DLNA Media Server for VLC:**
  - Instant HTTP `206` Byte-Range seeking for HD/4K movies, plus a persistent bottom Audio Player bar with album art.
  - Open the **Media** tab to add media folders (such as `D:\music` and `D:\movies`)—or automatically include pinned folders—and browse by **Folders, Albums, Artists, Genres, or All Tracks** with embedded & folder album art.
  - **Play in VLC (Desktop, Android, iOS) & Smart TVs:** Open *VLC → View → Playlist → Local Network → Universal Plug'n'Play → HomeLAN Media (<PC Name>)* (ensure Windows Firewall allows `UDP 1900` & `TCP 8095`), OR paste the 1-click **VLC XSPF** / **M3U8** playlist URL into *VLC → Media → Open Network Stream*.
  - **Consolidate Media Across Drives:** Click **📦 Consolidate Drives** in the Media Hub to safely scan all local drives, filter by type/size/name, preview source → destination paths, and move or copy all music into `D:\music` and videos into `D:\movies` (auto-creating `D:\movies`, bringing along `.srt` subtitles & cover art, and registering both in the DLNA Media Server).
- **Comic Books (`.cbz`, `.cbr`, `.cb7`, `.cbt`):** Built-in Comic Reader with natural page sorting, page slider, **Fit Height / Fit Width / 2-Page** spread toggle, click left/right side or arrow keys to flip pages, and next-page preloading.
- **E-Books (`.epub`):** Clean chapter-by-chapter book reader.
- **Office & Data (`.docx`, `.xlsx`, `.pptx`, `.csv`, `.tsv`):** Zero-dependency Word document, multi-sheet Excel/CSV table, and PowerPoint slide previews.
- **Code & Text:** Inline syntax-friendly viewer & editor with **Save Changes**.

---

## 6. Cloud Drives (Google Drive, OneDrive, MEGA, Yandex, Dropbox & WebDAV)
Open the **Cloud Drives** tab (and the separate **Cloud Drives** sidebar section):
1. **1-Click Local Sync Folders:** Automatically detects local `OneDrive`, `Google Drive (D:)`, `Dropbox`, `MEGA`, and `YandexDisk` folders. *(Note: Windows reports your local `C:` SSD size for local sync folders, so HomeLAN displays `Cloud Storage` instead of a misleading `223 GB` bar.)*
2. **Direct WebDAV (Zero Installs):** Presets for **Yandex Disk**, **pCloud**, **Koofr**, and **Nextcloud / OwnCloud**.
3. **Direct Cloud Login (`rclone` — 40+ Providers):**
   - Click **Install rclone Engine** once (or use `rclone` if already installed).
   - Pick **Google Drive, OneDrive, MEGA, Yandex, Dropbox, pCloud, or Box**, enter any display name, and click **Sign In & Mount Cloud**.
   - Shows your **real cloud storage quota** (e.g., **5 TB Google Drive**, **50 GB MEGA**) directly from the cloud API.
4. **Optional OS Drive Letter Mount (`rclone mount` + WinFsp):**
   - Install WinFsp once (`winget install WinFsp.WinFsp`), then run in a **normal (non-Admin)** PowerShell window:
     ```powershell
     Start-Process rclone -ArgumentList 'mount','mega:','Y:','--links','--vfs-cache-mode','full','--vfs-cache-max-size','10G','--volname','Mega Drive' -WindowStyle Hidden
     ```
   - Click `↻` next to Storage Pool and `Mega Drive (Y:)` appears with its real cloud quota!

---

## 7. Pairing Android Phones into the File Manager
Click **`+ Android`** in the sidebar (or **Pair Android Phone** in Drives & Mounter):
- **Wi-Fi FTP (Easiest — Zero PC Drivers):** Start the FTP server in *Material Files*, *CX File Explorer*, *Solid Explorer*, or *Mi File Manager* on your Android phone, enter `ftp://IP:PORT`, and click **Test Connection & Mount Phone**.
- **Android 11+ Wireless ADB:** Enable *Settings → Developer Options → Wireless Debugging → Pair device with pairing code* and enter the pairing IP:Port + 6-digit code.
- Once paired, your phone appears directly in the **Storage Pool** sidebar for browsing, previewing photos/videos, uploading, deleting, and PC↔Phone copy/move.

---

## 8. Running Scripts & Folder Terminal (PIN-Protected)
- **Run Scripts Directly (`.py`, `start.bat`, `.cmd`, `.ps1`, `.sh`):** Click any script in local drives or Local-Sync cloud folders (`Google Drive D:`, `OneDrive`) → click **`▶ Run Script`** in the preview header.
  - Choose **Launch in Terminal Window** for `start.bat` / `start.sh` / servers, or **Run & Show Output Here** for `.py` scripts.
- **Open Terminal in Any Folder (`>_ Terminal`):** Click **`>_ Terminal`** in the File Manager toolbar to either launch a visible **PowerShell / CMD / Windows Terminal** window right in that folder on your PC, OR run commands directly inside the browser (works from iPad/Android/laptops).
- **Security PIN:** Default is **`1234`** — change it anytime via the **⚙ Settings** button in the top-right bar.

---

## 9. Wake-on-LAN (WOL), Remote Power & Network Scanner
- Open **Devices & WOL** to see all PCs with live status (`Online (HomeLAN)`, `Online (SMB)`, or `Offline / Sleeping`).
- **Scan Home Network:** Probes your entire `/24` subnet to discover Windows SMB shares, Android FTP phones, Jellyfin servers, and MAC addresses—even on machines without HomeLAN installed.
- **Wake (WOL):** Sends multi-subnet Magic Packets (UDP ports 9 & 7). Ensure Ethernet cable is plugged in, BIOS `ErP Ready = Disabled`, and Windows Fast Startup is disabled (`setup-windows.ps1` handles NIC + Fast Startup).
- **Sleep / Restart / Shutdown:** Protected by your Security PIN.

---

## 10. Syncing All Projects Across Machines via GitHub (`vikrang`)
In the **Install & Setup** tab under **GitHub Multi-Project Sync**:
- Download **`clone-all-windows.ps1`** (for Desktop 2 / Windows laptops) or **`clone-all-linux.sh`** (for Linux machines) to clone or `git pull` all 53 private GitHub repositories into one workspace folder in a single command.
- Download **`sync-projects-to-github.ps1`** to push new or updated local project folders into private GitHub repos under `vikrang`.

---

## 11. Quick Troubleshooting
- **Desktop 2 shows `Online (SMB)` instead of `Online (HomeLAN)`:** Make sure `start-windows.bat` is running on Desktop 2 and run the 2-line `New-NetFirewallRule` command (Section 2) in Admin PowerShell on Desktop 2.
- **`rclone mount` drive letter (`Y:`) isn't visible in Explorer or HomeLAN:** Do not run `rclone mount` in an Administrator PowerShell window and omit `--network-mode`—run it in a normal PowerShell window.
- **Browser shows old UI after updating:** Press **`Ctrl + F5`** (hard refresh).
- **Change Security PIN or Jellyfin URL:** Click the **⚙ Settings** gear icon in the top-right bar.
