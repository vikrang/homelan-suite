from __future__ import annotations

import csv
import html
import io
import mimetypes
import os
import posixpath
import re
import shutil
import subprocess
import tarfile
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from fastapi.responses import Response

from .android import _adb_download_to_temp, _ftp_download_to_temp, _get_dev_or_404, is_android_root
from .archives import find_7z_binary, find_unrar_binary
from .cloud import (
    _get_cloud_or_404,
    _rclone_download_to_temp,
    _webdav_download_to_temp,
    is_cloud_root,
    is_local_cloud_root,
)
from .drives import safe_resolve

COMIC_EXTS = {".cbz", ".cbr", ".cb7", ".cbt"}
EBOOK_EXTS = {".epub"}
OFFICE_EXTS = {".docx", ".xlsx", ".pptx", ".csv", ".tsv"}
PAGE_IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif"}

# Small cache for remote cloud/android files opened in comic/ebook reader (keeps page turns instant!)
_REMOTE_CACHE: dict[str, tuple[float, Path]] = {}


def _natural_key(text: str) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", text)]


def _get_local_or_cached_file(root_id: str, rel_path: str) -> Path:
    """Resolve file to a local Path, caching remote cloud/android downloads briefly for fast page flipping."""
    import time

    if not is_android_root(root_id) and not (is_cloud_root(root_id) and not is_local_cloud_root(root_id)):
        _, target = safe_resolve(root_id, rel_path)
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        return target

    cache_key = f"{root_id}::{rel_path}"
    now = time.monotonic()
    # Clean expired cache entries (>15 min)
    for k in list(_REMOTE_CACHE.keys()):
        ts, p = _REMOTE_CACHE[k]
        if now - ts > 900:
            p.unlink(missing_ok=True)
            _REMOTE_CACHE.pop(k, None)

    if cache_key in _REMOTE_CACHE:
        _, cached_p = _REMOTE_CACHE[cache_key]
        if cached_p.exists():
            _REMOTE_CACHE[cache_key] = (now, cached_p)
            return cached_p

    if is_android_root(root_id):
        dev = _get_dev_or_404(root_id)
        tmp_p, _ = (
            _adb_download_to_temp(dev, rel_path)
            if dev["mode"] == "adb"
            else _ftp_download_to_temp(dev, rel_path)
        )
    else:
        dev = _get_cloud_or_404(root_id)
        tmp_p, _ = (
            _webdav_download_to_temp(dev, rel_path)
            if dev["mode"] == "webdav"
            else _rclone_download_to_temp(dev, rel_path)
        )

    _REMOTE_CACHE[cache_key] = (now, tmp_p)
    return tmp_p


def _is_valid_comic_image(name: str) -> bool:
    low = name.replace("\\", "/").lower()
    if "__macosx" in low or "/." in low or Path(low).name.startswith("."):
        return False
    return Path(low).suffix in PAGE_IMG_EXTS


# =====================================================================
# Comic Book Reader (.cbz, .cbr, .cb7, .cbt)
# =====================================================================

def _detect_comic_format(path: Path) -> str:
    """Detect real underlying archive format (many .cbr files are actually ZIP and vice versa!)."""
    try:
        with open(path, "rb") as f:
            magic = f.read(16)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Cannot read comic file: {exc}") from exc

    if magic.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return "zip"
    if magic.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")):
        return "rar"
    if magic.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    ext = path.suffix.lower()
    if ext == ".cbt":
        return "tar"
    if ext == ".cbz":
        return "zip"
    if ext == ".cbr":
        return "rar"
    if ext == ".cb7":
        return "7z"
    return "zip"


