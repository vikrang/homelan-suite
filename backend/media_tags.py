from __future__ import annotations

import base64
import os
import re
import struct
from functools import lru_cache
from pathlib import Path
from typing import Any

# Optional mutagen acceleration if installed; pure-Python parsers work with zero extra deps.
try:
    import mutagen  # type: ignore
    from mutagen.flac import FLAC  # type: ignore
    from mutagen.id3 import ID3  # type: ignore
    from mutagen.mp4 import MP4  # type: ignore
    HAS_MUTAGEN = True
except Exception:
    HAS_MUTAGEN = False


COVER_FILENAMES_PRIORITY = (
    "cover",
    "folder",
    "front",
    "album",
    "albumart",
    "albumartsmall",
    "albumartlarge",
    "artwork",
    "thumb",
    "poster",
    "disc",
)

COVER_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")

_DISC_DIR_RE = re.compile(r"^(cd|disc|disk)\s*\d+$", re.IGNORECASE)
_LEADING_TRACK_RE = re.compile(r"^\s*(\d{1,3})\s*[-._)]\s*(.+)$")
_GENRE_NUM_RE = re.compile(r"^\(?(\d{1,3})\)?\s*(.*)$")

# Subset of standard ID3v1 genres (indices 0..147, most common covered)
_ID3V1_GENRES = [
    "Blues", "Classic Rock", "Country", "Dance", "Disco", "Funk", "Grunge", "Hip-Hop",
    "Jazz", "Metal", "New Age", "Oldies", "Other", "Pop", "R&B", "Rap",
    "Reggae", "Rock", "Techno", "Industrial", "Alternative", "Ska", "Death Metal", "Pranks",
    "Soundtrack", "Euro-Techno", "Ambient", "Trip-Hop", "Vocal", "Jazz+Funk", "Fusion", "Trance",
    "Classical", "Instrumental", "Acid", "House", "Game", "Sound Clip", "Gospel", "Noise",
    "Alt. Rock", "Bass", "Soul", "Punk", "Space", "Meditative", "Instrumental Pop", "Instrumental Rock",
    "Ethnic", "Gothic", "Darkwave", "Techno-Industrial", "Electronic", "Pop-Folk", "Eurodance", "Dream",
    "Southern Rock", "Comedy", "Cult", "Gangsta", "Top 40", "Christian Rap", "Pop/Funk", "Jungle",
    "Native American", "Cabaret", "New Wave", "Psychedelic", "Rave", "Showtunes", "Trailer", "Lo-Fi",
    "Tribal", "Acid Punk", "Acid Jazz", "Polka", "Retro", "Musical", "Rock & Roll", "Hard Rock",
    "Folk", "Folk-Rock", "National Folk", "Swing", "Fast Fusion", "Bebop", "Latin", "Revival",
    "Celtic", "Bluegrass", "Avantgarde", "Gothic Rock", "Progressive Rock", "Psychedelic Rock",
    "Symphonic Rock", "Slow Rock", "Big Band", "Chorus", "Easy Listening", "Acoustic", "Humour",
    "Speech", "Chanson", "Opera", "Chamber Music", "Sonata", "Symphony", "Booty Bass", "Primus",
    "Porn Groove", "Satire", "Slow Jam", "Club", "Tango", "Samba", "Folklore", "Ballad",
    "Power Ballad", "Rhythmic Soul", "Freestyle", "Duet", "Punk Rock", "Drum Solo", "A Cappella",
    "Euro-House", "Dance Hall", "Goa", "Drum & Bass", "Club-House", "Hardcore", "Terror", "Indie",
    "BritPop", "Negerpunk", "Polsk Punk", "Beat", "Christian Gangsta", "Heavy Metal", "Black Metal",
    "Crossover", "Contemporary Christian", "Christian Rock", "Merengue", "Salsa", "Thrash Metal",
    "Anime", "JPop", "Synthpop",
]


def _detect_image_mime(data: bytes, hint: str = "") -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:2] == b"BM":
        return "image/bmp"
    h = (hint or "").strip().lower()
    if "png" in h:
        return "image/png"
    if "webp" in h:
        return "image/webp"
    if "gif" in h:
        return "image/gif"
    return "image/jpeg"


