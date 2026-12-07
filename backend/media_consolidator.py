from __future__ import annotations

import os
import platform
import re
import shutil
import stat as stat_mod
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from .config import state_manager
from .drives import list_storage_roots
from .files import AUDIO_EXTS, VIDEO_EXTS
from .media_tags import COVER_IMAGE_EXTS, extract_audio_metadata, find_folder_cover

SUBTITLE_EXTS = {".srt", ".vtt", ".ass", ".ssa", ".sub", ".idx"}

CONSOLIDATOR_SKIP_DIRS = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "windows.old",
    "program files",
    "program files (x86)",
    "programdata",
    "appdata",
    "application data",
    "recovery",
    "perflogs",
    "msocache",
    "winsxs",
    "intel",
    "amd",
    "nvidia",
    "drivers",
    "node_modules",
    ".git",
    ".svn",
    ".hg",
    ".venv",
    "venv",
    "__pycache__",
    "site-packages",
    "dist-packages",
    "proc",
    "sys",
    "dev",
    "run",
    "boot",
    "usr",
    "lib",
    "lib64",
    "etc",
    "var",
    "snap",
    "steamapps",
    "epic games",
    "riot games",
    "xboxgames",
    "windowsapps",
    ".cache",
    "cache",
    "temp",
    "tmp",
    ".vscode",
    ".android",
    ".gradle",
    ".npm",
    ".cargo",
    ".rustup",
}

_UNSAFE_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _sanitize_folder_segment(name: str, fallback: str = "Misc") -> str:
    clean = _UNSAFE_WIN_CHARS.sub(" ", (name or "").strip()).strip(". ")
    return clean[:120] or fallback


def _is_subpath(child: Path, parent: Path) -> bool:
    try:
        c = os.path.normcase(os.path.abspath(str(child)))
        p = os.path.normcase(os.path.abspath(str(parent)))
        return c == p or c.startswith(p + os.sep)
    except Exception:
        return False


def _default_destinations() -> tuple[str, str]:
    if platform.system() == "Windows":
        if os.path.exists("D:\\"):
            return "D:\\music", "D:\\movies"
        # Fall back to first non-C fixed drive if D: doesn't exist
        for root in list_storage_roots():
            if root.get("kind") in ("fixed", "removable") and not root.get("is_cloud_virtual"):
                p = root.get("path", "")
                if p and not p.upper().startswith("C:"):
                    base = p.rstrip("\\/")
                    return f"{base}\\music", f"{base}\\movies"
        return "D:\\music", "D:\\movies"
    home = str(Path.home())
    return os.path.join(home, "Music"), os.path.join(home, "Movies")


def get_consolidator_defaults() -> dict[str, Any]:
    """Return available local drives and smart default target folders (D:\\music & D:\\movies)."""
    music_dest, movies_dest = _default_destinations()
    drives: list[dict[str, Any]] = []
    for r in list_storage_roots():
        if r.get("kind") in ("fixed", "removable") and not r.get("is_cloud_virtual"):
            drives.append({
                "id": r["id"],
                "name": r["name"],
                "path": r["path"],
                "kind": r["kind"],
                "free": r.get("free", 0),
                "total": r.get("total", 0),
            })

    dest_free = 0
    try:
        probe = Path(music_dest)
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        if probe.exists():
            dest_free = psutil.disk_usage(str(probe)).free
    except OSError:
        dest_free = 0

    return {
        "drives": drives,
        "music_dest": music_dest,
        "movies_dest": movies_dest,
        "music_exists": os.path.isdir(music_dest),
        "movies_exists": os.path.isdir(movies_dest),
        "dest_free_bytes": dest_free,
        "audio_exts": sorted(AUDIO_EXTS),
        "video_exts": sorted(VIDEO_EXTS),
    }


