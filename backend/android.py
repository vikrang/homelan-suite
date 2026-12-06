from __future__ import annotations

import ftplib
import io
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from .archives import is_archive_name
from .config import state_manager
from .files import build_range_stream_response, classify_file

CHUNK_SIZE = 256 * 1024


def is_android_root(root_id: str) -> bool:
    return bool(root_id) and root_id.startswith("android_")


def find_adb_binary() -> str | None:
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        shutil.which("adb"),
        os.path.join(local_app, "Android", "Sdk", "platform-tools", "adb.exe") if local_app else "",
        r"C:\platform-tools\adb.exe",
        "/usr/bin/adb",
        "/usr/local/bin/adb",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def get_android_capabilities() -> dict[str, Any]:
    adb = find_adb_binary()
    connected_adb = list_adb_connected_devices() if adb else []
    return {
        "has_ftp": True,
        "has_adb": bool(adb),
        "adb_path": adb or "",
        "adb_connected": connected_adb,
    }


def _clean_rel(rel_path: str) -> str:
    parts = [p for p in (rel_path or "").replace("\\", "/").split("/") if p and p not in (".", "..")]
    return "/".join(parts)


def _join_remote(base_root: str, rel_path: str) -> str:
    base = "/" + base_root.strip("/")
    if base == "/":
        base = ""
    rel = _clean_rel(rel_path)
    if not rel:
        return base or "/"
    return f"{base}/{rel}"


# =====================================================================
# FTP Backend (Zero-dependency Wi-Fi File Server for ANY Android phone)
# =====================================================================

def _ftp_connect(dev: dict[str, Any], timeout: float = 12.0) -> ftplib.FTP:
    host = dev.get("host", "").strip()
    port = int(dev.get("port") or 2121)
    user = (dev.get("username") or "").strip() or "anonymous"
    pwd = dev.get("password") or ("anonymous@" if user == "anonymous" else "")

    ftp = ftplib.FTP()
    ftp.encoding = "utf-8"
    try:
        ftp.connect(host, port, timeout=timeout)
        ftp.login(user, pwd)
        ftp.set_pasv(True)
        try:
            ftp.sendcmd("OPTS UTF8 ON")
        except ftplib.all_errors:
            pass
    except Exception as exc:
        try:
            ftp.close()
        except Exception:
            pass
        raise RuntimeError(f"Cannot connect to Android FTP {host}:{port} — {exc}") from exc
    return ftp


def test_ftp_connection(host: str, port: int, username: str = "", password: str = "", root_path: str = "/") -> dict[str, Any]:
    dev = {"host": host, "port": port, "username": username, "password": password, "root_path": root_path}
    ftp = _ftp_connect(dev, timeout=8.0)
    try:
        pwd = ftp.pwd()
        return {"connected": True, "pwd": pwd}
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()


def _parse_ftp_list_line(line: str) -> dict[str, Any] | None:
    """Parse standard Unix-style `LIST` output from Android FTP servers."""
    parts = line.split(None, 8)
    if len(parts) < 9:
        return None
    perms, _, _, _, size_s, mon, day, time_or_year, name = parts
    if name in (".", ".."):
        return None
    is_dir = perms.startswith("d")
    try:
        size = 0 if is_dir else int(size_s)
    except ValueError:
        size = 0
    return {"name": name, "is_dir": is_dir, "size": size, "mtime": 0.0, "modified": ""}