def _parse_int_prefix(val: str | int | None) -> int:
    if val is None:
        return 0
    if isinstance(val, int):
        return max(0, val)
    s = str(val).strip()
    if "/" in s:
        s = s.split("/", 1)[0].strip()
    m = re.match(r"^(\d+)", s)
    return int(m.group(1)) if m else 0


def _clean_genre(raw: str) -> str:
    s = (raw or "").strip().strip("\x00").strip()
    if not s:
        return ""
    m = _GENRE_NUM_RE.match(s)
    if m:
        idx = int(m.group(1))
        rest = (m.group(2) or "").strip()
        if rest:
            return rest
        if 0 <= idx < len(_ID3V1_GENRES):
            return _ID3V1_GENRES[idx]
    return s


def _decode_id3_text(raw: bytes, encoding_byte: int) -> str:
    if not raw:
        return ""
    try:
        if encoding_byte == 0:
            text = raw.decode("latin-1", errors="replace")
        elif encoding_byte == 1:
            if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
                text = raw.decode("utf-16", errors="replace")
            else:
                text = raw.decode("utf-16-le", errors="replace")
        elif encoding_byte == 2:
            text = raw.decode("utf-16-be", errors="replace")
        elif encoding_byte == 3:
            text = raw.decode("utf-8", errors="replace")
        else:
            text = raw.decode("utf-8", errors="replace")
    except Exception:
        text = raw.decode("latin-1", errors="replace")
    return text.split("\x00", 1)[0].strip()


def _syncsafe_to_int(b: bytes) -> int:
    return ((b[0] & 0x7F) << 21) | ((b[1] & 0x7F) << 14) | ((b[2] & 0x7F) << 7) | (b[3] & 0x7F)


def _unsync_decode(data: bytes) -> bytes:
    return data.replace(b"\xff\x00", b"\xff")


def _parse_apic_frame(payload: bytes, is_v22: bool = False) -> tuple[int, str, bytes] | None:
    """Return (pic_type, mime, image_bytes) from an ID3 APIC/PIC frame."""
    if len(payload) < 10:
        return None
    enc = payload[0]
    pos = 1
    if is_v22:
        fmt = payload[pos : pos + 3].decode("latin-1", errors="ignore").lower()
        pos += 3
        mime = "image/png" if "png" in fmt else "image/jpeg"
    else:
        nul = payload.find(b"\x00", pos)
        if nul < 0:
            return None
        mime = payload[pos:nul].decode("latin-1", errors="ignore").strip().lower()
        pos = nul + 1
    if pos >= len(payload):
        return None
    pic_type = payload[pos]
    pos += 1
    # Skip description (null-terminated, 2-byte null for UTF-16)
    if enc in (1, 2):
        # Scan in 2-byte steps for 0x0000
        end = pos
        while end + 1 < len(payload):
            if payload[end] == 0 and payload[end + 1] == 0:
                end += 2
                break
            end += 2
        pos = end
    else:
        nul = payload.find(b"\x00", pos)
        if nul < 0:
            return None
        pos = nul + 1
    img = payload[pos:]
    if len(img) < 32:
        return None
    return pic_type, _detect_image_mime(img, mime), img


