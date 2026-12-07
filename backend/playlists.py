from __future__ import annotations

import json
import threading
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .cover_fetcher import get_cached_art_path
from .drives import list_storage_roots, safe_resolve
from .files import AUDIO_EXTS
from .media import _pretty_filename_title, read_audio_tags

PLAYLISTS_FILE = DATA_DIR / "playlists.json"
_LOCK = threading.RLock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_track(raw: dict[str, Any], default_root: str = "") -> dict[str, Any]:
    root_id = str(raw.get("root_id") or default_root or "").strip()
    rel_path = str(raw.get("rel_path") or "").replace("\\", "/").strip("/")
    name = str(raw.get("name") or (Path(rel_path).name if rel_path else "Track"))
    title = str(raw.get("title") or _pretty_filename_title(name))
    artist = str(raw.get("artist") or "")
    album = str(raw.get("album") or raw.get("folder_album") or "")
    year = str(raw.get("year") or "")
    art_rel = str(raw.get("art_rel_path") or "").replace("\\", "/").strip("/")
    art_cache = str(raw.get("art_cache_file") or "")
    if not art_cache and album:
        cp = get_cached_art_path(album)
        if cp:
            art_cache = cp.name
    ext = str(raw.get("ext") or Path(name).suffix.lower() or ".mp3").lower()
    size = int(raw.get("size") or 0)
    return {
        "root_id": root_id,
        "rel_path": rel_path,
        "name": name,
        "title": title,
        "artist": artist,
        "album": album,
        "year": year,
        "art_rel_path": art_rel,
        "art_cache_file": art_cache,
        "has_art": bool(art_rel or art_cache),
        "size": size,
        "ext": ext,
    }


def _track_key(t: dict[str, Any]) -> str:
    return f"{(t.get('root_id') or '').lower()}::{(t.get('rel_path') or '').lower()}"


def _decorate_playlist(pl: dict[str, Any]) -> dict[str, Any]:
    tracks = pl.get("tracks") or []
    collage: list[dict[str, str]] = []
    seen_art: set[str] = set()
    for t in tracks:
        cf = t.get("art_cache_file") or ""
        rp = t.get("art_rel_path") or ""
        k = cf or f"{t.get('root_id','')}:{rp}"
        if (cf or rp) and k not in seen_art:
            seen_art.add(k)
            collage.append({"root_id": t.get("root_id", ""), "rel_path": rp, "cache_file": cf})
            if len(collage) >= 4:
                break
    art_rel = collage[0]["rel_path"] if collage else ""
    art_cache = collage[0]["cache_file"] if collage else ""
    art_root = collage[0]["root_id"] if collage else ""
    return {
        "id": pl["id"],
        "name": pl["name"],
        "created_at": pl.get("created_at", ""),
        "updated_at": pl.get("updated_at", ""),
        "track_count": len(tracks),
        "total_size": sum(int(t.get("size") or 0) for t in tracks),
        "art_root_id": art_root,
        "art_rel_path": art_rel,
        "art_cache_file": art_cache,
        "collage_arts": collage,
        "tracks": tracks,
    }


def _load_raw() -> dict[str, Any]:
    if not PLAYLISTS_FILE.is_file():
        return {"favorites": [], "playlists": []}
    try:
        data = json.loads(PLAYLISTS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"favorites": [], "playlists": []}
        data.setdefault("favorites", [])
        data.setdefault("playlists", [])
        return data
    except (OSError, json.JSONDecodeError):
        return {"favorites": [], "playlists": []}


def _save_raw(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PLAYLISTS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PLAYLISTS_FILE)


def list_playlists_payload() -> dict[str, Any]:
    with _LOCK:
        data = _load_raw()
        favs = data.get("favorites") or []
        pls = [_decorate_playlist(p) for p in (data.get("playlists") or [])]
        fav_pl = _decorate_playlist({
            "id": "favorites",
            "name": "Favorites",
            "created_at": "",
            "updated_at": "",
            "tracks": favs,
        })
        return {
            "favorites": favs,
            "favorites_playlist": fav_pl,
            "favorites_count": len(favs),
            "playlists": pls,
            "count": len(pls),
        }


def get_playlist_by_id(playlist_id: str) -> dict[str, Any] | None:
    with _LOCK:
        data = _load_raw()
        if playlist_id == "favorites":
            return _decorate_playlist({
                "id": "favorites",
                "name": "Favorites",
                "tracks": data.get("favorites") or [],
            })
        for p in data.get("playlists") or []:
            if p.get("id") == playlist_id:
                return _decorate_playlist(p)
        return None


