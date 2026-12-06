from __future__ import annotations

import glob
import json
import os
import platform
import posixpath
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx
import psutil
from fastapi import BackgroundTasks, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from .archives import is_archive_name
from .config import state_manager
from .files import (
    build_range_stream_response,
    classify_file,
    copy_or_move_items,
    create_batch_zip_temp,
    create_folder,
    delete_items,
    list_directory,
    rename_item,
    save_uploaded_files,
    search_files,
)

CHUNK_SIZE = 256 * 1024

CLOUD_PROVIDERS = [
    {"id": "drive", "name": "Google Drive", "rclone_type": "drive", "auth": "oauth", "webdav_default": ""},
    {"id": "onedrive", "name": "Microsoft OneDrive", "rclone_type": "onedrive", "auth": "oauth", "webdav_default": ""},
    {"id": "mega", "name": "MEGA", "rclone_type": "mega", "auth": "credentials", "webdav_default": ""},
    {"id": "yandex", "name": "Yandex Disk", "rclone_type": "yandex", "auth": "webdav_or_oauth", "webdav_default": "https://webdav.yandex.com"},
    {"id": "dropbox", "name": "Dropbox", "rclone_type": "dropbox", "auth": "oauth", "webdav_default": ""},
    {"id": "pcloud", "name": "pCloud", "rclone_type": "pcloud", "auth": "webdav_or_oauth", "webdav_default": "https://webdav.pcloud.com"},
    {"id": "box", "name": "Box", "rclone_type": "box", "auth": "oauth", "webdav_default": ""},
    {"id": "nextcloud", "name": "Nextcloud / WebDAV", "rclone_type": "webdav", "auth": "webdav", "webdav_default": "https://"},
    {"id": "koofr", "name": "Koofr", "rclone_type": "koofr", "auth": "webdav_or_oauth", "webdav_default": "https://app.koofr.net/dav/Koofr"},
    {"id": "s3", "name": "S3 / Cloudflare R2 / B2", "rclone_type": "s3", "auth": "rclone", "webdav_default": ""},
]


def is_cloud_root(root_id: str) -> bool:
    return bool(root_id) and root_id.startswith("cloud_")


def is_local_cloud_root(root_id: str) -> bool:
    if not is_cloud_root(root_id):
        return False
    drv = state_manager.get_cloud_drive(root_id)
    return bool(drv and drv.get("mode") == "local")


def find_rclone_binary() -> str | None:
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        shutil.which("rclone"),
        r"C:\rclone\rclone.exe",
        r"C:\Program Files\rclone\rclone.exe",
        "/usr/bin/rclone",
        "/usr/local/bin/rclone",
    ]
    if local_app:
        candidates.extend(glob.glob(os.path.join(local_app, "Microsoft", "WinGet", "Packages", "Rclone*", "*", "rclone.exe")))
        candidates.extend(glob.glob(os.path.join(local_app, "Microsoft", "WinGet", "Links", "rclone.exe")))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def list_rclone_remotes() -> list[dict[str, str]]:
    rclone = find_rclone_binary()
    if not rclone:
        return []
    try:
        proc = subprocess.run([rclone, "listremotes", "--long"], capture_output=True, text=True, timeout=10)
        if proc.returncode != 0:
            return []
        remotes = []
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            parts = line.split()
            name = parts[0].rstrip(":")
            rtype = parts[1] if len(parts) > 1 else "cloud"
            remotes.append({"remote": f"{name}:", "name": name, "type": rtype})
        return remotes
    except Exception:
        return []