def _parse_id3_pure(file_path: Path, want_art_bytes: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "title": "",
        "artist": "",
        "album_artist": "",
        "album": "",
        "genre": "",
        "year": "",
        "track_num": 0,
        "disc_num": 0,
        "duration_sec": 0.0,
        "has_embedded_art": False,
        "art_mime": "",
        "art_bytes": None,
    }
    try:
        file_size = file_path.stat().st_size
        with open(file_path, "rb") as f:
            hdr = f.read(10)
            audio_offset = 0
            if len(hdr) == 10 and hdr[:3] == b"ID3":
                ver_major = hdr[3]
                flags = hdr[5]
                tag_size = _syncsafe_to_int(hdr[6:10])
                audio_offset = 10 + tag_size
                # Cap tag read at 16 MB for safety
                read_len = min(tag_size, 16 * 1024 * 1024)
                tag_data = f.read(read_len)
                unsync_all = bool(flags & 0x80) and ver_major < 4
                if unsync_all:
                    tag_data = _unsync_decode(tag_data)
                pos = 0
                # Skip extended header if present
                if flags & 0x40 and len(tag_data) >= 4:
                    if ver_major == 4:
                        ext_size = _syncsafe_to_int(tag_data[0:4])
                        pos = ext_size
                    elif ver_major == 3:
                        ext_size = struct.unpack(">I", tag_data[0:4])[0]
                        pos = 4 + ext_size

                best_art_priority = 999
                while pos < len(tag_data):
                    if tag_data[pos] == 0:
                        break
                    if ver_major == 2:
                        if pos + 6 > len(tag_data):
                            break
                        fid = tag_data[pos : pos + 3].decode("latin-1", errors="ignore")
                        fsize = (tag_data[pos + 3] << 16) | (tag_data[pos + 4] << 8) | tag_data[pos + 5]
                        pos += 6
                        fflags = 0
                    else:
                        if pos + 10 > len(tag_data):
                            break
                        fid = tag_data[pos : pos + 4].decode("latin-1", errors="ignore")
                        if ver_major == 4:
                            fsize = _syncsafe_to_int(tag_data[pos + 4 : pos + 8])
                        else:
                            fsize = struct.unpack(">I", tag_data[pos + 4 : pos + 8])[0]
                        fflags = struct.unpack(">H", tag_data[pos + 8 : pos + 10])[0]
                        pos += 10

                    if fsize <= 0 or pos + fsize > len(tag_data):
                        break
                    fdata = tag_data[pos : pos + fsize]
                    pos += fsize

                    if ver_major == 4 and (fflags & 0x0002):
                        fdata = _unsync_decode(fdata)
                    if ver_major == 4 and (fflags & 0x0001) and len(fdata) >= 4:
                        fdata = fdata[4:]

                    if fid in ("APIC", "PIC"):
                        parsed = _parse_apic_frame(fdata, is_v22=(fid == "PIC"))
                        if parsed:
                            pic_type, mime, img_bytes = parsed
                            # Prefer Front Cover (3), then Other (0), then anything else
                            prio = 0 if pic_type == 3 else (1 if pic_type == 0 else 2)
                            if prio < best_art_priority:
                                best_art_priority = prio
                                out["has_embedded_art"] = True
                                out["art_mime"] = mime
                                if want_art_bytes:
                                    out["art_bytes"] = img_bytes
                    elif fid in ("TIT2", "TT2") and len(fdata) >= 2:
                        out["title"] = _decode_id3_text(fdata[1:], fdata[0])
                    elif fid in ("TPE1", "TP1") and len(fdata) >= 2:
                        out["artist"] = _decode_id3_text(fdata[1:], fdata[0])
                    elif fid in ("TPE2", "TP2") and len(fdata) >= 2:
                        out["album_artist"] = _decode_id3_text(fdata[1:], fdata[0])
                    elif fid in ("TALB", "TAL") and len(fdata) >= 2:
                        out["album"] = _decode_id3_text(fdata[1:], fdata[0])
                    elif fid in ("TCON", "TCO") and len(fdata) >= 2:
                        out["genre"] = _clean_genre(_decode_id3_text(fdata[1:], fdata[0]))
                    elif fid in ("TRCK", "TRK") and len(fdata) >= 2:
                        out["track_num"] = _parse_int_prefix(_decode_id3_text(fdata[1:], fdata[0]))
                    elif fid in ("TPOS", "TPA") and len(fdata) >= 2:
                        out["disc_num"] = _parse_int_prefix(_decode_id3_text(fdata[1:], fdata[0]))
                    elif fid in ("TDRC", "TYER", "TYE") and len(fdata) >= 2:
                        yr = _decode_id3_text(fdata[1:], fdata[0])
                        if yr and not out["year"]:
                            out["year"] = yr[:4]

            # ID3v1 fallback if title/artist/album missing
            if (not out["title"] or not out["artist"] or not out["album"]) and file_size >= 128:
                f.seek(file_size - 128)
                v1 = f.read(128)
                if len(v1) == 128 and v1[:3] == b"TAG":
                    if not out["title"]:
                        out["title"] = v1[3:33].rstrip(b"\x00 ").decode("latin-1", errors="ignore").strip()
                    if not out["artist"]:
                        out["artist"] = v1[33:63].rstrip(b"\x00 ").decode("latin-1", errors="ignore").strip()
                    if not out["album"]:
                        out["album"] = v1[63:93].rstrip(b"\x00 ").decode("latin-1", errors="ignore").strip()
                    if not out["year"]:
                        out["year"] = v1[93:97].rstrip(b"\x00 ").decode("latin-1", errors="ignore").strip()
                    if not out["track_num"] and v1[125] == 0 and v1[126] > 0:
                        out["track_num"] = v1[126]
                    if not out["genre"] and v1[127] < len(_ID3V1_GENRES):
                        out["genre"] = _ID3V1_GENRES[v1[127]]

            # Quick MP3 duration estimate from first MPEG audio frame
            if not want_art_bytes:
                out["duration_sec"] = _estimate_mp3_duration(f, audio_offset, file_size)
    except OSError:
        pass
    return out


