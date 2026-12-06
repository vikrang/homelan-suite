from __future__ import annotations

import ctypes
import os
import platform
import re
import subprocess
from pathlib import Path
from typing import Any

import psutil

from .config import state_manager


def _get_windows_volume_label(drive_root: str) -> str:
    if platform.system() != "Windows":
        return ""
    try:
        vol_name_buf = ctypes.create_unicode_buffer(1024)
        fs_name_buf = ctypes.create_unicode_buffer(1024)
        res = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(drive_root),
            vol_name_buf,
            ctypes.sizeof(vol_name_buf),
            None,
            None,
            None,
            fs_name_buf,
            ctypes.sizeof(fs_name_buf),
        )
        if res:
            return vol_name_buf.value or ""
    except Exception:
        pass
    return ""


def _get_windows_drive_type(drive_root: str) -> str:
    if platform.system() != "Windows":
        return "fixed"
    try:
        dtype = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive_root))
        mapping = {
            2: "removable",
            3: "fixed",
            4: "network",
            5: "cdrom",
            6: "ramdisk",
        }
        return mapping.get(dtype, "fixed")
    except Exception:
        return "fixed"


def _sanitize_root_id(prefix: str, raw: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9]+", "_", raw).strip("_")
    return f"{prefix}_{clean or 'root'}"


