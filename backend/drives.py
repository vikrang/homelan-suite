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


def _get_windows_volume_info(drive_root: str) -> tuple[str, str]:
    """Return (label, fstype) for a Windows drive root or Volume GUID path."""
    if platform.system() != "Windows":
        return "", ""
    try:
        vol_name_buf = ctypes.create_unicode_buffer(1024)
        fs_name_buf = ctypes.create_unicode_buffer(1024)
        res = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(drive_root),
            vol_name_buf,
            len(vol_name_buf),
            None,
            None,
            None,
            fs_name_buf,
            len(fs_name_buf),
        )
        if res:
            return vol_name_buf.value or "", fs_name_buf.value or ""
    except Exception:
        pass
    return "", ""


def _get_windows_volume_label(drive_root: str) -> str:
    return _get_windows_volume_info(drive_root)[0]


def _iter_windows_volumes() -> list[tuple[str, int, list[str]]]:
    """Enumerate all Windows volumes as (volume_guid_path, drive_type, mount_paths)."""
    if platform.system() != "Windows":
        return []
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.FindFirstVolumeW.argtypes = [wintypes.LPWSTR, wintypes.DWORD]
    k32.FindFirstVolumeW.restype = wintypes.HANDLE
    k32.FindNextVolumeW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD]
    k32.FindNextVolumeW.restype = wintypes.BOOL
    k32.FindVolumeClose.argtypes = [wintypes.HANDLE]
    k32.FindVolumeClose.restype = wintypes.BOOL
    k32.GetVolumePathNamesForVolumeNameW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    k32.GetVolumePathNamesForVolumeNameW.restype = wintypes.BOOL

    vols: list[tuple[str, int, list[str]]] = []
    buf = ctypes.create_unicode_buffer(1024)
    handle = k32.FindFirstVolumeW(buf, len(buf))
    invalid = wintypes.HANDLE(-1).value
    if not handle or handle == invalid:
        return vols
    try:
        while True:
            vol = buf.value
            pbuf = ctypes.create_unicode_buffer(2048)
            ret_len = wintypes.DWORD(0)
            k32.GetVolumePathNamesForVolumeNameW(vol, pbuf, len(pbuf), ctypes.byref(ret_len))
            raw = ctypes.wstring_at(pbuf, max(0, ret_len.value))
            mount_paths = [x for x in raw.split("\x00") if x]
            dtype = int(k32.GetDriveTypeW(ctypes.c_wchar_p(vol)))
            vols.append((vol, dtype, mount_paths))
            if not k32.FindNextVolumeW(handle, buf, len(buf)):
                break
    finally:
        k32.FindVolumeClose(handle)
    return vols