_MPEG1_L3_BITRATES = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_MPEG2_L3_BITRATES = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]
_MPEG1_RATES = [44100, 48000, 32000, 0]
_MPEG2_RATES = [22050, 24000, 16000, 0]


def _estimate_mp3_duration(f, start_offset: int, file_size: int) -> float:
    try:
        f.seek(min(start_offset, file_size))
        chunk = f.read(8192)
        for i in range(len(chunk) - 4):
            if chunk[i] == 0xFF and (chunk[i + 1] & 0xE0) == 0xE0:
                b1, b2 = chunk[i + 1], chunk[i + 2]
                ver_bits = (b1 >> 3) & 0x03
                layer_bits = (b1 >> 1) & 0x03
                br_idx = (b2 >> 4) & 0x0F
                sr_idx = (b2 >> 2) & 0x03
                if ver_bits == 1 or layer_bits == 0 or br_idx in (0, 15) or sr_idx == 3:
                    continue
                is_mpeg1 = ver_bits == 3
                bitrate = (_MPEG1_L3_BITRATES if is_mpeg1 else _MPEG2_L3_BITRATES)[br_idx] * 1000
                sample_rate = (_MPEG1_RATES if is_mpeg1 else _MPEG2_RATES)[sr_idx]
                if bitrate <= 0 or sample_rate <= 0:
                    continue
                # Check for Xing / Info VBR frame count
                xing_pos = chunk.find(b"Xing", i, i + 64)
                if xing_pos < 0:
                    xing_pos = chunk.find(b"Info", i, i + 64)
                if xing_pos >= 0 and xing_pos + 12 <= len(chunk):
                    xflags = struct.unpack(">I", chunk[xing_pos + 4 : xing_pos + 8])[0]
                    if xflags & 0x01:
                        frames = struct.unpack(">I", chunk[xing_pos + 8 : xing_pos + 12])[0]
                        spf = 1152 if is_mpeg1 else 576
                        if frames > 0:
                            return round((frames * spf) / sample_rate, 2)
                audio_bytes = max(0, file_size - (start_offset + i))
                return round((audio_bytes * 8.0) / bitrate, 2)
    except Exception:
        pass
    return 0.0


def _parse_flac_picture_block(data: bytes) -> tuple[int, str, bytes] | None:
    if len(data) < 32:
        return None
    try:
        pos = 0
        pic_type, mime_len = struct.unpack(">II", data[pos : pos + 8])
        pos += 8
        mime = data[pos : pos + mime_len].decode("latin-1", errors="ignore")
        pos += mime_len
        desc_len = struct.unpack(">I", data[pos : pos + 4])[0]
        pos += 4 + desc_len + 16  # width, height, depth, colors
        img_len = struct.unpack(">I", data[pos : pos + 4])[0]
        pos += 4
        img = data[pos : pos + img_len]
        if len(img) < 32:
            return None
        return pic_type, _detect_image_mime(img, mime), img
    except Exception:
        return None