def create_playlist(name: str, tracks: list[dict[str, Any]] | None = None, default_root: str = "") -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Playlist name cannot be empty")
    now = _now_iso()
    norm_tracks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in tracks or []:
        t = _normalize_track(raw, default_root=default_root)
        if not t["rel_path"]:
            continue
        k = _track_key(t)
        if k not in seen:
            seen.add(k)
            norm_tracks.append(t)

    pl = {
        "id": f"pl_{uuid.uuid4().hex[:8]}",
        "name": clean_name,
        "created_at": now,
        "updated_at": now,
        "tracks": norm_tracks,
    }
    with _LOCK:
        data = _load_raw()
        data["playlists"].insert(0, pl)
        _save_raw(data)
    return _decorate_playlist(pl)


def update_playlist(
    playlist_id: str,
    name: str | None = None,
    tracks: list[dict[str, Any]] | None = None,
    default_root: str = "",
) -> dict[str, Any]:
    with _LOCK:
        data = _load_raw()
        target = next((p for p in data["playlists"] if p["id"] == playlist_id), None)
        if not target:
            raise KeyError("Playlist not found")
        if name is not None:
            clean = name.strip()
            if not clean:
                raise ValueError("Playlist name cannot be empty")
            target["name"] = clean
        if tracks is not None:
            target["tracks"] = [_normalize_track(t, default_root=default_root) for t in tracks if t.get("rel_path")]
        target["updated_at"] = _now_iso()
        _save_raw(data)
        return _decorate_playlist(target)


def delete_playlist(playlist_id: str) -> bool:
    with _LOCK:
        data = _load_raw()
        before = len(data["playlists"])
        data["playlists"] = [p for p in data["playlists"] if p["id"] != playlist_id]
        if len(data["playlists"]) == before:
            return False
        _save_raw(data)
        return True


def add_tracks_to_playlist(
    playlist_id: str,
    tracks: list[dict[str, Any]],
    default_root: str = "",
) -> dict[str, Any]:
    with _LOCK:
        data = _load_raw()
        target = next((p for p in data["playlists"] if p["id"] == playlist_id), None)
        if not target:
            raise KeyError("Playlist not found")
        seen = {_track_key(t) for t in target.get("tracks") or []}
        added = 0
        for raw in tracks:
            t = _normalize_track(raw, default_root=default_root)
            if not t["rel_path"]:
                continue
            k = _track_key(t)
            if k not in seen:
                seen.add(k)
                target["tracks"].append(t)
                added += 1
        target["updated_at"] = _now_iso()
        _save_raw(data)
        res = _decorate_playlist(target)
        res["added"] = added
        return res


def remove_track_from_playlist(playlist_id: str, index: int) -> dict[str, Any]:
    with _LOCK:
        data = _load_raw()
        if playlist_id == "favorites":
            favs = data.get("favorites") or []
            if 0 <= index < len(favs):
                favs.pop(index)
                data["favorites"] = favs
                _save_raw(data)
            return _decorate_playlist({"id": "favorites", "name": "Favorites", "tracks": favs})
        target = next((p for p in data["playlists"] if p["id"] == playlist_id), None)
        if not target:
            raise KeyError("Playlist not found")
        if 0 <= index < len(target["tracks"]):
            target["tracks"].pop(index)
            target["updated_at"] = _now_iso()
            _save_raw(data)
        return _decorate_playlist(target)


def toggle_favorite(track: dict[str, Any], default_root: str = "") -> dict[str, Any]:
    t = _normalize_track(track, default_root=default_root)
    if not t["rel_path"]:
        raise ValueError("Track rel_path is required")
    key = _track_key(t)
    with _LOCK:
        data = _load_raw()
        favs = data.get("favorites") or []
        idx = next((i for i, existing in enumerate(favs) if _track_key(existing) == key), -1)
        if idx >= 0:
            favs.pop(idx)
            favorited = False
        else:
            favs.insert(0, t)
            favorited = True
        data["favorites"] = favs
        _save_raw(data)
        return {"favorited": favorited, "favorites_count": len(favs), "favorites": favs}