def _get_windows_volume_guid_for_path(drive_root: str) -> str:
    if platform.system() != "Windows":
        return ""
    try:
        root = drive_root.rstrip("\\/") + "\\"
        buf = ctypes.create_unicode_buffer(256)
        ok = ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(
            ctypes.c_wchar_p(root), buf, len(buf)
        )
        return buf.value if ok else ""
    except Exception:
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
            "volume_guid": _get_windows_volume_guid_for_path(mp) if (sys_os == "Windows" and kind == "removable") else "",
            "mounted": True,
            "unmounted": False,
            "total": 0 if is_cloud_virtual else usage.total,
            "used": 0 if is_cloud_virtual else usage.used,
            "free": 0 if is_cloud_virtual else usage.free,
            "percent": 0.0 if is_cloud_virtual else usage.percent,
            "pinned": False,
            "is_cloud_virtual": is_cloud_virtual,
        })

    # 1b. Unmounted Removable USB Volumes (so user can 1-click Mount removable drives without unplugging)
    if sys_os == "Windows":
        for vol_guid, dtype, mount_paths in _iter_windows_volumes():
            if dtype != 2 or mount_paths:
                continue
            try:
                usage = psutil.disk_usage(vol_guid)
                if usage.total <= 0:
                    continue
            except OSError:
                continue
            label, fstype = _get_windows_volume_info(vol_guid)
            short_id = re.sub(r"[^A-Za-z0-9]", "", vol_guid.split("{")[-1])[:12] or "vol"
            roots.append({
                "id": f"usb_unmounted_{short_id}",
                "name": f"{label or 'USB / Removable'} (Unmounted)",
                "path": vol_guid,
                "kind": "removable",
                "fstype": fstype or "USB",
                "device": vol_guid,
                "volume_guid": vol_guid,
                "mounted": False,
                "unmounted": True,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "percent": usage.percent,
                "pinned": False,
                "is_cloud_virtual": False,
            })
    else:
        try:
            import json as _json

            proc = subprocess.run(
                ["lsblk", "-J", "-b", "-o", "NAME,PATH,LABEL,FSTYPE,SIZE,RM,TRAN,MOUNTPOINT,TYPE"],
                capture_output=True,
                text=True,
                timeout=6,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                blk = _json.loads(proc.stdout)

                def _walk_blk(nodes: list[dict[str, Any]], parent_rm: bool = False, parent_tran: str = "") -> None:
                    for dev in nodes:
                        is_rm = bool(dev.get("rm")) or parent_rm
                        tran = (dev.get("tran") or parent_tran or "").lower()
                        children = dev.get("children") or []
                        if dev.get("type") == "part" and (is_rm or tran == "usb") and not dev.get("mountpoint") and dev.get("fstype"):
                            dev_path = dev.get("path") or f"/dev/{dev.get('name')}"
                            lbl = (dev.get("label") or "").strip()
                            roots.append({
                                "id": _sanitize_root_id("usb_unmounted", dev.get("name") or dev_path),
                                "name": f"{lbl or dev.get('name') or 'USB Drive'} (Unmounted)",
                                "path": dev_path,
                                "kind": "removable",
                                "fstype": dev.get("fstype") or "USB",
                                "device": dev_path,
                                "volume_guid": "",
                                "mounted": False,
                                "unmounted": True,
                                "total": int(dev.get("size") or 0),
                                "used": 0,
                                "free": 0,
                                "percent": 0.0,
                                "pinned": False,
                                "is_cloud_virtual": False,
                            })
                        if children:
                            _walk_blk(children, is_rm, tran)

                _walk_blk(blk.get("blockdevices", []))
        except Exception:
            pass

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


def _pick_free_windows_drive_letter(preferred: str = "") -> str:
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    used = {chr(65 + i) for i in range(26) if mask & (1 << i)}
    if preferred:
        clean = preferred.strip().upper().rstrip(":\\/")
        if len(clean) != 1 or not ("D" <= clean <= "Z"):
            raise ValueError("Drive letter must be between D and Z")
        if clean in used:
            raise ValueError(f"Drive letter {clean}: is already in use")
        return clean
    for code in range(ord("E"), ord("Z") + 1):
        ch = chr(code)
        if ch not in used:
            return ch
    raise RuntimeError("No free drive letters available")


def _is_linux_removable_device(dev_path: str) -> bool:
    try:
        proc = subprocess.run(
            ["lsblk", "-no", "RM,TRAN", dev_path],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            txt = (proc.stdout or "").strip().lower()
            for line in txt.splitlines():
                parts = line.split()
                if parts and (parts[0] == "1" or (len(parts) > 1 and parts[1] == "usb")):
                    return True
    except Exception:
        pass
    return False


def mount_removable_drive(target: str, drive_letter: str = "") -> dict[str, Any]:
    """Mount an unmounted removable USB drive (strictly removable drives only)."""
    sys_os = platform.system()
    t = (target or "").strip()
    if not t:
        raise ValueError("Target removable volume or device is required")

    if sys_os == "Windows":
        if not t.startswith("\\\\?\\Volume{"):
            raise ValueError("Specify an unmounted removable Volume GUID path (\\\\?\\Volume{...}\\)")
        vol = t.rstrip("\\") + "\\"
        dtype = int(ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(vol)))
        if dtype != 2:
            raise ValueError("Only removable USB drives can be mounted here")
        letter = _pick_free_windows_drive_letter(drive_letter)
        proc = subprocess.run(["mountvol", f"{letter}:", vol], capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "Failed to assign drive letter via mountvol").strip()
            raise RuntimeError(err)
        return {
            "status": "mounted",
            "target": f"{letter}:\\",
            "volume_guid": vol,
            "message": f"Mounted removable drive at {letter}:\\",
        }

    # Linux: udisksctl mount on a verified removable block device
    if not t.startswith("/dev/"):
        raise ValueError("Specify a removable block device such as /dev/sdb1")
    if not _is_linux_removable_device(t):
        raise ValueError("Only removable USB drives can be mounted here")
    proc = subprocess.run(["udisksctl", "mount", "-b", t], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "udisksctl mount failed").strip())
    msg = (proc.stdout or "").strip() or f"Mounted {t}"
    return {"status": "mounted", "target": t, "message": msg}


