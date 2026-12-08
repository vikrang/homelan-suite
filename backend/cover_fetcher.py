from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .config import DATA_DIR

ART_CACHE_DIR = DATA_DIR / "album_art_cache"
MANIFEST_FILE = ART_CACHE_DIR / "manifest.json"

_JUNK_RE = re.compile(
    r"(https?://\S+|www\.\S+|\S+\.(?:com|net|org|in|info)|\bunknown\b|\balbum\b|\bartist\b|\bvarious\b|\ballbum\b)",
    re.IGNORECASE,
)
_SUFFIX_STRIP_RE = re.compile(
    r"(\b(?:ost|o\.s\.t|original motion picture soundtrack|soundtrack|tamil|hindi|songs|mp3|cd\s*\d+|disc\s*\d+|vol\.?\s*\d+)\b|\(\s*\d{4}\s*\)|\[\s*[^\]]+\s*\])",
    re.IGNORECASE,
)

# Helpful search aliases for abbreviated or alternate-spelling soundtracks & classical folders
_SEARCH_ALIASES: dict[str, tuple[str, str]] = {
    "dch": ("Dil Chahta Hai", "Shankar Ehsaan Loy"),
    "rang de": ("Rang De Basanti", "A.R. Rahman"),
    "ae": ("Ayutha Ezhuthu", "A.R. Rahman"),
    "atm": ("Azhagiya Tamil Magan", "A.R. Rahman"),
    "e20u18": ("Enakku 20 Unakku 18", "A.R. Rahman"),
    "ennakku 20 unnakku 18": ("Enakku 20 Unakku 18", "A.R. Rahman"),
    "jok": ("Sillunu Oru Kaadhal", "A.R. Rahman"),
    "sillunnu oru kadhal": ("Sillunu Oru Kaadhal", "A.R. Rahman"),
    "sillunu oru kaadhal": ("Sillunu Oru Kadhal", "A.R. Rahman"),
    "vv": ("Vettaiyaadu Vilaiyaadu", "Harris Jayaraj"),
    "12b": ("12B", "Harris Jayaraj"),
    "alaipayuthe": ("Alaipayuthey", "A.R. Rahman"),
    "alai payuthey": ("Alaipayuthey", "A.R. Rahman"),
    "kadalan": ("Kaadhalan", "A.R. Rahman"),
    "kadhalan": ("Kaadhalan", "A.R. Rahman"),
    "kadal desam": ("Kadhal Desam", "A.R. Rahman"),
    "kandukondein": ("Kandukondain Kandukondain", "A.R. Rahman"),
    "kandukonden kandukonden": ("Kandukondain Kandukondain", "A.R. Rahman"),
    "kangalal kaidhi sei": ("Kangalal Kaidhu Sei", "A.R. Rahman"),
    "kangalal kaithu sei": ("Kangalal Kaidhu Sei", "A.R. Rahman"),
    "may madham": ("May Madham", "A.R. Rahman"),
    "may matham": ("May Madham", "A.R. Rahman"),
    "paarthaley paravasam": ("Paarthale Paravasam", "A.R. Rahman"),
    "parthale paravasam": ("Paarthale Paravasam", "A.R. Rahman"),
    "thenaali": ("Thenali", "A.R. Rahman"),
    "vellithirai": ("Vellithirai", "G.V. Prakash Kumar"),
    "minnale": ("Minnale", "Harris Jayaraj"),
    "eeram": ("Eeram", "Thaman S"),
    "moonram pirai": ("Moondram Pirai", "Ilaiyaraaja"),
    "moondram pirai": ("Moondram Pirai", "Ilaiyaraaja"),
    "margazhi raagam": ("Margazhi Raagam", "T.M. Krishna"),
    "beethoven's 6th": ("Beethoven Symphony No. 6", ""),
    "beethoven's 9th": ("Beethoven Symphony No. 9", ""),
    "bizet": ("Bizet Carmen", "Georges Bizet"),
    "borodin": ("Borodin Polovtsian Dances", "Alexander Borodin"),
    "tchaikovsky nutcracker": ("Tchaikovsky The Nutcracker", "Tchaikovsky"),
    "yanni": ("Yanni Live at the Acropolis", "Yanni"),
    "music sridhar": ("Classical Masterpieces", "Orchestra"),
    "dramas": ("Crazy Mohan", "Crazy Mohan"),
    "vivekananda speech": ("Swami Vivekananda", "Swami Vivekananda"),
    "rajini hits": ("Baasha", "Deva"),
    "hariharan": ("Hariharan", "Hariharan"),
    "gaana": ("Tamil Gaana", "Deva"),
    "12ka4": ("One 2 Ka 4", "A.R. Rahman"),
    "one 2 ka 4": ("One 2 Ka 4", "A.R. Rahman"),
    "1947 earth": ("Earth", "A.R. Rahman"),
    "ah aah": ("Anbe Aaruyire", "A.R. Rahman"),
    "endhiran": ("Enthiran", "A.R. Rahman"),
    "kaaki chattai": ("Kakki Sattai", "Ilaiyaraaja"),
    "kalvanin kadhali": ("Kalvanin Kaadhali", "Yuvan Shankar Raja"),
    "kathal solla vanthen": ("Kadhal Solla Vandhen", "Yuvan Shankar Raja"),
    "laysa laysa": ("Lesa Lesa", "Harris Jayaraj"),
    "mmkr": ("Michael Madana Kama Rajan", "Ilaiyaraaja"),
    "nerukku ner": ("Nerrukku Ner", "Deva"),
    "ninai virukum varai": ("Ninaivirukkum Varai", "Deva"),
    "padu nilavae": ("Udhaya Geetham", "Ilaiyaraaja"),
    "udayageetham": ("Udhaya Geetham", "Ilaiyaraaja"),
    "tirupachi": ("Thirupaachi", "Dhina"),
    "ynm": ("Yaaradi Nee Mohini", "Yuvan Shankar Raja"),
    "thai moogambigai": ("Thai Mookambikai", "Ilaiyaraaja"),
    "vellithirai": ("Velli Thirai", "G.V. Prakash Kumar"),
}