def _compute_dest_path(
    src_file: Path,
    category: str,
    music_dest: Path,
    movies_dest: Path,
    organize_mode: str,
    source_root: Path,
) -> Path:
    base_dest = music_dest if category == "audio" else movies_dest
    if organize_mode == "flat":
        return base_dest / src_file.name

    if organize_mode == "tags" and category == "audio":
        meta = extract_audio_metadata(src_file, source_root)
        artist_dir = _sanitize_folder_segment(meta.get("album_artist") or meta.get("artist") or "Unknown Artist")
        album_dir = _sanitize_folder_segment(meta.get("album") or "Singles")
        return base_dest / artist_dir / album_dir / src_file.name

    # Default "preserve_parent": keep immediate parent folder name (e.g., Album or Movie folder)
    # unless the file sat directly in drive root or a generic Downloads/Desktop folder.
    parent = src_file.parent
    generic_parents = {"downloads", "desktop", "documents", "new folder", "temp", "tmp", ""}
    if parent != source_root and parent.name.lower() not in generic_parents:
        folder_seg = _sanitize_folder_segment(parent.name, "")
        if folder_seg:
            return base_dest / folder_seg / src_file.name
    return base_dest / src_file.name


def scan_media_for_consolidation(
    source_root_ids: list[str] | None = None,
    music_dest: str = "",
    movies_dest: str = "",
    include_audio: bool = True,
    include_video: bool = True,
    min_audio_kb: int = 200,
    min_video_mb: int = 10,
    extensions: list[str] | None = None,
    name_filter: str = "",
    organize_mode: str = "preserve_parent",  # preserve_parent | tags | flat
    max_results: int = 2500,
) -> dict[str, Any]:
    """
    Non-destructive dry-run scan across selected local drives to find audio & video
    files outside the destination folders and preview exact source -> destination paths.
    """
    def_music, def_movies = _default_destinations()
    music_dir = Path((music_dest or def_music).strip()).expanduser()
    movies_dir = Path((movies_dest or def_movies).strip()).expanduser()

    all_roots = list_storage_roots()
    root_by_id = {r["id"]: r for r in all_roots}

    if source_root_ids:
        chosen_roots = [root_by_id[rid] for rid in source_root_ids if rid in root_by_id]
    else:
        chosen_roots = [
            r for r in all_roots
            if r.get("kind") in ("fixed", "removable") and not r.get("is_cloud_virtual")
        ]

    allowed_exts: set[str] = set()
    if include_audio:
        allowed_exts |= AUDIO_EXTS
    if include_video:
        allowed_exts |= VIDEO_EXTS
    if extensions:
        norm_ext = {("." + e.lstrip(".").lower()) for e in extensions if e.strip()}
        if norm_ext:
            allowed_exts &= norm_ext

    min_audio_bytes = max(0, int(min_audio_kb)) * 1024
    min_video_bytes = max(0, int(min_video_mb)) * 1024 * 1024
    q = (name_filter or "").strip().lower()

    candidates: list[dict[str, Any]] = []
    seen_realpaths: set[str] = set()
    audio_count = 0
    video_count = 0
    total_bytes = 0
    truncated = False

    for r in chosen_roots:
        r_path = Path(r["path"])
        if not r_path.is_dir():
            continue
        stack: list[tuple[Path, int]] = [(r_path, 0)]
        max_depth = 12

        while stack:
            if len(candidates) >= max_results:
                truncated = True
                break
            curr, depth = stack.pop()
            if depth > max_depth:
                continue

            # Never scan inside target D:\music or D:\movies (avoids circular moves!)
            if _is_subpath(curr, music_dir) or _is_subpath(curr, movies_dir):
                continue

            try:
                with os.scandir(curr) as it:
                    entries = list(it)
            except (PermissionError, OSError):
                continue

            for entry in entries:
                if len(candidates) >= max_results:
                    truncated = True
                    break
                name_low = entry.name.lower()
                if name_low.startswith("."):
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue

                if is_dir:
                    if name_low in CONSOLIDATOR_SKIP_DIRS:
                        continue
                    sub_path = Path(entry.path)
                    if _is_subpath(sub_path, music_dir) or _is_subpath(sub_path, movies_dir):
                        continue
                    if depth < max_depth:
                        stack.append((sub_path, depth + 1))
                    continue

                ext = Path(entry.name).suffix.lower()
                if ext not in allowed_exts:
                    continue
                if q and q not in name_low and q not in str(curr).lower():
                    continue

                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue

                cat = "audio" if ext in AUDIO_EXTS else "video"
                if cat == "audio" and st.st_size < min_audio_bytes:
                    continue
                if cat == "video" and st.st_size < min_video_bytes:
                    continue

                src_path = Path(entry.path)
                norm_src = os.path.normcase(os.path.abspath(str(src_path)))
                if norm_src in seen_realpaths:
                    continue
                seen_realpaths.add(norm_src)

                dst_path = _compute_dest_path(
                    src_path, cat, music_dir, movies_dir, organize_mode, r_path
                )
                conflict = "none"
                if dst_path.exists():
                    try:
                        dst_sz = dst_path.stat().st_size
                        conflict = "same_size" if dst_sz == st.st_size else "name_exists"
                    except OSError:
                        conflict = "name_exists"

                if cat == "audio":
                    audio_count += 1
                else:
                    video_count += 1
                total_bytes += st.st_size

                candidates.append({
                    "id": f"cnd_{uuid.uuid4().hex[:10]}",
                    "category": cat,
                    "name": entry.name,
                    "ext": ext,
                    "size": st.st_size,
                    "modified": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                    "drive_id": r["id"],
                    "drive_name": r["name"],
                    "src_path": str(src_path),
                    "dst_path": str(dst_path),
                    "conflict": conflict,
                })

        if truncated:
            break

    candidates.sort(key=lambda x: (0 if x["category"] == "audio" else 1, x["src_path"].lower()))

    dest_free = 0
    try:
        probe = music_dir
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        if probe.exists():
            dest_free = psutil.disk_usage(str(probe)).free
    except OSError:
        dest_free = 0

    return {
        "music_dest": str(music_dir),
        "movies_dest": str(movies_dir),
        "organize_mode": organize_mode,
        "items": candidates,
        "count": len(candidates),
        "audio_count": audio_count,
        "video_count": video_count,
        "total_bytes": total_bytes,
        "dest_free_bytes": dest_free,
        "enough_space": (dest_free == 0) or (dest_free > total_bytes),
        "truncated": truncated,
    }