def export_playlist_m3u(playlist_id: str, base_url: str) -> tuple[str, str]:
    pl = get_playlist_by_id(playlist_id)
    if not pl:
        raise KeyError("Playlist not found")
    lines = ["#EXTM3U", f"#PLAYLIST:{pl['name']}"]
    for t in pl.get("tracks") or []:
        artist = t.get("artist") or ""
        title = t.get("title") or t.get("name") or "Track"
        disp = f"{artist} - {title}" if artist else title
        lines.append(f"#EXTINF:-1,{disp}")
        root_id = t.get("root_id") or ""
        rel_path = (t.get("rel_path") or "").replace("\\", "/")
        if root_id and rel_path:
            enc_rel = urllib.parse.quote(rel_path, safe="/")
            lines.append(f"{base_url.rstrip('/')}/upnp/media/{urllib.parse.quote(root_id)}/{enc_rel}")
    safe_fname = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in pl["name"]).strip() or "playlist"
    return f"{safe_fname}.m3u8", "\n".join(lines) + "\n"


def import_m3u_playlist(name: str, m3u_text: str, default_root_id: str = "") -> dict[str, Any]:
    """Import an .m3u / .m3u8 playlist (supports local paths, relative paths, or HomeLAN URLs)."""
    roots = list_storage_roots()
    root_paths: list[tuple[str, Path]] = []
    # Prefer default_root_id first, then pinned shares, then fixed drives
    ordered = sorted(
        roots,
        key=lambda r: (
            0 if r.get("id") == default_root_id else (1 if r.get("kind") == "pinned" else 2),
            -len(str(r.get("path") or "")),
        ),
    )
    for r in ordered:
        if r.get("mounted", True) and r.get("path"):
            try:
                root_paths.append((r["id"], Path(r["path"]).resolve()))
            except OSError:
                continue

    tracks: list[dict[str, Any]] = []
    pending_title = ""
    for raw_line in (m3u_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            parts = line.split(",", 1)
            pending_title = parts[1].strip() if len(parts) > 1 else ""
            continue
        if line.startswith("#"):
            continue

        resolved_root = ""
        resolved_rel = ""
        resolved_path: Path | None = None

        # Case 1: HomeLAN /upnp/media/<root_id>/<rel_path> URL
        if "/upnp/media/" in line:
            after = line.split("/upnp/media/", 1)[1]
            if "/" in after:
                r_id, r_rel = after.split("/", 1)
                r_id = urllib.parse.unquote(r_id)
                r_rel = urllib.parse.unquote(r_rel)
                try:
                    _, p = safe_resolve(r_id, r_rel)
                    if p.is_file():
                        resolved_root, resolved_rel, resolved_path = r_id, r_rel, p
                except Exception:
                    pass

        # Case 2: Absolute or relative filesystem path
        if not resolved_path:
            cand_str = urllib.parse.unquote(line.replace("file:///", "").replace("file://", ""))
            cand = Path(cand_str)
            if cand.is_absolute() and cand.is_file():
                try:
                    cand_res = cand.resolve()
                    for rid, rp in root_paths:
                        try:
                            rel = str(cand_res.relative_to(rp)).replace("\\", "/")
                            resolved_root, resolved_rel, resolved_path = rid, rel, cand_res
                            break
                        except ValueError:
                            continue
                except OSError:
                    pass
            elif not cand.is_absolute():
                for rid, rp in root_paths:
                    try:
                        p = (rp / cand_str.replace("\\", "/")).resolve()
                        if p.is_file() and str(p).lower().startswith(str(rp).lower()):
                            rel = str(p.relative_to(rp)).replace("\\", "/")
                            resolved_root, resolved_rel, resolved_path = rid, rel, p
                            break
                    except OSError:
                        continue

        if resolved_path and resolved_path.suffix.lower() in AUDIO_EXTS:
            tags = read_audio_tags(resolved_path)
            st_size = resolved_path.stat().st_size
            alb_name = tags.get("album") or resolved_path.parent.name
            cp = get_cached_art_path(alb_name)
            tracks.append({
                "root_id": resolved_root,
                "rel_path": resolved_rel,
                "name": resolved_path.name,
                "title": tags.get("title") or pending_title or _pretty_filename_title(resolved_path.name),
                "artist": tags.get("artist") or "",
                "album": alb_name,
                "year": tags.get("year") or "",
                "art_cache_file": cp.name if cp else "",
                "art_rel_path": "" if cp else resolved_rel,
                "size": st_size,
                "ext": resolved_path.suffix.lower(),
            })
        pending_title = ""

    pl = create_playlist(name or "Imported Playlist", tracks=tracks, default_root=default_root_id)
    pl["imported_count"] = len(tracks)
    return pl
