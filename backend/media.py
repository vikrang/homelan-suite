from __future__ import annotations

import collections
import mimetypes
import os
import re
import struct
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .cover_fetcher import (
    ART_CACHE_DIR,
    fetch_artist_photo,
    fetch_cover_for_album,
    get_cached_art_path,
    get_cached_artist_art_path,
    normalize_art_key,
)
from .drives import safe_resolve
from .files import AUDIO_EXTS, IMAGE_EXTS, SEARCH_SKIP_DIRS, VIDEO_EXTS, classify_file

_COVER_PRIORITY_EXACT = {
    "folder.jpg",
    "folder.jpeg",
    "folder.png",
    "folder.webp",
    "cover.jpg",
    "cover.jpeg",
    "cover.png",
    "cover.webp",
    "front.jpg",
    "front.jpeg",
    "front.png",
    "album.jpg",
    "album.jpeg",
    "album.png",
    "artwork.jpg",
    "artwork.png",
}

_ALBUM_SKIP_DIRS = SEARCH_SKIP_DIRS | {
    "program files",
    "program files (x86)",
    "programdata",
    "appdata",
    "perflogs",
    "recovery",
}

_NAT_RE = re.compile(r"(\d+)")
_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")
_TRACK_PREFIX_RE = re.compile(r"^\s*\d{1,2}\s*[-._)]\s*")
_JUNK_TAG_RE = re.compile(
    r"(https?://\S+|www\.\S+|\S+\.(?:com|net|org|in|info|co\.in))",
    re.IGNORECASE,
)
_GENERIC_TAGS = {"album", "artist", "unknown", "unknown album", "unknown artist", "various", "various artists", "track", "audio", "none"}

_ARTIST_CANONICAL: dict[str, str] = {
    "a r rahman": "A. R. Rahman",
    "a.r. rahman": "A. R. Rahman",
    "a. r. rahman": "A. R. Rahman",
    "ar rahman": "A. R. Rahman",
    "rahman": "A. R. Rahman",
    "ilayaraaja": "Ilaiyaraaja",
    "ilaiyaraaja": "Ilaiyaraaja",
    "ilayaraja": "Ilaiyaraaja",
    "yuvan sankar raja": "Yuvan Shankar Raja",
    "yuvan shankar raja": "Yuvan Shankar Raja",
    "harris jeyaraj": "Harris Jayaraj",
    "harris jayaraj": "Harris Jayaraj",
    "shankar ehsaan loy": "Shankar-Ehsaan-Loy",
    "shankar-ehsaan-loy": "Shankar-Ehsaan-Loy",
    "g v prakash": "G. V. Prakash Kumar",
    "g.v. prakash": "G. V. Prakash Kumar",
    "g v prakash kumar": "G. V. Prakash Kumar",
    "tm krishna, bombay jayshree": "T. M. Krishna & Bombay Jayashri",
    "msv": "M. S. Viswanathan",
    "devi sri prasad": "Devi Sri Prasad",
    "vidyasagar": "Vidyasagar",
    "mani sharma": "Mani Sharma",
    "karthik raja": "Karthik Raja",
    "vijay antony": "Vijay Antony",
    "bharadwaj": "Bharadwaj",
    "deva": "Deva",
    "yanni": "Yanni",
    "colonial cousins": "Colonial Cousins",
    "bombay jayashree": "Bombay Jayashri",
    "asha bhonsle": "Asha Bhosle",
    "s a rajkumar": "S. A. Rajkumar",
    "himesh": "Himesh Reshammiya",
    "daler": "Daler Mehndi",
    "vivekananda": "Swami Vivekananda",
    "leonard slatkin, st-louis so": "Leonard Slatkin",
    "saint louis symphony orchestra - leonard slatkin": "Leonard Slatkin",
    "simon rattle · wiener philharmoniker": "Sir Simon Rattle",
    "borodin - szell": "Alexander Borodin",
    "rajinikanth (super star), shriya saran ]": "Rajinikanth",
}

_ALBUM_TITLE_FIXES: dict[str, str] = {
    "dch": "Dil Chahta Hai",
    "rang de": "Rang De Basanti",
    "ae": "Ayutha Ezhuthu",
    "atm": "Azhagiya Tamil Magan",
    "e20u18": "Enakku 20 Unakku 18",
    "ennakku 20 unnakku 18": "Enakku 20 Unakku 18",
    "jok": "Sillunu Oru Kaadhal",
    "sillunnu oru kadhal": "Sillunu Oru Kaadhal",
    "vv": "Vettaiyaadu Vilaiyaadu",
    "alaipayuthe": "Alaipayuthey",
    "alai payuthey": "Alaipayuthey",
    "kadalan": "Kadhalan",
    "kadal desam": "Kadhal Desam",
    "kandukondein": "Kandukondain Kandukondain",
    "kandukonden kandukonden": "Kandukondain Kandukondain",
    "kangalal kaidhi sei": "Kangalal Kaidhu Sei",
    "kangalal kaithu sei": "Kangalal Kaidhu Sei",
    "may matham": "May Madham",
    "parthale paravasam": "Paarthale Paravasam",
    "paarthaley paravasam": "Paarthale Paravasam",
    "thenaali": "Thenali",
    "rajini hits": "Rajini Hits",
    "vivekananda speech": "Swami Vivekananda Speech",
    "beethoven's 6th": "Beethoven — Symphony No. 6 (Pastoral)",
    "beethoven's 9th": "Beethoven — Symphony No. 9 (Choral)",
    "bizet": "Georges Bizet — Carmen & Suites",
    "borodin": "Alexander Borodin — Polovtsian Dances",
    "tchaikovsky nutcracker": "Tchaikovsky — The Nutcracker",
}