def list_storage_roots() -> list[dict[str, Any]]:
    """
    Non-invasively enumerate all native drives, removable USB drives,
    network mounts, and user-pinned folders without formatting or touching disk layout.
    """
    roots: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    sys_os = platform.system()

    # 1. Native OS partitions / drives (use all=True on Windows so mapped SMB & WinFsp drives appear)
    try:
        partitions = psutil.disk_partitions(all=(sys_os == "Windows"))
    except Exception:
        partitions = []

    c_drive_total = 0
    if sys_os == "Windows":
        try:
            c_drive_total = psutil.disk_usage("C:\\").total
        except OSError:
            c_drive_total = 0

    ignored_linux_fstypes = {
        "squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs",
        "cgroup", "cgroup2", "devpts", "mqueue", "hugetlbfs", "debugfs",
        "tracefs", "fusectl", "configfs", "autofs", "bpf", "pstore",
    }
    ignored_linux_prefixes = ("/snap/", "/boot", "/var/lib/docker", "/proc", "/sys")

    # Track paths already mounted in Cloud Drives so virtual cloud drives don't duplicate
    mounted_cloud_local_paths = {
        os.path.normcase(os.path.abspath(c["path"]))
        for c in state_manager.list_cloud_drives()
        if c.get("mode") == "local" and c.get("path")
    }

    cloud_label_keywords = ("google drive", "onedrive", "pcloud", "dropbox", "mega", "yandex")

    for part in partitions:
        mp = part.mountpoint
        if not mp or not os.path.exists(mp):
            continue

        if sys_os != "Windows":
            if part.fstype.lower() in ignored_linux_fstypes:
                continue
            if any(mp.startswith(p) for p in ignored_linux_prefixes):
                continue

        norm = os.path.normcase(os.path.abspath(mp))
        if norm in seen_paths or norm in mounted_cloud_local_paths:
            continue

        try:
            usage = psutil.disk_usage(mp)
        except OSError:
            continue

        seen_paths.add(norm)
        is_cloud_virtual = False
        if sys_os == "Windows":
            letter = mp.rstrip("\\/")
            label = _get_windows_volume_label(mp)
            kind = _get_windows_drive_type(mp)
            # Only treat as misleading virtual cache size if its reported total mirrors C:'s local SSD size
            mirrors_c = bool(c_drive_total and abs(usage.total - c_drive_total) < 64 * 1024 * 1024)
            is_cloud_virtual = mirrors_c and any(k in label.lower() for k in cloud_label_keywords)
            display_name = f"{label} ({letter})" if label else f"Local Disk ({letter})"
            if kind == "network":
                display_name = f"{label or 'Network Drive'} ({letter})"
            elif kind == "removable":
                display_name = f"{label or 'USB / Removable'} ({letter})"
            root_id = _sanitize_root_id("drive", letter.replace(":", ""))
        else:
            kind = "network" if part.fstype.lower() in ("cifs", "smb3", "nfs", "nfs4", "fuse.sshfs") else (
                "removable" if mp.startswith(("/media/", "/run/media/", "/mnt/")) else "fixed"
            )
            display_name = "System Root (/)" if mp == "/" else f"{Path(mp).name} ({mp})"
            root_id = _sanitize_root_id("mount", "root" if mp == "/" else mp)

        # Virtual cloud drive letters (e.g. Google Drive D:) report the local C: cache size, not cloud quota
        roots.append({
            "id": root_id,
            "name": display_name,
            "path": mp,
            "kind": kind,
            "fstype": "Cloud Virtual" if is_cloud_virtual else (part.fstype or "Unknown"),
            "device": part.device or "",
            "total": 0 if is_cloud_virtual else usage.total,
            "used": 0 if is_cloud_virtual else usage.used,
            "free": 0 if is_cloud_virtual else usage.free,
            "percent": 0.0 if is_cloud_virtual else usage.percent,
            "pinned": False,
            "is_cloud_virtual": is_cloud_virtual,
        })

    # 2. User Home shortcut on Linux/Windows if convenient (not duplicate)
    # 3. User-pinned custom shares / folders
    for pin in state_manager.list_pinned_shares():
        p = pin.get("path", "")
        if not p or not os.path.isdir(p):
            continue
        try:
            usage = psutil.disk_usage(p)
            total, used, free, percent = usage.total, usage.used, usage.free, usage.percent
        except OSError:
            total = used = free = 0
            percent = 0.0

        roots.append({
            "id": pin["id"],
            "name": pin["name"],
            "path": p,
            "kind": "pinned",
            "fstype": "Folder Share",
            "device": p,
            "total": total,
            "used": used,
            "free": free,
            "percent": percent,
            "pinned": True,
        })

    # 4. Paired Android devices (Wi-Fi FTP / Wireless or USB ADB)
    for andr in state_manager.list_android_devices():
        mode = (andr.get("mode") or "ftp").upper()
        endpoint = (
            f"ftp://{andr.get('host', '')}:{andr.get('port', 2121)}"
            if mode == "FTP"
            else f"adb://{andr.get('serial') or andr.get('host', '')}"
        )
        roots.append({
            "id": andr["id"],
            "name": andr["name"],
            "path": endpoint,
            "kind": "android",
            "fstype": f"Android {mode}",
            "device": endpoint,
            "total": 0,
            "used": 0,
            "free": 0,
            "percent": 0.0,
            "pinned": False,
            "android": True,
            "android_mode": andr.get("mode", "ftp"),
        })

    # 5. Mounted Cloud Drives (Google Drive, OneDrive, MEGA, Yandex, Dropbox, WebDAV, rclone)
    from .cloud import get_rclone_quota_cached

    for cld in state_manager.list_cloud_drives():
        mode = cld.get("mode", "local")
        prov = (cld.get("provider") or "cloud").upper()
        total = used = free = 0
        percent = 0.0
        if mode == "local":
            p = cld.get("path", "")
            if not p or not os.path.isdir(p):
                continue
            # Do NOT report local C: SSD size as cloud quota (Windows sync/virtual drives mirror local disk)
            display_path = p
            fs_label = f"{prov} Sync"
        elif mode == "webdav":
            display_path = cld.get("url", "")
            fs_label = f"{prov} WebDAV"
        else:
            display_path = cld.get("remote", "")
            fs_label = f"{prov} Cloud"
            q = get_rclone_quota_cached(display_path)
            total, used, free, percent = q["total"], q["used"], q["free"], q["percent"]

        roots.append({
            "id": cld["id"],
            "name": cld["name"],
            "path": display_path,
            "kind": "cloud",
            "fstype": fs_label,
            "device": display_path,
            "total": total,
            "used": used,
            "free": free,
            "percent": percent,
            "pinned": False,
            "cloud": True,
            "cloud_provider": cld.get("provider", "cloud"),
            "cloud_mode": mode,
        })

    return roots


def resolve_root_path(root_id: str) -> Path:
    for r in list_storage_roots():
        if r["id"] == root_id:
            return Path(r["path"])
    raise KeyError(f"Storage root not found: {root_id}")