def _parse_flac_pure(file_path: Path, want_art_bytes: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "title": "",
        "artist": "",
        "album_artist": "",
        "album": "",
        "genre": "",
        "year": "",
        "track_num": 0,
        "disc_num": 0,
        "duration_sec": 0.0,
        "has_embedded_art": False,
        "art_mime": "",
        "art_bytes": None,
    }
    try:
        with open(file_path, "rb") as f:
            if f.read(4) != b"fLaC":
                return out
            best_prio = 999
            while True:
                bh = f.read(4)
                if len(bh) < 4:
                    break
                is_last = bool(bh[0] & 0x80)
                btype = bh[0] & 0x7F
                blen = (bh[1] << 16) | (bh[2] << 8) | bh[3]
                if btype == 0 and blen >= 18:
                    data = f.read(blen)
                    # bytes 10..17 hold 20-bit sample rate, 3-bit channels, 5-bit bps, 36-bit total samples
                    val = struct.unpack(">Q", data[10:18])[0]
                    sr = (val >> 44) & 0xFFFFF
                    total_samples = val & 0xFFFFFFFFF
                    if sr > 0 and total_samples > 0:
                        out["duration_sec"] = round(total_samples / sr, 2)
                elif btype == 4 and blen <= 4 * 1024 * 1024:
                    data = f.read(blen)
                    pos = 0
                    if len(data) >= 4:
                        vlen = struct.unpack("<I", data[0:4])[0]
                        pos = 4 + vlen
                        if pos + 4 <= len(data):
                            count = struct.unpack("<I", data[pos : pos + 4])[0]
                            pos += 4
                            for _ in range(count):
                                if pos + 4 > len(data):
                                    break
                                clen = struct.unpack("<I", data[pos : pos + 4])[0]
                                pos += 4
                                comment = data[pos : pos + clen].decode("utf-8", errors="replace")
                                pos += clen
                                if "=" not in comment:
                                    continue
                                k, v = comment.split("=", 1)
                                kl = k.strip().lower()
                                vs = v.strip()
                                if kl == "title" and not out["title"]:
                                    out["title"] = vs
                                elif kl == "artist" and not out["artist"]:
                                    out["artist"] = vs
                                elif kl in ("albumartist", "album_artist") and not out["album_artist"]:
                                    out["album_artist"] = vs
                                elif kl == "album" and not out["album"]:
                                    out["album"] = vs
                                elif kl == "genre" and not out["genre"]:
                                    out["genre"] = vs
                                elif kl in ("date", "year") and not out["year"]:
                                    out["year"] = vs[:4]
                                elif kl == "tracknumber" and not out["track_num"]:
                                    out["track_num"] = _parse_int_prefix(vs)
                                elif kl == "discnumber" and not out["disc_num"]:
                                    out["disc_num"] = _parse_int_prefix(vs)
                                elif kl == "metadata_block_picture":
                                    try:
                                        pic_raw = base64.b64decode(vs)
                                        parsed = _parse_flac_picture_block(pic_raw)
                                        if parsed:
                                            ptype, mime, img = parsed
                                            prio = 0 if ptype == 3 else 1
                                            if prio < best_prio:
                                                best_prio = prio
                                                out["has_embedded_art"] = True
                                                out["art_mime"] = mime
                                                if want_art_bytes:
                                                    out["art_bytes"] = img
                                    except Exception:
                                        pass
                elif btype == 6 and blen <= 16 * 1024 * 1024:
                    data = f.read(blen)
                    parsed = _parse_flac_picture_block(data)
                    if parsed:
                        ptype, mime, img = parsed
                        prio = 0 if ptype == 3 else 1
                        if prio < best_prio:
                            best_prio = prio
                            out["has_embedded_art"] = True
                            out["art_mime"] = mime
                            if want_art_bytes:
                                out["art_bytes"] = img
                else:
                    f.seek(blen, os.SEEK_CUR)
                if is_last:
                    break
    except OSError:
        pass
    return out


def _iter_mp4_atoms(buf: bytes, start: int = 0, end: int | None = None):
    if end is None:
        end = len(buf)
    pos = start
    while pos + 8 <= end:
        size = struct.unpack(">I", buf[pos : pos + 4])[0]
        atype = buf[pos + 4 : pos + 8]
        hdr_len = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack(">Q", buf[pos + 8 : pos + 16])[0]
            hdr_len = 16
        elif size == 0:
            size = end - pos
        if size < hdr_len or pos + size > end:
            break
        yield atype, pos + hdr_len, pos + size
        pos += size


