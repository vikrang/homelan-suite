from __future__ import annotations

import json
import os
import platform
import socket
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
STATE_FILE = DATA_DIR / "state.json"

_lock = threading.RLock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_primary_network_info() -> dict[str, Any]:
    """Detect primary LAN IPv4, MAC address, and subnet broadcast address."""
    primary_ip = "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            primary_ip = s.getsockname()[0]
    except OSError:
        try:
            primary_ip = socket.gethostbyname(socket.gethostname())
        except OSError:
            primary_ip = "127.0.0.1"

    mac_addr = ""
    broadcast_addr = "255.255.255.255"
    iface_name = ""

    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()

    af_link = getattr(psutil, "AF_LINK", -1)
    for name, addr_list in addrs.items():
        if name in stats and not stats[name].isup:
            continue
        ipv4 = None
        mac = None
        bcast = None
        for a in addr_list:
            if a.family == socket.AF_INET and not a.address.startswith("127."):
                if ipv4 is None or a.address == primary_ip:
                    ipv4 = a.address
                    bcast = a.broadcast
            elif a.family == af_link and a.address:
                cleaned = a.address.replace("-", ":").upper()
                if cleaned != "00:00:00:00:00:00" and len(cleaned) == 17:
                    mac = cleaned
        if ipv4 == primary_ip and mac:
            mac_addr = mac
            iface_name = name
            if bcast:
                broadcast_addr = bcast
            break

    # Fallback if primary_ip wasn't matched directly
    if not mac_addr:
        node_mac = uuid.getnode()
        mac_addr = ":".join(f"{(node_mac >> ele) & 0xFF:02X}" for ele in range(40, -1, -8))

    return {
        "ip": primary_ip,
        "mac": mac_addr,
        "broadcast": broadcast_addr,
        "interface": iface_name,
    }


def get_all_broadcast_addresses() -> list[str]:
    """Return all active IPv4 subnet broadcast addresses plus global 255.255.255.255."""
    bcasts: set[str] = {"255.255.255.255"}
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    for name, addr_list in addrs.items():
        if name in stats and not stats[name].isup:
            continue
        for a in addr_list:
            if a.family == socket.AF_INET and not a.address.startswith("127."):
                if a.broadcast:
                    bcasts.add(a.broadcast)
                elif a.netmask:
                    try:
                        ip_parts = [int(p) for p in a.address.split(".")]
                        mask_parts = [int(p) for p in a.netmask.split(".")]
                        calc = ".".join(str(ip_parts[i] | (255 ^ mask_parts[i])) for i in range(4))
                        bcasts.add(calc)
                    except ValueError:
                        pass
    return sorted(bcasts)


def get_all_active_ipv4_interfaces() -> list[dict[str, str]]:
    """Return active non-loopback, non-link-local IPv4 interface addresses and netmasks."""
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    for name, addr_list in addrs.items():
        if name in stats and not stats[name].isup:
            continue
        for a in addr_list:
            if a.family == socket.AF_INET:
                ip = a.address
                if not ip or ip.startswith("127.") or ip.startswith("169.254.") or ip in seen:
                    continue
                seen.add(ip)
                results.append({
                    "interface": name,
                    "ip": ip,
                    "netmask": a.netmask or "255.255.255.0",
                })
    return results


def _default_media_server(node_name: str = "") -> dict[str, Any]:
    return {
        "enabled": True,
        "friendly_name": "",
        "udn": str(uuid.uuid4()),
        "include_pinned_shares": True,
        "libraries": [],  # [{"id": "mlib_...", "name": "Music", "path": "D:\\music", "media_type": "all|audio|video|image", "added_at": "..."}]
    }