def normalize_art_key(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()
    return s


def clean_album_query(text: str) -> str:
    s = _JUNK_RE.sub(" ", text or "")
    s = _SUFFIX_STRIP_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" -_|/•")
    return s


def art_cache_filename(key: str) -> str:
    norm = normalize_art_key(key)
    slug = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")[:48] or "album"
    digest = hashlib.md5(norm.encode("utf-8")).hexdigest()[:8]
    return f"{slug}_{digest}.jpg"


def load_manifest() -> dict[str, Any]:
    if not MANIFEST_FILE.is_file():
        return {}
    try:
        return json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_manifest(manifest: dict[str, Any]) -> None:
    ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(MANIFEST_FILE)


def _candidate_keys(album_title: str, folder_key: str = "") -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()

    def _add(val: str) -> None:
        n = normalize_art_key(val)
        if n and n not in seen:
            seen.add(n)
            keys.append(n)

    _add(folder_key)
    _add(album_title)
    cleaned_alb = clean_album_query(album_title)
    _add(cleaned_alb)
    if folder_key:
        _add(Path(folder_key).name)
        _add(clean_album_query(Path(folder_key).name))

    # Also check alias target title
    for k in list(keys):
        alias = _SEARCH_ALIASES.get(k)
        if alias:
            _add(alias[0])
    return keys


def _detect_image_ext_mime(data: bytes) -> tuple[str, str] | None:
    if not data or len(data) < 256:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif", "image/gif"
    return None