def safe_resolve(root_id: str, rel_path: str = "") -> tuple[Path, Path]:
    """
    Resolve (root_id, rel_path) safely, preventing directory traversal outside root
    without breaking Windows virtual drives (e.g. Google Drive), junctions, or symlinks.
    Returns (root_path, target_path).
    """
    raw_root = os.path.abspath(str(resolve_root_path(root_id)))
    root_path = Path(raw_root)
    clean_rel = (rel_path or "").replace("\\", "/").lstrip("/")
    if not clean_rel:
        return root_path, root_path

    # Reject explicit parent traversal segments before joining
    parts = [p for p in clean_rel.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise PermissionError("Path escapes storage root")

    raw_cand = os.path.abspath(os.path.join(raw_root, *parts)) if parts else raw_root
    try:
        common = os.path.commonpath([os.path.normcase(raw_root), os.path.normcase(raw_cand)])
    except ValueError as exc:
        raise PermissionError("Path escapes storage root") from exc
    if common != os.path.normcase(raw_root):
        raise PermissionError("Path escapes storage root")
    return root_path, Path(raw_cand)


def mount_network_share(
    network_path: str,
    drive_letter: str = "",
    mount_point: str = "",
    username: str = "",
    password: str = "",
    persistent: bool = False,
) -> dict[str, Any]:
    """
    Mount an SMB/CIFS share non-invasively on Windows (`net use`) or Linux (`gio mount` / `mount -t cifs`).
    """
    sys_os = platform.system()
    raw = network_path.strip()
    if not raw:
        raise ValueError("Network share path is required (e.g. \\\\192.168.1.50\\Media or smb://192.168.1.50/Media)")

    if sys_os == "Windows":
        # Convert smb://host/share -> \\host\share
        if raw.lower().startswith("smb://"):
            raw = "\\\\" + raw[6:].replace("/", "\\")
        else:
            raw = raw.replace("/", "\\")
            if not raw.startswith("\\\\"):
                raw = "\\\\" + raw.lstrip("\\")

        letter = drive_letter.strip().upper().rstrip(":\\")
        target = f"{letter}:" if letter else "*"
        cmd = ["net", "use", target, raw]
        if username:
            cmd.append(f"/user:{username}")
            if password:
                cmd.append(password)
        cmd.append("/persistent:yes" if persistent else "/persistent:no")

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "Failed to mount SMB share").strip()
            raise RuntimeError(err)

        return {
            "status": "mounted",
            "target": target,
            "network_path": raw,
            "message": proc.stdout.strip() or f"Mounted {raw} successfully.",
        }

    # Linux
    smb_url = raw
    cifs_path = raw
    if raw.startswith("\\\\"):
        cifs_path = "//" + raw.lstrip("\\").replace("\\", "/")
        smb_url = "smb:" + cifs_path
    elif raw.lower().startswith("smb://"):
        cifs_path = "//" + raw[6:]
    elif raw.startswith("//"):
        smb_url = "smb:" + raw
    else:
        cifs_path = "//" + raw.lstrip("/")
        smb_url = "smb:" + cifs_path

    if mount_point.strip():
        mp = str(Path(mount_point.strip()).expanduser().resolve())
        os.makedirs(mp, exist_ok=True)
        opts = []
        if username:
            opts.append(f"username={username}")
            if password:
                opts.append(f"password={password}")
        else:
            opts.append("guest")
        opts.append(f"uid={os.getuid()},gid={os.getgid()}")
        cmd = ["mount", "-t", "cifs", cifs_path, mp, "-o", ",".join(opts)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "mount -t cifs failed (try running with sudo or use gio mount)").strip())
        return {
            "status": "mounted",
            "target": mp,
            "network_path": cifs_path,
            "message": f"Mounted {cifs_path} at {mp}",
        }

    # Try user-space gio mount (no root needed on desktop Linux!)
    proc = subprocess.run(["gio", "mount", smb_url], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "gio mount failed; provide a mount point path for CIFS").strip())
    return {
        "status": "mounted",
        "target": smb_url,
        "network_path": smb_url,
        "message": proc.stdout.strip() or f"Mounted {smb_url} via GVFS",
    }


def unmount_network_share(target: str) -> dict[str, Any]:
    sys_os = platform.system()
    t = target.strip()
    if not t:
        raise ValueError("Target drive or mount point is required")

    if sys_os == "Windows":
        if len(t) <= 3:
            t = t[0].upper() + ":"
        proc = subprocess.run(["net", "use", t, "/delete", "/y"], capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "Failed to disconnect network drive").strip())
        return {"status": "unmounted", "target": t, "message": proc.stdout.strip() or f"Disconnected {t}"}

    if t.lower().startswith("smb://"):
        proc = subprocess.run(["gio", "mount", "-u", t], capture_output=True, text=True, timeout=15)
    else:
        proc = subprocess.run(["umount", t], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "Failed to unmount share").strip())
    return {"status": "unmounted", "target": t, "message": f"Unmounted {t}"}


def get_system_stats() -> dict[str, Any]:
    mem = psutil.virtual_memory()
    return {
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "memory_total": mem.total,
        "memory_used": mem.used,
        "memory_percent": mem.percent,
        "boot_time": psutil.boot_time(),
    }