def _parse_mlsd_time(val: str) -> tuple[float, str]:
    if not val or len(val) < 14:
        return 0.0, ""
    try:
        dt = datetime.strptime(val[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        return dt.timestamp(), dt.isoformat()
    except ValueError:
        return 0.0, ""


def _ftp_list_raw(ftp: ftplib.FTP, remote_dir: str) -> list[dict[str, Any]]:
    raw_items: list[dict[str, Any]] = []
    try:
        for name, facts in ftp.mlsd(remote_dir):
            if name in (".", ".."):
                continue
            ftype = (facts.get("type") or "").lower()
            if ftype in ("cdir", "pdir"):
                continue
            is_dir = ftype == "dir"
            try:
                size = 0 if is_dir else int(facts.get("size", "0"))
            except ValueError:
                size = 0
            mtime, mod_iso = _parse_mlsd_time(facts.get("modify", ""))
            raw_items.append({"name": name, "is_dir": is_dir, "size": size, "mtime": mtime, "modified": mod_iso})
        return raw_items
    except ftplib.all_errors:
        lines: list[str] = []
        ftp.cwd(remote_dir)
        ftp.retrlines("LIST", lines.append)
        for line in lines:
            parsed = _parse_ftp_list_line(line)
            if parsed:
                raw_items.append(parsed)
        return raw_items


def _ftp_ensure_dirs(ftp: ftplib.FTP, remote_dir: str) -> None:
    parts = [p for p in remote_dir.strip("/").split("/") if p]
    curr = ""
    for part in parts:
        curr += "/" + part
        try:
            ftp.mkd(curr)
        except ftplib.all_errors:
            pass


def _ftp_delete_recursive(ftp: ftplib.FTP, remote_path: str) -> None:
    try:
        ftp.delete(remote_path)
        return
    except ftplib.all_errors:
        pass
    # Directory: delete children first
    for child in _ftp_list_raw(ftp, remote_path):
        child_path = posixpath.join(remote_path, child["name"])
        if child["is_dir"]:
            _ftp_delete_recursive(ftp, child_path)
        else:
            ftp.delete(child_path)
    ftp.rmd(remote_path)


def _ftp_download_to_temp(dev: dict[str, Any], rel_path: str) -> tuple[Path, str]:
    remote = _join_remote(dev.get("root_path", "/"), rel_path)
    fname = posixpath.basename(remote) or "android_file"
    suffix = Path(fname).suffix
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_andr_", suffix=suffix, delete=False)
    tmp_path = Path(tmp.name)
    ftp = _ftp_connect(dev, timeout=30.0)
    try:
        with tmp:
            ftp.retrbinary(f"RETR {remote}", tmp.write, blocksize=CHUNK_SIZE)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Failed to read file from Android: {exc}") from exc
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return tmp_path, fname


# =====================================================================
# ADB Backend (Built-in Android 11+ Wireless Debugging / USB)
# =====================================================================

def _run_adb(args: list[str], timeout: float = 20.0) -> str:
    adb = find_adb_binary()
    if not adb:
        raise RuntimeError(
            "ADB (Android Platform-Tools) is not installed on this PC. "
            "Install via 'winget install Google.PlatformTools' (Windows) or 'sudo apt install adb' (Linux), "
            "or use the Wireless FTP tab which needs zero extra tools."
        )
    proc = subprocess.run([adb] + args, capture_output=True, text=True, timeout=timeout)
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        raise RuntimeError(err or out or f"adb {' '.join(args)} failed")
    return out


def list_adb_connected_devices() -> list[dict[str, str]]:
    if not find_adb_binary():
        return []
    try:
        out = _run_adb(["devices", "-l"], timeout=6.0)
    except Exception:
        return []
    devices: list[dict[str, str]] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or "offline" in line:
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            serial = parts[0]
            model = ""
            for p in parts[2:]:
                if p.startswith("model:"):
                    model = p.split(":", 1)[1].replace("_", " ")
            devices.append({"serial": serial, "model": model or serial})
    return devices


def adb_pair_wireless(pair_address: str, pair_code: str) -> dict[str, Any]:
    out = _run_adb(["pair", pair_address.strip(), pair_code.strip()], timeout=20.0)
    if "Successfully paired" not in out and "paired" not in out.lower():
        raise RuntimeError(out or "ADB pairing failed")
    return {"status": "paired", "message": out}


def adb_connect_wireless(connect_address: str, name: str = "") -> dict[str, Any]:
    addr = connect_address.strip()
    out = _run_adb(["connect", addr], timeout=15.0)
    if "connected to" not in out.lower() and "already connected" not in out.lower():
        raise RuntimeError(out or "ADB connect failed")
    host = addr.split(":")[0]
    port = int(addr.split(":")[1]) if ":" in addr else 5555
    rec = state_manager.upsert_android_device({
        "name": name.strip() or f"Android ADB ({host})",
        "mode": "adb",
        "host": host,
        "port": port,
        "serial": addr,
        "root_path": "/sdcard",
    })
    return {"status": "connected", "message": out, "device": rec}


def _adb_list_raw(dev: dict[str, Any], remote_dir: str) -> list[dict[str, Any]]:
    serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
    q_dir = shlex.quote(remote_dir)
    out = _run_adb(["-s", serial, "shell", f"ls -la {q_dir}"], timeout=15.0)
    items: list[dict[str, Any]] = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith("total "):
            continue
        # Android toybox ls -la: drwxrwx--- 2 u0_a123 media_rw 3452 2025-05-01 12:34 DCIM
        m = re.match(r"^([dl\-])[rwxstST\-]{9}\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\s+(.+)$", line)
        if not m:
            continue
        ftype, size_s, dt_s, name = m.groups()
        if name in (".", ".."):
            continue
        if ftype == "l" and " -> " in name:
            name = name.split(" -> ", 1)[0]
        is_dir = ftype == "d"
        try:
            dt = datetime.strptime(dt_s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
            mtime, mod_iso = dt.timestamp(), dt.isoformat()
        except ValueError:
            mtime, mod_iso = 0.0, ""
        items.append({
            "name": name,
            "is_dir": is_dir,
            "size": 0 if is_dir else int(size_s),
            "mtime": mtime,
            "modified": mod_iso,
        })
    return items


def _adb_download_to_temp(dev: dict[str, Any], rel_path: str) -> tuple[Path, str]:
    serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
    remote = _join_remote(dev.get("root_path", "/sdcard"), rel_path)
    fname = posixpath.basename(remote) or "android_file"
    suffix = Path(fname).suffix
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_adb_", suffix=suffix, delete=False)
    tmp.close()
    tmp_path = Path(tmp.name)
    try:
        _run_adb(["-s", serial, "pull", remote, str(tmp_path)], timeout=300.0)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"ADB pull failed: {exc}") from exc
    return tmp_path, fname


# =====================================================================
# Unified Android File Manager API (mirrors backend/files.py)
# =====================================================================

def _get_dev_or_404(root_id: str) -> dict[str, Any]:
    dev = state_manager.get_android_device(root_id)
    if not dev:
        raise HTTPException(status_code=404, detail=f"Paired Android device not found: {root_id}")
    return dev


def android_list_directory(root_id: str, rel_path: str = "", show_hidden: bool | None = None) -> dict[str, Any]:
    dev = _get_dev_or_404(root_id)
    clean_rel = _clean_rel(rel_path)
    remote_dir = _join_remote(dev.get("root_path", "/"), clean_rel)
    allow_hidden = state_manager.get("allow_hidden_files", False) if show_hidden is None else show_hidden

    try:
        if dev["mode"] == "adb":
            raw_items = _adb_list_raw(dev, remote_dir)
        else:
            ftp = _ftp_connect(dev)
            try:
                raw_items = _ftp_list_raw(ftp, remote_dir)
            finally:
                try:
                    ftp.quit()
                except Exception:
                    ftp.close()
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
        "root_path": dev.get("root_path", "/"),
        "rel_path": clean_rel,
        "full_path": remote_dir,
        "breadcrumbs": breadcrumbs,
        "count": len(items),
        "items": items,
    }


def android_search_files(root_id: str, query: str, rel_path: str = "", limit: int = 80) -> list[dict[str, Any]]:
    q = query.strip().lower()
    if not q:
        return []
    dev = _get_dev_or_404(root_id)
    start_rel = _clean_rel(rel_path)
    matches: list[dict[str, Any]] = []
    queue: list[tuple[str, int]] = [(start_rel, 0)]
    max_depth = 3

    ftp = _ftp_connect(dev) if dev["mode"] == "ftp" else None
    try:
        while queue and len(matches) < limit:
            curr_rel, depth = queue.pop(0)
            remote_dir = _join_remote(dev.get("root_path", "/"), curr_rel)
            try:
                raw_items = _adb_list_raw(dev, remote_dir) if dev["mode"] == "adb" else _ftp_list_raw(ftp, remote_dir)  # type: ignore
            except Exception:
                continue
            for raw in raw_items:
                name = raw["name"]
                if name.startswith("."):
                    continue
                is_dir = raw["is_dir"]
                entry_rel = f"{curr_rel}/{name}" if curr_rel else name
                if q in name.lower():
                    cat, mime = classify_file(name, is_dir)
                    matches.append({
                        "name": name,
                        "rel_path": entry_rel,
                        "parent_rel": curr_rel,
                        "is_dir": is_dir,
                        "size": raw["size"],
                        "modified": raw["modified"],
                        "category": cat,
                        "mime": mime,
                        "is_archive": (not is_dir) and is_archive_name(name),
                    })
                    if len(matches) >= limit:
                        break
                if is_dir and depth < max_depth and name.lower() not in ("android", "cache", ".thumbnails"):
                    queue.append((entry_rel, depth + 1))
    finally:
        if ftp:
            try:
                ftp.quit()
            except Exception:
                ftp.close()
    return matches


def android_stream_response(
    root_id: str,
    rel_path: str,
    request: Request,
    background_tasks: BackgroundTasks,
    download: bool = False,
) -> StreamingResponse | FileResponse:
    dev = _get_dev_or_404(root_id)
    tmp_path, fname = (
        _adb_download_to_temp(dev, rel_path)
        if dev["mode"] == "adb"
        else _ftp_download_to_temp(dev, rel_path)
    )

    def _cleanup(p: Path) -> None:
        p.unlink(missing_ok=True)

    background_tasks.add_task(_cleanup, tmp_path)
    resp = build_range_stream_response(tmp_path, request, download=download)
    disposition = "attachment" if download else "inline"
    safe_name = fname.replace('"', "'")
    resp.headers["Content-Disposition"] = f'{disposition}; filename="{safe_name}"'
    return resp


def android_read_text(root_id: str, rel_path: str, max_bytes: int = 1_000_000) -> dict[str, Any]:
    dev = _get_dev_or_404(root_id)
    tmp_path, fname = (
        _adb_download_to_temp(dev, rel_path)
        if dev["mode"] == "adb"
        else _ftp_download_to_temp(dev, rel_path)
    )
    try:
        size = tmp_path.stat().st_size
        with open(tmp_path, "rb") as f:
            raw = f.read(max_bytes)
        return {
            "name": fname,
            "size": size,
            "truncated": size > max_bytes,
            "content": raw.decode("utf-8", errors="replace"),
        }
    finally:
        tmp_path.unlink(missing_ok=True)


def android_save_text(root_id: str, rel_path: str, content: str) -> dict[str, Any]:
    dev = _get_dev_or_404(root_id)
    remote = _join_remote(dev.get("root_path", "/"), rel_path)
    data = content.encode("utf-8")
    if dev["mode"] == "adb":
        serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
        tmp = tempfile.NamedTemporaryFile(prefix="homelan_adb_txt_", delete=False)
        tmp_path = Path(tmp.name)
        try:
            tmp_path.write_bytes(data)
            _run_adb(["-s", serial, "push", str(tmp_path), remote], timeout=30.0)
        finally:
            tmp_path.unlink(missing_ok=True)
    else:
        ftp = _ftp_connect(dev)
        try:
            ftp.storbinary(f"STOR {remote}", io.BytesIO(data), blocksize=CHUNK_SIZE)
        finally:
            try:
                ftp.quit()
            except Exception:
                ftp.close()
    return {"status": "saved", "size": len(data)}


async def android_upload_files(
    root_id: str,
    rel_path: str,
    files: list[UploadFile],
    relative_paths: list[str] | None = None,
) -> list[dict[str, Any]]:
    dev = _get_dev_or_404(root_id)
    base_rel = _clean_rel(rel_path)
    saved: list[dict[str, Any]] = []

    if dev["mode"] == "adb":
        serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
        for idx, uf in enumerate(files):
            raw_name = (
                relative_paths[idx]
                if relative_paths and idx < len(relative_paths) and relative_paths[idx]
                else (uf.filename or f"upload_{idx}")
            )
            parts = [p for p in raw_name.replace("\\", "/").split("/") if p and p not in (".", "..")]
            rel_item = "/".join(([base_rel] if base_rel else []) + parts)
            remote = _join_remote(dev.get("root_path", "/sdcard"), rel_item)
            parent = posixpath.dirname(remote)
            _run_adb(["-s", serial, "shell", f"mkdir -p {shlex.quote(parent)}"], timeout=15.0)

            tmp = tempfile.NamedTemporaryFile(prefix="homelan_adb_up_", delete=False)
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
                _run_adb(["-s", serial, "push", str(tmp_path), remote], timeout=600.0)
            finally:
                tmp_path.unlink(missing_ok=True)
            saved.append({"name": parts[-1], "rel_path": rel_item, "size": written})
        return saved

    ftp = _ftp_connect(dev, timeout=60.0)
    try:
        for idx, uf in enumerate(files):
            raw_name = (
                relative_paths[idx]
                if relative_paths and idx < len(relative_paths) and relative_paths[idx]
                else (uf.filename or f"upload_{idx}")
            )
            parts = [p for p in raw_name.replace("\\", "/").split("/") if p and p not in (".", "..")]
            rel_item = "/".join(([base_rel] if base_rel else []) + parts)
            remote = _join_remote(dev.get("root_path", "/"), rel_item)
            _ftp_ensure_dirs(ftp, posixpath.dirname(remote))

            tmp = tempfile.NamedTemporaryFile(prefix="homelan_ftp_up_", delete=False)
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
                with open(tmp_path, "rb") as fp:
                    ftp.storbinary(f"STOR {remote}", fp, blocksize=CHUNK_SIZE)
            finally:
                tmp_path.unlink(missing_ok=True)
            saved.append({"name": parts[-1], "rel_path": rel_item, "size": written})
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return saved


def android_mkdir(root_id: str, rel_path: str, name: str) -> dict[str, Any]:
    clean_name = name.strip().strip("\\/")
    if not clean_name or "/" in clean_name or "\\" in clean_name or clean_name in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid folder name")
    dev = _get_dev_or_404(root_id)
    base_rel = _clean_rel(rel_path)
    new_rel = f"{base_rel}/{clean_name}" if base_rel else clean_name
    remote = _join_remote(dev.get("root_path", "/"), new_rel)

    if dev["mode"] == "adb":
        serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
        _run_adb(["-s", serial, "shell", f"mkdir -p {shlex.quote(remote)}"], timeout=15.0)
    else:
        ftp = _ftp_connect(dev)
        try:
            ftp.mkd(remote)
        finally:
            try:
                ftp.quit()
            except Exception:
                ftp.close()
    return {"name": clean_name, "rel_path": new_rel}


def android_rename(root_id: str, rel_path: str, new_name: str) -> dict[str, Any]:
    clean_name = new_name.strip().strip("\\/")
    if not clean_name or "/" in clean_name or "\\" in clean_name or clean_name in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid name")
    dev = _get_dev_or_404(root_id)
    src_rel = _clean_rel(rel_path)
    parent_rel = posixpath.dirname(src_rel)
    dst_rel = f"{parent_rel}/{clean_name}" if parent_rel else clean_name
    src_remote = _join_remote(dev.get("root_path", "/"), src_rel)
    dst_remote = _join_remote(dev.get("root_path", "/"), dst_rel)

    if dev["mode"] == "adb":
        serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
        _run_adb(["-s", serial, "shell", f"mv {shlex.quote(src_remote)} {shlex.quote(dst_remote)}"], timeout=20.0)
    else:
        ftp = _ftp_connect(dev)
        try:
            ftp.rename(src_remote, dst_remote)
        finally:
            try:
                ftp.quit()
            except Exception:
                ftp.close()
    return {"name": clean_name, "rel_path": dst_rel}


def android_delete(root_id: str, rel_paths: list[str]) -> dict[str, Any]:
    dev = _get_dev_or_404(root_id)
    deleted = 0
    failed: list[dict[str, str]] = []

    if dev["mode"] == "adb":
        serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
        for rp in rel_paths:
            clean = _clean_rel(rp)
            if not clean:
                continue
            try:
                remote = _join_remote(dev.get("root_path", "/sdcard"), clean)
                _run_adb(["-s", serial, "shell", f"rm -rf {shlex.quote(remote)}"], timeout=30.0)
                deleted += 1
            except Exception as exc:
                failed.append({"path": rp, "error": str(exc)})
        if deleted == 0 and failed:
            raise HTTPException(status_code=400, detail=f"Android delete failed: {failed[0]['error']}")
        return {"deleted": deleted, "failed": failed}

    try:
        ftp = _ftp_connect(dev, timeout=30.0)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        for rp in rel_paths:
            clean = _clean_rel(rp)
            if not clean:
                continue
            try:
                remote = _join_remote(dev.get("root_path", "/"), clean)
                _ftp_delete_recursive(ftp, remote)
                deleted += 1
            except Exception as exc:
                failed.append({"path": rp, "error": f"{exc} (ensure Android FTP server allows write/delete)"})
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()

    if deleted == 0 and failed:
        raise HTTPException(status_code=400, detail=f"Android FTP delete failed: {failed[0]['error']}")
    return {"deleted": deleted, "failed": failed}


def android_batch_zip_temp(root_id: str, rel_paths: list[str]) -> Path:
    dev = _get_dev_or_404(root_id)
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_andr_dl_", suffix=".zip", delete=False)
    tmp.close()
    tmp_path = Path(tmp.name)
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for rp in rel_paths:
            local_f, fname = (
                _adb_download_to_temp(dev, rp)
                if dev["mode"] == "adb"
                else _ftp_download_to_temp(dev, rp)
            )
            try:
                zf.write(local_f, arcname=fname)
            finally:
                local_f.unlink(missing_ok=True)
    return tmp_path


def transfer_with_android(
    src_root_id: str,
    src_rel_paths: list[str],
    dst_root_id: str,
    dst_rel_path: str,
    mode: str,
    resolve_local_fn,
) -> dict[str, Any]:
    """Support copying/moving files between Android and Local Drives seamlessly."""
    src_is_and = is_android_root(src_root_id)
    dst_is_and = is_android_root(dst_root_id)
    processed = 0

    if src_is_and and not dst_is_and:
        # Android -> Local PC Drive
        dev = _get_dev_or_404(src_root_id)
        _, dst_dir = resolve_local_fn(dst_root_id, dst_rel_path)
        for rp in src_rel_paths:
            tmp_f, fname = (
                _adb_download_to_temp(dev, rp)
                if dev["mode"] == "adb"
                else _ftp_download_to_temp(dev, rp)
            )
            target = dst_dir / fname
            if target.exists():
                i = 1
                while (dst_dir / f"{target.stem} ({i}){target.suffix}").exists():
                    i += 1
                target = dst_dir / f"{target.stem} ({i}){target.suffix}"
            shutil.move(str(tmp_f), str(target))
            if mode == "move":
                android_delete(src_root_id, [rp])
            processed += 1
        return {"status": mode, "count": processed}

    if not src_is_and and dst_is_and:
        # Local PC Drive -> Android
        dev = _get_dev_or_404(dst_root_id)
        base_rel = _clean_rel(dst_rel_path)
        ftp = _ftp_connect(dev, timeout=60.0) if dev["mode"] == "ftp" else None
        try:
            for rp in src_rel_paths:
                _, local_src = resolve_local_fn(src_root_id, rp)
                if not local_src.exists() or local_src.is_dir():
                    continue
                target_rel = f"{base_rel}/{local_src.name}" if base_rel else local_src.name
                remote = _join_remote(dev.get("root_path", "/"), target_rel)
                if dev["mode"] == "adb":
                    serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
                    _run_adb(["-s", serial, "push", str(local_src), remote], timeout=600.0)
                else:
                    with open(local_src, "rb") as fp:
                        ftp.storbinary(f"STOR {remote}", fp, blocksize=CHUNK_SIZE)  # type: ignore
                if mode == "move":
                    local_src.unlink(missing_ok=True)
                processed += 1
        finally:
            if ftp:
                try:
                    ftp.quit()
                except Exception:
                    ftp.close()
        return {"status": mode, "count": processed}

    # Android -> Android (same device move/rename or copy)
    if src_is_and and dst_is_and and src_root_id == dst_root_id and mode == "move":
        dev = _get_dev_or_404(src_root_id)
        base_rel = _clean_rel(dst_rel_path)
        for rp in src_rel_paths:
            src_clean = _clean_rel(rp)
            fname = posixpath.basename(src_clean)
            dst_clean = f"{base_rel}/{fname}" if base_rel else fname
            src_remote = _join_remote(dev.get("root_path", "/"), src_clean)
            dst_remote = _join_remote(dev.get("root_path", "/"), dst_clean)
            if dev["mode"] == "adb":
                serial = dev.get("serial") or f"{dev.get('host')}:{dev.get('port', 5555)}"
                _run_adb(["-s", serial, "shell", f"mv {shlex.quote(src_remote)} {shlex.quote(dst_remote)}"], timeout=20.0)
            else:
                ftp = _ftp_connect(dev)
                try:
                    ftp.rename(src_remote, dst_remote)
                finally:
                    try:
                        ftp.quit()
                    except Exception:
                        ftp.close()
            processed += 1
        return {"status": mode, "count": processed}

    raise HTTPException(status_code=400, detail="Unsupported cross-Android operation")
