from __future__ import annotations

import mimetypes
import os
import shutil
import stat as stat_mod
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator
from urllib.parse import quote

import aiofiles
from fastapi import HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse

from .archives import is_archive_name
from .config import state_manager
from .drives import safe_resolve

CHUNK_SIZE = 1024 * 1024  # 1 MB chunks for full gigabit LAN throughput

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".ico", ".avif", ".jfif"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v", ".ogv", ".ts", ".wmv", ".flv"}
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus", ".wma"}
COMIC_EXTS = {".cbz", ".cbr", ".cb7", ".cbt"}
EBOOK_EXTS = {".epub"}
OFFICE_EXTS = {".docx", ".xlsx", ".pptx", ".csv", ".tsv"}
TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".log", ".xml", ".html", ".htm", ".css", ".js", ".mjs", ".ts", ".tsx",
    ".jsx", ".py", ".sh", ".bash", ".ps1", ".bat", ".cmd", ".c", ".cpp", ".h", ".hpp",
    ".java", ".go", ".rs", ".rb", ".php", ".sql", ".env", ".gitignore", ".dockerfile",
}
PDF_EXTS = {".pdf"}

SEARCH_SKIP_DIRS = {
    "$recycle.bin", "system volume information", "windows", "node_modules", ".git", "__pycache__", ".venv", "proc", "sys",
}


def classify_file(name: str, is_dir: bool) -> tuple[str, str]:
    if is_dir:
        return "folder", "inode/directory"
    ext = Path(name).suffix.lower()
    if ext in IMAGE_EXTS:
        cat = "image"
    elif ext in VIDEO_EXTS:
        cat = "video"
    elif ext in AUDIO_EXTS:
        cat = "audio"
    elif ext in PDF_EXTS:
        cat = "pdf"
    elif ext in COMIC_EXTS:
        cat = "comic"
    elif ext in EBOOK_EXTS:
        cat = "ebook"
    elif ext in OFFICE_EXTS:
        cat = "office"
    elif is_archive_name(name):
        cat = "archive"
    elif ext in TEXT_EXTS or name.lower() in {"dockerfile", "makefile", "readme", "license"}:
        cat = "text"
    else:
        cat = "other"

    explicit_mimes = {
        ".mp3": "audio/mpeg",
        ".flac": "audio/flac",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".ogg": "audio/ogg",
        ".opus": "audio/opus",
        ".wav": "audio/wav",
        ".wma": "audio/x-ms-wma",
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".mkv": "video/x-matroska",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".avi": "video/x-msvideo",
        ".wmv": "video/x-ms-wmv",
        ".ts": "video/mp2t",
        ".webp": "image/webp",
        ".avif": "image/avif",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".jfif": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
    }
    mime = explicit_mimes.get(ext)
    if not mime:
        mime, _ = mimetypes.guess_type(name)
    if not mime:
        if cat == "text":
            mime = "text/plain; charset=utf-8"
        else:
            mime = "application/octet-stream"
    return cat, mime


def _is_hidden_entry(entry: os.DirEntry) -> bool:
    if entry.name.startswith("."):
        return True
    if entry.name.lower() in {"$recycle.bin", "system volume information", "pagefile.sys", "hiberfil.sys", "swapfile.sys"}:
        return True
    return False


def list_directory(root_id: str, rel_path: str = "", show_hidden: bool | None = None) -> dict[str, Any]:
    root_path, target = safe_resolve(root_id, rel_path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="Path is not a directory")

    allow_hidden = state_manager.get("allow_hidden_files", False) if show_hidden is None else show_hidden
    items: list[dict[str, Any]] = []

    try:
        with os.scandir(target) as it:
            for entry in it:
                if not allow_hidden and _is_hidden_entry(entry):
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=True)
                    try:
                        stat = entry.stat(follow_symlinks=True)
                    except OSError:
                        stat = entry.stat(follow_symlinks=False)
                    cat, mime = classify_file(entry.name, is_dir)
                    entry_rel = str((target / entry.name).relative_to(root_path)).replace("\\", "/")
                    items.append({
                        "name": entry.name,
                        "rel_path": entry_rel,
                        "is_dir": is_dir,
                        "size": 0 if is_dir else stat.st_size,
                        "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                        "mtime": stat.st_mtime,
                        "ext": "" if is_dir else Path(entry.name).suffix.lower(),
                        "category": cat,
                        "mime": mime,
                        "is_archive": (not is_dir) and is_archive_name(entry.name),
                    })
                except OSError:
                    continue
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"Access denied: {target}") from exc

    items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
    current_rel = "" if target == root_path else str(target.relative_to(root_path)).replace("\\", "/")
    breadcrumbs = []
    if current_rel:
        acc = []
        for part in current_rel.split("/"):
            acc.append(part)
            breadcrumbs.append({"name": part, "rel_path": "/".join(acc)})

    return {
        "root_id": root_id,
        "root_path": str(root_path),
        "rel_path": current_rel,
        "full_path": str(target),
        "breadcrumbs": breadcrumbs,
        "count": len(items),
        "items": items,
    }