# In-memory scan cache: (root_id, rel_path) -> (timestamp, payload)
_ALBUM_SCAN_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SEC = 180.0


def invalidate_album_cache() -> None:
    _ALBUM_SCAN_CACHE.clear()


def _natural_key(text: str) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in _NAT_RE.split(text)]


def _clean_tag_str(raw: str) -> str:
    if not raw:
        return ""
    s = raw.replace("\xa0", " ").replace("\x00", "").strip()
    s = _JUNK_TAG_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" -_|/•")
    if s.lower() in _GENERIC_TAGS:
        return ""
    return s


def _normalize_artist(raw: str) -> str:
    cleaned = _clean_tag_str(raw)
    if not cleaned:
        return ""
    key = re.sub(r"\s+", " ", cleaned.lower()).strip()
    return _ARTIST_CANONICAL.get(key, cleaned)


def _normalize_album_title(raw: str) -> str:
    cleaned = _clean_tag_str(raw)
    if not cleaned:
        return ""
    key = re.sub(r"\s+", " ", cleaned.lower()).strip()
    return _ALBUM_TITLE_FIXES.get(key, cleaned)


def _pretty_filename_title(filename: str) -> str:
    stem = Path(filename).stem
    stem = _JUNK_TAG_RE.sub("", stem)
    stem = _TRACK_PREFIX_RE.sub("", stem)
    stem = stem.replace("_", " ").replace("\xa0", " ")
    stem = _CAMEL_RE.sub(" ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" -.")
    return stem or Path(filename).stem


def _detect_image_mime(data: bytes, hint: str = "") -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    h = (hint or "").strip().lower()
    if h in ("image/jpg", "jpg", "jpeg"):
        return "image/jpeg"
    if h in ("png", "image/png"):
        return "image/png"
    if h.startswith("image/"):
        return h
    return "image/jpeg"


def _syncsafe_int(b: bytes) -> int:
    return ((b[0] & 0x7F) << 21) | ((b[1] & 0x7F) << 14) | ((b[2] & 0x7F) << 7) | (b[3] & 0x7F)


def _decode_id3_text(payload: bytes) -> str:
    if len(payload) < 2:
        return ""
    enc = payload[0]
    raw = payload[1:]
    try:
        if enc == 0:
            txt = raw.decode("latin1", errors="ignore")
        elif enc == 1:
            txt = raw.decode("utf-16", errors="ignore")
        elif enc == 2:
            txt = raw.decode("utf-16-be", errors="ignore")
        else:
            txt = raw.decode("utf-8", errors="ignore")
    except Exception:
        return ""
    return txt.replace("\x00", "").strip()


def read_audio_tags(path: Path) -> dict[str, Any]:
    """Fast pure-Python reader for ID3v2 / ID3v1 / MP4 text tags + embedded art presence."""
    tags: dict[str, Any] = {
        "title": "",
        "artist": "",
        "album": "",
        "year": "",
        "genre": "",
        "has_embedded_art": False,
    }
    ext = path.suffix.lower()

    if ext == ".mp3":
        try:
            with open(path, "rb") as fp:
                hdr = fp.read(10)
                if len(hdr) == 10 and hdr[:3] == b"ID3":
                    major = hdr[3]
                    flags = hdr[5]
                    tag_size = _syncsafe_int(hdr[6:10])
                    data = fp.read(min(tag_size, 512 * 1024)) if tag_size > 0 else b""
                    pos = 0
                    end = len(data)
                    if (flags & 0x40) and major in (3, 4) and end >= 4:
                        ext_sz = _syncsafe_int(data[0:4]) if major == 4 else struct.unpack(">I", data[0:4])[0]
                        pos += (4 + ext_sz) if major == 3 else ext_sz

                    if major in (3, 4):
                        while pos + 10 <= end:
                            fid = data[pos : pos + 4]
                            if fid == b"\x00\x00\x00\x00":
                                break
                            raw_sz = data[pos + 4 : pos + 8]
                            if major == 4:
                                fsize = _syncsafe_int(raw_sz)
                                if pos + 10 + fsize > end:
                                    alt = struct.unpack(">I", raw_sz)[0]
                                    if pos + 10 + alt <= end:
                                        fsize = alt
                            else:
                                fsize = struct.unpack(">I", raw_sz)[0]
                            pos += 10
                            if fsize <= 0 or pos + fsize > end:
                                break
                            pl = data[pos : pos + fsize]
                            pos += fsize

                            if fid == b"APIC":
                                tags["has_embedded_art"] = True
                            elif fid == b"TIT2" and not tags["title"]:
                                tags["title"] = _clean_tag_str(_decode_id3_text(pl))
                            elif fid in (b"TPE1", b"TPE2") and not tags["artist"]:
                                tags["artist"] = _normalize_artist(_decode_id3_text(pl))
                            elif fid == b"TALB" and not tags["album"]:
                                tags["album"] = _normalize_album_title(_decode_id3_text(pl))
                            elif fid in (b"TYER", b"TDRC") and not tags["year"]:
                                yr = _decode_id3_text(pl)[:4]
                                if yr.isdigit() and 1900 <= int(yr) <= 2099:
                                    tags["year"] = yr
                            elif fid == b"TCON" and not tags["genre"]:
                                g = re.sub(r"^\(\d+\)", "", _decode_id3_text(pl)).strip()
                                tags["genre"] = _clean_tag_str(g)
                    elif major == 2:
                        while pos + 6 <= end:
                            fid = data[pos : pos + 3]
                            if fid == b"\x00\x00\x00":
                                break
                            fsize = (data[pos + 3] << 16) | (data[pos + 4] << 8) | data[pos + 5]
                            pos += 6
                            if fsize <= 0 or pos + fsize > end:
                                break
                            pl = data[pos : pos + fsize]
                            pos += fsize
                            if fid == b"PIC":
                                tags["has_embedded_art"] = True
                            elif fid == b"TT2" and not tags["title"]:
                                tags["title"] = _clean_tag_str(_decode_id3_text(pl))
                            elif fid == b"TP1" and not tags["artist"]:
                                tags["artist"] = _normalize_artist(_decode_id3_text(pl))
                            elif fid == b"TAL" and not tags["album"]:
                                tags["album"] = _normalize_album_title(_decode_id3_text(pl))

                # ID3v1 fallback if any key field is missing
                if not tags["title"] or not tags["artist"] or not tags["album"]:
                    fp.seek(0, os.SEEK_END)
                    if fp.tell() >= 128:
                        fp.seek(-128, os.SEEK_END)
                        v1 = fp.read(128)
                        if v1[:3] == b"TAG":
                            if not tags["title"]:
                                tags["title"] = _clean_tag_str(v1[3:33].decode("latin1", errors="ignore"))
                            if not tags["artist"]:
                                tags["artist"] = _normalize_artist(v1[33:63].decode("latin1", errors="ignore"))
                            if not tags["album"]:
                                tags["album"] = _normalize_album_title(v1[63:93].decode("latin1", errors="ignore"))
                            if not tags["year"]:
                                yr = v1[93:97].decode("latin1", errors="ignore").strip()
                                if yr.isdigit() and 1900 <= int(yr) <= 2099:
                                    tags["year"] = yr
        except OSError:
            pass

    elif ext in (".m4a", ".mp4", ".aac"):
        try:
            fsize = path.stat().st_size
            with open(path, "rb") as fp:
                buf = fp.read(min(fsize, 512 * 1024))
            ilst = _walk_mp4_boxes(buf, 0, len(buf), [b"moov", b"udta", b"meta", b"ilst"])
            if ilst:
                for atom, field in ((b"\xa9nam", "title"), (b"\xa9ART", "artist"), (b"\xa9alb", "album"), (b"\xa9day", "year")):
                    dbox = _walk_mp4_boxes(ilst, 0, len(ilst), [atom, b"data"])
                    if dbox and len(dbox) > 8:
                        val = dbox[8:].decode("utf-8", errors="ignore").strip()
                        if field == "artist":
                            tags[field] = _normalize_artist(val)
                        elif field == "album":
                            tags[field] = _normalize_album_title(val)
                        elif field == "year":
                            yr = val[:4]
                            if yr.isdigit():
                                tags[field] = yr
                        else:
                            tags[field] = _clean_tag_str(val)
                if _walk_mp4_boxes(ilst, 0, len(ilst), [b"covr", b"data"]):
                    tags["has_embedded_art"] = True
        except OSError:
            pass

    return tags


def _extract_id3v2_art(path: Path) -> tuple[bytes, str] | None:
    try:
        with open(path, "rb") as fp:
            hdr = fp.read(10)
            if len(hdr) < 10 or hdr[:3] != b"ID3":
                return None
            major = hdr[3]
            flags = hdr[5]
            tag_size = _syncsafe_int(hdr[6:10])
            if tag_size <= 0:
                return None
            data = fp.read(min(tag_size, 6 * 1024 * 1024))
    except OSError:
        return None

    pos = 0
    end = len(data)
    if (flags & 0x40) and major in (3, 4) and end >= 4:
        ext_size = _syncsafe_int(data[0:4]) if major == 4 else struct.unpack(">I", data[0:4])[0]
        pos += (4 + ext_size) if major == 3 else ext_size

    fallback: tuple[bytes, str] | None = None

    if major == 2:
        while pos + 6 <= end:
            fid = data[pos : pos + 3]
            if fid == b"\x00\x00\x00":
                break
            fsize = (data[pos + 3] << 16) | (data[pos + 4] << 8) | data[pos + 5]
            pos += 6
            if fsize <= 0 or pos + fsize > end:
                break
            payload = data[pos : pos + fsize]
            pos += fsize
            if fid == b"PIC" and len(payload) > 6:
                enc = payload[0]
                fmt = payload[1:4].decode("latin1", errors="ignore")
                pic_type = payload[4]
                idx = 5
                if enc in (1, 2):
                    while idx + 1 < len(payload) and payload[idx : idx + 2] != b"\x00\x00":
                        idx += 2
                    idx += 2
                else:
                    nul = payload.find(b"\x00", idx)
                    idx = (nul + 1) if nul >= 0 else len(payload)
                img = payload[idx:]
                if len(img) > 32:
                    res = (img, _detect_image_mime(img, fmt))
                    if pic_type == 3:
                        return res
                    if fallback is None:
                        fallback = res
        return fallback

    if major not in (3, 4):
        return None

    while pos + 10 <= end:
        fid = data[pos : pos + 4]
        if fid == b"\x00\x00\x00\x00":
            break
        raw_sz = data[pos + 4 : pos + 8]
        if major == 4:
            fsize = _syncsafe_int(raw_sz)
            if pos + 10 + fsize > end:
                alt = struct.unpack(">I", raw_sz)[0]
                if pos + 10 + alt <= end:
                    fsize = alt
        else:
            fsize = struct.unpack(">I", raw_sz)[0]
        frame_flags = struct.unpack(">H", data[pos + 8 : pos + 10])[0]
        pos += 10
        if fsize <= 0 or pos + fsize > end:
            break
        payload = data[pos : pos + fsize]
        pos += fsize

        if fid != b"APIC" or len(payload) < 8:
            continue

        if major == 4:
            if frame_flags & 0x0001:
                payload = payload[4:]
            if frame_flags & 0x0002:
                payload = payload.replace(b"\xff\x00", b"\xff")
        elif flags & 0x80:
            payload = payload.replace(b"\xff\x00", b"\xff")

        if len(payload) < 6:
            continue
        enc = payload[0]
        nul_mime = payload.find(b"\x00", 1)
        if nul_mime < 0 or nul_mime + 2 >= len(payload):
            continue
        mime_hint = payload[1:nul_mime].decode("latin1", errors="ignore")
        pic_type = payload[nul_mime + 1]
        idx = nul_mime + 2
        if enc in (1, 2):
            while idx + 1 < len(payload) and payload[idx : idx + 2] != b"\x00\x00":
                idx += 2
            idx += 2
        else:
            nul_desc = payload.find(b"\x00", idx)
            idx = (nul_desc + 1) if nul_desc >= 0 else len(payload)
        img = payload[idx:]
        if len(img) > 32:
            res = (img, _detect_image_mime(img, mime_hint))
            if pic_type == 3:
                return res
            if fallback is None:
                fallback = res

    return fallback


def _walk_mp4_boxes(buf: bytes, start: int, end: int, path_atoms: list[bytes]) -> bytes | None:
    if not path_atoms:
        return None
    target = path_atoms[0]
    pos = start
    while pos + 8 <= end:
        size, btype = struct.unpack(">I4s", buf[pos : pos + 8])
        hdr_len = 8
        if size == 1 and pos + 16 <= end:
            size = struct.unpack(">Q", buf[pos + 8 : pos + 16])[0]
            hdr_len = 16
        elif size == 0:
            size = end - pos
        if size < hdr_len or pos + size > end:
            break
        body_start = pos + hdr_len
        body_end = pos + size
        if btype == target:
            if len(path_atoms) == 1:
                return buf[body_start:body_end]
            child_start = body_start + 4 if btype == b"meta" else body_start
            found = _walk_mp4_boxes(buf, child_start, body_end, path_atoms[1:])
            if found is not None:
                return found
        pos = body_end
    return None


def _extract_mp4_art(path: Path) -> tuple[bytes, str] | None:
    try:
        size = path.stat().st_size
        with open(path, "rb") as fp:
            if size <= 10 * 1024 * 1024:
                buf = fp.read()
            else:
                buf = fp.read(2 * 1024 * 1024)
                if b"moov" not in buf:
                    fp.seek(max(0, size - 2 * 1024 * 1024))
                    buf = fp.read()
    except OSError:
        return None

    data_box = _walk_mp4_boxes(buf, 0, len(buf), [b"moov", b"udta", b"meta", b"ilst", b"covr", b"data"])
    if not data_box or len(data_box) <= 8:
        return None
    img = data_box[8:]
    if len(img) <= 32:
        return None
    return img, _detect_image_mime(img)


def _extract_flac_art(path: Path) -> tuple[bytes, str] | None:
    try:
        with open(path, "rb") as fp:
            if fp.read(4) != b"fLaC":
                return None
            while True:
                hdr = fp.read(4)
                if len(hdr) < 4:
                    return None
                is_last = bool(hdr[0] & 0x80)
                btype = hdr[0] & 0x7F
                blen = (hdr[1] << 16) | (hdr[2] << 8) | hdr[3]
                if btype == 6 and 32 < blen <= 6 * 1024 * 1024:
                    block = fp.read(blen)
                    pos = 4
                    mime_len = struct.unpack(">I", block[pos : pos + 4])[0]
                    pos += 4
                    mime = block[pos : pos + mime_len].decode("latin1", errors="ignore")
                    pos += mime_len
                    desc_len = struct.unpack(">I", block[pos : pos + 4])[0]
                    pos += 4 + desc_len + 16
                    img_len = struct.unpack(">I", block[pos : pos + 4])[0]
                    pos += 4
                    img = block[pos : pos + img_len]
                    if len(img) > 32:
                        return img, _detect_image_mime(img, mime)
                else:
                    fp.seek(blen, os.SEEK_CUR)
                if is_last:
                    return None
    except (OSError, struct.error):
        return None


def extract_embedded_cover_art(path: Path) -> tuple[bytes, str] | None:
    ext = path.suffix.lower()
    if ext == ".mp3":
        return _extract_id3v2_art(path)
    if ext in (".m4a", ".mp4", ".aac"):
        return _extract_mp4_art(path)
    if ext == ".flac":
        return _extract_flac_art(path)
    return None


def list_folder_cover_images(folder: Path) -> list[Path]:
    """Return candidate cover images in a folder sorted by quality (Folder.jpg / Large art first)."""
    if not folder.is_dir():
        return []
    candidates: list[tuple[int, int, Path]] = []
    try:
        with os.scandir(folder) as it:
            for entry in it:
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                low = entry.name.lower()
                ext = Path(low).suffix
                if ext not in IMAGE_EXTS:
                    continue
                try:
                    fsize = entry.stat(follow_symlinks=False).st_size
                except OSError:
                    fsize = 0
                if fsize < 1024:
                    continue

                if low in _COVER_PRIORITY_EXACT:
                    prio = 0
                elif "albumart" in low and "large" in low:
                    prio = 1
                elif "small" not in low and "thumb" not in low:
                    prio = 2
                else:
                    prio = 3
                candidates.append((prio, -fsize, Path(entry.path)))
    except (PermissionError, OSError):
        return []

    candidates.sort(key=lambda x: (x[0], x[1], x[2].name.lower()))
    return [c[2] for c in candidates]


def find_folder_cover_image(folder: Path) -> Path | None:
    imgs = list_folder_cover_images(folder)
    return imgs[0] if imgs else None


def get_cached_cover_bytes(cache_file: str) -> tuple[bytes, str] | None:
    safe_name = Path(cache_file).name
    if not safe_name or safe_name != cache_file:
        return None
    p = ART_CACHE_DIR / safe_name
    if not p.is_file():
        return None
    try:
        data = p.read_bytes()
        if len(data) < 256:
            return None
        return data, _detect_image_mime(data)
    except OSError:
        return None


def get_media_art(root_id: str, rel_path: str, cache_file: str = "") -> tuple[bytes, str] | None:
    """
    Resolve album / track cover art bytes & MIME type.
    Supports:
      - Direct cached cover file (`cache_file`)
      - Audio file (`rel_path`): embedded cover art -> cached art for track's ID3 album -> folder cover image
      - Image file (`rel_path`): direct image bytes
      - Directory (`rel_path`): cached folder art -> folder cover image -> embedded art
    """
    if cache_file:
        hit = get_cached_cover_bytes(cache_file)
        if hit:
            return hit

    if not rel_path:
        return None

    _, target = safe_resolve(root_id, rel_path)
    if not target.exists():
        return None

    if target.is_file():
        ext = target.suffix.lower()
        if ext in IMAGE_EXTS:
            try:
                data = target.read_bytes()
                mime = mimetypes.guess_type(target.name)[0] or _detect_image_mime(data)
                return data, mime
            except OSError:
                return None
        if ext in AUDIO_EXTS:
            emb = extract_embedded_cover_art(target)
            if emb:
                return emb
            tags = read_audio_tags(target)
            if tags.get("album"):
                cached = get_cached_art_path(tags["album"])
                if cached:
                    try:
                        data = cached.read_bytes()
                        return data, _detect_image_mime(data)
                    except OSError:
                        pass
            cached_parent = get_cached_art_path(target.parent.name)
            if cached_parent:
                try:
                    data = cached_parent.read_bytes()
                    return data, _detect_image_mime(data)
                except OSError:
                    pass
            folder_img = find_folder_cover_image(target.parent)
            if folder_img:
                try:
                    data = folder_img.read_bytes()
                    mime = mimetypes.guess_type(folder_img.name)[0] or _detect_image_mime(data)
                    return data, mime
                except OSError:
                    return None
        return None

    if target.is_dir():
        cached = get_cached_art_path(target.name)
        if cached:
            try:
                data = cached.read_bytes()
                return data, _detect_image_mime(data)
            except OSError:
                pass
        folder_img = find_folder_cover_image(target)
        if folder_img:
            try:
                data = folder_img.read_bytes()
                mime = mimetypes.guess_type(folder_img.name)[0] or _detect_image_mime(data)
                return data, mime
            except OSError:
                pass
        checked = 0
        try:
            with os.scandir(target) as it:
                for entry in it:
                    if checked >= 6:
                        break
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    if Path(entry.name).suffix.lower() in AUDIO_EXTS:
                        checked += 1
                        emb = extract_embedded_cover_art(Path(entry.path))
                        if emb:
                            return emb
        except (PermissionError, OSError):
            pass

    return None


def _classify_album(folder_rel: str, sub_rel: str, title: str, artist: str, is_compilation: bool) -> str:
    low_sub = sub_rel.lower().replace("\\", "/")
    low_title = title.lower()
    low_art = artist.lower()

    if low_sub.startswith("movie songs/"):
        return "Tamil Movies"
    if low_sub == "hindi" or low_sub.startswith("hindi/"):
        return "Hindi Movies" if "/" in low_sub else "Collections & Eras"
    if any(k in low_sub for k in ("bgm", "anthem", "vande mataram")):
        return "BGMs & Anthems"
    if any(k in low_sub for k in ("drama", "speech", "vivekananda", "comedy")):
        return "Dramas & Spoken"
    if any(k in low_sub for k in ("beethoven", "bizet", "borodin", "tchaikovsky", "yanni", "margazhi", "music sridhar", "classical")):
        return "Classical & Instrumental"
    if is_compilation or any(k in low_title for k in ("80s", "1990", "2003", "2008", "2010", "hits", "gaana", "hariharan")):
        return "Collections & Eras"
    if any(k in low_art for k in ("rahman", "ilaiyaraaja", "harris", "yuvan", "vidyasagar", "deva", "prakash", "mani sharma")) or low_title == "eeram":
        return "Tamil Movies"
    return "Collections & Eras" if is_compilation else "Albums"


_CATEGORY_ORDER = [
    "Tamil Movies",
    "Hindi Movies",
    "Collections & Eras",
    "BGMs & Anthems",
    "Classical & Instrumental",
    "Dramas & Spoken",
    "Albums",
]


def scan_music_albums(
    root_id: str,
    rel_path: str = "",
    limit_albums: int = 500,
    rescan: bool = False,
) -> dict[str, Any]:
    """
    Scan audio files by subfolder, enrich with full ID3/MP4 metadata (title, artist, album, year),
    classify into clean categories, resolve high-res cover art & 2x2 compilation collages,
    and build artist index.
    """
    cache_key = (root_id, rel_path)
    if not rescan and cache_key in _ALBUM_SCAN_CACHE:
        ts, payload = _ALBUM_SCAN_CACHE[cache_key]
        if (time.monotonic() - ts) < _CACHE_TTL_SEC:
            return payload

    root_path, start_dir = safe_resolve(root_id, rel_path)
    if not start_dir.is_dir():
        return {"albums": [], "categories": [], "artists": [], "album_count": 0, "track_count": 0, "missing_art_count": 0}

    albums: list[dict[str, Any]] = []
    category_counts: collections.Counter[str] = collections.Counter()
    artist_counts: collections.Counter[str] = collections.Counter()
    artist_art: dict[str, dict[str, str]] = {}
    artist_albums: dict[str, set[str]] = collections.defaultdict(set)
    total_tracks = 0
    missing_art_count = 0

    stack: list[tuple[Path, int]] = [(start_dir, 0)]
    max_depth = 6

    while stack and len(albums) < limit_albums:
        curr, depth = stack.pop()
        if depth > max_depth:
            continue

        subdirs: list[Path] = []
        audio_entries: list[os.DirEntry[str]] = []

        try:
            with os.scandir(curr) as it:
                for entry in it:
                    name_low = entry.name.lower()
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        if name_low not in _ALBUM_SKIP_DIRS and not name_low.startswith(".") and depth < max_depth:
                            subdirs.append(Path(entry.path))
                        continue
                    if Path(entry.name).suffix.lower() in AUDIO_EXTS:
                        audio_entries.append(entry)
        except (PermissionError, OSError):
            continue

        subdirs.sort(key=lambda p: _natural_key(p.name), reverse=True)
        for sd in subdirs:
            stack.append((sd, depth + 1))

        if not audio_entries:
            continue

        audio_entries.sort(key=lambda e: _natural_key(e.name))

        folder_rel = str(curr.relative_to(root_path)).replace("\\", "/")
        if folder_rel == ".":
            folder_rel = ""

        sub_rel = str(curr.relative_to(start_dir)).replace("\\", "/")
        if sub_rel == ".":
            raw_folder_title = start_dir.name or "Music"
            sub_rel = ""
        else:
            raw_folder_title = sub_rel.split("/")[-1]

        # Read ID3 / MP4 tags for all tracks in this folder
        raw_tracks: list[tuple[os.DirEntry[str], os.stat_result, dict[str, Any]]] = []
        id3_albums: collections.Counter[str] = collections.Counter()
        id3_artists: collections.Counter[str] = collections.Counter()
        id3_years: collections.Counter[str] = collections.Counter()

        for entry in audio_entries:
            try:
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            tags = read_audio_tags(Path(entry.path))
            raw_tracks.append((entry, stat, tags))
            if tags["album"]:
                id3_albums[tags["album"]] += 1
            if tags["artist"]:
                id3_artists[tags["artist"]] += 1
            if tags["year"]:
                id3_years[tags["year"]] += 1

        if not raw_tracks:
            continue

        # Determine if this folder is a single cohesive album or a multi-album compilation/mix
        tagged_alb_total = sum(id3_albums.values())
        top_id3_alb, top_id3_cnt = id3_albums.most_common(1)[0] if id3_albums else ("", 0)
        distinct_id3_albs = len(id3_albums)

        is_compilation = (
            distinct_id3_albs >= 3
            or (distinct_id3_albs == 2 and top_id3_cnt / max(1, tagged_alb_total) < 0.7)
            or raw_folder_title.lower() in {"80s", "1990-2003", "2003-2008", "2008 onwards", "new songs 2010", "rajini hits", "hariharan", "gaana", "bgms", "dramas", "hindi"}
        )

        # Pick clean display title: prefer full ID3 album title for single-album folders (fixes AE, VV, DCH, JOK, ATM, E20U18, root Eeram)
        if not is_compilation and top_id3_alb and (top_id3_cnt / max(1, len(raw_tracks)) >= 0.5):
            title = _normalize_album_title(top_id3_alb)
        else:
            title = _normalize_album_title(raw_folder_title)

        # Primary artist / composer
        if is_compilation:
            if len(id3_artists) == 1:
                primary_artist = id3_artists.most_common(1)[0][0]
            elif raw_folder_title.lower() == "hariharan":
                primary_artist = "Hariharan & Various Composers"
            elif raw_folder_title.lower() == "rajini hits":
                primary_artist = "Rajinikanth Classics"
            elif raw_folder_title.lower() == "dramas":
                primary_artist = "Crazy Mohan & Stage Comedy"
            else:
                top_names = [a for a, _ in id3_artists.most_common(3)]
                primary_artist = ", ".join(top_names) if top_names else "Various Artists"
        else:
            primary_artist = id3_artists.most_common(1)[0][0] if id3_artists else ""
            if not primary_artist:
                if "beethoven" in raw_folder_title.lower():
                    primary_artist = "Ludwig van Beethoven"
                elif "tchaikovsky" in raw_folder_title.lower():
                    primary_artist = "Pyotr Ilyich Tchaikovsky"
                elif "bizet" in raw_folder_title.lower():
                    primary_artist = "Georges Bizet"
                elif "borodin" in raw_folder_title.lower():
                    primary_artist = "Alexander Borodin"
                elif "vivekananda" in raw_folder_title.lower():
                    primary_artist = "Swami Vivekananda"
                elif "yanni" in raw_folder_title.lower():
                    primary_artist = "Yanni"

        primary_year = ""
        if not is_compilation and id3_years:
            primary_year = id3_years.most_common(1)[0][0]

        category_label = _classify_album(folder_rel, sub_rel, title, primary_artist, is_compilation)
        category_counts[category_label] += 1

        # Cover art resolution (prefer high-res fetched cache -> folder cover -> embedded art)
        folder_images = list_folder_cover_images(curr)
        cached_cover = get_cached_art_path(title, folder_rel or raw_folder_title)
        art_rel_path = ""
        art_cache_file = ""
        art_source = "none"
        collage_arts: list[dict[str, str]] = []

        if is_compilation:
            # Build up to 4 distinct images for a Spotify-style 2x2 playlist cover collage
            large_imgs = [img for img in folder_images if "small" not in img.name.lower()]
            for img in large_imgs[:4]:
                collage_arts.append({"rel_path": str(img.relative_to(root_path)).replace("\\", "/"), "cache_file": ""})

            if len(collage_arts) < 4:
                # Supplement collage with cached covers of constituent ID3 albums!
                seen_cache: set[str] = set()
                for alb_name, _ in id3_albums.most_common(12):
                    cp = get_cached_art_path(alb_name)
                    if cp and cp.name not in seen_cache:
                        seen_cache.add(cp.name)
                        collage_arts.append({"rel_path": "", "cache_file": cp.name})
                        if len(collage_arts) >= 4:
                            break

            if collage_arts:
                art_rel_path = collage_arts[0]["rel_path"]
                art_cache_file = collage_arts[0]["cache_file"]
                art_source = "collage" if len(collage_arts) >= 2 else ("cache" if art_cache_file else "folder")
            elif cached_cover:
                art_cache_file = cached_cover.name
                art_source = "cache"
            elif folder_images:
                art_rel_path = str(folder_images[0].relative_to(root_path)).replace("\\", "/")
                art_source = "folder"
        else:
            if cached_cover:
                art_cache_file = cached_cover.name
                art_source = "cache"
            elif folder_images:
                art_rel_path = str(folder_images[0].relative_to(root_path)).replace("\\", "/")
                art_source = "folder"
            else:
                for entry, _, tags in raw_tracks[:6]:
                    if tags["has_embedded_art"]:
                        art_rel_path = str(Path(entry.path).relative_to(root_path)).replace("\\", "/")
                        art_source = "embedded"
                        break

        if art_source == "none":
            missing_art_count += 1

        tracks: list[dict[str, Any]] = []
        total_size = 0
        latest_mtime = 0.0

        for entry, stat, tags in raw_tracks:
            ext = Path(entry.name).suffix.lower()
            cat, mime = classify_file(entry.name, False)
            entry_rel = str(Path(entry.path).relative_to(root_path)).replace("\\", "/")
            total_size += stat.st_size
            if stat.st_mtime > latest_mtime:
                latest_mtime = stat.st_mtime

            t_title = tags["title"] or _pretty_filename_title(entry.name)
            t_artist = tags["artist"] or (primary_artist if not is_compilation else "")
            t_album = tags["album"] or title
            t_year = tags["year"] or primary_year

            # Per-track cover art resolution
            t_art_rel = ""
            t_art_cache = ""
            if tags["has_embedded_art"]:
                t_art_rel = entry_rel
            else:
                # For compilation tracks, try that song's own movie cover in cache first!
                if is_compilation and tags["album"]:
                    tc = get_cached_art_path(tags["album"])
                    if tc:
                        t_art_cache = tc.name
                if not t_art_cache:
                    t_art_cache = art_cache_file
                    t_art_rel = art_rel_path

            if t_artist and t_artist not in ("Various Artists", "Rajinikanth Classics", "Hariharan & Various Composers"):
                artist_counts[t_artist] += 1
                alb_key = normalize_art_key(t_album or title)
                if alb_key:
                    artist_albums[t_artist].add(alb_key)
                if t_artist not in artist_art and (t_art_cache or t_art_rel):
                    artist_art[t_artist] = {"rel_path": t_art_rel, "cache_file": t_art_cache}

            tracks.append({
                "name": entry.name,
                "title": t_title,
                "artist": t_artist,
                "album": t_album,
                "folder_album": title,
                "year": t_year,
                "category_label": category_label,
                "rel_path": entry_rel,
                "folder": folder_rel,
                "art_rel_path": t_art_rel,
                "art_cache_file": t_art_cache,
                "has_art": bool(t_art_rel or t_art_cache),
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                "mtime": stat.st_mtime,
                "ext": ext,
                "category": cat,
                "mime": mime,
            })

        total_tracks += len(tracks)
        albums.append({
            "id": folder_rel or "_root",
            "title": title,
            "folder_name": raw_folder_title,
            "artist": primary_artist,
            "year": primary_year,
            "category_label": category_label,
            "is_compilation": is_compilation,
            "folder": folder_rel,
            "track_count": len(tracks),
            "total_size": total_size,
            "mtime": latest_mtime,
            "has_art": art_source != "none",
            "art_source": art_source,
            "art_rel_path": art_rel_path,
            "art_cache_file": art_cache_file,
            "collage_arts": collage_arts,
            "tracks": tracks,
        })

    cat_rank = {c: i for i, c in enumerate(_CATEGORY_ORDER)}
    albums.sort(key=lambda a: (cat_rank.get(a["category_label"], 99), _natural_key(a["title"])))

    categories = [
        {"name": c, "count": category_counts[c]}
        for c in _CATEGORY_ORDER
        if category_counts.get(c, 0) > 0
    ]

    artists = []
    for name, cnt in artist_counts.most_common(60):
        if cnt < 2:
            continue
        portrait = get_cached_artist_art_path(name)
        if portrait:
            a_rel = ""
            a_cache = portrait.name
        else:
            a_rel = artist_art.get(name, {}).get("rel_path", "")
            a_cache = artist_art.get(name, {}).get("cache_file", "")
        artists.append({
            "name": name,
            "track_count": cnt,
            "album_count": len(artist_albums.get(name, set())),
            "has_portrait": bool(portrait),
            "art_rel_path": a_rel,
            "art_cache_file": a_cache,
        })

    payload = {
        "albums": albums,
        "categories": categories,
        "artists": artists,
        "album_count": len(albums),
        "track_count": total_tracks,
        "missing_art_count": missing_art_count,
    }
    _ALBUM_SCAN_CACHE[cache_key] = (time.monotonic(), payload)
    return payload


def fetch_missing_album_covers(
    root_id: str,
    rel_path: str = "",
    force: bool = False,
    include_compilation_tracks: bool = True,
) -> dict[str, Any]:
    """Fetch 600x600 official album art for missing albums in a root share."""
    data = scan_music_albums(root_id, rel_path=rel_path, rescan=True)
    fetched = 0
    cached = 0
    not_found = 0
    details: list[dict[str, Any]] = []

    for alb in data.get("albums", []):
        if alb["is_compilation"] and alb["has_art"] and not force:
            cached += 1
            continue
        if not alb["is_compilation"] and alb["art_source"] in ("cache", "folder") and not force:
            cached += 1
            continue

        res = fetch_cover_for_album(
            album_title=alb["title"],
            artist=alb.get("artist", ""),
            folder_key=alb.get("folder") or alb.get("folder_name") or alb["title"],
            force=force,
        )
        st = res.get("status")
        if st == "fetched":
            fetched += 1
        elif st == "cached":
            cached += 1
        else:
            not_found += 1
        details.append({"album": alb["title"], **res})

    if include_compilation_tracks:
        seen_sub: set[str] = set()
        for alb in data.get("albums", []):
            if not alb["is_compilation"]:
                continue
            counts: collections.Counter[str] = collections.Counter()
            art_map: dict[str, str] = {}
            for t in alb.get("tracks", []):
                ta = t.get("album", "")
                if ta and ta != alb["title"]:
                    counts[ta] += 1
                    if ta not in art_map and t.get("artist"):
                        art_map[ta] = t["artist"]
            for sub_alb, _ in counts.most_common():
                norm = normalize_art_key(sub_alb)
                if norm in seen_sub:
                    continue
                seen_sub.add(norm)
                if get_cached_art_path(sub_alb):
                    continue
                res = fetch_cover_for_album(sub_alb, artist=art_map.get(sub_alb, ""), force=False)
                if res.get("status") == "fetched":
                    fetched += 1
                    details.append({"album": sub_alb, **res})
                elif res.get("status") == "not_found":
                    not_found += 1

    # Also fetch portrait photos for artists/composers
    for art_obj in data.get("artists", []):
        aname = art_obj.get("name", "")
        if not aname:
            continue
        if not force and art_obj.get("has_portrait"):
            continue
        ares = fetch_artist_photo(aname, force=force)
        if ares.get("status") == "fetched":
            fetched += 1
            details.append({"artist": aname, **ares})

    invalidate_album_cache()
    return {
        "fetched": fetched,
        "cached": cached,
        "not_found": not_found,
        "details": details,
    }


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