def get_cached_art_path(album_title: str, folder_key: str = "") -> Path | None:
    """Look up a cached or custom cover image by normalized album title, cleaned title, alias, or folder path."""
    manifest = load_manifest()
    cands = _candidate_keys(album_title, folder_key)
    # Prefer user-imported custom covers first
    for norm in cands:
        entry = manifest.get(f"custom:{norm}")
        if entry and entry.get("file"):
            p = ART_CACHE_DIR / entry["file"]
            if p.is_file() and p.stat().st_size > 256:
                return p
    for norm in cands:
        entry = manifest.get(norm)
        if entry and entry.get("file"):
            p = ART_CACHE_DIR / entry["file"]
            if p.is_file() and p.stat().st_size > 256:
                return p
        direct = ART_CACHE_DIR / art_cache_filename(norm)
        if direct.is_file() and direct.stat().st_size > 1000:
            return direct
    return None


def get_custom_or_cached_art_path(
    album_title: str = "",
    folder_key: str = "",
    container_id: str = "",
) -> Path | None:
    """Look up custom cover by exact container_id first, then custom/cached cover by album title/folder."""
    manifest = load_manifest()
    if container_id:
        entry = manifest.get(f"cid:{container_id}")
        if entry and entry.get("file"):
            p = ART_CACHE_DIR / entry["file"]
            if p.is_file() and p.stat().st_size > 256:
                return p
    if album_title or folder_key:
        return get_cached_art_path(album_title, folder_key)
    return None


def save_custom_cover(
    image_bytes: bytes,
    title: str = "",
    container_id: str = "",
    artist: str = "",
    folder_key: str = "",
) -> dict[str, Any]:
    """Validate and save a user-imported album/artist/folder cover persistently."""
    if not image_bytes:
        raise ValueError("Empty image file")
    if len(image_bytes) > 15 * 1024 * 1024:
        raise ValueError("Image is too large (max 15 MB)")
    detected = _detect_image_ext_mime(image_bytes)
    if not detected:
        raise ValueError("Unsupported image format. Please use JPG, PNG, WebP, or GIF.")
    ext, mime = detected

    key_seed = container_id or folder_key or title or "cover"
    norm_seed = normalize_art_key(key_seed) or "cover"
    slug = re.sub(r"[^a-z0-9]+", "_", norm_seed).strip("_")[:42] or "cover"
    digest = hashlib.md5(f"{key_seed}:{time.time_ns()}".encode("utf-8")).hexdigest()[:10]
    fname = f"custom_{slug}_{digest}{ext}"

    ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    dest = ART_CACHE_DIR / fname
    dest.write_bytes(image_bytes)

    manifest = load_manifest()
    meta = {
        "file": fname,
        "album": title,
        "artist": artist,
        "container_id": container_id,
        "custom": True,
        "bytes": len(image_bytes),
        "updated_at": int(time.time()),
    }
    if container_id:
        manifest[f"cid:{container_id}"] = meta
    norm_title = normalize_art_key(title)
    if norm_title:
        manifest[f"custom:{norm_title}"] = meta
        manifest[norm_title] = meta
    cleaned = normalize_art_key(clean_album_query(title))
    if cleaned and cleaned != norm_title:
        manifest[f"custom:{cleaned}"] = meta
        manifest[cleaned] = meta
    if folder_key:
        nf = normalize_art_key(folder_key)
        if nf:
            manifest[f"custom:{nf}"] = meta
            manifest[nf] = meta
    save_manifest(manifest)

    return {
        "status": "saved",
        "file": fname,
        "path": dest,
        "mime": mime,
        "bytes": len(image_bytes),
    }