def unmount_removable_drive(target: str, eject: bool = False) -> dict[str, Any]:
    """Unmount (remove drive letter) or safely eject a removable USB drive (strictly removable drives only)."""
    sys_os = platform.system()
    t = (target or "").strip()
    if not t:
        raise ValueError("Target removable drive is required")

    if sys_os == "Windows":
        m = re.match(r"^([A-Za-z]):?\\?$", t)
        if not m:
            raise ValueError("Specify a mounted removable drive letter such as H: or I:")
        letter = m.group(1).upper()
        root = f"{letter}:\\"
        dtype = int(ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)))
        if dtype != 2:
            raise ValueError(f"Drive {letter}: is not a removable USB drive — fixed drives cannot be unmounted")
        vol_guid = _get_windows_volume_guid_for_path(root)

        # Flush write cache first so data is safe
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", f"Write-VolumeCache -DriveLetter '{letter}' -ErrorAction SilentlyContinue"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except Exception:
            pass

        if eject:
            ps_eject = (
                f"$sa = New-Object -ComObject Shell.Application; "
                f"$item = $sa.Namespace(17).ParseName('{letter}:'); "
                f"if ($item) {{ $item.InvokeVerb('Eject') }} else {{ throw 'Drive not found in Shell' }}"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_eject],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or f"Could not eject {letter}:").strip()
                raise RuntimeError(err)
            return {
                "status": "ejected",
                "target": f"{letter}:",
                "volume_guid": vol_guid,
                "message": f"Safely ejected removable drive {letter}: — you can unplug it now.",
            }

        # Unmount (remove drive letter while keeping USB volume discoverable for 1-click re-mount)
        proc = subprocess.run(["mountvol", f"{letter}:", "/D"], capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"Failed to unmount {letter}: (close any open files and retry)").strip()
            raise RuntimeError(err)
        return {
            "status": "unmounted",
            "target": f"{letter}:",
            "volume_guid": vol_guid,
            "message": f"Unmounted removable drive {letter}: (right-click it anytime to mount it back).",
        }

    # Linux
    dev_path = t
    if not t.startswith("/dev/"):
        # Resolve mount point to backing device
        for part in psutil.disk_partitions(all=False):
            if os.path.normpath(part.mountpoint) == os.path.normpath(t):
                dev_path = part.device
                break
    if not dev_path.startswith("/dev/") or not _is_linux_removable_device(dev_path):
        raise ValueError("Only removable USB drives can be unmounted here")
    proc = subprocess.run(["udisksctl", "unmount", "-b", dev_path], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        proc2 = subprocess.run(["umount", t], capture_output=True, text=True, timeout=20)
        if proc2.returncode != 0:
            raise RuntimeError((proc.stderr or proc2.stderr or "Failed to unmount removable drive").strip())
    if eject:
        subprocess.run(["udisksctl", "power-off", "-b", dev_path], capture_output=True, text=True, timeout=15)
        return {"status": "ejected", "target": dev_path, "message": f"Safely ejected {dev_path}."}
    return {"status": "unmounted", "target": dev_path, "message": f"Unmounted removable drive {dev_path}."}


def get_system_stats() -> dict[str, Any]:
    mem = psutil.virtual_memory()
    return {
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "memory_total": mem.total,
        "memory_used": mem.used,
        "memory_percent": mem.percent,
        "boot_time": psutil.boot_time(),
    }
