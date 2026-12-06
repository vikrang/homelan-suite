from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .drives import safe_resolve
from .files import AUDIO_EXTS, IMAGE_EXTS, SEARCH_SKIP_DIRS, VIDEO_EXTS, classify_file


def scan_media_items(
    root_id: str,
    rel_path: str = "",
    media_type: str = "all",
    limit: int = 240,
) -> list[dict[str, Any]]:
    """
    Scan a drive or folder non-invasively for videos, audio, and photos
    for instant LAN media playback on desktop, iPad, and Android.
    """
    root_path, start_dir = safe_resolve(root_id, rel_path)
    if not start_dir.is_dir():
        return []

    allowed_exts = set()
    if media_type in ("all", "video"):
        allowed_exts |= VIDEO_EXTS
    if media_type in ("all", "audio"):
        allowed_exts |= AUDIO_EXTS
    if media_type in ("all", "image"):
        allowed_exts |= IMAGE_EXTS

    items: list[dict[str, Any]] = []
    stack: list[tuple[Path, int]] = [(start_dir, 0)]
    max_depth = 5

    while stack and len(items) < limit:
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
                    if is_dir:
                        if name_low not in SEARCH_SKIP_DIRS and not name_low.startswith(".") and depth < max_depth:
                            stack.append((Path(entry.path), depth + 1))
                        continue

                    ext = Path(entry.name).suffix.lower()
                    if ext not in allowed_exts:
                        continue
                    try:
                        stat = entry.stat(follow_symlinks=False)
                        cat, mime = classify_file(entry.name, False)
                        entry_rel = str(Path(entry.path).relative_to(root_path)).replace("\\", "/")
                        folder_rel = str(Path(entry.path).parent.relative_to(root_path)).replace("\\", "/")
                        if folder_rel == ".":
                            folder_rel = ""
                        items.append({
                            "name": entry.name,
                            "rel_path": entry_rel,
                            "folder": folder_rel,
                            "size": stat.st_size,
                            "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                            "mtime": stat.st_mtime,
                            "ext": ext,
                            "category": cat,
                            "mime": mime,
                        })
                        if len(items) >= limit:
                            break
                    except OSError:
                        continue
        except (PermissionError, OSError):
            continue

    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items