def _parse_mp4_pure(file_path: Path, want_art_bytes: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "title": "",
        "artist": "",
        "album_artist": "",
        "album": "",
        "genre": "",
        "year": "",
        "track_num": 0,
        "disc_num": 0,
        "duration_sec": 0.0,
        "has_embedded_art": False,
        "art_mime": "",
        "art_bytes": None,
    }
    try:
        file_size = file_path.stat().st_size
        with open(file_path, "rb") as f:
            pos = 0
            moov_bytes = b""
            while pos + 8 <= file_size:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                size = struct.unpack(">I", hdr[0:4])[0]
                atype = hdr[4:8]
                hdr_len = 8
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = struct.unpack(">Q", ext)[0]
                    hdr_len = 16
                elif size == 0:
                    size = file_size - pos
                if size < hdr_len:
                    break
                if atype == b"moov":
                    payload_len = min(size - hdr_len, 16 * 1024 * 1024)
                    moov_bytes = f.read(payload_len)
                    break
                pos += size

        if not moov_bytes:
            return out

        for atype, s, e in _iter_mp4_atoms(moov_bytes):
            if atype == b"mvhd" and e - s >= 20:
                ver = moov_bytes[s]
                if ver == 0 and e - s >= 20:
                    timescale, duration = struct.unpack(">II", moov_bytes[s + 12 : s + 20])
                elif ver == 1 and e - s >= 32:
                    timescale, duration = struct.unpack(">IQ", moov_bytes[s + 20 : s + 32])
                else:
                    timescale, duration = 0, 0
                if timescale > 0 and duration > 0:
                    out["duration_sec"] = round(duration / timescale, 2)
            elif atype == b"udta":
                for u_type, us, ue in _iter_mp4_atoms(moov_bytes, s, e):
                    if u_type == b"meta" and ue - us > 4:
                        # meta has 4-byte version/flags header before child atoms
                        for m_type, ms, me in _iter_mp4_atoms(moov_bytes, us + 4, ue):
                            if m_type == b"ilst":
                                for itype, is_, ie in _iter_mp4_atoms(moov_bytes, ms, me):
                                    for dtype, ds, de in _iter_mp4_atoms(moov_bytes, is_, ie):
                                        if dtype != b"data" or de - ds < 8:
                                            continue
                                        val_bytes = moov_bytes[ds + 8 : de]
                                        if itype == b"\xa9nam":
                                            out["title"] = val_bytes.decode("utf-8", errors="replace").strip()
                                        elif itype == b"\xa9ART":
                                            out["artist"] = val_bytes.decode("utf-8", errors="replace").strip()
                                        elif itype == b"aART":
                                            out["album_artist"] = val_bytes.decode("utf-8", errors="replace").strip()
                                        elif itype == b"\xa9alb":
                                            out["album"] = val_bytes.decode("utf-8", errors="replace").strip()
                                        elif itype == b"\xa9gen":
                                            out["genre"] = val_bytes.decode("utf-8", errors="replace").strip()
                                        elif itype == b"gnre" and len(val_bytes) >= 2 and not out["genre"]:
                                            gidx = struct.unpack(">H", val_bytes[:2])[0] - 1
                                            if 0 <= gidx < len(_ID3V1_GENRES):
                                                out["genre"] = _ID3V1_GENRES[gidx]
                                        elif itype == b"\xa9day":
                                            out["year"] = val_bytes.decode("utf-8", errors="replace").strip()[:4]
                                        elif itype == b"trkn" and len(val_bytes) >= 4:
                                            out["track_num"] = struct.unpack(">H", val_bytes[2:4])[0]
                                        elif itype == b"disk" and len(val_bytes) >= 4:
                                            out["disc_num"] = struct.unpack(">H", val_bytes[2:4])[0]
                                        elif itype == b"covr" and len(val_bytes) >= 32:
                                            out["has_embedded_art"] = True
                                            out["art_mime"] = _detect_image_mime(val_bytes)
                                            if want_art_bytes and out["art_bytes"] is None:
                                                out["art_bytes"] = val_bytes
    except OSError:
        pass
    return out