def detect_local_cloud_folders() -> list[dict[str, str]]:
    """Auto-detect existing installed cloud sync folders (OneDrive, Google Drive, Dropbox, MEGA, Yandex, etc.)."""
    home = Path.home()
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(provider: str, name: str, path: Path) -> None:
        if not path.exists() or not path.is_dir():
            return
        norm = os.path.normcase(os.path.abspath(str(path)))
        if norm in seen:
            return
        seen.add(norm)
        found.append({"provider": provider, "name": name, "path": str(path)})

    # Home-dir sync folders
    patterns = [
        ("onedrive", "OneDrive*"),
        ("dropbox", "Dropbox*"),
        ("mega", "MEGA*"),
        ("yandex", "Yandex*"),
        ("drive", "Google Drive*"),
        ("pcloud", "pCloudDrive*"),
        ("nextcloud", "Nextcloud*"),
        ("icloud", "iCloudDrive*"),
    ]
    for prov, pat in patterns:
        for p in sorted(home.glob(pat)):
            if p.is_dir():
                _add(prov, p.name, p)

    # Windows virtual cloud drives (e.g., Google Drive D:\, pCloud P:\)
    if platform.system() == "Windows":
        import ctypes
        for part in psutil.disk_partitions(all=False):
            mp = part.mountpoint
            try:
                buf = ctypes.create_unicode_buffer(512)
                fs = ctypes.create_unicode_buffer(512)
                if ctypes.windll.kernel32.GetVolumeInformationW(
                    ctypes.c_wchar_p(mp), buf, 512, None, None, None, fs, 512
                ):
                    label = buf.value or ""
                    low = label.lower()
                    if "google drive" in low:
                        _add("drive", f"{label} ({mp.rstrip(os.sep)})", Path(mp))
                    elif "pcloud" in low:
                        _add("pcloud", f"{label} ({mp.rstrip(os.sep)})", Path(mp))
                    elif "mega" in low:
                        _add("mega", f"{label} ({mp.rstrip(os.sep)})", Path(mp))
                    elif "yandex" in low:
                        _add("yandex", f"{label} ({mp.rstrip(os.sep)})", Path(mp))
                    elif "dropbox" in low:
                        _add("dropbox", f"{label} ({mp.rstrip(os.sep)})", Path(mp))
                    elif "onedrive" in low:
                        _add("onedrive", f"{label} ({mp.rstrip(os.sep)})", Path(mp))
            except Exception:
                continue

    return found


def get_cloud_status() -> dict[str, Any]:
    rclone = find_rclone_binary()
    mounted_enriched = []
    for c in state_manager.list_cloud_drives():
        item = dict(c)
        if item.get("mode") == "rclone" and item.get("remote"):
            item["quota"] = get_rclone_quota_cached(item["remote"])
        else:
            item["quota"] = {"total": 0, "used": 0, "free": 0, "percent": 0.0}
        mounted_enriched.append(item)

    return {
        "has_rclone": bool(rclone),
        "rclone_path": rclone or "",
        "rclone_remotes": list_rclone_remotes() if rclone else [],
        "detected_local": detect_local_cloud_folders(),
        "providers": CLOUD_PROVIDERS,
        "mounted": mounted_enriched,
    }


def install_rclone_helper() -> dict[str, Any]:
    existing = find_rclone_binary()
    if existing:
        return {"status": "already_installed", "path": existing, "message": f"rclone is already installed at {existing}"}

    sys_os = platform.system()
    if sys_os == "Windows":
        winget = shutil.which("winget")
        if not winget:
            raise RuntimeError("winget not found. Download rclone from https://rclone.org/downloads/ and place rclone.exe in C:\\rclone\\")
        proc = subprocess.run(
            [winget, "install", "--id", "Rclone.Rclone", "-e", "--silent", "--accept-package-agreements", "--accept-source-agreements"],
            capture_output=True,
            text=True,
            timeout=180,
        )
        found = find_rclone_binary()
        if found:
            return {"status": "installed", "path": found, "message": f"Installed rclone at {found}"}
        if proc.returncode == 0:
            return {"status": "installed", "path": "", "message": "rclone installed via winget! Restart HomeLAN Suite if PATH didn't refresh yet."}
        raise RuntimeError((proc.stderr or proc.stdout or "winget install failed").strip())

    raise RuntimeError("On Linux, install rclone in terminal via: sudo apt install rclone  (or curl https://rclone.org/install.sh | sudo bash)")