def _unique_dest_path(target: Path) -> Path:
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    parent = target.parent
    idx = 1
    while True:
        cand = parent / f"{stem} ({idx}){suffix}"
        if not cand.exists():
            return cand
        idx += 1


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except PermissionError:
        try:
            os.chmod(path, stat_mod.S_IWRITE | stat_mod.S_IREAD)
            path.unlink()
        except OSError:
            raise


def _safe_transfer_single(src: Path, dst: Path, mode: str) -> int:
    """
    Safely move or copy a single file (works reliably across NTFS/exFAT/ext4 drives).
    In move mode across drives: copies to temp file -> verifies exact byte size ->
    atomic replace -> removes source only after verified write.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_size = src.stat().st_size

    if mode == "move":
        try:
            # Fast atomic rename when on the same drive/filesystem
            os.replace(str(src), str(dst))
            return src_size
        except OSError:
            pass

    tmp_dst = dst.parent / f".homelan_tmp_{uuid.uuid4().hex[:8]}_{dst.name}"
    try:
        shutil.copy2(str(src), str(tmp_dst))
        if tmp_dst.stat().st_size != src_size:
            raise OSError("Copied file size mismatch; aborting move to protect source")
        os.replace(str(tmp_dst), str(dst))
    except Exception:
        try:
            tmp_dst.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    if mode == "move":
        _safe_unlink(src)
    return src_size


def _transfer_companions(src: Path, dst: Path, category: str, mode: str) -> int:
    """Bring along matching subtitles for videos and folder cover art for music albums."""
    extra_count = 0
    if category == "video":
        stem_low = src.stem.lower()
        try:
            with os.scandir(src.parent) as it:
                for entry in it:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    ep = Path(entry.path)
                    if ep.suffix.lower() in SUBTITLE_EXTS and ep.stem.lower().startswith(stem_low):
                        sub_dst = dst.parent / ep.name
                        if not sub_dst.exists():
                            try:
                                _safe_transfer_single(ep, sub_dst, mode)
                                extra_count += 1
                            except OSError:
                                continue
        except OSError:
            pass
    elif category == "audio":
        # Copy (not delete!) folder cover art into destination album folder if missing there
        try:
            cov = find_folder_cover(src.parent)
            if cov and cov.is_file():
                # Check if destination folder already has any cover image
                if not find_folder_cover(dst.parent):
                    cov_dst = dst.parent / cov.name
                    if not cov_dst.exists():
                        shutil.copy2(str(cov), str(cov_dst))
                        extra_count += 1
        except OSError:
            pass
    return extra_count


def execute_media_consolidation(
    items: list[dict[str, Any]],
    music_dest: str,
    movies_dest: str,
    mode: str = "move",  # move | copy
    conflict_policy: str = "skip_same",  # skip_same | rename | overwrite
    include_companions: bool = True,
    register_dlna_libraries: bool = True,
) -> dict[str, Any]:
    """
    Execute the user-approved media move/copy plan into music_dest and movies_dest,
    creating missing folders (such as D:\\movies) and optionally registering both
    in the UPnP/DLNA Media Server.
    """
    if mode not in ("move", "copy"):
        raise ValueError("mode must be 'move' or 'copy'")
    if conflict_policy not in ("skip_same", "rename", "overwrite"):
        conflict_policy = "skip_same"

    music_dir = Path(music_dest.strip()).expanduser()
    movies_dir = Path(movies_dest.strip()).expanduser()

    # Create target directories up front (e.g., D:\music and D:\movies)
    try:
        music_dir.mkdir(parents=True, exist_ok=True)
        movies_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Could not create destination folders ({music_dir}, {movies_dir}): {exc}") from exc

    moved_count = 0
    skipped_count = 0
    companion_count = 0
    transferred_bytes = 0
    errors: list[dict[str, str]] = []
    details: list[dict[str, Any]] = []

    for rec in items:
        src_str = (rec.get("src_path") or "").strip()
        dst_str = (rec.get("dst_path") or "").strip()
        cat = (rec.get("category") or "audio").strip().lower()
        if not src_str or not dst_str:
            continue

        src = Path(src_str)
        dst = Path(dst_str)

        # Security check: ensure destination strictly lies inside music_dir or movies_dir
        if not (_is_subpath(dst, music_dir) or _is_subpath(dst, movies_dir)):
            errors.append({"file": src.name, "error": "Destination outside target music/movies folders"})
            continue

        if not src.exists() or not src.is_file():
            skipped_count += 1
            continue

        if os.path.normcase(os.path.abspath(str(src))) == os.path.normcase(os.path.abspath(str(dst))):
            skipped_count += 1
            continue

        try:
            src_size = src.stat().st_size
            final_dst = dst
            if final_dst.exists():
                dst_size = final_dst.stat().st_size
                if conflict_policy == "skip_same":
                    if dst_size == src_size:
                        skipped_count += 1
                        details.append({"src": str(src), "dst": str(final_dst), "status": "skipped_duplicate"})
                        continue
                    final_dst = _unique_dest_path(final_dst)
                elif conflict_policy == "rename":
                    final_dst = _unique_dest_path(final_dst)
                # else overwrite: keep final_dst

            nbytes = _safe_transfer_single(src, final_dst, mode)
            transferred_bytes += nbytes
            moved_count += 1
            if include_companions:
                companion_count += _transfer_companions(src, final_dst, cat, mode)
            details.append({"src": str(src), "dst": str(final_dst), "status": mode + "d", "bytes": nbytes})
        except Exception as exc:
            errors.append({"file": str(src), "error": str(exc)})

    registered_libs: list[dict[str, Any]] = []
    if register_dlna_libraries:
        try:
            if music_dir.is_dir():
                registered_libs.append(state_manager.add_media_library("Music", str(music_dir), "audio"))
            if movies_dir.is_dir():
                registered_libs.append(state_manager.add_media_library("Movies", str(movies_dir), "video"))
        except Exception:
            pass

    return {
        "status": "completed",
        "mode": mode,
        "music_dest": str(music_dir),
        "movies_dest": str(movies_dir),
        "transferred_count": moved_count,
        "skipped_count": skipped_count,
        "companion_count": companion_count,
        "transferred_bytes": transferred_bytes,
        "error_count": len(errors),
        "errors": errors[:50],
        "registered_libraries": registered_libs,
        "details_sample": details[:100],
    }