def _parse_with_mutagen(file_path: Path, want_art_bytes: bool = False) -> dict[str, Any] | None:
    if not HAS_MUTAGEN:
        return None
    try:
        mf = mutagen.File(str(file_path))
        if mf is None:
            return None
        out: dict[str, Any] = {
            "title": "",
            "artist": "",
            "album_artist": "",
            "album": "",
            "genre": "",
            "year": "",
            "track_num": 0,
            "disc_num": 0,
            "duration_sec": round(float(getattr(mf.info, "length", 0.0) or 0.0), 2),
            "has_embedded_art": False,
            "art_mime": "",
            "art_bytes": None,
        }
        tags = getattr(mf, "tags", None)
        if tags is None:
            return out

        def _first(keys: tuple[str, ...]) -> str:
            for k in keys:
                if k in tags:
                    v = tags[k]
                    if hasattr(v, "text") and v.text:
                        return str(v.text[0]).strip()
                    if isinstance(v, (list, tuple)) and v:
                        return str(v[0]).strip()
                    return str(v).strip()
            return ""

        out["title"] = _first(("TIT2", "title", "\xa9nam", "Title"))
        out["artist"] = _first(("TPE1", "artist", "\xa9ART", "Author"))
        out["album_artist"] = _first(("TPE2", "albumartist", "aART"))
        out["album"] = _first(("TALB", "album", "\xa9alb", "WM/AlbumTitle"))
        out["genre"] = _clean_genre(_first(("TCON", "genre", "\xa9gen", "WM/Genre")))
        out["year"] = _first(("TDRC", "TYER", "date", "year", "\xa9day"))[:4]

        # Track & disc numbers
        if "trkn" in tags and tags["trkn"]:
            out["track_num"] = _parse_int_prefix(tags["trkn"][0][0])
        else:
            out["track_num"] = _parse_int_prefix(_first(("TRCK", "tracknumber", "WM/TrackNumber")))
        if "disk" in tags and tags["disk"]:
            out["disc_num"] = _parse_int_prefix(tags["disk"][0][0])
        else:
            out["disc_num"] = _parse_int_prefix(_first(("TPOS", "discnumber")))

        # Embedded artwork
        if isinstance(tags, ID3):
            apics = tags.getall("APIC")
            if apics:
                apics.sort(key=lambda a: 0 if getattr(a, "type", 0) == 3 else 1)
                art = apics[0]
                if getattr(art, "data", None):
                    out["has_embedded_art"] = True
                    out["art_mime"] = _detect_image_mime(art.data, getattr(art, "mime", ""))
                    if want_art_bytes:
                        out["art_bytes"] = bytes(art.data)
        elif isinstance(mf, FLAC) and getattr(mf, "pictures", None):
            pics = sorted(mf.pictures, key=lambda p: 0 if getattr(p, "type", 0) == 3 else 1)
            if pics and pics[0].data:
                out["has_embedded_art"] = True
                out["art_mime"] = _detect_image_mime(pics[0].data, getattr(pics[0], "mime", ""))
                if want_art_bytes:
                    out["art_bytes"] = bytes(pics[0].data)
        elif isinstance(mf, MP4) and "covr" in tags and tags["covr"]:
            raw = bytes(tags["covr"][0])
            out["has_embedded_art"] = True
            out["art_mime"] = _detect_image_mime(raw)
            if want_art_bytes:
                out["art_bytes"] = raw
        elif "metadata_block_picture" in tags:
            try:
                raw = base64.b64decode(tags["metadata_block_picture"][0])
                parsed = _parse_flac_picture_block(raw)
                if parsed:
                    out["has_embedded_art"] = True
                    out["art_mime"] = parsed[1]
                    if want_art_bytes:
                        out["art_bytes"] = parsed[2]
            except Exception:
                pass
        return out
    except Exception:
        return None


def _extract_raw_tags(file_path: Path, want_art_bytes: bool = False) -> dict[str, Any]:
    if HAS_MUTAGEN:
        res = _parse_with_mutagen(file_path, want_art_bytes=want_art_bytes)
        if res is not None:
            return res

    ext = file_path.suffix.lower()
    if ext == ".mp3":
        return _parse_id3_pure(file_path, want_art_bytes=want_art_bytes)
    if ext == ".flac":
        return _parse_flac_pure(file_path, want_art_bytes=want_art_bytes)
    if ext in (".m4a", ".mp4", ".aac"):
        return _parse_mp4_pure(file_path, want_art_bytes=want_art_bytes)
    return {
        "title": "",
        "artist": "",
        "album_artist": "",
        "album": "",
        "genre": "",
        "year": "",
        "track_num": 0,
        "disc_num": 0,
        "duration_sec": 0.0,
        "has_embedded_art": False,
        "art_mime": "",
        "art_bytes": None,
    }