def search_files(root_id: str, query: str, rel_path: str = "", limit: int = 120) -> list[dict[str, Any]]:
    q = query.strip().lower()
    if not q:
        return []
    root_path, start_dir = safe_resolve(root_id, rel_path)
    if not start_dir.is_dir():
        return []

    matches: list[dict[str, Any]] = []
    stack: list[tuple[Path, int]] = [(start_dir, 0)]
    max_depth = 7

    while stack and len(matches) < limit:
        curr, depth = stack.pop()
        if depth > max_depth:
            continue
        try:
            with os.scandir(curr) as it:
                for entry in it:
                    name_low = entry.name.lower()
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir and name_low in SEARCH_SKIP_DIRS:
                        continue
                    if q in name_low:
                        try:
                            stat = entry.stat(follow_symlinks=False)
                            cat, mime = classify_file(entry.name, is_dir)
                            entry_rel = str(Path(entry.path).relative_to(root_path)).replace("\\", "/")
                            parent_rel = str(Path(entry.path).parent.relative_to(root_path)).replace("\\", "/")
                            if parent_rel == ".":
                                parent_rel = ""
                            matches.append({
                                "name": entry.name,
                                "rel_path": entry_rel,
                                "parent_rel": parent_rel,
                                "is_dir": is_dir,
                                "size": 0 if is_dir else stat.st_size,
                                "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                                "category": cat,
                                "mime": mime,
                                "is_archive": (not is_dir) and is_archive_name(entry.name),
                            })
                            if len(matches) >= limit:
                                break
                        except OSError:
                            pass
                    if is_dir and depth < max_depth:
                        stack.append((Path(entry.path), depth + 1))
        except (PermissionError, OSError):
            continue

    return matches


def _safe_content_disposition(disposition: str, filename: str) -> str:
    ascii_fallback = filename.encode("ascii", errors="ignore").decode("ascii").replace('"', "'").strip() or "media"
    utf8_encoded = quote(filename, safe="")
    return f"{disposition}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_encoded}"


def build_range_stream_response(
    file_path: Path,
    request: Request,
    download: bool = False,
    dlna_headers: bool = False,
) -> StreamingResponse | FileResponse | Response:
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    file_size = file_path.stat().st_size
    cat, mime = classify_file(file_path.name, False)
    range_header = request.headers.get("range")
    is_head = request.method.upper() == "HEAD"

    disposition = "attachment" if download else "inline"
    cd_header = _safe_content_disposition(disposition, file_path.name)

    extra_dlna: dict[str, str] = {}
    if dlna_headers:
        mode = "Interactive" if cat == "image" else "Streaming"
        extra_dlna = {
            "transferMode.dlna.org": mode,
            "contentFeatures.dlna.org": "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000",
        }

    if not range_header:
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
            "Content-Disposition": cd_header,
            **extra_dlna,
        }
        if is_head:
            return Response(status_code=200, media_type=mime, headers=headers)
        return FileResponse(path=str(file_path), media_type=mime, headers=headers)

    # Parse HTTP Range: bytes=start-end
    try:
        unit, rng = range_header.strip().split("=", 1)
        if unit.lower() != "bytes":
            raise ValueError
        first_range = rng.split(",")[0].strip()
        start_s, end_s = first_range.split("-", 1)
        if start_s == "":
            suffix = int(end_s)
            start = max(0, file_size - suffix)
            end = file_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else file_size - 1
        end = min(end, file_size - 1)
        if start < 0 or start > end or start >= file_size:
            raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable")
    except ValueError:
        raise HTTPException(status_code=416, detail="Invalid Range Header")

    content_length = end - start + 1

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Content-Disposition": cd_header,
        **extra_dlna,
    }
    if is_head:
        return Response(status_code=206, media_type=mime, headers=headers)

    async def file_iterator() -> AsyncGenerator[bytes, None]:
        async with aiofiles.open(file_path, "rb") as f:
            await f.seek(start)
            remaining = content_length
            while remaining > 0:
                chunk = await f.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(file_iterator(), status_code=206, media_type=mime, headers=headers)


async def save_uploaded_files(
    root_id: str,
    rel_path: str,
    files: list[UploadFile],
    relative_paths: list[str] | None = None,
) -> list[dict[str, Any]]:
    root_path, dest_dir = safe_resolve(root_id, rel_path)
    if not dest_dir.exists() or not dest_dir.is_dir():
        raise HTTPException(status_code=404, detail="Destination folder not found")

    saved: list[dict[str, Any]] = []
    for idx, uf in enumerate(files):
        raw_name = (
            relative_paths[idx]
            if relative_paths and idx < len(relative_paths) and relative_paths[idx]
            else (uf.filename or f"upload_{idx}")
        )
        # Strip leading slashes and prevent traversal
        parts = [p for p in raw_name.replace("\\", "/").split("/") if p and p not in (".", "..")]
        if not parts:
            parts = [f"upload_{idx}"]
        target_path = Path(os.path.abspath(str(dest_dir / Path(*parts))))
        root_abs = os.path.abspath(str(root_path))
        try:
            if os.path.commonpath([root_abs, str(target_path)]) != root_abs:
                raise ValueError("Path escapes root")
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid upload path: {raw_name}")

        target_path.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        async with aiofiles.open(target_path, "wb") as out:
            while True:
                chunk = await uf.read(CHUNK_SIZE)
                if not chunk:
                    break
                await out.write(chunk)
                written += len(chunk)

        rel_saved = os.path.relpath(str(target_path), root_abs).replace("\\", "/")
        saved.append({
            "name": target_path.name,
            "rel_path": rel_saved,
            "size": written,
        })
    return saved