def save_custom_cover_from_url(
    url: str,
    title: str = "",
    container_id: str = "",
    artist: str = "",
    folder_key: str = "",
) -> dict[str, Any]:
    clean_url = (url or "").strip()
    parsed = urllib.parse.urlparse(clean_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Please enter a valid http:// or https:// image URL")
    req = urllib.request.Request(
        clean_url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) HomeLANSuite/1.0",
            "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read(15 * 1024 * 1024 + 1)
    except Exception as exc:
        raise ValueError(f"Could not download image URL: {exc}") from exc
    return save_custom_cover(data, title=title, container_id=container_id, artist=artist, folder_key=folder_key)


def remove_custom_cover(title: str = "", container_id: str = "", folder_key: str = "") -> dict[str, Any]:
    """Remove custom/cached cover mappings for an album/container."""
    manifest = load_manifest()
    keys_to_del: set[str] = set()
    if container_id:
        keys_to_del.add(f"cid:{container_id}")
    for norm in _candidate_keys(title, folder_key):
        keys_to_del.add(f"custom:{norm}")
        keys_to_del.add(norm)

    removed_files: set[str] = set()
    removed_count = 0
    for k in keys_to_del:
        entry = manifest.pop(k, None)
        if entry:
            removed_count += 1
            if entry.get("file"):
                removed_files.add(entry["file"])

    # Also remove direct hash file if present
    for norm in _candidate_keys(title, folder_key):
        direct = ART_CACHE_DIR / art_cache_filename(norm)
        if direct.is_file():
            try:
                direct.unlink()
                removed_count += 1
            except OSError:
                pass

    still_used = {v.get("file") for v in manifest.values() if isinstance(v, dict) and v.get("file")}
    for fname in removed_files:
        if fname not in still_used:
            p = ART_CACHE_DIR / fname
            if p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass

    save_manifest(manifest)
    return {"status": "removed", "removed": removed_count}


def _clean_term(text: str) -> str:
    s = _JUNK_RE.sub(" ", text or "")
    s = re.sub(r"\s+", " ", s).strip(" -_")
    return s


def _itunes_search(term: str, entity: str = "album", country: str = "in", limit: int = 10) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode({
        "term": term,
        "media": "music",
        "entity": entity,
        "country": country,
        "limit": str(limit),
    })
    url = f"https://itunes.apple.com/search?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "HomeLANSuite/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            return data.get("results", []) or []
    except Exception:
        return []


def _saavn_search(term: str) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode({
        "__call": "autocomplete.get",
        "_format": "json",
        "_marker": "0",
        "cc": "in",
        "includeMetaTags": "1",
        "query": term,
    })
    url = f"https://www.jiosaavn.com/api.php?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "HomeLANSuite/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return []

    out: list[dict[str, Any]] = []
    for section in ("albums", "topquery", "songs"):
        items = (data.get(section) or {}).get("data") or []
        for item in items:
            if not isinstance(item, dict):
                continue
            itype = (item.get("type") or "").lower()
            if section == "topquery" and itype not in ("album", "song"):
                continue
            img = (item.get("image") or "").replace("\\/", "/")
            if not img or "default" in img.lower():
                continue
            hi_img = re.sub(r"-\d+x\d+\.(jpg|jpeg|png)$", r"-500x500.\1", img)
            more = item.get("more_info") or {}
            title = item.get("album") or item.get("title") or ""
            artist = more.get("music") or more.get("primary_artists") or more.get("singers") or item.get("description") or ""
            out.append({
                "artworkUrl600": hi_img,
                "collectionName": title,
                "artistName": artist,
                "_is_album": section == "albums" or itype == "album",
            })
    return out


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _token_overlap(a: str, b: str) -> float:
    ta = set(normalize_art_key(a).split())
    tb = set(normalize_art_key(b).split())
    if not ta or not tb:
        return 0.0
    # Exact or prefix/phonetic match (handles kadhalan/kaadhalan, sillunu/sillunnu)
    hits = 0.0
    for wa in ta:
        if wa in tb:
            hits += 1.0
        elif len(wa) >= 4:
            for wb in tb:
                if wb.startswith(wa[:4]) or wa.startswith(wb[:4]):
                    hits += 0.75
                    break
    return hits / max(1, len(ta))


def _pick_best_art(results: list[dict[str, Any]], query_album: str, query_artist: str) -> dict[str, Any] | None:
    best = None
    best_score = -1.0
    q_alb = normalize_art_key(query_album)
    q_alb_compact = _compact(query_album)
    q_art = normalize_art_key(query_artist)

    for item in results:
        art_url = item.get("artworkUrl600") or item.get("artworkUrl100") or item.get("artworkUrl60")
        if not art_url:
            continue
        col_name = item.get("collectionName") or item.get("trackName") or ""
        art_name = item.get("artistName") or ""
        col_norm = normalize_art_key(col_name)
        col_compact = _compact(col_name)

        alb_overlap = _token_overlap(q_alb, col_name)
        exact_sub = bool(q_alb and (q_alb in col_norm or (len(q_alb_compact) >= 3 and q_alb_compact in col_compact)))

        # CRITICAL: Never accept a completely unrelated album just because the composer matched!
        if alb_overlap < 0.45 and not exact_sub:
            continue

        score = alb_overlap * 3.5
        if exact_sub:
            score += 2.2
        if q_art:
            score += _token_overlap(q_art, art_name) * 1.5
            art_low = art_name.lower()
            if (
                ("rahman" in q_art and "rahman" in art_low)
                or ("harris" in q_art and "harris" in art_low)
                or ("yuvan" in q_art and "yuvan" in art_low)
                or ("ilay" in q_art and ("ilay" in art_low or "ilaiy" in art_low))
                or ("prakash" in q_art and "prakash" in art_low)
                or ("vidyasagar" in q_art and "vidyasagar" in art_low)
                or ("deva" in q_art and "deva" in art_low)
            ):
                score += 1.4

        col_low = col_name.lower()
        if "original motion picture soundtrack" in col_low:
            score += 1.0
        if any(
            bad in col_low
            for bad in (
                "karaoke",
                "lullaby",
                "8-bit",
                "cover version",
                "instrumental",
                "tribute",
                "ringtone",
                "lo-fi",
                "lofi",
                "mashup",
                "violin",
                "piano cover",
                "flute",
                "unplugged",
                "(cover)",
                "cover)",
            )
        ):
            score -= 4.5
        if col_low.endswith(" - single") and "soundtrack" not in col_low:
            score -= 0.8

        if score > best_score:
            best_score = score
            best = item

    if best is None or best_score < 1.5:
        return None
    return best


def fetch_cover_for_album(
    album_title: str,
    artist: str = "",
    folder_key: str = "",
    force: bool = False,
) -> dict[str, Any]:
    """Fetch 600x600 official album art from iTunes / Deezer and save in local cache."""
    if not force:
        existing = get_cached_art_path(album_title, folder_key)
        if existing:
            return {"status": "cached", "file": existing.name}

    norm_alb = normalize_art_key(album_title)
    cleaned_alb = clean_album_query(album_title)
    norm_clean = normalize_art_key(cleaned_alb)
    norm_fold = normalize_art_key(Path(folder_key).name if folder_key else "")
    alias = _SEARCH_ALIASES.get(norm_alb) or _SEARCH_ALIASES.get(norm_clean) or _SEARCH_ALIASES.get(norm_fold)

    if alias:
        q_album, q_artist = alias
    else:
        q_album = cleaned_alb or _clean_term(album_title)
        q_artist = _clean_term(artist)
        art_low = q_artist.lower()
        if "a r rahman" in art_low or "a.r. rahman" in art_low:
            q_artist = "A.R. Rahman"
        elif "harris jeyaraj" in art_low:
            q_artist = "Harris Jayaraj"
        elif "yuvan sankar" in art_low:
            q_artist = "Yuvan Shankar Raja"
        elif "ilayaraaja" in art_low or "ilaiyaraaja" in art_low:
            q_artist = "Ilaiyaraaja"

    if not q_album or len(q_album) < 2:
        return {"status": "skipped", "reason": "empty album name"}

    chosen = None

    # 1. Try JioSaavn first (authoritative Indian Tamil/Hindi soundtrack catalog, 500x500 covers, fast & reliable)
    sv_queries = [q_album]
    if q_artist and len(q_album.split()) <= 2:
        sv_queries.insert(0, f"{q_album} {q_artist}")
    for sv_term in sv_queries:
        sv_res = _saavn_search(sv_term)
        chosen = _pick_best_art(sv_res, q_album, q_artist)
        if chosen:
            break
        time.sleep(0.05)

    # 2. Fallback to iTunes Search API if JioSaavn missed (great for Western classical / global albums)
    if not chosen:
        itunes_queries = []
        if q_artist:
            itunes_queries.append((f"{q_album} {q_artist}", "album", "in"))
        itunes_queries.append((q_album, "album", "in"))
        itunes_queries.append((f"{q_album} {q_artist}".strip(), "album", "us"))

        for term, entity, country in itunes_queries:
            results = _itunes_search(term, entity=entity, country=country, limit=10)
            chosen = _pick_best_art(results, q_album, q_artist)
            if chosen:
                break
            time.sleep(0.2)

    if not chosen:
        return {"status": "not_found", "query": q_album}

    if chosen.get("artworkUrl600"):
        hi_url = chosen["artworkUrl600"]
    else:
        raw_url = chosen.get("artworkUrl100") or chosen.get("artworkUrl60")
        hi_url = re.sub(r"\d+x\d+bb\.", "600x600bb.", raw_url)

    try:
        req = urllib.request.Request(hi_url, headers={"User-Agent": "HomeLANSuite/1.0"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            img_bytes = resp.read()
        if len(img_bytes) < 1000:
            return {"status": "error", "reason": "image too small"}
    except Exception as exc:
        return {"status": "error", "reason": str(exc)}

    ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    fname = art_cache_filename(folder_key or album_title)
    dest = ART_CACHE_DIR / fname
    dest.write_bytes(img_bytes)

    manifest = load_manifest()
    meta = {
        "file": fname,
        "album": album_title,
        "matched_collection": chosen.get("collectionName", ""),
        "matched_artist": chosen.get("artistName", ""),
        "bytes": len(img_bytes),
    }
    if norm_alb:
        manifest[norm_alb] = meta
    if norm_clean and norm_clean != norm_alb:
        manifest[norm_clean] = meta
    if folder_key:
        manifest[normalize_art_key(folder_key)] = meta
    save_manifest(manifest)

    return {"status": "fetched", "file": fname, "matched": chosen.get("collectionName", ""), "bytes": len(img_bytes)}


# -------------------- Artist Portrait Photos --------------------

_ARTIST_WIKI_PAGES: dict[str, str] = {
    "a r rahman": "A. R. Rahman",
    "ilaiyaraaja": "Ilaiyaraaja",
    "yuvan shankar raja": "Yuvan Shankar Raja",
    "harris jayaraj": "Harris Jayaraj",
    "yanni": "Yanni",
    "vidyasagar": "Vidyasagar (composer)",
    "shankar ehsaan loy": "Shankar–Ehsaan–Loy",
    "deva": "Deva (composer)",
    "leonard slatkin": "Leonard Slatkin",
    "g v prakash kumar": "G. V. Prakash Kumar",
    "colonial cousins": "Colonial Cousins",
    "mani sharma": "Mani Sharma",
    "t m krishna bombay jayashri": "T. M. Krishna",
    "alexander borodin": "Alexander Borodin",
    "devi sri prasad": "Devi Sri Prasad",
    "karthik raja": "Karthik Raja",
    "bombay jayashri": "Bombay Jayashri",
    "sir simon rattle": "Simon Rattle",
    "asha bhosle": "Asha Bhosle",
    "georges bizet": "Georges Bizet",
    "bharadwaj": "Bharadwaj (composer)",
    "m s viswanathan": "M. S. Viswanathan",
    "hariharan": "Hariharan (singer)",
    "himesh reshammiya": "Himesh Reshammiya",
    "vijay antony": "Vijay Antony",
    "karthik": "Karthik (singer)",
    "srikanth deva": "Srikanth Deva",
    "s a rajkumar": "S. A. Rajkumar",
    "swami vivekananda": "Swami Vivekananda",
    "daler mehndi": "Daler Mehndi",
    "rajinikanth": "Rajinikanth",
    "ludwig van beethoven": "Ludwig van Beethoven",
    "pyotr ilyich tchaikovsky": "Pyotr Ilyich Tchaikovsky",
}


def artist_art_filename(artist_name: str) -> str:
    norm = normalize_art_key(artist_name)
    slug = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")[:42] or "artist"
    digest = hashlib.md5(f"artist:{norm}".encode("utf-8")).hexdigest()[:8]
    return f"artist_{slug}_{digest}.jpg"


def get_cached_artist_art_path(artist_name: str) -> Path | None:
    norm = normalize_art_key(artist_name)
    if not norm:
        return None
    manifest = load_manifest()
    entry = manifest.get(f"artist:{norm}")
    if entry and entry.get("file"):
        p = ART_CACHE_DIR / entry["file"]
        if p.is_file() and p.stat().st_size > 1000:
            return p
    direct = ART_CACHE_DIR / artist_art_filename(artist_name)
    if direct.is_file() and direct.stat().st_size > 1000:
        return direct
    return None


def _saavn_artist_photo(artist_name: str) -> tuple[str, str] | None:
    q_norm = normalize_art_key(artist_name)
    # Use JioSaavn's dedicated artist search endpoint (much more accurate than autocomplete)
    queries = [artist_name]
    if q_norm == "a r rahman":
        queries = ["A.R. Rahman"]
    elif q_norm == "t m krishna bombay jayashri":
        queries = ["T. M. Krishna", "Bombay Jayashri"]

    candidates: list[dict[str, Any]] = []
    for q in queries:
        params = urllib.parse.urlencode({
            "__call": "search.getArtistResults",
            "_format": "json",
            "_marker": "0",
            "cc": "in",
            "q": q,
            "n": "5",
        })
        url = f"https://www.jiosaavn.com/api.php?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "HomeLANSuite/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                candidates.extend(data.get("results") or [])
        except Exception:
            continue

    best_url = ""
    best_name = ""
    best_score = -1.0
    for item in candidates:
        if not isinstance(item, dict):
            continue
        img = (item.get("image") or "").replace("\\/", "/")
        if not img or "default" in img.lower() or "placeholder" in img.lower():
            continue
        name = item.get("name") or item.get("title") or ""
        name_norm = normalize_art_key(name)
        ov = _token_overlap(q_norm, name)
        # Also allow matching filename slug like Srikanth_Deva_000... when Saavn's display name is abbreviated
        img_slug_ov = _token_overlap(q_norm, Path(urllib.parse.urlparse(img).path).stem)
        eff_ov = max(ov, img_slug_ov)
        if eff_ov < 0.65 and q_norm not in name_norm:
            continue
        score = eff_ov * 3.0 + (1.5 if q_norm == name_norm else 0.0)
        if "/artists/" in img:
            score += 0.8
        if score > best_score:
            best_score = score
            # Upgrade both _50x50.jpg (artists) and -50x50.jpg (albums) to 500x500 HD
            best_url = re.sub(r"([-_])\d+x\d+\.(jpg|jpeg|png)$", r"\g<1>500x500.\2", img)
            best_name = name

    return (best_url, best_name) if best_url else None


def _deezer_artist_photo(artist_name: str) -> tuple[str, str] | None:
    q_norm = normalize_art_key(artist_name)
    q_search = "T. M. Krishna" if q_norm == "t m krishna bombay jayashri" else artist_name
    params = urllib.parse.urlencode({"q": q_search, "limit": "5"})
    url = f"https://api.deezer.com/search/artist?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "HomeLANSuite/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None

    best_url = ""
    best_name = ""
    best_score = -1.0
    for item in data.get("data") or []:
        if not isinstance(item, dict):
            continue
        img = item.get("picture_big") or item.get("picture_xl") or item.get("picture_medium") or ""
        if not img or "/images/artist//" in img:
            continue
        name = item.get("name") or ""
        ov = max(_token_overlap(q_norm, name), _token_overlap(normalize_art_key(q_search), name))
        # Allow last-name exact match for classical composers (e.g., "Alexander Borodin" -> "Borodin")
        q_tokens = q_norm.split()
        last_match = bool(len(q_tokens) >= 2 and normalize_art_key(name) == q_tokens[-1])
        if ov < 0.65 and not last_match:
            continue
        score = ov * 3.0 + (1.2 if last_match else 0.0)
        if score > best_score:
            best_score = score
            best_url = img
            best_name = name

    return (best_url, best_name) if best_url else None


def _wikipedia_artist_photo(artist_name: str) -> tuple[str, str] | None:
    norm = normalize_art_key(artist_name)
    page = _ARTIST_WIKI_PAGES.get(norm) or artist_name.strip()
    if not page:
        return None
    slug = urllib.parse.quote(page.replace(" ", "_"), safe="")
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "HomeLANSuite/1.0 (https://github.com/vikrang/homelan-suite; contact: local)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None

    thumb = (data.get("thumbnail") or {}).get("source") or ""
    orig = (data.get("originalimage") or {}).get("source") or ""
    img_url = thumb or orig
    if not img_url or img_url.lower().endswith(".svg"):
        return None
    return img_url, data.get("title", page)


def _download_image_bytes(url: str) -> bytes | None:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "HomeLANSuite/1.0 (https://github.com/vikrang/homelan-suite; contact: local)"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = resp.read()
        if len(data) >= 1500 and (
            data.startswith(b"\xff\xd8\xff")
            or data.startswith(b"\x89PNG\r\n\x1a\n")
            or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")
        ):
            return data
    except Exception:
        return None
    return None


def fetch_artist_photo(artist_name: str, force: bool = False) -> dict[str, Any]:
    """Fetch a 500x500 HD portrait photo for an artist/composer (JioSaavn -> Deezer -> Wikipedia)."""
    clean_name = (artist_name or "").strip()
    norm = normalize_art_key(clean_name)
    if not norm or norm in ("various artists", "chorus", "unknown", "unknown artist"):
        return {"status": "skipped", "reason": "generic artist"}

    if not force:
        existing = get_cached_artist_art_path(clean_name)
        if existing:
            return {"status": "cached", "file": existing.name}

    candidates: list[tuple[str, str, str]] = []
    sv_hit = _saavn_artist_photo(clean_name)
    if sv_hit:
        sv_url, sv_name = sv_hit
        candidates.append((sv_url, sv_name, "saavn"))
        alt_150 = re.sub(r"([-_])500x500\.(jpg|jpeg|png)$", r"\g<1>150x150.\2", sv_url)
        if alt_150 != sv_url:
            candidates.append((alt_150, sv_name, "saavn"))

    dz_hit = _deezer_artist_photo(clean_name)
    if dz_hit:
        candidates.append((dz_hit[0], dz_hit[1], "deezer"))

    wiki_hit = _wikipedia_artist_photo(clean_name)
    if wiki_hit:
        candidates.append((wiki_hit[0], wiki_hit[1], "wikipedia"))

    img_bytes = None
    matched_name = ""
    source = ""
    for url, mname, src in candidates:
        data = _download_image_bytes(url)
        if data:
            img_bytes = data
            matched_name = mname
            source = src
            break

    if not img_bytes:
        return {"status": "not_found", "artist": clean_name}

    ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    fname = artist_art_filename(clean_name)
    dest = ART_CACHE_DIR / fname
    dest.write_bytes(img_bytes)

    manifest = load_manifest()
    manifest[f"artist:{norm}"] = {
        "file": fname,
        "artist": clean_name,
        "matched_artist": matched_name,
        "source": source,
        "bytes": len(img_bytes),
    }
    save_manifest(manifest)

    return {"status": "fetched", "file": fname, "matched": matched_name, "source": source, "bytes": len(img_bytes)}