def _default_state() -> dict[str, Any]:
    net = get_primary_network_info()
    node_name = socket.gethostname()
    return {
        "node_id": str(uuid.uuid4())[:12],
        "node_name": node_name,
        "os": platform.system(),
        "os_version": platform.release(),
        "port": int(os.environ.get("HOMELAN_PORT", "8095")),
        "discovery_port": int(os.environ.get("HOMELAN_DISCOVERY_PORT", "8091")),
        "power_pin": os.environ.get("HOMELAN_PIN", "1234"),
        "jellyfin_url": "",
        "allow_hidden_files": False,
        "mac": net["mac"],
        "ip": net["ip"],
        "pinned_shares": [],  # [{"id": "...", "name": "...", "path": "..."}]
        "media_server": _default_media_server(node_name),
        "android_devices": [],  # [{"id": "android_...", "name": "...", "mode": "ftp|adb", ...}]
        "cloud_drives": [],  # [{"id": "cloud_...", "name": "...", "provider": "gdrive|onedrive|mega|yandex|dropbox|webdav|...", "mode": "local|webdav|rclone", ...}]
        "known_devices": [],  # [{"id": "...", "name": "...", "ip": "...", "mac": "...", "port": 8095, "os": "...", "is_homelan": true, "last_seen": "..."}]
        "project_roots": [],  # ["/home/user/projects", "C:\\Projects"]
        "projects": [],  # [{"id": "proj_...", "name": "...", "path": "...", "command": "...", "port": 8000, ...}]
        "cast_renderers": [],  # Manual UPnP/DLNA TV renderer URLs [{"id": "...", "name": "...", "location": "http://..."}]
    }