def _list_7z_image_entries(path: Path) -> list[str]:
    seven_z = find_7z_binary()
    if not seven_z:
        unrar = find_unrar_binary()
        if unrar and _detect_comic_format(path) == "rar":
            proc = subprocess.run([unrar, "lb", str(path)], capture_output=True, text=True, timeout=30)
            if proc.returncode == 0:
                return [ln.strip() for ln in proc.stdout.splitlines() if _is_valid_comic_image(ln.strip())]
        raise HTTPException(
            status_code=400,
            detail="Install 7-Zip (via scripts/setup-windows.ps1 or 'winget install 7zip.7zip') to read RAR/7z (.cbr/.cb7) comic books. ZIP comics (.cbz) work natively!",
        )

    proc = subprocess.run([seven_z, "l", "-slt", str(path)], capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise HTTPException(status_code=400, detail=f"Cannot open comic archive: {proc.stderr or proc.stdout}")

    pages: list[str] = []
    cur_path = ""
    is_dir = False
    for line in proc.stdout.splitlines():
        s = line.strip()
        if not s:
            if cur_path and not is_dir and _is_valid_comic_image(cur_path):
                pages.append(cur_path)
            cur_path = ""
            is_dir = False
            continue
        if s.startswith("Path = "):
            cur_path = s[7:]
        elif s.startswith("Folder = "):
            is_dir = s[9:] == "+"
    if cur_path and not is_dir and _is_valid_comic_image(cur_path):
        pages.append(cur_path)
    # First entry can be the archive path itself
    if pages and Path(pages[0]).name == path.name:
        pages = pages[1:]
    return pages


def get_comic_info(root_id: str, rel_path: str) -> dict[str, Any]:
    path = _get_local_or_cached_file(root_id, rel_path)
    fmt = _detect_comic_format(path)
    pages: list[str] = []

    if fmt == "zip":
        with zipfile.ZipFile(path, "r") as zf:
            pages = [info.filename for info in zf.infolist() if not info.is_dir() and _is_valid_comic_image(info.filename)]
    elif fmt == "tar":
        with tarfile.open(path, "r:*") as tf:
            pages = [m.name for m in tf.getmembers() if m.isfile() and _is_valid_comic_image(m.name)]
    else:
        pages = _list_7z_image_entries(path)

    pages.sort(key=_natural_key)
    return {
        "name": Path(rel_path).name,
        "format": fmt,
        "page_count": len(pages),
        "pages": pages,
    }


def get_comic_page_response(root_id: str, rel_path: str, page_index: int) -> Response:
    path = _get_local_or_cached_file(root_id, rel_path)
    info = get_comic_info(root_id, rel_path)
    pages = info["pages"]
    if page_index < 0 or page_index >= len(pages):
        raise HTTPException(status_code=404, detail="Comic page out of range")

    entry_name = pages[page_index]
    fmt = info["format"]
    data: bytes

    if fmt == "zip":
        with zipfile.ZipFile(path, "r") as zf:
            data = zf.read(entry_name)
    elif fmt == "tar":
        with tarfile.open(path, "r:*") as tf:
            f = tf.extractfile(entry_name)
            if not f:
                raise HTTPException(status_code=404, detail="Page not readable")
            data = f.read()
    else:
        seven_z = find_7z_binary()
        if seven_z:
            proc = subprocess.run([seven_z, "e", "-so", str(path), entry_name], capture_output=True, timeout=30)
            if proc.returncode != 0:
                raise HTTPException(status_code=500, detail="7-Zip failed to extract comic page")
            data = proc.stdout
        else:
            unrar = find_unrar_binary()
            if not unrar:
                raise HTTPException(status_code=400, detail="Install 7-Zip to read .cbr/.cb7 comic pages")
            proc = subprocess.run([unrar, "p", "-inul", str(path), entry_name], capture_output=True, timeout=30)
            if proc.returncode != 0:
                raise HTTPException(status_code=500, detail="UnRAR failed to extract comic page")
            data = proc.stdout

    mime, _ = mimetypes.guess_type(entry_name)
    return Response(
        content=data,
        media_type=mime or "image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


# =====================================================================
# EPUB E-Book Reader (.epub)
# =====================================================================

def read_epub_book(root_id: str, rel_path: str) -> dict[str, Any]:
    path = _get_local_or_cached_file(root_id, rel_path)
    chapters: list[dict[str, str]] = []
    title = Path(rel_path).stem

    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        opf_path = ""
        if "META-INF/container.xml" in names:
            c_root = ET.fromstring(zf.read("META-INF/container.xml"))
            rf = c_root.find(".//{*}rootfile")
            if rf is not None:
                opf_path = rf.attrib.get("full-path", "")

        spine_files: list[str] = []
        if opf_path and opf_path in names:
            opf_dir = posixpath.dirname(opf_path)
            opf_root = ET.fromstring(zf.read(opf_path))
            t_el = opf_root.find(".//{*}title")
            if t_el is not None and t_el.text:
                title = t_el.text.strip()
            manifest: dict[str, str] = {}
            for item in opf_root.findall(".//{*}manifest/{*}item"):
                iid = item.attrib.get("id", "")
                href = item.attrib.get("href", "")
                if iid and href:
                    full = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else href
                    manifest[iid] = full
            for itemref in opf_root.findall(".//{*}spine/{*}itemref"):
                idref = itemref.attrib.get("idref", "")
                if idref in manifest and manifest[idref] in names:
                    spine_files.append(manifest[idref])

        if not spine_files:
            spine_files = sorted(
                [n for n in names if n.lower().endswith((".xhtml", ".html", ".htm"))],
                key=_natural_key,
            )

        for idx, ch_file in enumerate(spine_files[:120]):
            raw_html = zf.read(ch_file).decode("utf-8", errors="replace")
            # Strip scripts/styles and extract clean body text/markup
            raw_html = re.sub(r"<(script|style|head)[^>]*>.*?</\1>", "", raw_html, flags=re.IGNORECASE | re.DOTALL)
            body_m = re.search(r"<body[^>]*>(.*)</body>", raw_html, flags=re.IGNORECASE | re.DOTALL)
            body = body_m.group(1) if body_m else raw_html
            # Keep safe structural HTML tags only
            safe_body = re.sub(r"</?(?!p|br|h1|h2|h3|h4|em|i|b|strong|blockquote|ul|ol|li|hr|div|span\b)[^>]+>", "", body, flags=re.IGNORECASE)
            # Strip inline event handlers
            safe_body = re.sub(r"\son\w+\s*=\s*(['\"]).*?\1", "", safe_body, flags=re.IGNORECASE)
            plain_check = re.sub(r"<[^>]+>", "", safe_body).strip()
            if not plain_check:
                continue
            h_match = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", safe_body, flags=re.IGNORECASE | re.DOTALL)
            ch_title = re.sub(r"<[^>]+>", "", h_match.group(1)).strip() if h_match else f"Chapter {len(chapters) + 1}"
            chapters.append({"index": len(chapters), "title": ch_title[:80] or f"Section {idx + 1}", "html": safe_body})

    return {"title": title, "chapter_count": len(chapters), "chapters": chapters}


# =====================================================================
# Office Document Previewer (.docx, .xlsx, .pptx, .csv, .tsv)
# =====================================================================

def _read_docx_html(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise HTTPException(status_code=400, detail="Invalid DOCX file")
        root = ET.fromstring(zf.read("word/document.xml"))

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    blocks: list[str] = []
    body = root.find("w:body", ns)
    if body is None:
        return {"kind": "html", "html": "<p>Empty document</p>"}

    for child in body:
        tag = child.tag.split("}")[-1]
        if tag == "p":
            texts = [t.text for t in child.findall(".//w:t", ns) if t.text]
            line = "".join(texts).strip()
            if not line:
                continue
            pstyle = child.find(".//w:pStyle", ns)
            sname = (pstyle.attrib.get(f"{{{ns['w']}}}val", "") if pstyle is not None else "").lower()
            if "heading1" in sname or sname == "title":
                blocks.append(f"<h2>{html.escape(line)}</h2>")
            elif "heading2" in sname or "subtitle" in sname:
                blocks.append(f"<h3>{html.escape(line)}</h3>")
            elif "heading" in sname:
                blocks.append(f"<h4>{html.escape(line)}</h4>")
            else:
                blocks.append(f"<p>{html.escape(line)}</p>")
        elif tag == "tbl":
            rows_html = []
            for tr in child.findall("w:tr", ns):
                cells = []
                for tc in tr.findall("w:tc", ns):
                    cell_txt = " ".join("".join(t.text or "" for t in p.findall(".//w:t", ns)) for p in tc.findall(".//w:p", ns)).strip()
                    cells.append(f"<td>{html.escape(cell_txt)}</td>")
                if cells:
                    rows_html.append("<tr>" + "".join(cells) + "</tr>")
            if rows_html:
                blocks.append("<table class='doc-table'>" + "".join(rows_html) + "</table>")

    return {"kind": "html", "html": "\n".join(blocks) or "<p>Empty document</p>"}


def _read_xlsx_tables(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(".//{*}si"):
                shared_strings.append("".join(t.text or "" for t in si.findall(".//{*}t")))

        sheet_names: list[str] = []
        if "xl/workbook.xml" in names:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            for sh in wb_root.findall(".//{*}sheet"):
                sheet_names.append(sh.attrib.get("name", f"Sheet {len(sheet_names) + 1}"))

        sheet_files = sorted(
            [n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)],
            key=_natural_key,
        )

        sheets: list[dict[str, Any]] = []
        for idx, sf in enumerate(sheet_files[:12]):
            s_root = ET.fromstring(zf.read(sf))
            rows: list[list[str]] = []
            for row_el in s_root.findall(".//{*}sheetData/{*}row")[:250]:
                row_vals: list[str] = []
                for c in row_el.findall("{*}c"):
                    ctype = c.attrib.get("t", "")
                    val = ""
                    if ctype == "s":
                        v_el = c.find("{*}v")
                        if v_el is not None and v_el.text and v_el.text.isdigit():
                            si_idx = int(v_el.text)
                            val = shared_strings[si_idx] if si_idx < len(shared_strings) else ""
                    elif ctype == "inlineStr":
                        val = "".join(t.text or "" for t in c.findall(".//{*}t"))
                    else:
                        v_el = c.find("{*}v")
                        val = v_el.text if v_el is not None and v_el.text else ""
                    row_vals.append(val)
                if any(v != "" for v in row_vals):
                    rows.append(row_vals[:40])
            sheets.append({
                "name": sheet_names[idx] if idx < len(sheet_names) else f"Sheet {idx + 1}",
                "rows": rows,
            })

    return {"kind": "sheets", "sheets": sheets}


def _read_pptx_slides(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path, "r") as zf:
        slide_files = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=_natural_key,
        )
        slides = []
        for idx, sf in enumerate(slide_files[:100]):
            s_root = ET.fromstring(zf.read(sf))
            lines = []
            for p in s_root.findall(".//{*}p"):
                txt = "".join(t.text or "" for t in p.findall(".//{*}t")).strip()
                if txt:
                    lines.append(txt)
            slides.append({"number": idx + 1, "lines": lines})
    return {"kind": "slides", "slides": slides}


def _read_csv_table(path: Path) -> dict[str, Any]:
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    rows: list[list[str]] = []
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f, delimiter=delim)
        for i, row in enumerate(reader):
            if i >= 300:
                break
            rows.append(row[:40])
    return {"kind": "sheets", "sheets": [{"name": path.name, "rows": rows}]}


def read_office_document(root_id: str, rel_path: str) -> dict[str, Any]:
    path = _get_local_or_cached_file(root_id, rel_path)
    ext = Path(rel_path).suffix.lower()
    if ext == ".docx":
        return _read_docx_html(path)
    if ext == ".xlsx":
        return _read_xlsx_tables(path)
    if ext == ".pptx":
        return _read_pptx_slides(path)
    if ext in (".csv", ".tsv"):
        return _read_csv_table(path)
    raise HTTPException(status_code=400, detail=f"Unsupported office format: {ext}")
