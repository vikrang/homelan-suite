from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import struct
import threading
import time
import uuid
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import formatdate
from pathlib import Path
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

from .config import DATA_DIR, get_all_active_ipv4_interfaces, state_manager
from .cover_fetcher import get_cached_artist_art_path, get_custom_or_cached_art_path, normalize_art_key
from .files import AUDIO_EXTS, IMAGE_EXTS, SEARCH_SKIP_DIRS, VIDEO_EXTS, classify_file
from .media_tags import clear_art_cache, extract_audio_metadata, extract_embedded_art, find_folder_cover

DLNA_META_CACHE_FILE = DATA_DIR / "dlna_meta_cache.json"

_COMPILATION_DIR_NAMES = {
    "80s", "90s", "1990-2003", "2003-2008", "2008 onwards",
    "new songs 2010", "rajini hits", "hariharan", "gaana",
    "bgms", "dramas", "hindi", "misc music", "movie songs",
    "collections", "compilations", "favorites", "favourites", "music",
}

SSDP_MCAST_GRP = "239.255.255.250"
SSDP_PORT = 1900
SSDP_MAX_AGE = 1800
SSDP_NOTIFY_INTERVAL = 60.0

_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _xml_clean(text: Any) -> str:
    return _XML_ILLEGAL_RE.sub("", str(text or ""))


def _xml_esc(text: Any) -> str:
    return xml_escape(_xml_clean(text), {'"': "&quot;", "'": "&apos;"})


def _short_id(prefix: str, key: str) -> str:
    digest = hashlib.sha1(key.encode("utf-8", errors="replace")).hexdigest()[:14]
    return f"{prefix}_{digest}"