def _clean_rel(rel_path: str) -> str:
    parts = [p for p in (rel_path or "").replace("\\", "/").split("/") if p and p not in (".", "..")]
    return "/".join(parts)


# =====================================================================
# WebDAV Client (Pure Python httpx — Yandex Disk, Nextcloud, Koofr, pCloud...)
# =====================================================================

def _webdav_url(dev: dict[str, Any], rel_path: str = "", is_dir: bool = False) -> str:
    base = dev.get("url", "").rstrip("/")
    rel = _clean_rel(rel_path)
    if not rel:
        return base + "/"
    encoded = "/".join(urllib.parse.quote(p, safe="") for p in rel.split("/"))
    return f"{base}/{encoded}/" if is_dir else f"{base}/{encoded}"


def _webdav_auth(dev: dict[str, Any]) -> tuple[str, str] | None:
    u = (dev.get("username") or "").strip()
    p = dev.get("password") or ""
    return (u, p) if u else None


def test_webdav_connection(url: str, username: str = "", password: str = "") -> dict[str, Any]:
    clean_url = url.strip().rstrip("/") + "/"
    auth = (username.strip(), password) if username.strip() else None
    with httpx.Client(auth=auth, timeout=12.0, follow_redirects=True) as client:
        resp = client.request("PROPFIND", clean_url, headers={"Depth": "0"})
    if resp.status_code not in (200, 207):
        raise RuntimeError(f"WebDAV login failed (HTTP {resp.status_code}). Check URL, username, and app password.")
    return {"connected": True, "status_code": resp.status_code}


def _webdav_list(dev: dict[str, Any], rel_path: str) -> list[dict[str, Any]]:
    url = _webdav_url(dev, rel_path, is_dir=True)
    with httpx.Client(auth=_webdav_auth(dev), timeout=20.0, follow_redirects=True) as client:
        resp = client.request("PROPFIND", url, headers={"Depth": "1"})
    if resp.status_code not in (200, 207):
        raise HTTPException(status_code=502, detail=f"WebDAV error (HTTP {resp.status_code})")

    req_path = urllib.parse.unquote(urllib.parse.urlsplit(url).path).rstrip("/")
    items: list[dict[str, Any]] = []
    root_el = ET.fromstring(resp.content)

    for response in root_el.findall(".//{DAV:}response"):
        href_el = response.find("{DAV:}href")
        if href_el is None or not href_el.text:
            continue
        href_path = urllib.parse.unquote(urllib.parse.urlsplit(href_el.text).path).rstrip("/")
        if href_path == req_path:
            continue
        name = posixpath.basename(href_path)
        if not name:
            continue

        prop = response.find(".//{DAV:}prop")
        is_dir = False
        size = 0
        mtime = 0.0
        mod_iso = ""
        if prop is not None:
            rt = prop.find("{DAV:}resourcetype")
            if rt is not None and rt.find("{DAV:}collection") is not None:
                is_dir = True
            cl = prop.find("{DAV:}getcontentlength")
            if cl is not None and cl.text and not is_dir:
                try:
                    size = int(cl.text)
                except ValueError:
                    size = 0
            lm = prop.find("{DAV:}getlastmodified")
            if lm is not None and lm.text:
                try:
                    dt = parsedate_to_datetime(lm.text)
                    mtime = dt.timestamp()
                    mod_iso = dt.astimezone(timezone.utc).isoformat()
                except Exception:
                    pass
        items.append({"name": name, "is_dir": is_dir, "size": size, "mtime": mtime, "modified": mod_iso})
    return items


def _webdav_download_to_temp(dev: dict[str, Any], rel_path: str) -> tuple[Path, str]:
    url = _webdav_url(dev, rel_path, is_dir=False)
    fname = posixpath.basename(_clean_rel(rel_path)) or "cloud_file"
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_dav_", suffix=Path(fname).suffix, delete=False)
    tmp_path = Path(tmp.name)
    try:
        with httpx.Client(auth=_webdav_auth(dev), timeout=120.0, follow_redirects=True) as client:
            with client.stream("GET", url) as r:
                if r.status_code >= 400:
                    raise HTTPException(status_code=r.status_code, detail=f"WebDAV download failed ({r.status_code})")
                with tmp:
                    for chunk in r.iter_bytes(CHUNK_SIZE):
                        tmp.write(chunk)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path, fname