def extract_audio_metadata(file_path: Path, lib_root: Path) -> dict[str, Any]:
    """
    Extract audio tags + embedded-art flag (without storing raw bytes in memory)
    and apply clean folder/filename fallbacks so untagged music is still categorized.
    """
    tags = _extract_raw_tags(file_path, want_art_bytes=False)
    tags.pop("art_bytes", None)

    stem = file_path.stem.strip()
    inferred_track = 0
    inferred_title = stem
    m = _LEADING_TRACK_RE.match(stem)
    if m:
        inferred_track = int(m.group(1))
        inferred_title = m.group(2).strip() or stem

    # Determine folder parts relative to library root (e.g., ["Rock", "Pink Floyd", "The Wall"])
    try:
        rel_parent = file_path.parent.relative_to(lib_root)
        parts = [p for p in rel_parent.parts if p not in (".", "")]
    except ValueError:
        parts = [file_path.parent.name] if file_path.parent.name else []

    # Strip trailing CD1/Disc 1 folder when inferring Album/Artist
    eff_parts = list(parts)
    if eff_parts and _DISC_DIR_RE.match(eff_parts[-1]) and len(eff_parts) > 1:
        eff_parts = eff_parts[:-1]

    inferred_album = eff_parts[-1] if eff_parts else lib_root.name or "Singles"
    inferred_artist = eff_parts[-2] if len(eff_parts) >= 2 else ""

    title = tags["title"] or inferred_title
    artist = tags["artist"] or tags["album_artist"] or inferred_artist or "Unknown Artist"
    album_artist = tags["album_artist"] or artist
    album = tags["album"] or inferred_album or "Unknown Album"
    genre = tags["genre"] or (parts[0] if len(parts) >= 2 else "Music")
    track_num = tags["track_num"] or inferred_track

    return {
        "title": title,
        "artist": artist,
        "album_artist": album_artist,
        "album": album,
        "genre": genre,
        "year": tags["year"],
        "track_num": track_num,
        "disc_num": tags["disc_num"],
        "duration_sec": tags["duration_sec"],
        "has_embedded_art": bool(tags["has_embedded_art"]),
        "art_mime": tags["art_mime"],
    }


@lru_cache(maxsize=256)
def _cached_embedded_art(path_str: str, mtime_ns: int) -> tuple[bytes, str] | None:
    res = _extract_raw_tags(Path(path_str), want_art_bytes=True)
    raw = res.get("art_bytes")
    if not raw:
        return None
    mime = res.get("art_mime") or _detect_image_mime(raw)
    return bytes(raw), mime


def extract_embedded_art(file_path: Path) -> tuple[bytes, str] | None:
    """Lazily extract embedded cover art (cached by path + mtime)."""
    try:
        st = file_path.stat()
    except OSError:
        return None
    return _cached_embedded_art(str(file_path), st.st_mtime_ns)


def clear_art_cache() -> None:
    _cached_embedded_art.cache_clear()


def find_folder_cover(folder: Path, stop_at: Path | None = None) -> Path | None:
    """
    Find album art image inside a folder (cover.jpg, folder.jpg, front.png, etc.,
    falling back to any image file in the folder, or parent folder for CD1/Disc 1).
    """
    search_dirs = [folder]
    if _DISC_DIR_RE.match(folder.name) and folder.parent != folder:
        if stop_at is None or str(folder.parent).startswith(str(stop_at)):
            search_dirs.append(folder.parent)

    for d in search_dirs:
        if not d.is_dir():
            continue
        candidates: list[tuple[int, str, Path]] = []
        try:
            with os.scandir(d) as it:
                for entry in it:
                    if not entry.is_file(follow_symlinks=True):
                        continue
                    ext = Path(entry.name).suffix.lower()
                    if ext not in COVER_IMAGE_EXTS:
                        continue
                    stem = Path(entry.name).stem.lower().strip()
                    prio = 100
                    for idx, kw in enumerate(COVER_FILENAMES_PRIORITY):
                        if stem == kw:
                            prio = idx
                            break
                        if stem.startswith(kw):
                            prio = 50 + idx
                            break
                    candidates.append((prio, entry.name.lower(), Path(entry.path)))
        except OSError:
            continue
        if candidates:
            candidates.sort(key=lambda x: (x[0], x[1]))
            return candidates[0][2]
    return None