def _format_dlna_duration(seconds: float) -> str:
    if not seconds or seconds <= 0:
        return ""
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    m = (total_s // 60) % 60
    h = total_s // 3600
    return f"{h}:{m:02d}:{s:02d}.{ms:03d}"


def _ip_in_subnet(ip: str, iface_ip: str, netmask: str) -> bool:
    try:
        ip_i = struct.unpack("!I", socket.inet_aton(ip))[0]
        if_i = struct.unpack("!I", socket.inet_aton(iface_ip))[0]
        nm_i = struct.unpack("!I", socket.inet_aton(netmask))[0]
        return (ip_i & nm_i) == (if_i & nm_i)
    except OSError:
        return False


def _pick_local_ip_for_peer(peer_ip: str) -> str:
    if peer_ip.startswith("127."):
        return "127.0.0.1"
    ifaces = get_all_active_ipv4_interfaces()
    for info in ifaces:
        if info["ip"] == peer_ip:
            return info["ip"]
    for info in ifaces:
        if _ip_in_subnet(peer_ip, info["ip"], info["netmask"]):
            return info["ip"]
    return state_manager.get("ip") or (ifaces[0]["ip"] if ifaces else "127.0.0.1")


def _art_ext_for_mime(mime: str) -> str:
    m = (mime or "").lower()
    if "png" in m:
        return "png"
    if "webp" in m:
        return "webp"
    if "gif" in m:
        return "gif"
    return "jpg"


def _dlna_art_profile(mime: str) -> str:
    m = (mime or "").lower()
    if "png" in m:
        return "PNG_TN"
    return "JPEG_TN"


def generate_server_icon_png(size: int = 48) -> bytes:
    """Generate a crisp pure-Python PNG icon (no Pillow dependency) for UPnP device.xml."""
    w = h = size
    rows = bytearray()
    cx = cy = (size - 1) / 2.0
    r_outer = size * 0.45
    r_inner = size * 0.16
    for y in range(h):
        rows.append(0)  # PNG filter type 0 (None)
        for x in range(w):
            dx = x - cx
            dy = y - cy
            dist = (dx * dx + dy * dy) ** 0.5
            if dist <= r_outer:
                # Vinyl / media hub disc aesthetic in HomeLAN slate-blue
                if dist <= r_inner:
                    r, g, b, a = 245, 248, 252, 255
                elif abs(dist - r_outer * 0.62) < 1.3:
                    r, g, b, a = 155, 192, 226, 255
                else:
                    r, g, b, a = 78, 107, 136, 255
            else:
                r, g, b, a = 0, 0, 0, 0
            rows.extend((r, g, b, a))

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


_SERVER_ICON_PNG = generate_server_icon_png(48)


@dataclass
class MediaItem:
    item_id: str
    lib_id: str
    lib_name: str
    path: Path
    rel_path: str
    folder_rel: str
    name: str
    category: str  # audio | video | image
    mime: str
    size: int
    mtime: float
    title: str
    artist: str = ""
    album_artist: str = ""
    album: str = ""
    genre: str = ""
    year: str = ""
    track_num: int = 0
    disc_num: int = 0
    duration_sec: float = 0.0
    art_id: str = ""
    art_mime: str = ""


@dataclass
class ContainerNode:
    container_id: str
    parent_id: str
    title: str
    upnp_class: str = "object.container.storageFolder"
    art_id: str = ""
    art_mime: str = ""
    artist: str = ""
    genre: str = ""
    subtitle: str = ""
    children_containers: list[str] = field(default_factory=list)
    children_items: list[str] = field(default_factory=list)


class MediaLibraryIndex:
    """
    In-memory categorized index of all configured HomeLAN Media Server libraries.
    Builds folder trees, Artist/Album/Genre categories, and album art mappings
    for UPnP/DLNA (VLC, Kodi, Smart TVs), M3U8/XSPF playlists, and the Web UI.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._system_update_id = 1
        self._scanning = False
        self._last_scan_iso = ""
        self._scan_duration_ms = 0
        self._containers: dict[str, ContainerNode] = {}
        self._items: dict[str, MediaItem] = {}
        # art_id -> ("file", Path, mime) | ("embedded", Path, mime)
        self._art_sources: dict[str, tuple[str, Path, str]] = {}
        self._stats: dict[str, Any] = {
            "libraries": 0,
            "audio": 0,
            "video": 0,
            "image": 0,
            "total_items": 0,
            "albums": 0,
            "artists": 0,
            "genres": 0,
            "folders": 0,
            "with_art": 0,
        }
        self._meta_cache: dict[str, dict[str, Any]] = self._load_meta_cache()
        self._build_empty_tree()

    @staticmethod
    def _load_meta_cache() -> dict[str, dict[str, Any]]:
        try:
            if DLNA_META_CACHE_FILE.is_file():
                raw = json.loads(DLNA_META_CACHE_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
        except (OSError, json.JSONDecodeError):
            pass
        return {}

    @staticmethod
    def _save_meta_cache(cache: dict[str, dict[str, Any]]) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = DLNA_META_CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
            tmp.replace(DLNA_META_CACHE_FILE)
        except OSError:
            pass

    def _build_empty_tree(self) -> None:
        root = ContainerNode("0", "-1", "HomeLAN Media")
        lib_c = ContainerNode("lib", "0", "Folders & Libraries")
        music_c = ContainerNode("music", "0", "Music")
        root.children_containers = ["music", "lib"]
        self._containers = {"0": root, "lib": lib_c, "music": music_c}
        self._items = {}
        self._art_sources = {}

    @property
    def system_update_id(self) -> int:
        with self._lock:
            return self._system_update_id

    def get_stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                **self._stats,
                "system_update_id": self._system_update_id,
                "scanning": self._scanning,
                "last_scan": self._last_scan_iso,
                "scan_duration_ms": self._scan_duration_ms,
            }

    def rebuild(self, clear_caches: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._scanning:
                return self.get_stats()
            self._scanning = True

        t0 = time.monotonic()
        if clear_caches:
            clear_art_cache()
            meta_cache: dict[str, dict[str, Any]] = {}
        else:
            meta_cache = dict(self._meta_cache)
        new_meta_cache: dict[str, dict[str, Any]] = {}
        cache_dirty = clear_caches

        try:
            libraries = state_manager.get_effective_media_libraries()
            containers: dict[str, ContainerNode] = {}
            items: dict[str, MediaItem] = {}
            art_sources: dict[str, tuple[str, Path, str]] = {}

            def _register_file_art(img_path: Path) -> tuple[str, str]:
                _, mime = classify_file(img_path.name, False)
                if not mime.startswith("image/"):
                    mime = "image/jpeg"
                aid = _short_id("artf", str(img_path))
                art_sources[aid] = ("file", img_path, mime)
                return aid, mime

            def _register_embedded_art(audio_path: Path, mime: str) -> tuple[str, str]:
                m = mime if mime and mime.startswith("image/") else "image/jpeg"
                aid = _short_id("arte", str(audio_path))
                art_sources[aid] = ("embedded", audio_path, m)
                return aid, m

            root = ContainerNode("0", "-1", "HomeLAN Media")
            lib_root_node = ContainerNode("lib", "0", "Folders & Libraries")
            music_node = ContainerNode("music", "0", "Music")
            music_folders_node = ContainerNode("music:folders", "music", "Music Folders")
            music_albums_node = ContainerNode("music:albums", "music", "Albums")
            music_artists_node = ContainerNode("music:artists", "music", "Artists")
            music_genres_node = ContainerNode("music:genres", "music", "Genres")
            music_all_node = ContainerNode("music:all", "music", "All Tracks")
            music_recent_node = ContainerNode("music:recent", "music", "Recently Added")

            videos_node = ContainerNode("videos", "0", "Videos")
            videos_folders_node = ContainerNode("videos:folders", "videos", "Video Folders")
            videos_all_node = ContainerNode("videos:all", "videos", "All Videos")
            videos_recent_node = ContainerNode("videos:recent", "videos", "Recently Added Videos")

            photos_node = ContainerNode("photos", "0", "Photos")
            photos_folders_node = ContainerNode("photos:folders", "photos", "Photo Folders")
            photos_all_node = ContainerNode("photos:all", "photos", "All Photos")

            containers["0"] = root
            containers["lib"] = lib_root_node
            containers["music"] = music_node
            containers["music:folders"] = music_folders_node
            containers["music:albums"] = music_albums_node
            containers["music:artists"] = music_artists_node
            containers["music:genres"] = music_genres_node
            containers["music:all"] = music_all_node
            containers["music:recent"] = music_recent_node
            containers["videos"] = videos_node
            containers["videos:folders"] = videos_folders_node
            containers["videos:all"] = videos_all_node
            containers["videos:recent"] = videos_recent_node
            containers["photos"] = photos_node
            containers["photos:folders"] = photos_folders_node
            containers["photos:all"] = photos_all_node

            folder_cover_cache: dict[str, tuple[str, str]] = {}

            def _get_folder_art(folder: Path, stop_at: Path) -> tuple[str, str]:
                key = str(folder)
                if key in folder_cover_cache:
                    return folder_cover_cache[key]
                cov = find_folder_cover(folder, stop_at=stop_at)
                res = _register_file_art(cov) if cov else ("", "")
                folder_cover_cache[key] = res
                return res

            audio_items: list[MediaItem] = []
            video_items: list[MediaItem] = []
            photo_items: list[MediaItem] = []
            total_folders = 0

            # Scan each configured media library
            for lib in libraries:
                lib_id = lib["id"]
                lib_name = lib["name"]
                lib_path = Path(lib["path"])
                if not lib_path.is_dir():
                    continue
                mtype = lib.get("media_type", "all")
                allowed_exts: set[str] = set()
                if mtype in ("all", "audio"):
                    allowed_exts |= AUDIO_EXTS
                if mtype in ("all", "video"):
                    allowed_exts |= VIDEO_EXTS
                if mtype in ("all", "image"):
                    allowed_exts |= IMAGE_EXTS

                # Build directory tree for this library
                lib_cid = f"lib:{lib_id}"
                lib_node = ContainerNode(lib_cid, "lib", lib_name, subtitle=str(lib_path))
                containers[lib_cid] = lib_node
                lib_root_node.children_containers.append(lib_cid)

                dir_nodes: dict[str, ContainerNode] = {"": lib_node}
                lib_has_audio = False
                lib_has_video = False
                lib_has_photo = False

                def _ensure_dir_node(rel_dir: str) -> ContainerNode:
                    nonlocal total_folders
                    if rel_dir in dir_nodes:
                        return dir_nodes[rel_dir]
                    parts = rel_dir.split("/")
                    parent_rel = "/".join(parts[:-1])
                    parent_node = _ensure_dir_node(parent_rel)
                    cid = _short_id("dir", f"{lib_id}/{rel_dir}")
                    node = ContainerNode(cid, parent_node.container_id, parts[-1], subtitle=rel_dir)
                    containers[cid] = node
                    parent_node.children_containers.append(cid)
                    dir_nodes[rel_dir] = node
                    total_folders += 1
                    return node

                # Walk directory safely up to depth 10
                stack: list[tuple[Path, str, int]] = [(lib_path, "", 0)]
                max_depth = 10
                while stack:
                    curr_dir, rel_dir, depth = stack.pop()
                    if depth > max_depth:
                        continue
                    try:
                        entries = list(os.scandir(curr_dir))
                    except (PermissionError, OSError):
                        continue

                    entries.sort(key=lambda e: e.name.lower())
                    sub_dirs: list[tuple[Path, str]] = []
                    audio_batch: list[tuple[os.DirEntry[str], os.stat_result, str, dict[str, Any]]] = []
                    other_batch: list[tuple[os.DirEntry[str], os.stat_result, str, str]] = []

                    for entry in entries:
                        name_low = entry.name.lower()
                        if name_low.startswith("."):
                            continue
                        try:
                            is_dir = entry.is_dir(follow_symlinks=True)
                        except OSError:
                            continue
                        if is_dir:
                            if name_low not in SEARCH_SKIP_DIRS and depth < max_depth:
                                sub_rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
                                sub_dirs.append((Path(entry.path), sub_rel))
                            continue

                        ext = Path(entry.name).suffix.lower()
                        if ext not in allowed_exts:
                            continue
                        try:
                            st = entry.stat(follow_symlinks=True)
                        except OSError:
                            continue

                        cat, mime = classify_file(entry.name, False)
                        if cat not in ("audio", "video", "image"):
                            continue

                        # Skip standalone cover.jpg/folder.jpg from cluttering audio-only libraries
                        if mtype == "audio" and cat != "audio":
                            continue

                        if cat == "audio":
                            entry_path = Path(entry.path)
                            cache_key = str(entry_path)
                            mtime_i = int(st.st_mtime)
                            cached_rec = meta_cache.get(cache_key)
                            if (
                                isinstance(cached_rec, dict)
                                and cached_rec.get("s") == st.st_size
                                and cached_rec.get("m") == mtime_i
                                and isinstance(cached_rec.get("d"), dict)
                            ):
                                meta = cached_rec["d"]
                            else:
                                meta = extract_audio_metadata(entry_path, lib_path)
                                cache_dirty = True
                            new_meta_cache[cache_key] = {"s": st.st_size, "m": mtime_i, "d": meta}
                            audio_batch.append((entry, st, mime, meta))
                        else:
                            other_batch.append((entry, st, cat, mime))

                    folder_art_id, folder_art_mime = _get_folder_art(curr_dir, lib_path)

                    # Detect multi-album compilation folders (e.g. 2003-2008, Rajini hits, 1990-2003):
                    # NEVER stamp a compilation folder's generic Folder.jpg onto unrelated albums inside it!
                    distinct_dir_albums = {
                        m["album"].strip().lower()
                        for _, _, _, m in audio_batch
                        if m.get("album") and m["album"].strip().lower() not in ("", "unknown album")
                    }
                    is_multi_album_dir = (
                        curr_dir == lib_path
                        or curr_dir.name.lower() in _COMPILATION_DIR_NAMES
                        or len(distinct_dir_albums) >= 2
                    )

                    for entry, st, mime, meta in audio_batch:
                        entry_path = Path(entry.path)
                        entry_rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
                        item_id = _short_id("itm", f"{lib_id}/{entry_rel}")

                        art_id, art_mime = "", ""
                        alb_title = (meta.get("album") or "").strip()
                        cached_alb_art = get_custom_or_cached_art_path(alb_title) if alb_title else None
                        if cached_alb_art:
                            art_id, art_mime = _register_file_art(cached_alb_art)
                        elif meta.get("has_embedded_art"):
                            art_id, art_mime = _register_embedded_art(entry_path, meta.get("art_mime", ""))
                        elif not is_multi_album_dir and folder_art_id:
                            art_id, art_mime = folder_art_id, folder_art_mime

                        item = MediaItem(
                            item_id=item_id,
                            lib_id=lib_id,
                            lib_name=lib_name,
                            path=entry_path,
                            rel_path=entry_rel,
                            folder_rel=rel_dir,
                            name=entry.name,
                            category="audio",
                            mime=mime,
                            size=st.st_size,
                            mtime=st.st_mtime,
                            title=meta["title"],
                            artist=meta["artist"],
                            album_artist=meta["album_artist"],
                            album=meta["album"],
                            genre=meta["genre"],
                            year=meta["year"],
                            track_num=meta["track_num"],
                            disc_num=meta["disc_num"],
                            duration_sec=meta["duration_sec"],
                            art_id=art_id,
                            art_mime=art_mime,
                        )
                        audio_items.append(item)
                        lib_has_audio = True
                        items[item_id] = item
                        dnode = _ensure_dir_node(rel_dir)
                        dnode.children_items.append(item_id)
                        if not dnode.art_id and item.art_id:
                            dnode.art_id = item.art_id
                            dnode.art_mime = item.art_mime

                    for entry, st, cat, mime in other_batch:
                        entry_path = Path(entry.path)
                        entry_rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
                        item_id = _short_id("itm", f"{lib_id}/{entry_rel}")

                        if cat == "video":
                            item = MediaItem(
                                item_id=item_id,
                                lib_id=lib_id,
                                lib_name=lib_name,
                                path=entry_path,
                                rel_path=entry_rel,
                                folder_rel=rel_dir,
                                name=entry.name,
                                category="video",
                                mime=mime,
                                size=st.st_size,
                                mtime=st.st_mtime,
                                title=entry_path.stem,
                                album=curr_dir.name if rel_dir else lib_name,
                                art_id=folder_art_id,
                                art_mime=folder_art_mime,
                            )
                            video_items.append(item)
                            lib_has_video = True
                        else:
                            img_aid, img_amime = _register_file_art(entry_path)
                            item = MediaItem(
                                item_id=item_id,
                                lib_id=lib_id,
                                lib_name=lib_name,
                                path=entry_path,
                                rel_path=entry_rel,
                                folder_rel=rel_dir,
                                name=entry.name,
                                category="image",
                                mime=mime,
                                size=st.st_size,
                                mtime=st.st_mtime,
                                title=entry_path.stem,
                                album=curr_dir.name if rel_dir else lib_name,
                                art_id=img_aid,
                                art_mime=img_amime,
                            )
                            photo_items.append(item)
                            lib_has_photo = True

                        items[item_id] = item
                        dnode = _ensure_dir_node(rel_dir)
                        dnode.children_items.append(item_id)
                        if not dnode.art_id and item.art_id:
                            dnode.art_id = item.art_id
                            dnode.art_mime = item.art_mime

                    # Push subdirectories in reverse alphabetical order so stack pops alphabetically
                    for sp, sr in reversed(sub_dirs):
                        stack.append((sp, sr, depth + 1))

                # Sort children inside each directory node and propagate cover art upwards
                sorted_rels = sorted(dir_nodes.keys(), key=lambda r: r.count("/"), reverse=True)
                for r in sorted_rels:
                    dn = dir_nodes[r]
                    dn.children_containers.sort(key=lambda cid: containers[cid].title.lower())
                    dn.children_items.sort(
                        key=lambda iid: (
                            items[iid].disc_num or 999,
                            items[iid].track_num or 9999,
                            items[iid].name.lower(),
                        )
                    )
                    custom_dir_art = get_custom_or_cached_art_path(container_id=dn.container_id)
                    if custom_dir_art:
                        dn.art_id, dn.art_mime = _register_file_art(custom_dir_art)
                    elif not dn.art_id:
                        f_art, f_mime = _get_folder_art(lib_path / r if r else lib_path, lib_path)
                        if f_art:
                            dn.art_id, dn.art_mime = f_art, f_mime
                        else:
                            for child_cid in dn.children_containers:
                                if containers[child_cid].art_id:
                                    dn.art_id = containers[child_cid].art_id
                                    dn.art_mime = containers[child_cid].art_mime
                                    break
                    if dn.art_id and r:
                        parent_rel = "/".join(r.split("/")[:-1])
                        pnode = dir_nodes.get(parent_rel)
                        if pnode and not pnode.art_id:
                            pnode.art_id = dn.art_id
                            pnode.art_mime = dn.art_mime

                if lib_has_audio:
                    music_folders_node.children_containers.append(lib_cid)
                if lib_has_video:
                    videos_folders_node.children_containers.append(lib_cid)
                if lib_has_photo:
                    photos_folders_node.children_containers.append(lib_cid)

            # ---- Build Categorized Music Containers ----
            # Group by Album (album name + album_artist fallback for uniqueness)
            albums_map: dict[str, list[MediaItem]] = {}
            artists_map: dict[str, list[MediaItem]] = {}
            genres_map: dict[str, list[MediaItem]] = {}

            for it in audio_items:
                alb_key = it.album.strip() or "Unknown Album"
                albums_map.setdefault(alb_key, []).append(it)
                art_key = (it.album_artist or it.artist).strip() or "Unknown Artist"
                artists_map.setdefault(art_key, []).append(it)
                gen_key = it.genre.strip() or "Music"
                genres_map.setdefault(gen_key, []).append(it)

            # Albums
            for alb_name in sorted(albums_map.keys(), key=lambda s: s.lower()):
                tracks = sorted(
                    albums_map[alb_name],
                    key=lambda x: (x.disc_num or 999, x.track_num or 9999, x.title.lower()),
                )
                cid = _short_id("malb", alb_name.lower())
                custom_or_cached = get_custom_or_cached_art_path(alb_name, container_id=cid)
                if custom_or_cached:
                    first_art = _register_file_art(custom_or_cached)
                else:
                    first_art = next(((t.art_id, t.art_mime) for t in tracks if t.art_id), ("", ""))
                artists_in_alb = {t.artist for t in tracks if t.artist and t.artist != "Unknown Artist"}
                alb_artist = next(iter(artists_in_alb)) if len(artists_in_alb) == 1 else (
                    "Various Artists" if len(artists_in_alb) > 1 else tracks[0].artist
                )
                node = ContainerNode(
                    container_id=cid,
                    parent_id="music:albums",
                    title=alb_name,
                    upnp_class="object.container.album.musicAlbum",
                    art_id=first_art[0],
                    art_mime=first_art[1],
                    artist=alb_artist,
                    genre=tracks[0].genre,
                    subtitle=alb_artist,
                    children_items=[t.item_id for t in tracks],
                )
                containers[cid] = node
                music_albums_node.children_containers.append(cid)

            # Artists (with sub-albums if artist has >1 album, or direct tracks if 1 album)
            for artist_name in sorted(artists_map.keys(), key=lambda s: s.lower()):
                tracks = artists_map[artist_name]
                cid = _short_id("mart", artist_name.lower())
                custom_artist_art = get_custom_or_cached_art_path(container_id=cid) or get_cached_artist_art_path(artist_name)
                if custom_artist_art:
                    first_art = _register_file_art(custom_artist_art)
                else:
                    first_art = next(((t.art_id, t.art_mime) for t in tracks if t.art_id), ("", ""))
                by_alb: dict[str, list[MediaItem]] = {}
                for t in tracks:
                    by_alb.setdefault(t.album or "Unknown Album", []).append(t)

                node = ContainerNode(
                    container_id=cid,
                    parent_id="music:artists",
                    title=artist_name,
                    upnp_class="object.container.person.musicArtist",
                    art_id=first_art[0],
                    art_mime=first_art[1],
                    artist=artist_name,
                    subtitle=f"{len(by_alb)} album(s) • {len(tracks)} track(s)",
                )
                if len(by_alb) > 1:
                    for alb_name in sorted(by_alb.keys(), key=lambda s: s.lower()):
                        atracks = sorted(
                            by_alb[alb_name],
                            key=lambda x: (x.disc_num or 999, x.track_num or 9999, x.title.lower()),
                        )
                        sub_cid = _short_id("maa", f"{artist_name.lower()}::{alb_name.lower()}")
                        sub_cached = get_custom_or_cached_art_path(alb_name, container_id=sub_cid)
                        if sub_cached:
                            sub_art = _register_file_art(sub_cached)
                        else:
                            sub_art = next(((t.art_id, t.art_mime) for t in atracks if t.art_id), ("", ""))
                        sub_node = ContainerNode(
                            container_id=sub_cid,
                            parent_id=cid,
                            title=alb_name,
                            upnp_class="object.container.album.musicAlbum",
                            art_id=sub_art[0],
                            art_mime=sub_art[1],
                            artist=artist_name,
                            subtitle=artist_name,
                            children_items=[t.item_id for t in atracks],
                        )
                        containers[sub_cid] = sub_node
                        node.children_containers.append(sub_cid)
                else:
                    ordered = sorted(
                        tracks,
                        key=lambda x: (x.disc_num or 999, x.track_num or 9999, x.title.lower()),
                    )
                    node.children_items = [t.item_id for t in ordered]

                containers[cid] = node
                music_artists_node.children_containers.append(cid)

            # Genres
            for genre_name in sorted(genres_map.keys(), key=lambda s: s.lower()):
                tracks = sorted(
                    genres_map[genre_name],
                    key=lambda x: (x.artist.lower(), x.album.lower(), x.disc_num or 999, x.track_num or 9999, x.title.lower()),
                )
                cid = _short_id("mgen", genre_name.lower())
                first_art = next(((t.art_id, t.art_mime) for t in tracks if t.art_id), ("", ""))
                node = ContainerNode(
                    container_id=cid,
                    parent_id="music:genres",
                    title=genre_name,
                    upnp_class="object.container.genre.musicGenre",
                    art_id=first_art[0],
                    art_mime=first_art[1],
                    genre=genre_name,
                    subtitle=f"{len(tracks)} track(s)",
                    children_items=[t.item_id for t in tracks],
                )
                containers[cid] = node
                music_genres_node.children_containers.append(cid)

            # All Tracks & Recently Added
            audio_sorted = sorted(
                audio_items,
                key=lambda x: (x.artist.lower(), x.album.lower(), x.disc_num or 999, x.track_num or 9999, x.title.lower()),
            )
            music_all_node.children_items = [t.item_id for t in audio_sorted]
            audio_recent = sorted(audio_items, key=lambda x: x.mtime, reverse=True)[:120]
            music_recent_node.children_items = [t.item_id for t in audio_recent]

            music_node.children_containers = [
                "music:folders",
                "music:albums",
                "music:artists",
                "music:genres",
                "music:all",
                "music:recent",
            ]
            # Assign cover art to top-level Music category if available
            first_music_art = next(((t.art_id, t.art_mime) for t in audio_items if t.art_id), ("", ""))
            if first_music_art[0]:
                music_node.art_id, music_node.art_mime = first_music_art

            # Videos & Photos
            videos_all_node.children_items = [v.item_id for v in sorted(video_items, key=lambda x: x.title.lower())]
            videos_recent_node.children_items = [v.item_id for v in sorted(video_items, key=lambda x: x.mtime, reverse=True)[:100]]
            videos_node.children_containers = ["videos:folders", "videos:all", "videos:recent"]

            photos_all_node.children_items = [p.item_id for p in sorted(photo_items, key=lambda x: x.mtime, reverse=True)]
            photos_node.children_containers = ["photos:folders", "photos:all"]

            # Assemble Root children cleanly
            root_children = ["music", "lib"]
            if video_items:
                root_children.append("videos")
            if photo_items:
                root_children.append("photos")
            root.children_containers = root_children

            with_art = sum(1 for it in items.values() if it.art_id)
            elapsed_ms = int((time.monotonic() - t0) * 1000)

            if cache_dirty or len(new_meta_cache) != len(meta_cache):
                self._save_meta_cache(new_meta_cache)

            with self._lock:
                self._meta_cache = new_meta_cache
                self._containers = containers
                self._items = items
                self._art_sources = art_sources
                self._system_update_id += 1
                self._last_scan_iso = datetime.now(timezone.utc).isoformat()
                self._scan_duration_ms = elapsed_ms
                self._stats = {
                    "libraries": len(libraries),
                    "audio": len(audio_items),
                    "video": len(video_items),
                    "image": len(photo_items),
                    "total_items": len(items),
                    "albums": len(albums_map),
                    "artists": len(artists_map),
                    "genres": len(genres_map),
                    "folders": total_folders,
                    "with_art": with_art,
                }
                return self.get_stats()
        finally:
            with self._lock:
                self._scanning = False

    def get_container(self, container_id: str) -> ContainerNode | None:
        with self._lock:
            return self._containers.get(container_id)

    def get_item(self, item_id: str) -> MediaItem | None:
        with self._lock:
            return self._items.get(item_id)

    def get_art_bytes(self, art_id: str) -> tuple[bytes, str] | None:
        # Strip optional extension (e.g., artf_xxx.jpg -> artf_xxx)
        clean_id = art_id.split(".", 1)[0]
        with self._lock:
            src = self._art_sources.get(clean_id)
        if not src:
            return None
        kind, path, mime = src
        if kind == "file":
            try:
                return path.read_bytes(), mime
            except OSError:
                return None
        if kind == "embedded":
            return extract_embedded_art(path)
        return None

    def update_container_art(
        self,
        container_id: str = "",
        album_title: str = "",
        img_path: Path | None = None,
        mime: str = "image/jpeg",
    ) -> tuple[str, str]:
        """Update album/artist/folder cover art live in memory without requiring a full rescan."""
        with self._lock:
            art_id = ""
            art_mime = ""
            if img_path is not None and img_path.is_file():
                art_mime = mime if mime and mime.startswith("image/") else "image/jpeg"
                art_id = _short_id("artf", f"{img_path}:{time.time_ns()}")
                self._art_sources[art_id] = ("file", img_path, art_mime)

            norm_title = normalize_art_key(album_title) if album_title else ""
            if container_id and container_id in self._containers:
                c = self._containers[container_id]
                c.art_id = art_id
                c.art_mime = art_mime
                for iid in c.children_items:
                    it = self._items.get(iid)
                    if it and it.category == "audio":
                        it.art_id = art_id
                        it.art_mime = art_mime

            if norm_title:
                for c in self._containers.values():
                    if c.upnp_class == "object.container.album.musicAlbum" and normalize_art_key(c.title) == norm_title:
                        c.art_id = art_id
                        c.art_mime = art_mime
                for it in self._items.values():
                    if it.category == "audio" and normalize_art_key(it.album) == norm_title:
                        it.art_id = art_id
                        it.art_mime = art_mime

            self._system_update_id += 1
            return art_id, art_mime

    def child_count(self, node: ContainerNode) -> int:
        return len(node.children_containers) + len(node.children_items)

    def browse(
        self,
        object_id: str,
        browse_flag: str = "BrowseDirectChildren",
        starting_index: int = 0,
        requested_count: int = 0,
    ) -> tuple[list[ContainerNode | MediaItem], int, int]:
        with self._lock:
            oid = (object_id or "0").strip()
            if browse_flag == "BrowseMetadata":
                if oid in self._containers:
                    return [self._containers[oid]], 1, self._system_update_id
                if oid in self._items:
                    return [self._items[oid]], 1, self._system_update_id
                return [], 0, self._system_update_id

            node = self._containers.get(oid)
            if not node:
                return [], 0, self._system_update_id

            all_entries: list[ContainerNode | MediaItem] = []
            for cid in node.children_containers:
                c = self._containers.get(cid)
                if c:
                    all_entries.append(c)
            for iid in node.children_items:
                it = self._items.get(iid)
                if it:
                    all_entries.append(it)

            total = len(all_entries)
            start = max(0, int(starting_index or 0))
            count = int(requested_count or 0)
            # UPnP ContentDirectory spec: RequestedCount == 0 means return ALL remaining matches
            sliced = all_entries[start:] if count <= 0 else all_entries[start : start + count]
            return sliced, total, self._system_update_id

    def search(
        self,
        container_id: str,
        search_criteria: str,
        starting_index: int = 0,
        requested_count: int = 0,
    ) -> tuple[list[MediaItem], int, int]:
        with self._lock:
            crit = (search_criteria or "*").strip()
            want_cat = None
            crit_low = crit.lower()
            if "audioitem" in crit_low:
                want_cat = "audio"
            elif "videoitem" in crit_low:
                want_cat = "video"
            elif "imageitem" in crit_low:
                want_cat = "image"

            # Extract quoted search term if present (e.g. dc:title contains "foo")
            term = ""
            m = re.search(r'(?:contains|=)\s*"([^"]+)"', crit, re.IGNORECASE)
            if m and not m.group(1).startswith("object."):
                term = m.group(1).strip().lower()

            pool = self.collect_items_for_container(container_id or "0")
            matches: list[MediaItem] = []
            for it in pool:
                if want_cat and it.category != want_cat:
                    continue
                if term:
                    hay = f"{it.title} {it.artist} {it.album} {it.genre} {it.name}".lower()
                    if term not in hay:
                        continue
                matches.append(it)

            total = len(matches)
            start = max(0, int(starting_index or 0))
            count = int(requested_count or 0)
            sliced = matches[start:] if count <= 0 else matches[start : start + count]
            return sliced, total, self._system_update_id

    def collect_items_for_container(self, container_id: str = "0", media_filter: str = "") -> list[MediaItem]:
        """Recursively collect playable items under a container (deduplicated, preserving order)."""
        with self._lock:
            cid = (container_id or "0").strip()
            if cid in self._items:
                it = self._items[cid]
                return [it] if (not media_filter or it.category == media_filter) else []

            if cid == "0":
                # Default whole-server playlist: all music first, then videos
                ordered_ids = list(self._containers["music:all"].children_items)
                if not media_filter or media_filter == "video":
                    ordered_ids.extend(self._containers["videos:all"].children_items)
                seen: set[str] = set()
                out: list[MediaItem] = []
                for iid in ordered_ids:
                    if iid in seen:
                        continue
                    it = self._items.get(iid)
                    if it and (not media_filter or it.category == media_filter):
                        seen.add(iid)
                        out.append(it)
                return out

            visited_c: set[str] = set()
            seen_i: set[str] = set()
            result: list[MediaItem] = []

            def _dfs(curr_cid: str) -> None:
                if curr_cid in visited_c:
                    return
                visited_c.add(curr_cid)
                node = self._containers.get(curr_cid)
                if not node:
                    return
                for iid in node.children_items:
                    if iid not in seen_i:
                        it = self._items.get(iid)
                        if it and (not media_filter or it.category == media_filter):
                            seen_i.add(iid)
                            result.append(it)
                for sub_cid in node.children_containers:
                    _dfs(sub_cid)

            _dfs(cid)
            return result

    def breadcrumbs(self, container_id: str) -> list[dict[str, str]]:
        with self._lock:
            trail: list[dict[str, str]] = []
            seen: set[str] = set()
            curr = container_id
            while curr and curr in self._containers and curr not in seen:
                seen.add(curr)
                node = self._containers[curr]
                trail.append({"id": node.container_id, "title": node.title})
                if node.parent_id in ("", "-1"):
                    break
                curr = node.parent_id
            trail.reverse()
            return trail


# -------------------- UPnP / DLNA XML & SOAP Helpers --------------------

CONTENT_DIRECTORY_SCPD_XML = """<?xml version="1.0" encoding="utf-8"?>
<scpd xmlns="urn:schemas-upnp-org:service-1-0">
  <specVersion><major>1</major><minor>0</minor></specVersion>
  <actionList>
    <action>
      <name>Browse</name>
      <argumentList>
        <argument><name>ObjectID</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_ObjectID</relatedStateVariable></argument>
        <argument><name>BrowseFlag</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_BrowseFlag</relatedStateVariable></argument>
        <argument><name>Filter</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_Filter</relatedStateVariable></argument>
        <argument><name>StartingIndex</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_Index</relatedStateVariable></argument>
        <argument><name>RequestedCount</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_Count</relatedStateVariable></argument>
        <argument><name>SortCriteria</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_SortCriteria</relatedStateVariable></argument>
        <argument><name>Result</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_Result</relatedStateVariable></argument>
        <argument><name>NumberReturned</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_Count</relatedStateVariable></argument>
        <argument><name>TotalMatches</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_Count</relatedStateVariable></argument>
        <argument><name>UpdateID</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_UpdateID</relatedStateVariable></argument>
      </argumentList>
    </action>
    <action>
      <name>Search</name>
      <argumentList>
        <argument><name>ContainerID</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_ObjectID</relatedStateVariable></argument>
        <argument><name>SearchCriteria</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_SearchCriteria</relatedStateVariable></argument>
        <argument><name>Filter</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_Filter</relatedStateVariable></argument>
        <argument><name>StartingIndex</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_Index</relatedStateVariable></argument>
        <argument><name>RequestedCount</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_Count</relatedStateVariable></argument>
        <argument><name>SortCriteria</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_SortCriteria</relatedStateVariable></argument>
        <argument><name>Result</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_Result</relatedStateVariable></argument>
        <argument><name>NumberReturned</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_Count</relatedStateVariable></argument>
        <argument><name>TotalMatches</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_Count</relatedStateVariable></argument>
        <argument><name>UpdateID</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_UpdateID</relatedStateVariable></argument>
      </argumentList>
    </action>
    <action>
      <name>GetSearchCapabilities</name>
      <argumentList>
        <argument><name>SearchCaps</name><direction>out</direction><relatedStateVariable>SearchCapabilities</relatedStateVariable></argument>
      </argumentList>
    </action>
    <action>
      <name>GetSortCapabilities</name>
      <argumentList>
        <argument><name>SortCaps</name><direction>out</direction><relatedStateVariable>SortCapabilities</relatedStateVariable></argument>
      </argumentList>
    </action>
    <action>
      <name>GetSystemUpdateID</name>
      <argumentList>
        <argument><name>Id</name><direction>out</direction><relatedStateVariable>SystemUpdateID</relatedStateVariable></argument>
      </argumentList>
    </action>
  </actionList>
  <serviceStateTable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_ObjectID</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_Result</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_SearchCriteria</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_BrowseFlag</name><dataType>string</dataType>
      <allowedValueList><allowedValue>BrowseMetadata</allowedValue><allowedValue>BrowseDirectChildren</allowedValue></allowedValueList>
    </stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_Filter</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_SortCriteria</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_Index</name><dataType>ui4</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_Count</name><dataType>ui4</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_UpdateID</name><dataType>ui4</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>SearchCapabilities</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>SortCapabilities</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="yes"><name>SystemUpdateID</name><dataType>ui4</dataType></stateVariable>
  </serviceStateTable>
</scpd>
"""

CONNECTION_MANAGER_SCPD_XML = """<?xml version="1.0" encoding="utf-8"?>
<scpd xmlns="urn:schemas-upnp-org:service-1-0">
  <specVersion><major>1</major><minor>0</minor></specVersion>
  <actionList>
    <action>
      <name>GetProtocolInfo</name>
      <argumentList>
        <argument><name>Source</name><direction>out</direction><relatedStateVariable>SourceProtocolInfo</relatedStateVariable></argument>
        <argument><name>Sink</name><direction>out</direction><relatedStateVariable>SinkProtocolInfo</relatedStateVariable></argument>
      </argumentList>
    </action>
    <action>
      <name>GetCurrentConnectionIDs</name>
      <argumentList>
        <argument><name>ConnectionIDs</name><direction>out</direction><relatedStateVariable>CurrentConnectionIDs</relatedStateVariable></argument>
      </argumentList>
    </action>
    <action>
      <name>GetCurrentConnectionInfo</name>
      <argumentList>
        <argument><name>ConnectionID</name><direction>in</direction><relatedStateVariable>A_ARG_TYPE_ConnectionID</relatedStateVariable></argument>
        <argument><name>RcsID</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_RcsID</relatedStateVariable></argument>
        <argument><name>AVTransportID</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_AVTransportID</relatedStateVariable></argument>
        <argument><name>ProtocolInfo</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_ProtocolInfo</relatedStateVariable></argument>
        <argument><name>PeerConnectionManager</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_ConnectionManager</relatedStateVariable></argument>
        <argument><name>PeerConnectionID</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_ConnectionID</relatedStateVariable></argument>
        <argument><name>Direction</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_Direction</relatedStateVariable></argument>
        <argument><name>Status</name><direction>out</direction><relatedStateVariable>A_ARG_TYPE_ConnectionStatus</relatedStateVariable></argument>
      </argumentList>
    </action>
  </actionList>
  <serviceStateTable>
    <stateVariable sendEvents="yes"><name>SourceProtocolInfo</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="yes"><name>SinkProtocolInfo</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="yes"><name>CurrentConnectionIDs</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_ConnectionStatus</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_ConnectionManager</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_Direction</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_ProtocolInfo</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_ConnectionID</name><dataType>i4</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_AVTransportID</name><dataType>i4</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_RcsID</name><dataType>i4</dataType></stateVariable>
  </serviceStateTable>
</scpd>
"""

SOURCE_PROTOCOL_INFO = ",".join(
    f"http-get:*:{m}:*"
    for m in (
        "audio/mpeg",
        "audio/flac",
        "audio/mp4",
        "audio/aac",
        "audio/ogg",
        "audio/opus",
        "audio/wav",
        "audio/x-ms-wma",
        "video/mp4",
        "video/x-matroska",
        "video/webm",
        "video/quicktime",
        "video/x-msvideo",
        "video/mp2t",
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif",
    )
)


def _soap_envelope(service_type: str, action_name: str, body_inner: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        "<s:Body>"
        f'<u:{action_name}Response xmlns:u="{service_type}">'
        f"{body_inner}"
        f"</u:{action_name}Response>"
        "</s:Body>"
        "</s:Envelope>"
    )


def _soap_fault(code: int, desc: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        "<s:Body><s:Fault>"
        "<faultcode>s:Client</faultcode>"
        "<faultstring>UPnPError</faultstring>"
        "<detail><UPnPError xmlns=\"urn:schemas-upnp-org:control-1-0\">"
        f"<errorCode>{code}</errorCode>"
        f"<errorDescription>{_xml_esc(desc)}</errorDescription>"
        "</UPnPError></detail>"
        "</s:Fault></s:Body></s:Envelope>"
    )


def _parse_soap_args(body_bytes: bytes) -> tuple[str, dict[str, str]]:
    """Extract (action_name, args_dict) from a UPnP SOAP XML request body."""
    root = ET.fromstring(body_bytes)
    action_name = ""
    args: dict[str, str] = {}
    for elem in root.iter():
        tag = elem.tag.split("}", 1)[-1]
        if tag == "Body":
            for child in elem:
                action_name = child.tag.split("}", 1)[-1]
                for arg in child:
                    args[arg.tag.split("}", 1)[-1]] = (arg.text or "").strip()
                break
            break
    return action_name, args


# -------------------- SSDP Multicast Broadcaster & Listener --------------------

class SSDPServer:
    """
    UPnP SSDP (UDP 239.255.255.250:1900) responder & announcer.
    Joins multicast across all active IPv4 LAN interfaces so VLC on Windows,
    Linux, macOS, Android, and Smart TVs auto-discovers HomeLAN Media reliably.
    """

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._threads: list[threading.Thread] = []
        self._running = False
        self._error = ""
        self._bound_interfaces: list[str] = []
        self._msearch_hits = 0
        self._last_msearch_from = ""
        self._boot_id = int(time.time())

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "error": self._error,
                "multicast": f"{SSDP_MCAST_GRP}:{SSDP_PORT}",
                "bound_interfaces": list(self._bound_interfaces),
                "msearch_hits": self._msearch_hits,
                "last_msearch_from": self._last_msearch_from,
            }

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._stop_event.clear()
            self._error = ""
            t_listen = threading.Thread(target=self._listen_loop, name="homelan-ssdp-listen", daemon=True)
            t_notify = threading.Thread(target=self._notify_loop, name="homelan-ssdp-notify", daemon=True)
            self._running = True
            t_listen.start()
            t_notify.start()
            self._threads = [t_listen, t_notify]

    def stop(self) -> None:
        with self._lock:
            if not self._running and not self._threads:
                return
            self._stop_event.set()
            self._running = False
        try:
            self._send_notify_all("ssdp:byebye")
        except Exception:
            pass
        for t in self._threads:
            t.join(timeout=1.5)
        with self._lock:
            self._threads = []

    def _service_targets(self, udn: str) -> list[tuple[str, str]]:
        return [
            ("upnp:rootdevice", f"uuid:{udn}::upnp:rootdevice"),
            (f"uuid:{udn}", f"uuid:{udn}"),
            ("urn:schemas-upnp-org:device:MediaServer:1", f"uuid:{udn}::urn:schemas-upnp-org:device:MediaServer:1"),
            (
                "urn:schemas-upnp-org:service:ContentDirectory:1",
                f"uuid:{udn}::urn:schemas-upnp-org:service:ContentDirectory:1",
            ),
            (
                "urn:schemas-upnp-org:service:ConnectionManager:1",
                f"uuid:{udn}::urn:schemas-upnp-org:service:ConnectionManager:1",
            ),
        ]

    def _build_msearch_reply(self, local_ip: str, port: int, st: str, usn: str) -> bytes:
        date_hdr = formatdate(usegmt=True)
        lines = [
            "HTTP/1.1 200 OK",
            f"CACHE-CONTROL: max-age={SSDP_MAX_AGE}",
            f"DATE: {date_hdr}",
            "EXT:",
            f"LOCATION: http://{local_ip}:{port}/dlna/device.xml",
            "OPT: \"http://schemas.upnp.org/upnp/1/0/\"; ns=01",
            "SERVER: HomeLAN/1.0 UPnP/1.0 HomeLAN-DLNA/1.0",
            f"ST: {st}",
            f"USN: {usn}",
            f"BOOTID.UPNP.ORG: {self._boot_id}",
            "CONFIGID.UPNP.ORG: 1",
            "",
            "",
        ]
        return "\r\n".join(lines).encode("utf-8")

    def _build_notify(self, local_ip: str, port: int, nt: str, usn: str, nts: str) -> bytes:
        lines = [
            "NOTIFY * HTTP/1.1",
            f"HOST: {SSDP_MCAST_GRP}:{SSDP_PORT}",
            f"CACHE-CONTROL: max-age={SSDP_MAX_AGE}",
            f"LOCATION: http://{local_ip}:{port}/dlna/device.xml",
            f"NT: {nt}",
            f"NTS: {nts}",
            "SERVER: HomeLAN/1.0 UPnP/1.0 HomeLAN-DLNA/1.0",
            f"USN: {usn}",
            f"BOOTID.UPNP.ORG: {self._boot_id}",
            "CONFIGID.UPNP.ORG: 1",
            "",
            "",
        ]
        return "\r\n".join(lines).encode("utf-8")

    def _send_notify_all(self, nts: str = "ssdp:alive") -> None:
        cfg = state_manager.get_media_server_config()
        if nts == "ssdp:alive" and not cfg["enabled"]:
            return
        udn = cfg["udn"]
        port = int(state_manager.get("port", 8095))
        ifaces = get_all_active_ipv4_interfaces()
        ips = [info["ip"] for info in ifaces] or [state_manager.get("ip", "127.0.0.1")]
        targets = self._service_targets(udn)

        for ip in ips:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, struct.pack("b", 4))
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, struct.pack("b", 1))
                    try:
                        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
                    except OSError:
                        pass
                    for nt, usn in targets:
                        pkt = self._build_notify(ip, port, nt, usn, nts)
                        try:
                            sock.sendto(pkt, (SSDP_MCAST_GRP, SSDP_PORT))
                        except OSError:
                            continue
            except OSError:
                continue

    def _notify_loop(self) -> None:
        # Short delay so FastAPI HTTP routes are ready before announcing LOCATION
        if self._stop_event.wait(0.7):
            return
        # Send twice at startup per UPnP recommendation (UDP packet loss resilience)
        self._send_notify_all("ssdp:alive")
        if self._stop_event.wait(0.4):
            return
        self._send_notify_all("ssdp:alive")

        while not self._stop_event.wait(SSDP_NOTIFY_INTERVAL):
            self._send_notify_all("ssdp:alive")

    def _listen_loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass

        try:
            sock.bind(("", SSDP_PORT))
        except OSError as exc:
            with self._lock:
                self._error = f"Could not bind UDP {SSDP_PORT}: {exc}"
                self._running = False
            sock.close()
            return

        # Join multicast group on EVERY active LAN interface (critical on Windows multi-NIC PCs)
        joined: list[str] = []
        mcast_bin = socket.inet_aton(SSDP_MCAST_GRP)
        for info in get_all_active_ipv4_interfaces():
            ip = info["ip"]
            try:
                mreq = mcast_bin + socket.inet_aton(ip)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                joined.append(ip)
            except OSError:
                continue

        if not joined:
            try:
                mreq = struct.pack("4sL", mcast_bin, socket.INADDR_ANY)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                joined.append("0.0.0.0")
            except OSError as exc:
                with self._lock:
                    self._error = f"Could not join SSDP multicast {SSDP_MCAST_GRP}: {exc}"

        with self._lock:
            self._bound_interfaces = joined

        sock.settimeout(1.5)
        try:
            while not self._stop_event.is_set():
                try:
                    raw, (sender_ip, sender_port) = sock.recvfrom(65535)
                except socket.timeout:
                    continue
                except OSError:
                    break

                try:
                    text = raw.decode("utf-8", errors="ignore")
                except Exception:
                    continue
                if not text.upper().startswith("M-SEARCH"):
                    continue

                headers: dict[str, str] = {}
                for line in text.splitlines()[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        headers[k.strip().lower()] = v.strip()

                if headers.get("man", "").strip('"').lower() != "ssdp:discover":
                    continue

                st = headers.get("st", "").strip()
                if not st:
                    continue

                cfg = state_manager.get_media_server_config()
                if not cfg["enabled"]:
                    continue

                udn = cfg["udn"]
                port = int(state_manager.get("port", 8095))
                targets = self._service_targets(udn)
                st_low = st.lower()
                matched: list[tuple[str, str]] = []
                if st_low == "ssdp:all":
                    matched = targets
                else:
                    for t_st, t_usn in targets:
                        if st_low == t_st.lower():
                            matched.append((t_st, t_usn))
                            break

                if not matched:
                    continue

                local_ip = _pick_local_ip_for_peer(sender_ip)
                with self._lock:
                    self._msearch_hits += 1
                    self._last_msearch_from = sender_ip

                for r_st, r_usn in matched:
                    pkt = self._build_msearch_reply(local_ip, port, r_st, r_usn)
                    try:
                        sock.sendto(pkt, (sender_ip, sender_port))
                    except OSError:
                        continue
        finally:
            sock.close()


# -------------------- Unified DLNA Media Server Service --------------------

class DLNAMediaServerService:
    def __init__(self) -> None:
        self.index = MediaLibraryIndex()
        self.ssdp = SSDPServer()
        self._bg_scan_thread: threading.Thread | None = None

    def start(self) -> None:
        cfg = state_manager.get_media_server_config()
        # Run initial library scan in a background thread so FastAPI startup stays instant
        self.trigger_async_rescan(clear_caches=False)
        if cfg["enabled"]:
            self.ssdp.start()

    def stop(self) -> None:
        self.ssdp.stop()

    def apply_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        cfg = state_manager.update_media_server_config(updates)
        if cfg["enabled"]:
            self.ssdp.start()
            self.ssdp._send_notify_all("ssdp:alive")
        else:
            self.ssdp.stop()
        if "include_pinned_shares" in updates:
            self.index.rebuild(clear_caches=False)
        return self.get_status()

    def trigger_async_rescan(self, clear_caches: bool = False) -> None:
        t = threading.Thread(
            target=self.index.rebuild,
            kwargs={"clear_caches": clear_caches},
            name="homelan-media-scan",
            daemon=True,
        )
        t.start()
        self._bg_scan_thread = t

    def refresh_if_including_pinned(self) -> None:
        cfg = state_manager.get_media_server_config()
        if cfg.get("include_pinned_shares", True):
            self.trigger_async_rescan(clear_caches=False)

    def get_base_url(self, request_host: str = "") -> str:
        if request_host:
            return f"http://{request_host}"
        ip = state_manager.get("ip", "127.0.0.1")
        port = int(state_manager.get("port", 8095))
        return f"http://{ip}:{port}"

    def stream_url(self, item: MediaItem, base_url: str) -> str:
        safe_fname = quote(item.name, safe="")
        return f"{base_url}/dlna/stream/{item.item_id}/{safe_fname}"

    def art_url(self, art_id: str, art_mime: str, base_url: str) -> str:
        if not art_id:
            return ""
        ext = _art_ext_for_mime(art_mime)
        return f"{base_url}/dlna/art/{art_id}.{ext}"

    def get_status(self, request_host: str = "") -> dict[str, Any]:
        cfg = state_manager.get_media_server_config()
        base_url = self.get_base_url(request_host)
        lan_base = self.get_base_url("")
        effective_libs = state_manager.get_effective_media_libraries()
        return {
            "enabled": cfg["enabled"],
            "friendly_name": cfg["friendly_name"],
            "effective_friendly_name": cfg["effective_friendly_name"],
            "udn": cfg["udn"],
            "include_pinned_shares": cfg["include_pinned_shares"],
            "libraries": effective_libs,
            "stats": self.index.get_stats(),
            "ssdp": self.ssdp.status(),
            "urls": {
                "lan_base": lan_base,
                "device_xml": f"{lan_base}/dlna/device.xml",
                "xspf_playlist": f"{lan_base}/api/media/playlist.xspf",
                "m3u_playlist": f"{lan_base}/api/media/playlist.m3u8",
                "relative_xspf": "/api/media/playlist.xspf",
                "relative_m3u": "/api/media/playlist.m3u8",
                "request_base": base_url,
            },
        }

    def build_device_xml(self, base_url: str) -> str:
        cfg = state_manager.get_media_server_config()
        friendly = _xml_esc(cfg["effective_friendly_name"])
        udn = _xml_esc(cfg["udn"])
        return f"""<?xml version="1.0" encoding="utf-8"?>
<root xmlns="urn:schemas-upnp-org:device-1-0" xmlns:dlna="urn:schemas-dlna-org:device-1-0">
  <specVersion>
    <major>1</major>
    <minor>0</minor>
  </specVersion>
  <device>
    <deviceType>urn:schemas-upnp-org:device:MediaServer:1</deviceType>
    <dlna:X_DLNADOC>DMS-1.50</dlna:X_DLNADOC>
    <friendlyName>{friendly}</friendlyName>
    <manufacturer>HomeLAN Suite</manufacturer>
    <manufacturerURL>{_xml_esc(base_url)}</manufacturerURL>
    <modelDescription>HomeLAN Suite UPnP/DLNA Media Server</modelDescription>
    <modelName>HomeLAN Media Server</modelName>
    <modelNumber>1.0</modelNumber>
    <serialNumber>{udn[:12]}</serialNumber>
    <UDN>uuid:{udn}</UDN>
    <presentationURL>{_xml_esc(base_url)}/</presentationURL>
    <iconList>
      <icon>
        <mimetype>image/png</mimetype>
        <width>48</width>
        <height>48</height>
        <depth>32</depth>
        <url>/dlna/icon.png</url>
      </icon>
    </iconList>
    <serviceList>
      <service>
        <serviceType>urn:schemas-upnp-org:service:ContentDirectory:1</serviceType>
        <serviceId>urn:upnp-org:serviceId:ContentDirectory</serviceId>
        <SCPDURL>/dlna/ContentDirectory.xml</SCPDURL>
        <controlURL>/dlna/control/ContentDirectory</controlURL>
        <eventSubURL>/dlna/event/ContentDirectory</eventSubURL>
      </service>
      <service>
        <serviceType>urn:schemas-upnp-org:service:ConnectionManager:1</serviceType>
        <serviceId>urn:upnp-org:serviceId:ConnectionManager</serviceId>
        <SCPDURL>/dlna/ConnectionManager.xml</SCPDURL>
        <controlURL>/dlna/control/ConnectionManager</controlURL>
        <eventSubURL>/dlna/event/ConnectionManager</eventSubURL>
      </service>
    </serviceList>
  </device>
</root>
"""

    def build_didl_lite(self, entries: list[ContainerNode | MediaItem], base_url: str, parent_override: str = "") -> str:
        parts = [
            '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
            'xmlns:dlna="urn:schemas-dlna-org:metadata-1-0/">'
        ]
        for entry in entries:
            if isinstance(entry, ContainerNode):
                cc = self.index.child_count(entry)
                pid = parent_override or entry.parent_id
                parts.append(
                    f'<container id="{_xml_esc(entry.container_id)}" '
                    f'parentID="{_xml_esc(pid)}" restricted="1" searchable="1" childCount="{cc}">'
                )
                parts.append(f"<dc:title>{_xml_esc(entry.title)}</dc:title>")
                parts.append(f"<upnp:class>{_xml_esc(entry.upnp_class)}</upnp:class>")
                if entry.artist:
                    parts.append(f"<upnp:artist>{_xml_esc(entry.artist)}</upnp:artist>")
                    parts.append(f"<dc:creator>{_xml_esc(entry.artist)}</dc:creator>")
                if entry.genre:
                    parts.append(f"<upnp:genre>{_xml_esc(entry.genre)}</upnp:genre>")
                if entry.art_id:
                    aurl = self.art_url(entry.art_id, entry.art_mime, base_url)
                    prof = _dlna_art_profile(entry.art_mime)
                    parts.append(f'<upnp:albumArtURI dlna:profileID="{prof}">{_xml_esc(aurl)}</upnp:albumArtURI>')
                parts.append("</container>")
            else:
                pid = parent_override or "0"
                uclass = (
                    "object.item.audioItem.musicTrack"
                    if entry.category == "audio"
                    else ("object.item.videoItem" if entry.category == "video" else "object.item.imageItem.photo")
                )
                parts.append(
                    f'<item id="{_xml_esc(entry.item_id)}" parentID="{_xml_esc(pid)}" restricted="1">'
                )
                parts.append(f"<dc:title>{_xml_esc(entry.title)}</dc:title>")
                parts.append(f"<upnp:class>{uclass}</upnp:class>")
                if entry.artist:
                    parts.append(f"<upnp:artist>{_xml_esc(entry.artist)}</upnp:artist>")
                    parts.append(f"<dc:creator>{_xml_esc(entry.artist)}</dc:creator>")
                if entry.album:
                    parts.append(f"<upnp:album>{_xml_esc(entry.album)}</upnp:album>")
                if entry.genre:
                    parts.append(f"<upnp:genre>{_xml_esc(entry.genre)}</upnp:genre>")
                if entry.year:
                    parts.append(f"<dc:date>{_xml_esc(entry.year)}-01-01</dc:date>")
                if entry.track_num > 0:
                    parts.append(f"<upnp:originalTrackNumber>{entry.track_num}</upnp:originalTrackNumber>")
                if entry.art_id:
                    aurl = self.art_url(entry.art_id, entry.art_mime, base_url)
                    prof = _dlna_art_profile(entry.art_mime)
                    parts.append(f'<upnp:albumArtURI dlna:profileID="{prof}">{_xml_esc(aurl)}</upnp:albumArtURI>')

                flags = "00D00000000000000000000000000000" if entry.category == "image" else "01700000000000000000000000000000"
                proto = f"http-get:*:{entry.mime}:DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS={flags}"
                dur_attr = ""
                dur_str = _format_dlna_duration(entry.duration_sec)
                if dur_str:
                    dur_attr = f' duration="{dur_str}"'
                surl = self.stream_url(entry, base_url)
                parts.append(
                    f'<res protocolInfo="{_xml_esc(proto)}" size="{entry.size}"{dur_attr}>{_xml_esc(surl)}</res>'
                )
                parts.append("</item>")
        parts.append("</DIDL-Lite>")
        return "".join(parts)

    def handle_content_directory_soap(self, soap_action: str, body_bytes: bytes, base_url: str) -> tuple[int, str]:
        svc = "urn:schemas-upnp-org:service:ContentDirectory:1"
        try:
            action, args = _parse_soap_args(body_bytes)
        except Exception:
            return 500, _soap_fault(402, "Invalid SOAP XML")

        if not action and "#" in soap_action:
            action = soap_action.split("#", 1)[1].strip('" ')

        if action == "GetSystemUpdateID":
            return 200, _soap_envelope(svc, action, f"<Id>{self.index.system_update_id}</Id>")

        if action == "GetSearchCapabilities":
            return 200, _soap_envelope(
                svc, action, "<SearchCaps>dc:title,upnp:artist,upnp:album,upnp:genre,upnp:class</SearchCaps>"
            )

        if action == "GetSortCapabilities":
            return 200, _soap_envelope(
                svc, action, "<SortCaps>dc:title,upnp:artist,upnp:album,upnp:originalTrackNumber</SortCaps>"
            )

        if action == "Browse":
            object_id = args.get("ObjectID", "0")
            browse_flag = args.get("BrowseFlag", "BrowseDirectChildren")
            start_idx = int(args.get("StartingIndex", "0") or 0)
            req_count = int(args.get("RequestedCount", "0") or 0)
            entries, total, upd_id = self.index.browse(object_id, browse_flag, start_idx, req_count)
            didl = self.build_didl_lite(
                entries,
                base_url,
                parent_override=(object_id if browse_flag == "BrowseDirectChildren" else ""),
            )
            inner = (
                f"<Result>{_xml_esc(didl)}</Result>"
                f"<NumberReturned>{len(entries)}</NumberReturned>"
                f"<TotalMatches>{total}</TotalMatches>"
                f"<UpdateID>{upd_id}</UpdateID>"
            )
            return 200, _soap_envelope(svc, "Browse", inner)

        if action == "Search":
            container_id = args.get("ContainerID", "0")
            criteria = args.get("SearchCriteria", "*")
            start_idx = int(args.get("StartingIndex", "0") or 0)
            req_count = int(args.get("RequestedCount", "0") or 0)
            entries, total, upd_id = self.index.search(container_id, criteria, start_idx, req_count)
            didl = self.build_didl_lite(entries, base_url, parent_override=container_id)
            inner = (
                f"<Result>{_xml_esc(didl)}</Result>"
                f"<NumberReturned>{len(entries)}</NumberReturned>"
                f"<TotalMatches>{total}</TotalMatches>"
                f"<UpdateID>{upd_id}</UpdateID>"
            )
            return 200, _soap_envelope(svc, "Search", inner)

        return 500, _soap_fault(401, f"Invalid Action: {action}")

    def handle_connection_manager_soap(self, soap_action: str, body_bytes: bytes) -> tuple[int, str]:
        svc = "urn:schemas-upnp-org:service:ConnectionManager:1"
        try:
            action, _ = _parse_soap_args(body_bytes)
        except Exception:
            action = ""
        if not action and "#" in soap_action:
            action = soap_action.split("#", 1)[1].strip('" ')

        if action == "GetProtocolInfo":
            return 200, _soap_envelope(
                svc, action, f"<Source>{_xml_esc(SOURCE_PROTOCOL_INFO)}</Source><Sink></Sink>"
            )
        if action == "GetCurrentConnectionIDs":
            return 200, _soap_envelope(svc, action, "<ConnectionIDs>0</ConnectionIDs>")
        if action == "GetCurrentConnectionInfo":
            inner = (
                "<RcsID>-1</RcsID><AVTransportID>-1</AVTransportID>"
                "<ProtocolInfo></ProtocolInfo><PeerConnectionManager></PeerConnectionManager>"
                "<PeerConnectionID>-1</PeerConnectionID><Direction>Output</Direction><Status>OK</Status>"
            )
            return 200, _soap_envelope(svc, action, inner)
        return 500, _soap_fault(401, f"Invalid Action: {action}")

    def build_m3u_playlist(self, container_id: str, base_url: str, media_filter: str = "") -> str:
        cnode = self.index.get_container(container_id or "0")
        cfg = state_manager.get_media_server_config()
        pl_title = cnode.title if cnode and container_id not in ("", "0") else cfg["effective_friendly_name"]
        tracks = self.index.collect_items_for_container(container_id or "0", media_filter=media_filter)
        lines = ["#EXTM3U", f"#PLAYLIST:{pl_title}"]
        for it in tracks:
            dur = int(round(it.duration_sec)) if it.duration_sec > 0 else -1
            label = f"{it.artist} - {it.title}" if it.artist and it.artist != "Unknown Artist" else it.title
            lines.append(f"#EXTINF:{dur},{label}")
            if it.art_id:
                lines.append(f"#EXTIMG:{self.art_url(it.art_id, it.art_mime, base_url)}")
            lines.append(self.stream_url(it, base_url))
        return "\n".join(lines) + "\n"

    def build_xspf_playlist(self, container_id: str, base_url: str, media_filter: str = "") -> str:
        cnode = self.index.get_container(container_id or "0")
        cfg = state_manager.get_media_server_config()
        pl_title = cnode.title if cnode and container_id not in ("", "0") else cfg["effective_friendly_name"]
        tracks = self.index.collect_items_for_container(container_id or "0", media_filter=media_filter)

        parts = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<playlist xmlns="http://xspf.org/ns/0/" version="1">',
            f"  <title>{_xml_esc(pl_title)}</title>",
            "  <creator>HomeLAN Suite</creator>",
            "  <trackList>",
        ]
        for it in tracks:
            parts.append("    <track>")
            parts.append(f"      <location>{_xml_esc(self.stream_url(it, base_url))}</location>")
            parts.append(f"      <title>{_xml_esc(it.title)}</title>")
            if it.artist:
                parts.append(f"      <creator>{_xml_esc(it.artist)}</creator>")
            if it.album:
                parts.append(f"      <album>{_xml_esc(it.album)}</album>")
            if it.track_num > 0:
                parts.append(f"      <trackNum>{it.track_num}</trackNum>")
            if it.duration_sec > 0:
                parts.append(f"      <duration>{int(round(it.duration_sec * 1000))}</duration>")
            if it.art_id:
                parts.append(f"      <image>{_xml_esc(self.art_url(it.art_id, it.art_mime, base_url))}</image>")
            parts.append("    </track>")
        parts.append("  </trackList>")
        parts.append("</playlist>\n")
        return "\n".join(parts)

    def browse_json(
        self,
        container_id: str = "0",
        query: str = "",
        offset: int = 0,
        limit: int = 200,
        base_url: str = "",
    ) -> dict[str, Any]:
        cid = (container_id or "0").strip()
        q = (query or "").strip()

        if q:
            items, total, _ = self.index.search(cid, f'dc:title contains "{q}"', offset, limit)
            containers_out: list[dict[str, Any]] = []
            items_out = [self._serialize_item(it, base_url) for it in items]
            cnode = self.index.get_container(cid)
            return {
                "container_id": cid,
                "title": cnode.title if cnode else "Search Results",
                "breadcrumbs": self.index.breadcrumbs(cid),
                "total": total,
                "containers": containers_out,
                "items": items_out,
                "playlist_xspf": f"{base_url}/api/media/playlist.xspf?container_id={quote(cid, safe='')}",
                "playlist_m3u": f"{base_url}/api/media/playlist.m3u8?container_id={quote(cid, safe='')}",
            }

        entries, total, _ = self.index.browse(cid, "BrowseDirectChildren", offset, limit)
        containers_out = []
        items_out = []
        for entry in entries:
            if isinstance(entry, ContainerNode):
                containers_out.append({
                    "id": entry.container_id,
                    "parent_id": entry.parent_id,
                    "title": entry.title,
                    "subtitle": entry.subtitle,
                    "artist": entry.artist,
                    "genre": entry.genre,
                    "upnp_class": entry.upnp_class,
                    "child_count": self.index.child_count(entry),
                    "art_url": self.art_url(entry.art_id, entry.art_mime, base_url) if entry.art_id else "",
                    "xspf_url": f"{base_url}/api/media/playlist.xspf?container_id={quote(entry.container_id, safe='')}",
                    "m3u_url": f"{base_url}/api/media/playlist.m3u8?container_id={quote(entry.container_id, safe='')}",
                })
            else:
                items_out.append(self._serialize_item(entry, base_url))

        cnode = self.index.get_container(cid)
        return {
            "container_id": cid,
            "title": cnode.title if cnode else "HomeLAN Media",
            "breadcrumbs": self.index.breadcrumbs(cid),
            "total": total,
            "containers": containers_out,
            "items": items_out,
            "playlist_xspf": f"{base_url}/api/media/playlist.xspf?container_id={quote(cid, safe='')}",
            "playlist_m3u": f"{base_url}/api/media/playlist.m3u8?container_id={quote(cid, safe='')}",
        }

    def _serialize_item(self, it: MediaItem, base_url: str) -> dict[str, Any]:
        return {
            "id": it.item_id,
            "lib_id": it.lib_id,
            "lib_name": it.lib_name,
            "name": it.name,
            "rel_path": it.rel_path,
            "folder": it.folder_rel,
            "category": it.category,
            "mime": it.mime,
            "ext": it.path.suffix.lower(),
            "size": it.size,
            "title": it.title,
            "artist": it.artist,
            "album": it.album,
            "genre": it.genre,
            "year": it.year,
            "track_num": it.track_num,
            "disc_num": it.disc_num,
            "duration_sec": it.duration_sec,
            "art_url": self.art_url(it.art_id, it.art_mime, base_url) if it.art_id else "",
            "stream_url": self.stream_url(it, base_url),
        }

    @staticmethod
    def icon_png_bytes() -> bytes:
        return _SERVER_ICON_PNG


dlna_service = DLNAMediaServerService()