def create_folder(root_id: str, rel_path: str, name: str) -> dict[str, Any]:
    clean_name = name.strip().strip("\\/")
    if not clean_name or "/" in clean_name or "\\" in clean_name or clean_name in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid folder name")
    root_path, parent = safe_resolve(root_id, rel_path)
    new_dir = parent / clean_name
    new_dir.mkdir(parents=False, exist_ok=False)
    return {
        "name": new_dir.name,
        "rel_path": str(new_dir.relative_to(root_path)).replace("\\", "/"),
    }


def rename_item(root_id: str, rel_path: str, new_name: str) -> dict[str, Any]:
    clean_name = new_name.strip().strip("\\/")
    if not clean_name or "/" in clean_name or "\\" in clean_name or clean_name in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid name")
    root_path, src = safe_resolve(root_id, rel_path)
    if src == root_path or not src.exists():
        raise HTTPException(status_code=404, detail="Item not found")
    dst = src.parent / clean_name
    if dst.exists():
        raise HTTPException(status_code=409, detail="Target name already exists")
    src.rename(dst)
    return {
        "name": dst.name,
        "rel_path": str(dst.relative_to(root_path)).replace("\\", "/"),
    }


def _handle_remove_readonly(func, path, exc_info):
    """Clear Windows/POSIX read-only attribute and retry deletion."""
    try:
        os.chmod(path, stat_mod.S_IWRITE | stat_mod.S_IREAD)
        func(path)
    except Exception:
        raise


def delete_items(root_id: str, rel_paths: list[str]) -> dict[str, Any]:
    deleted = 0
    deleted_paths: list[str] = []
    failed: list[dict[str, str]] = []

    for rp in rel_paths:
        try:
            root_path, target = safe_resolve(root_id, rp)
            if os.path.normcase(str(target)) == os.path.normcase(str(root_path)):
                failed.append({"path": rp, "error": "Cannot delete storage root"})
                continue
            if not target.exists() and not target.is_symlink():
                failed.append({"path": rp, "error": "Item no longer exists"})
                continue

            if target.is_symlink() or not target.is_dir():
                try:
                    os.chmod(target, stat_mod.S_IWRITE | stat_mod.S_IREAD)
                except OSError:
                    pass
                target.unlink()
            else:
                shutil.rmtree(target, onexc=_handle_remove_readonly)

            deleted += 1
            deleted_paths.append(rp)
        except Exception as exc:
            failed.append({"path": rp, "error": str(exc)})

    if deleted == 0 and failed:
        raise HTTPException(
            status_code=400,
            detail=f"Could not delete: {failed[0]['error']}",
        )

    return {"deleted": deleted, "deleted_paths": deleted_paths, "failed": failed}


def _unique_dest(dest_dir: Path, name: str) -> Path:
    candidate = dest_dir / name
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    i = 1
    while True:
        cand = dest_dir / f"{stem} ({i}){suffix}"
        if not cand.exists():
            return cand
        i += 1


def copy_or_move_items(
    src_root_id: str,
    src_rel_paths: list[str],
    dst_root_id: str,
    dst_rel_path: str,
    mode: str = "copy",
) -> dict[str, Any]:
    _, dst_dir = safe_resolve(dst_root_id, dst_rel_path)
    if not dst_dir.exists() or not dst_dir.is_dir():
        raise HTTPException(status_code=404, detail="Destination directory not found")

    processed = 0
    for rp in src_rel_paths:
        src_root, src = safe_resolve(src_root_id, rp)
        if src == src_root or not src.exists():
            continue
        dest = _unique_dest(dst_dir, src.name)
        if mode == "move":
            shutil.move(str(src), str(dest))
        else:
            if src.is_dir():
                shutil.copytree(src, dest)
            else:
                shutil.copy2(src, dest)
        processed += 1
    return {"status": mode, "count": processed}


def create_batch_zip_temp(root_id: str, rel_paths: list[str]) -> Path:
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_dl_", suffix=".zip", delete=False)
    tmp.close()
    tmp_path = Path(tmp.name)
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for rp in rel_paths:
            _, target = safe_resolve(root_id, rp)
            if not target.exists():
                continue
            if target.is_dir():
                base = target.parent
                for r, dirs, files in os.walk(target):
                    rp_dir = Path(r)
                    if not files and not dirs:
                        rel_dir = str(rp_dir.relative_to(base)).replace("\\", "/")
                        zf.writestr(f"{rel_dir}/", "")
                    for fname in files:
                        fp = rp_dir / fname
                        zf.write(fp, arcname=str(fp.relative_to(base)).replace("\\", "/"))
            else:
                zf.write(target, arcname=target.name)
    return tmp_path