class StateManager:
    def __init__(self, path: Path = STATE_FILE):
        self.path = path
        self.state: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        with _lock:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            defaults = _default_state()
            if self.path.exists():
                try:
                    loaded = json.loads(self.path.read_text(encoding="utf-8"))
                    defaults.update(loaded)
                except (json.JSONDecodeError, OSError):
                    pass

            # Refresh dynamic host network properties on boot
            net = get_primary_network_info()
            defaults["ip"] = net["ip"]
            if net["mac"]:
                defaults["mac"] = net["mac"]
            defaults["os"] = platform.system()
            defaults["os_version"] = platform.release()
            if not defaults.get("node_name"):
                defaults["node_name"] = socket.gethostname()
            if not defaults.get("node_id"):
                defaults["node_id"] = str(uuid.uuid4())[:12]

            # Normalize media_server section for existing state.json upgrades
            ms_defaults = _default_media_server(defaults["node_name"])
            ms_loaded = defaults.get("media_server")
            if isinstance(ms_loaded, dict):
                ms_defaults.update(ms_loaded)
            if not ms_defaults.get("udn"):
                ms_defaults["udn"] = str(uuid.uuid4())
            if not isinstance(ms_defaults.get("libraries"), list):
                ms_defaults["libraries"] = []
            defaults["media_server"] = ms_defaults

            if not isinstance(defaults.get("project_roots"), list):
                defaults["project_roots"] = []
            if not isinstance(defaults.get("projects"), list):
                defaults["projects"] = []
            if not isinstance(defaults.get("cast_renderers"), list):
                defaults["cast_renderers"] = []

            self.state = defaults
            self.save()

    def save(self) -> None:
        with _lock:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
            tmp.replace(self.path)

    def get(self, key: str, default: Any = None) -> Any:
        with _lock:
            return self.state.get(key, default)

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        allowed = {"node_name", "power_pin", "jellyfin_url", "allow_hidden_files"}
        with _lock:
            for k, v in updates.items():
                if k in allowed and v is not None:
                    self.state[k] = v
            self.save()
            return self.public_settings()

    def public_settings(self) -> dict[str, Any]:
        with _lock:
            return {
                "node_id": self.state["node_id"],
                "node_name": self.state["node_name"],
                "os": self.state["os"],
                "os_version": self.state["os_version"],
                "ip": self.state["ip"],
                "mac": self.state["mac"],
                "port": self.state["port"],
                "discovery_port": self.state["discovery_port"],
                "jellyfin_url": self.state.get("jellyfin_url", ""),
                "allow_hidden_files": bool(self.state.get("allow_hidden_files", False)),
                "has_custom_pin": self.state.get("power_pin", "1234") != "1234",
            }

    def verify_pin(self, pin: str) -> bool:
        with _lock:
            return str(pin).strip() == str(self.state.get("power_pin", "1234")).strip()

    # --- Pinned Shares ---
    def list_pinned_shares(self) -> list[dict[str, Any]]:
        with _lock:
            return list(self.state.get("pinned_shares", []))

    def add_pinned_share(self, name: str, path: str) -> dict[str, Any]:
        resolved = str(Path(path).expanduser().resolve())
        if not os.path.isdir(resolved):
            raise ValueError(f"Directory does not exist: {resolved}")
        with _lock:
            shares = self.state.setdefault("pinned_shares", [])
            for existing in shares:
                if os.path.normcase(existing["path"]) == os.path.normcase(resolved):
                    existing["name"] = name.strip() or existing["name"]
                    self.save()
                    return existing
            item = {
                "id": f"pin_{uuid.uuid4().hex[:8]}",
                "name": name.strip() or Path(resolved).name or resolved,
                "path": resolved,
                "added_at": _utc_now(),
            }
            shares.append(item)
            self.save()
            return item

    def remove_pinned_share(self, share_id: str) -> bool:
        with _lock:
            shares = self.state.get("pinned_shares", [])
            before = len(shares)
            self.state["pinned_shares"] = [s for s in shares if s["id"] != share_id]
            if len(self.state["pinned_shares"]) != before:
                self.save()
                return True
            return False

    # --- Media Server (UPnP / DLNA + Playlists) ---
    def get_media_server_config(self) -> dict[str, Any]:
        with _lock:
            ms = self.state.setdefault("media_server", _default_media_server(self.state.get("node_name", "")))
            if not ms.get("udn"):
                ms["udn"] = str(uuid.uuid4())
                self.save()
            friendly = (ms.get("friendly_name") or "").strip() or f"HomeLAN Media ({self.state.get('node_name', 'PC')})"
            return {
                "enabled": bool(ms.get("enabled", True)),
                "friendly_name": (ms.get("friendly_name") or "").strip(),
                "effective_friendly_name": friendly,
                "udn": ms["udn"],
                "include_pinned_shares": bool(ms.get("include_pinned_shares", True)),
                "libraries": [dict(lib) for lib in ms.get("libraries", [])],
            }

    def update_media_server_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        with _lock:
            ms = self.state.setdefault("media_server", _default_media_server(self.state.get("node_name", "")))
            if "enabled" in updates and updates["enabled"] is not None:
                ms["enabled"] = bool(updates["enabled"])
            if "friendly_name" in updates and updates["friendly_name"] is not None:
                ms["friendly_name"] = str(updates["friendly_name"]).strip()
            if "include_pinned_shares" in updates and updates["include_pinned_shares"] is not None:
                ms["include_pinned_shares"] = bool(updates["include_pinned_shares"])
            self.save()
            return self.get_media_server_config()

    def list_media_libraries(self) -> list[dict[str, Any]]:
        with _lock:
            ms = self.state.setdefault("media_server", _default_media_server(self.state.get("node_name", "")))
            return [dict(lib) for lib in ms.get("libraries", [])]

    def add_media_library(self, name: str, path: str, media_type: str = "all") -> dict[str, Any]:
        resolved = str(Path(path).expanduser().resolve())
        if not os.path.isdir(resolved):
            raise ValueError(f"Directory does not exist: {resolved}")
        mtype = (media_type or "all").strip().lower()
        if mtype not in ("all", "audio", "video", "image"):
            mtype = "all"
        with _lock:
            ms = self.state.setdefault("media_server", _default_media_server(self.state.get("node_name", "")))
            libs = ms.setdefault("libraries", [])
            for existing in libs:
                if os.path.normcase(existing.get("path", "")) == os.path.normcase(resolved):
                    existing["name"] = name.strip() or existing["name"]
                    existing["media_type"] = mtype
                    self.save()
                    return dict(existing)
            item = {
                "id": f"mlib_{uuid.uuid4().hex[:8]}",
                "name": name.strip() or Path(resolved).name or resolved,
                "path": resolved,
                "media_type": mtype,
                "added_at": _utc_now(),
            }
            libs.append(item)
            self.save()
            return dict(item)

    def remove_media_library(self, lib_id: str) -> bool:
        with _lock:
            ms = self.state.setdefault("media_server", _default_media_server(self.state.get("node_name", "")))
            libs = ms.get("libraries", [])
            before = len(libs)
            ms["libraries"] = [lib for lib in libs if lib.get("id") != lib_id]
            if len(ms["libraries"]) != before:
                self.save()
                return True
            return False

    def get_effective_media_libraries(self) -> list[dict[str, Any]]:
        """
        Return all active media server library folders: explicit Media Server libraries
        plus (when include_pinned_shares is enabled) any pinned folders not already added.
        """
        with _lock:
            cfg = self.get_media_server_config()
            result: list[dict[str, Any]] = []
            seen: set[str] = set()
            for lib in cfg["libraries"]:
                p = lib.get("path", "")
                if not p or not os.path.isdir(p):
                    continue
                norm = os.path.normcase(os.path.abspath(p))
                if norm in seen:
                    continue
                seen.add(norm)
                result.append({
                    **lib,
                    "media_type": lib.get("media_type", "all"),
                    "source": "library",
                })
            if cfg["include_pinned_shares"]:
                for pin in self.state.get("pinned_shares", []):
                    p = pin.get("path", "")
                    if not p or not os.path.isdir(p):
                        continue
                    norm = os.path.normcase(os.path.abspath(p))
                    if norm in seen:
                        continue
                    seen.add(norm)
                    result.append({
                        "id": pin["id"],
                        "name": pin.get("name") or Path(p).name or p,
                        "path": p,
                        "media_type": "all",
                        "added_at": pin.get("added_at", ""),
                        "source": "pinned",
                    })
            return result

    # --- Paired Android Devices (FTP / ADB) ---
    def list_android_devices(self) -> list[dict[str, Any]]:
        with _lock:
            return [dict(a) for a in self.state.get("android_devices", [])]

    def get_android_device(self, root_id: str) -> dict[str, Any] | None:
        with _lock:
            for a in self.state.get("android_devices", []):
                if a.get("id") == root_id:
                    return dict(a)
        return None

    def upsert_android_device(self, device: dict[str, Any]) -> dict[str, Any]:
        with _lock:
            items = self.state.setdefault("android_devices", [])
            mode = device.get("mode", "ftp")
            host = (device.get("host") or "").strip()
            port = int(device.get("port") or (2121 if mode == "ftp" else 5555))
            serial = (device.get("serial") or "").strip()

            existing = None
            for it in items:
                if device.get("id") and it.get("id") == device["id"]:
                    existing = it
                    break
                if mode == "ftp" and it.get("mode") == "ftp" and it.get("host") == host and int(it.get("port", 2121)) == port:
                    existing = it
                    break
                if mode == "adb" and it.get("mode") == "adb" and serial and it.get("serial") == serial:
                    existing = it
                    break

            if existing is None:
                rec = {
                    "id": f"android_{uuid.uuid4().hex[:8]}",
                    "name": (device.get("name") or f"Android ({host or serial})").strip(),
                    "mode": mode,
                    "host": host,
                    "port": port,
                    "username": device.get("username", ""),
                    "password": device.get("password", ""),
                    "serial": serial,
                    "root_path": device.get("root_path") or ("/sdcard" if mode == "adb" else "/"),
                    "added_at": _utc_now(),
                }
                items.append(rec)
                self.save()
                return dict(rec)

            for k in ("name", "host", "port", "username", "password", "serial", "root_path"):
                if k in device and device[k] is not None:
                    existing[k] = device[k]
            self.save()
            return dict(existing)

    def remove_android_device(self, device_id: str) -> bool:
        with _lock:
            items = self.state.get("android_devices", [])
            before = len(items)
            self.state["android_devices"] = [a for a in items if a.get("id") != device_id]
            if len(self.state["android_devices"]) != before:
                self.save()
                return True
            return False

    # --- Cloud Drives (Local Cloud Sync, WebDAV, rclone) ---
    def list_cloud_drives(self) -> list[dict[str, Any]]:
        with _lock:
            return [dict(c) for c in self.state.get("cloud_drives", [])]

    def get_cloud_drive(self, root_id: str) -> dict[str, Any] | None:
        with _lock:
            for c in self.state.get("cloud_drives", []):
                if c.get("id") == root_id:
                    return dict(c)
        return None

    def upsert_cloud_drive(self, drive: dict[str, Any]) -> dict[str, Any]:
        with _lock:
            items = self.state.setdefault("cloud_drives", [])
            mode = drive.get("mode", "local")
            provider = (drive.get("provider") or "cloud").lower()
            target_key = (drive.get("path") or drive.get("url") or drive.get("remote") or "").strip()

            existing = None
            for it in items:
                if drive.get("id") and it.get("id") == drive["id"]:
                    existing = it
                    break
                it_key = (it.get("path") or it.get("url") or it.get("remote") or "").strip()
                if it.get("mode") == mode and target_key and os.path.normcase(it_key) == os.path.normcase(target_key):
                    existing = it
                    break

            if existing is None:
                rec = {
                    "id": f"cloud_{uuid.uuid4().hex[:8]}",
                    "name": (drive.get("name") or provider.title()).strip(),
                    "provider": provider,
                    "mode": mode,  # local | webdav | rclone
                    "path": drive.get("path", ""),
                    "url": drive.get("url", ""),
                    "remote": drive.get("remote", ""),
                    "username": drive.get("username", ""),
                    "password": drive.get("password", ""),
                    "root_path": drive.get("root_path", "/"),
                    "added_at": _utc_now(),
                }
                items.append(rec)
                self.save()
                return dict(rec)

            for k in ("name", "provider", "path", "url", "remote", "username", "password", "root_path"):
                if k in drive and drive[k] is not None:
                    existing[k] = drive[k]
            self.save()
            return dict(existing)

    def remove_cloud_drive(self, cloud_id: str) -> bool:
        with _lock:
            items = self.state.get("cloud_drives", [])
            before = len(items)
            self.state["cloud_drives"] = [c for c in items if c.get("id") != cloud_id]
            if len(self.state["cloud_drives"]) != before:
                self.save()
                return True
            return False

    # --- Known Devices (Peers + Manual WOL targets) ---
    def list_known_devices(self) -> list[dict[str, Any]]:
        with _lock:
            return [dict(d) for d in self.state.get("known_devices", [])]

    def upsert_known_device(self, device: dict[str, Any]) -> dict[str, Any]:
        mac = (device.get("mac") or "").replace("-", ":").upper().strip()
        dev_id = device.get("id") or (mac.replace(":", "").lower() if mac else f"dev_{uuid.uuid4().hex[:8]}")

        with _lock:
            # Never store ourselves as a remote peer
            if dev_id == self.state.get("node_id") or (mac and mac == self.state.get("mac")):
                return {}

            devices = self.state.setdefault("known_devices", [])
            target = None
            for d in devices:
                if d.get("id") == dev_id or (mac and d.get("mac", "").upper() == mac):
                    target = d
                    break

            if target is None:
                target = {
                    "id": dev_id,
                    "name": device.get("name") or device.get("ip") or "Unknown Device",
                    "ip": device.get("ip", ""),
                    "mac": mac,
                    "port": int(device.get("port") or 8090),
                    "os": device.get("os", "Unknown"),
                    "is_homelan": bool(device.get("is_homelan", False)),
                    "last_seen": device.get("last_seen") or _utc_now(),
                    "notes": device.get("notes", ""),
                }
                devices.append(target)
            else:
                if device.get("name"):
                    target["name"] = device["name"]
                if device.get("ip"):
                    target["ip"] = device["ip"]
                if mac:
                    target["mac"] = mac
                if device.get("port"):
                    target["port"] = int(device["port"])
                if device.get("os") and device["os"] != "Unknown":
                    target["os"] = device["os"]
                if "is_homelan" in device:
                    target["is_homelan"] = bool(device["is_homelan"]) or bool(target.get("is_homelan"))
                if device.get("last_seen"):
                    target["last_seen"] = device["last_seen"]
                if "notes" in device and device["notes"] is not None:
                    target["notes"] = device["notes"]

            self.save()
            return dict(target)

    def remove_known_device(self, device_id: str) -> bool:
        with _lock:
            devices = self.state.get("known_devices", [])
            before = len(devices)
            self.state["known_devices"] = [d for d in devices if d["id"] != device_id]
            if len(self.state["known_devices"]) != before:
                self.save()
                return True
            return False

    # --- Projects Hub (Roots & Custom Project Configs) ---
    def list_project_roots(self) -> list[str]:
        with _lock:
            return list(self.state.get("project_roots", []))

    def add_project_root(self, path: str) -> str:
        resolved = str(Path(path).expanduser().resolve())
        norm = os.path.normcase(resolved)
        with _lock:
            roots = self.state.setdefault("project_roots", [])
            for existing in roots:
                if os.path.normcase(existing) == norm:
                    return existing
            roots.append(resolved)
            self.save()
            return resolved

    def remove_project_root(self, path: str) -> bool:
        norm = os.path.normcase(str(Path(path).expanduser().resolve())) if path else ""
        raw_norm = os.path.normcase(path.strip()) if path else ""
        with _lock:
            roots = self.state.get("project_roots", [])
            before = len(roots)
            self.state["project_roots"] = [
                r for r in roots if os.path.normcase(r) not in (norm, raw_norm)
            ]
            if len(self.state["project_roots"]) != before:
                self.save()
                return True
            return False

    def list_saved_projects(self) -> list[dict[str, Any]]:
        with _lock:
            return [dict(p) for p in self.state.get("projects", [])]

    def upsert_project(self, proj: dict[str, Any]) -> dict[str, Any]:
        resolved_path = str(Path(proj["path"]).expanduser().resolve()) if proj.get("path") else ""
        norm_path = os.path.normcase(resolved_path) if resolved_path else ""
        pid = (proj.get("id") or "").strip()
        with _lock:
            items = self.state.setdefault("projects", [])
            target = None
            for p in items:
                if (pid and p.get("id") == pid) or (norm_path and os.path.normcase(p.get("path", "")) == norm_path):
                    target = p
                    break
            if target is None:
                rec = {
                    "id": pid or f"proj_{uuid.uuid4().hex[:8]}",
                    "name": (proj.get("name") or Path(resolved_path).name or "Project").strip(),
                    "path": resolved_path,
                    "kind": (proj.get("kind") or "").strip(),
                    "command": (proj.get("command") or "").strip(),
                    "install_command": (proj.get("install_command") or "").strip(),
                    "port": int(proj["port"]) if proj.get("port") else 0,
                    "url_path": (proj.get("url_path") or "/").strip() or "/",
                    "auto_host_bind": bool(proj.get("auto_host_bind", True)),
                    "env": dict(proj.get("env") or {}),
                    "notes": (proj.get("notes") or "").strip(),
                    "manual": bool(proj.get("manual", True)),
                    "updated_at": _utc_now(),
                }
                items.append(rec)
                self.save()
                return dict(rec)

            for k in ("name", "kind", "command", "install_command", "url_path", "notes"):
                if k in proj and proj[k] is not None:
                    target[k] = str(proj[k]).strip()
            if resolved_path:
                target["path"] = resolved_path
            if "port" in proj and proj["port"] is not None:
                try:
                    target["port"] = int(proj["port"])
                except (TypeError, ValueError):
                    target["port"] = 0
            if "auto_host_bind" in proj and proj["auto_host_bind"] is not None:
                target["auto_host_bind"] = bool(proj["auto_host_bind"])
            if "env" in proj and isinstance(proj["env"], dict):
                target["env"] = {str(k): str(v) for k, v in proj["env"].items() if str(k).strip()}
            if "manual" in proj and proj["manual"] is not None:
                target["manual"] = bool(proj["manual"])
            target["updated_at"] = _utc_now()
            self.save()
            return dict(target)

    def remove_project(self, proj_id: str) -> bool:
        with _lock:
            items = self.state.get("projects", [])
            before = len(items)
            self.state["projects"] = [p for p in items if p.get("id") != proj_id]
            if len(self.state["projects"]) != before:
                self.save()
                return True
            return False

    # --- Manual UPnP/DLNA Cast Renderers ---
    def list_cast_renderers(self) -> list[dict[str, Any]]:
        with _lock:
            return [dict(r) for r in self.state.get("cast_renderers", [])]

    def upsert_cast_renderer(self, name: str, location: str) -> dict[str, Any]:
        loc = location.strip()
        with _lock:
            items = self.state.setdefault("cast_renderers", [])
            for r in items:
                if r.get("location") == loc:
                    if name.strip():
                        r["name"] = name.strip()
                    self.save()
                    return dict(r)
            rec = {
                "id": f"cast_{uuid.uuid4().hex[:8]}",
                "name": name.strip() or loc,
                "location": loc,
                "added_at": _utc_now(),
            }
            items.append(rec)
            self.save()
            return dict(rec)

    def remove_cast_renderer(self, renderer_id: str) -> bool:
        with _lock:
            items = self.state.get("cast_renderers", [])
            before = len(items)
            self.state["cast_renderers"] = [r for r in items if r.get("id") != renderer_id]
            if len(self.state["cast_renderers"]) != before:
                self.save()
                return True
            return False


state_manager = StateManager()
