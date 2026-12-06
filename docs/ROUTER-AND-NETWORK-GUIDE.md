# Router, Flat LAN & Wake-on-LAN Setup Guide
**Tailored for: Hathway GX India Main Router + TP-Link Archer C64 + D-Link DIR-825**

---

## Why Flattening Your 3-Router Network Matters
By default, downstream routers create separate subnets (**Double NAT**), which causes:
- PCs on Archer C64 not seeing PCs on DIR-825 or Hathway GX.
- Slow/broken SMB file sharing & peer discovery.
- **Wake-on-LAN (WOL) failing** because Layer 2 Magic Packets cannot cross router boundaries.

Converting both secondary routers to **Access Point (AP) Mode** puts your entire house on **one single gigabit LAN subnet** (e.g., `192.168.1.x`) with zero extra hardware cost.

---

## Step 1: Main Router — Hathway GX India
1. Log into the Hathway GX router admin page (usually `http://192.168.1.1` or `http://192.168.0.1`).
2. Keep **DHCP Server = Enabled** on this router ONLY.
3. Note its LAN IP (e.g., `192.168.1.1`) and DHCP range (e.g., `192.168.1.100 – 192.168.1.254`).
4. Go to **DHCP Reservation / Static IP Binding** and reserve fixed IPs for your desktops (and laptops) using their MAC addresses, e.g.:
   - `Desktop-1` → `192.168.1.10`
   - `Desktop-2` → `192.168.1.11`
   - `Laptop-1`  → `192.168.1.12`
   - `Laptop-2`  → `192.168.1.13`

---

## Step 2: Secondary Router 1 — TP-Link Archer C64 (AP Mode)
The Archer C64 has a built-in **Access Point Mode**:
1. Connect an Ethernet cable from a **LAN port** on the Hathway GX router to the **WAN/Internet port** (or any LAN port) on the Archer C64.
2. Log into the Archer C64 (`http://tplinkwifi.net` or Tether app).
3. Go to **Advanced → System → Operation Mode** (or **Advanced → Operation Mode**).
4. Select **Access Point** and click **Save** (the router will reboot).
5. Your Archer C64 now extends the exact same Hathway LAN subnet! Plug wired desktops into its gigabit LAN ports for full ~110 MB/s transfers.

---

## Step 3: Secondary Router 2 — D-Link DIR-825 (AP Mode)
Depending on your DIR-825 hardware revision, use **one** of these two methods:

### Method A (Built-in AP Mode, if available in firmware)
1. Log into `http://192.168.0.1` or `http://dlinkrouter.local`.
2. Go to **Settings / Setup → Network Mode / Operation Mode** → select **Access Point Mode** → Save & Reboot.
3. Wire an Ethernet cable from the Hathway GX LAN port to the DIR-825.

### Method B (Universal Manual AP Mode — works on ALL DIR-825 revisions)
1. Connect a PC temporarily to the DIR-825 and open its admin page.
2. Go to **Network / LAN Settings**:
   - Change its **LAN IP** to an unused IP inside the Hathway subnet, e.g., `192.168.1.3` (if Hathway is `192.168.1.1`).
   - Set **DHCP Server = Disabled**.
   - Click **Save & Reboot**.
3. **CRITICAL WIRING**: Plug the Ethernet cable coming from the Hathway GX router into a **LAN port (1–4)** on the DIR-825 — **leave the WAN/Internet port empty!**

---

## Step 4: Enable Wake-on-LAN (WOL) on Your 2 Desktops
1. **Use Wired Ethernet** from each desktop to the nearest router (Hathway GX, Archer C64, or DIR-825).
2. **BIOS / UEFI Settings** (press `Del` or `F2` at boot):
   - Enable **Wake on LAN / Power On By PCI-E / Resume by PCI-E Device**.
   - **Disable `ErP Ready` / `Deep Sleep` / `EuP`** (if ErP is enabled, the motherboard cuts power to the Ethernet port when off and WOL won't work!).
3. **OS Configuration**:
   - On Windows: Run `powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1 -InstallAutoStart` as Administrator (enables NIC Magic Packet, disables Windows Fast Startup, opens firewall, and auto-starts HomeLAN at boot!).
   - On Linux: Run `sudo ./scripts/setup-linux.sh --autostart`.

---

## Step 5: Waking PCs & Accessing Files from Android & iPad
### When at least ONE PC is powered on:
- Open `http://<PC-IP>:8095` in Safari (iPad) or Chrome (Android).
- Tap **Share → Add to Home Screen** so HomeLAN Suite behaves like a native app!
- Go to **Devices & WOL** and tap **⚡ Wake (WOL)** on any sleeping desktop — it wakes in ~15–25s and its drives appear automatically in the sidebar.

### When ALL PCs are powered off:
- Install a lightweight free WOL app on your phone/iPad:
  - **Android:** *Wake On Lan* by Mike Webb (open-source, ad-free)
  - **iPad / iOS:** *Mocha WOL* or *Wake Me Up*
- Add Desktop-1 and Desktop-2's MAC addresses (visible in HomeLAN's **Devices & WOL** tab).
- Tap to wake Desktop-1 on home Wi-Fi → 20 seconds later open your HomeLAN Home Screen icon!

### Optional Native SMB Mounting (Full Speed in Native Apps)
- **iPad Files App:** Tap `•••` → **Connect to Server** → enter `smb://192.168.1.10`
- **Android:** Use *CX File Explorer* or *Solid Explorer* → Network → SMB → `192.168.1.10`
- **Windows Explorer:** Type `\\192.168.1.10` in the address bar.