# =====================================================================
# rclone Engine (Google Drive, MEGA, Yandex, Dropbox, OneDrive, pCloud, Box, S3)
# =====================================================================

def _run_rclone(args: list[str], timeout: float = 60.0) -> str:
    rclone = find_rclone_binary()
    if not rclone:
        raise RuntimeError("rclone is not installed yet. Click 'Install rclone' in Cloud Drives first.")
    proc = subprocess.run([rclone] + args, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or f"rclone {' '.join(args[:2])} failed").strip())
    return proc.stdout


def create_rclone_remote(
    remote_name: str,
    provider_type: str,
    params: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Create an rclone remote cleanly.
    - For MEGA / WebDAV / S3 (credential-based): runs non-interactively in ~2 seconds.
    - For Google Drive / Dropbox / OneDrive / Yandex / pCloud / Box (OAuth): opens browser login automatically.
    """
    clean_name = "".join(ch for ch in remote_name.strip() if ch.isalnum() or ch in ("_", "-"))
    if not clean_name:
        raise ValueError("Remote name must contain letters or numbers (e.g., my_mega, my_gdrive)")

    cmd = ["config", "create", clean_name, provider_type]
    if provider_type == "mega":
        cmd.append("--obscure")
    for k, v in (params or {}).items():
        if v is not None and str(v) != "":
            cmd.extend([k, str(v)])

    # Allow 120s for OAuth browser login if needed
    _run_rclone(cmd, timeout=120.0)
    return {"remote": f"{clean_name}:", "name": clean_name, "type": provider_type}


_RCLONE_QUOTA_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
QUOTA_TTL_SECONDS = 300.0


def get_rclone_quota_cached(remote: str) -> dict[str, Any]:
    """Query actual cloud storage quota via `rclone about <remote>: --json` (cached 5 min)."""
    if not remote:
        return {"total": 0, "used": 0, "free": 0, "percent": 0.0}
    key = remote.rstrip("/")
    if not key.endswith(":"):
        key += ":"
    now = time.monotonic()
    cached = _RCLONE_QUOTA_CACHE.get(key)
    if cached and (now - cached[0]) < QUOTA_TTL_SECONDS:
        return cached[1]

    result = {"total": 0, "used": 0, "free": 0, "percent": 0.0}
    try:
        out = _run_rclone(["about", key, "--json"], timeout=8.0)
        data = json.loads(out or "{}")
        total = int(data.get("total") or 0)
        used = int(data.get("used") or 0)
        free = int(data.get("free") or max(0, total - used))
        percent = round((used / total) * 100.0, 1) if total > 0 else 0.0
        result = {"total": total, "used": used, "free": free, "percent": percent}
    except Exception:
        pass
    _RCLONE_QUOTA_CACHE[key] = (now, result)
    return result


def _rclone_target(dev: dict[str, Any], rel_path: str = "") -> str:
    remote = dev.get("remote", "").rstrip("/")
    if not remote.endswith(":"):
        remote += ":"
    rel = _clean_rel(rel_path)
    return f"{remote}{rel}" if rel else remote


def _rclone_list(dev: dict[str, Any], rel_path: str) -> list[dict[str, Any]]:
    target = _rclone_target(dev, rel_path)
    out = _run_rclone(["lsjson", target], timeout=30.0)
    raw = json.loads(out or "[]")
    items: list[dict[str, Any]] = []
    for entry in raw:
        name = entry.get("Name", "")
        if not name:
            continue
        is_dir = bool(entry.get("IsDir", False))
        size = 0 if is_dir else int(entry.get("Size") or 0)
        mod_iso = entry.get("ModTime", "")
        mtime = 0.0
        if mod_iso:
            try:
                mtime = datetime.fromisoformat(mod_iso.replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
        items.append({"name": name, "is_dir": is_dir, "size": size, "mtime": mtime, "modified": mod_iso})
    return items


def _rclone_download_to_temp(dev: dict[str, Any], rel_path: str) -> tuple[Path, str]:
    target = _rclone_target(dev, rel_path)
    fname = posixpath.basename(_clean_rel(rel_path)) or "cloud_file"
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_rc_", suffix=Path(fname).suffix, delete=False)
    tmp.close()
    tmp_path = Path(tmp.name)
    try:
        _run_rclone(["copyto", target, str(tmp_path)], timeout=300.0)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Cloud download failed: {exc}") from exc
    return tmp_path, fname


# =====================================================================
# Unified Cloud File Manager API (mirrors backend/files.py)
# =====================================================================

def _get_cloud_or_404(root_id: str) -> dict[str, Any]:
    dev = state_manager.get_cloud_drive(root_id)
    if not dev:
        raise HTTPException(status_code=404, detail=f"Cloud drive not found: {root_id}")
    return dev


def cloud_list_directory(root_id: str, rel_path: str = "", show_hidden: bool | None = None) -> dict[str, Any]:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        return list_directory(root_id, rel_path, show_hidden=show_hidden)

    clean_rel = _clean_rel(rel_path)
    allow_hidden = state_manager.get("allow_hidden_files", False) if show_hidden is None else show_hidden

    try:
        raw_items = _webdav_list(dev, clean_rel) if dev["mode"] == "webdav" else _rclone_list(dev, clean_rel)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    items: list[dict[str, Any]] = []
    for raw in raw_items:
        name = raw["name"]
        if not allow_hidden and name.startswith("."):
            continue
        is_dir = raw["is_dir"]
        cat, mime = classify_file(name, is_dir)
        entry_rel = f"{clean_rel}/{name}" if clean_rel else name
        items.append({
            "name": name,
            "rel_path": entry_rel,
            "is_dir": is_dir,
            "size": raw["size"],
            "modified": raw["modified"],
            "mtime": raw["mtime"],
            "ext": "" if is_dir else Path(name).suffix.lower(),
            "category": cat,
            "mime": mime,
            "is_archive": (not is_dir) and is_archive_name(name),
        })

    items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
    breadcrumbs = []
    if clean_rel:
        acc = []
        for part in clean_rel.split("/"):
            acc.append(part)
            breadcrumbs.append({"name": part, "rel_path": "/".join(acc)})

    return {
        "root_id": root_id,
        "root_path": dev.get("url") or dev.get("remote") or "/",
        "rel_path": clean_rel,
        "full_path": clean_rel or "/",
        "breadcrumbs": breadcrumbs,
        "count": len(items),
        "items": items,
    }


def cloud_search_files(root_id: str, query: str, rel_path: str = "", limit: int = 80) -> list[dict[str, Any]]:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        return search_files(root_id, query, rel_path=rel_path, limit=limit)
    q = query.strip().lower()
    if not q:
        return []
    # Fast single-level or rclone recursive search
    if dev["mode"] == "rclone":
        try:
            target = _rclone_target(dev, rel_path)
            out = _run_rclone(["lsjson", "-R", "--max-depth", "3", target], timeout=30.0)
            raw = json.loads(out or "[]")
            base_rel = _clean_rel(rel_path)
            matches = []
            for e in raw:
                name = e.get("Name", "")
                if q not in name.lower():
                    continue
                is_dir = bool(e.get("IsDir", False))
                sub = e.get("Path", name)
                full_rel = f"{base_rel}/{sub}" if base_rel else sub
                cat, mime = classify_file(name, is_dir)
                matches.append({
                    "name": name,
                    "rel_path": full_rel,
                    "parent_rel": posixpath.dirname(full_rel),
                    "is_dir": is_dir,
                    "size": 0 if is_dir else int(e.get("Size") or 0),
                    "modified": e.get("ModTime", ""),
                    "category": cat,
                    "mime": mime,
                    "is_archive": (not is_dir) and is_archive_name(name),
                })
                if len(matches) >= limit:
                    break
            return matches
        except Exception:
            return []

    # WebDAV current folder search
    listing = cloud_list_directory(root_id, rel_path)
    return [it for it in listing["items"] if q in it["name"].lower()][:limit]


def cloud_stream_response(
    root_id: str,
    rel_path: str,
    request: Request,
    background_tasks: BackgroundTasks,
    download: bool = False,
    resolve_local_fn=None,
) -> StreamingResponse | FileResponse:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        _, target = resolve_local_fn(root_id, rel_path)
        return build_range_stream_response(target, request, download=download)

    tmp_path, fname = (
        _webdav_download_to_temp(dev, rel_path)
        if dev["mode"] == "webdav"
        else _rclone_download_to_temp(dev, rel_path)
    )

    def _cleanup(p: Path) -> None:
        p.unlink(missing_ok=True)

    background_tasks.add_task(_cleanup, tmp_path)
    resp = build_range_stream_response(tmp_path, request, download=download)
    disposition = "attachment" if download else "inline"
    resp.headers["Content-Disposition"] = f'{disposition}; filename="{fname.replace(chr(34), chr(39))}"'
    return resp


def cloud_read_text(root_id: str, rel_path: str, max_bytes: int = 1_000_000, resolve_local_fn=None) -> dict[str, Any]:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        _, target = resolve_local_fn(root_id, rel_path)
        size = target.stat().st_size
        with open(target, "rb") as f:
            raw = f.read(max_bytes)
        return {"name": target.name, "size": size, "truncated": size > max_bytes, "content": raw.decode("utf-8", errors="replace")}

    tmp_path, fname = (
        _webdav_download_to_temp(dev, rel_path)
        if dev["mode"] == "webdav"
        else _rclone_download_to_temp(dev, rel_path)
    )
    try:
        size = tmp_path.stat().st_size
        with open(tmp_path, "rb") as f:
            raw = f.read(max_bytes)
        return {"name": fname, "size": size, "truncated": size > max_bytes, "content": raw.decode("utf-8", errors="replace")}
    finally:
        tmp_path.unlink(missing_ok=True)


def cloud_save_text(root_id: str, rel_path: str, content: str, resolve_local_fn=None) -> dict[str, Any]:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        _, target = resolve_local_fn(root_id, rel_path)
        target.write_text(content, encoding="utf-8")
        return {"status": "saved", "size": target.stat().st_size}

    data = content.encode("utf-8")
    if dev["mode"] == "webdav":
        url = _webdav_url(dev, rel_path, is_dir=False)
        with httpx.Client(auth=_webdav_auth(dev), timeout=30.0) as client:
            r = client.put(url, content=data)
        if r.status_code >= 400:
            raise HTTPException(status_code=r.status_code, detail="WebDAV save failed")
        return {"status": "saved", "size": len(data)}

    tmp = tempfile.NamedTemporaryFile(prefix="homelan_rc_txt_", delete=False)
    tmp_path = Path(tmp.name)
    try:
        tmp_path.write_bytes(data)
        _run_rclone(["copyto", str(tmp_path), _rclone_target(dev, rel_path)], timeout=60.0)
    finally:
        tmp_path.unlink(missing_ok=True)
    return {"status": "saved", "size": len(data)}


async def cloud_upload_files(
    root_id: str,
    rel_path: str,
    files: list[UploadFile],
    relative_paths: list[str] | None = None,
) -> list[dict[str, Any]]:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        return await save_uploaded_files(root_id, rel_path, files, relative_paths=relative_paths)

    base_rel = _clean_rel(rel_path)
    saved: list[dict[str, Any]] = []
    for idx, uf in enumerate(files):
        raw_name = (
            relative_paths[idx]
            if relative_paths and idx < len(relative_paths) and relative_paths[idx]
            else (uf.filename or f"upload_{idx}")
        )
        parts = [p for p in raw_name.replace("\\", "/").split("/") if p and p not in (".", "..")]
        rel_item = "/".join(([base_rel] if base_rel else []) + parts)

        tmp = tempfile.NamedTemporaryFile(prefix="homelan_cld_up_", delete=False)
        tmp_path = Path(tmp.name)
        written = 0
        try:
            with tmp:
                while True:
                    chunk = await uf.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    tmp.write(chunk)
                    written += len(chunk)

            if dev["mode"] == "webdav":
                # Ensure parent collections exist
                if len(parts) > 1:
                    acc = base_rel
                    with httpx.Client(auth=_webdav_auth(dev), timeout=20.0) as client:
                        for sub in parts[:-1]:
                            acc = f"{acc}/{sub}" if acc else sub
                            client.request("MKCOL", _webdav_url(dev, acc, is_dir=True))
                with httpx.Client(auth=_webdav_auth(dev), timeout=300.0) as client:
                    with open(tmp_path, "rb") as fp:
                        r = client.put(_webdav_url(dev, rel_item, is_dir=False), content=fp.read())
                if r.status_code >= 400:
                    raise HTTPException(status_code=r.status_code, detail=f"WebDAV upload failed ({r.status_code})")
            else:
                _run_rclone(["copyto", str(tmp_path), _rclone_target(dev, rel_item)], timeout=600.0)
        finally:
            tmp_path.unlink(missing_ok=True)
        saved.append({"name": parts[-1], "rel_path": rel_item, "size": written})
    return saved


def cloud_mkdir(root_id: str, rel_path: str, name: str) -> dict[str, Any]:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        return create_folder(root_id, rel_path, name)

    clean_name = name.strip().strip("\\/")
    base_rel = _clean_rel(rel_path)
    new_rel = f"{base_rel}/{clean_name}" if base_rel else clean_name
    if dev["mode"] == "webdav":
        with httpx.Client(auth=_webdav_auth(dev), timeout=20.0) as client:
            r = client.request("MKCOL", _webdav_url(dev, new_rel, is_dir=True))
        if r.status_code >= 400:
            raise HTTPException(status_code=r.status_code, detail=f"WebDAV mkdir failed ({r.status_code})")
    else:
        _run_rclone(["mkdir", _rclone_target(dev, new_rel)], timeout=20.0)
    return {"name": clean_name, "rel_path": new_rel}


def cloud_rename(root_id: str, rel_path: str, new_name: str) -> dict[str, Any]:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        return rename_item(root_id, rel_path, new_name)

    clean_name = new_name.strip().strip("\\/")
    src_rel = _clean_rel(rel_path)
    parent = posixpath.dirname(src_rel)
    dst_rel = f"{parent}/{clean_name}" if parent else clean_name

    if dev["mode"] == "webdav":
        src_url = _webdav_url(dev, src_rel, is_dir=False)
        dst_url = _webdav_url(dev, dst_rel, is_dir=False)
        with httpx.Client(auth=_webdav_auth(dev), timeout=20.0) as client:
            r = client.request("MOVE", src_url, headers={"Destination": dst_url, "Overwrite": "F"})
        if r.status_code >= 400:
            raise HTTPException(status_code=r.status_code, detail=f"WebDAV rename failed ({r.status_code})")
    else:
        _run_rclone(["moveto", _rclone_target(dev, src_rel), _rclone_target(dev, dst_rel)], timeout=30.0)
    return {"name": clean_name, "rel_path": dst_rel}


def cloud_delete(root_id: str, rel_paths: list[str]) -> dict[str, Any]:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        return delete_items(root_id, rel_paths)

    deleted = 0
    failed: list[dict[str, str]] = []
    for rp in rel_paths:
        clean = _clean_rel(rp)
        if not clean:
            continue
        try:
            if dev["mode"] == "webdav":
                with httpx.Client(auth=_webdav_auth(dev), timeout=30.0) as client:
                    r = client.delete(_webdav_url(dev, clean, is_dir=False))
                if r.status_code >= 400:
                    raise RuntimeError(f"HTTP {r.status_code}")
            else:
                target = _rclone_target(dev, clean)
                try:
                    _run_rclone(["deletefile", target], timeout=30.0)
                except RuntimeError:
                    _run_rclone(["purge", target], timeout=60.0)
            deleted += 1
        except Exception as exc:
            failed.append({"path": rp, "error": str(exc)})

    if deleted == 0 and failed:
        raise HTTPException(status_code=400, detail=f"Cloud delete failed: {failed[0]['error']}")
    return {"deleted": deleted, "failed": failed}


def cloud_batch_zip_temp(root_id: str, rel_paths: list[str]) -> Path:
    dev = _get_cloud_or_404(root_id)
    if dev["mode"] == "local":
        return create_batch_zip_temp(root_id, rel_paths)

    tmp = tempfile.NamedTemporaryFile(prefix="homelan_cld_dl_", suffix=".zip", delete=False)
    tmp.close()
    tmp_path = Path(tmp.name)
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for rp in rel_paths:
            local_f, fname = (
                _webdav_download_to_temp(dev, rp)
                if dev["mode"] == "webdav"
                else _rclone_download_to_temp(dev, rp)
            )
            try:
                zf.write(local_f, arcname=fname)
            finally:
                local_f.unlink(missing_ok=True)
    return tmp_path


def transfer_with_cloud(
    src_root_id: str,
    src_rel_paths: list[str],
    dst_root_id: str,
    dst_rel_path: str,
    mode: str,
    resolve_local_fn,
) -> dict[str, Any]:
    src_is_remote_cloud = is_cloud_root(src_root_id) and not is_local_cloud_root(src_root_id)
    dst_is_remote_cloud = is_cloud_root(dst_root_id) and not is_local_cloud_root(dst_root_id)

    if not src_is_remote_cloud and not dst_is_remote_cloud:
        return copy_or_move_items(src_root_id, src_rel_paths, dst_root_id, dst_rel_path, mode=mode)

    processed = 0
    if src_is_remote_cloud and not dst_is_remote_cloud:
        dev = _get_cloud_or_404(src_root_id)
        _, dst_dir = resolve_local_fn(dst_root_id, dst_rel_path)
        for rp in src_rel_paths:
            tmp_f, fname = (
                _webdav_download_to_temp(dev, rp)
                if dev["mode"] == "webdav"
                else _rclone_download_to_temp(dev, rp)
            )
            target = dst_dir / fname
            if target.exists():
                i = 1
                while (dst_dir / f"{target.stem} ({i}){target.suffix}").exists():
                    i += 1
                target = dst_dir / f"{target.stem} ({i}){target.suffix}"
            shutil.move(str(tmp_f), str(target))
            if mode == "move":
                cloud_delete(src_root_id, [rp])
            processed += 1
        return {"status": mode, "count": processed}

    if not src_is_remote_cloud and dst_is_remote_cloud:
        dev = _get_cloud_or_404(dst_root_id)
        base_rel = _clean_rel(dst_rel_path)
        for rp in src_rel_paths:
            _, local_src = resolve_local_fn(src_root_id, rp)
            if not local_src.exists() or local_src.is_dir():
                continue
            target_rel = f"{base_rel}/{local_src.name}" if base_rel else local_src.name
            if dev["mode"] == "webdav":
                with httpx.Client(auth=_webdav_auth(dev), timeout=300.0) as client:
                    r = client.put(_webdav_url(dev, target_rel, is_dir=False), content=local_src.read_bytes())
                if r.status_code >= 400:
                    raise HTTPException(status_code=r.status_code, detail="WebDAV upload failed")
            else:
                _run_rclone(["copyto", str(local_src), _rclone_target(dev, target_rel)], timeout=600.0)
            if mode == "move":
                local_src.unlink(missing_ok=True)
            processed += 1
        return {"status": mode, "count": processed}

    raise HTTPException(status_code=400, detail="Direct cloud-to-cloud copy: copy to a local folder first.")
