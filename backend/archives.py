from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path
from typing import Any

ARCHIVE_EXTENSIONS = (
    ".zip", ".7z", ".rar", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2",
    ".tar.xz", ".txz", ".gz", ".bz2", ".xz", ".iso", ".cab",
)

try:
    import py7zr  # type: ignore
    HAS_PY7ZR = True
except ImportError:
    HAS_PY7ZR = False


def find_7z_binary() -> str | None:
    candidates = [
        shutil.which("7z"),
        shutil.which("7zz"),
        shutil.which("7za"),
        r"C:\Program Files\7-Zip\7z.exe",
        r"C:\Program Files (x86)\7-Zip\7z.exe",
        "/usr/bin/7z",
        "/usr/bin/7zz",
        "/usr/local/bin/7z",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def find_unrar_binary() -> str | None:
    candidates = [
        shutil.which("unrar"),
        r"C:\Program Files\WinRAR\UnRAR.exe",
        r"C:\Program Files (x86)\WinRAR\UnRAR.exe",
        "/usr/bin/unrar",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def get_archive_capabilities() -> dict[str, Any]:
    seven_z = find_7z_binary()
    unrar = find_unrar_binary()
    extract_formats = [".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz"]
    compress_formats = ["zip", "tar.gz", "tar.xz"]
    if seven_z:
        extract_formats.extend([".7z", ".rar", ".iso", ".gz", ".bz2", ".xz", ".cab"])
        compress_formats.append("7z")
    else:
        if HAS_PY7ZR:
            extract_formats.append(".7z")
            compress_formats.append("7z")
        if unrar:
            extract_formats.append(".rar")

    return {
        "has_7z": bool(seven_z),
        "seven_z_path": seven_z or "",
        "has_unrar": bool(unrar),
        "has_py7zr": HAS_PY7ZR,
        "extract_formats": sorted(set(extract_formats)),
        "compress_formats": compress_formats,
    }


def is_archive_name(name: str) -> bool:
    low = name.lower()
    return any(low.endswith(ext) for ext in ARCHIVE_EXTENSIONS)


def list_archive_entries(archive_path: Path, limit: int = 500) -> list[dict[str, Any]]:
    low = archive_path.name.lower()
    entries: list[dict[str, Any]] = []

    if low.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist()[:limit]:
                entries.append({
                    "name": info.filename,
                    "size": info.file_size,
                    "compressed_size": info.compress_size,
                    "is_dir": info.is_dir(),
                })
        return entries

    if low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        with tarfile.open(archive_path, "r:*") as tf:
            for m in tf.getmembers()[:limit]:
                entries.append({
                    "name": m.name,
                    "size": m.size,
                    "compressed_size": m.size,
                    "is_dir": m.isdir(),
                })
        return entries

    seven_z = find_7z_binary()
    if seven_z:
        proc = subprocess.run(
            [seven_z, "l", "-slt", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode == 0:
            current: dict[str, Any] = {}
            for line in proc.stdout.splitlines():
                line = line.strip()
                if not line:
                    if current.get("name"):
                        entries.append(current)
                        if len(entries) >= limit:
                            break
                    current = {}
                    continue
                if line.startswith("Path = "):
                    current["name"] = line[7:]
                elif line.startswith("Size = "):
                    try:
                        current["size"] = int(line[7:])
                    except ValueError:
                        current["size"] = 0
                elif line.startswith("Packed Size = "):
                    try:
                        current["compressed_size"] = int(line[14:])
                    except ValueError:
                        current["compressed_size"] = 0
                elif line.startswith("Folder = "):
                    current["is_dir"] = line[9:] == "+"
            if current.get("name") and len(entries) < limit:
                entries.append(current)
            # First entry in 7z -slt is sometimes the archive itself
            if entries and Path(entries[0]["name"]).name == archive_path.name:
                entries = entries[1:]
            return entries

    if low.endswith(".7z") and HAS_PY7ZR:
        with py7zr.SevenZipFile(archive_path, mode="r") as z:
            for item in z.list()[:limit]:
                entries.append({
                    "name": item.filename,
                    "size": item.uncompressed,
                    "compressed_size": item.compressed or 0,
                    "is_dir": item.is_directory,
                })
        return entries

    raise RuntimeError(
        f"Install 7-Zip (included in our setup scripts) to inspect '{archive_path.suffix}' archives."
    )


def _safe_extract_zip(archive_path: Path, dest_dir: Path, password: str = "") -> None:
    pwd = password.encode("utf-8") if password else None
    with zipfile.ZipFile(archive_path, "r") as zf:
        for member in zf.infolist():
            target = (dest_dir / member.filename).resolve()
            target.relative_to(dest_dir.resolve())
        zf.extractall(dest_dir, pwd=pwd)


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    with tarfile.open(archive_path, "r:*") as tf:
        for member in tf.getmembers():
            target = (dest_dir / member.name).resolve()
            target.relative_to(dest_dir.resolve())
        tf.extractall(dest_dir)


def extract_archive(archive_path: Path, dest_dir: Path, password: str = "") -> dict[str, Any]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    low = archive_path.name.lower()

    if low.endswith(".zip") and not password:
        _safe_extract_zip(archive_path, dest_dir)
        return {"status": "extracted", "destination": str(dest_dir), "engine": "zipfile"}

    if low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        _safe_extract_tar(archive_path, dest_dir)
        return {"status": "extracted", "destination": str(dest_dir), "engine": "tarfile"}

    seven_z = find_7z_binary()
    if seven_z:
        cmd = [seven_z, "x", "-y", f"-o{dest_dir}"]
        if password:
            cmd.append(f"-p{password}")
        else:
            cmd.append("-p-")
        cmd.append(str(archive_path))
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "7-Zip extraction failed").strip())
        return {"status": "extracted", "destination": str(dest_dir), "engine": "7z"}

    if low.endswith(".zip"):
        _safe_extract_zip(archive_path, dest_dir, password=password)
        return {"status": "extracted", "destination": str(dest_dir), "engine": "zipfile"}

    if low.endswith(".7z") and HAS_PY7ZR:
        with py7zr.SevenZipFile(archive_path, mode="r", password=password or None) as z:
            z.extractall(path=dest_dir)
        return {"status": "extracted", "destination": str(dest_dir), "engine": "py7zr"}

    if low.endswith(".rar"):
        unrar = find_unrar_binary()
        if unrar:
            cmd = [unrar, "x", "-y"]
            if password:
                cmd.append(f"-p{password}")
            else:
                cmd.append("-p-")
            cmd.extend([str(archive_path), str(dest_dir) + os.sep])
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            if proc.returncode != 0:
                raise RuntimeError((proc.stderr or proc.stdout or "UnRAR extraction failed").strip())
            return {"status": "extracted", "destination": str(dest_dir), "engine": "unrar"}

    raise RuntimeError(
        f"Cannot extract '{archive_path.name}': install 7-Zip via scripts/setup-windows.ps1 or setup-linux.sh."
    )


def create_archive(sources: list[Path], output_path: Path, fmt: str = "zip") -> dict[str, Any]:
    fmt = fmt.lower().lstrip(".")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "zip":
        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as zf:
            for src in sources:
                if src.is_dir():
                    base = src.parent
                    for root, _, files in os.walk(src):
                        root_p = Path(root)
                        if not files:
                            zf.write(root_p, arcname=str(root_p.relative_to(base)))
                        for fname in files:
                            fp = root_p / fname
                            zf.write(fp, arcname=str(fp.relative_to(base)))
                elif src.is_file():
                    zf.write(src, arcname=src.name)
        return {"status": "created", "path": str(output_path), "size": output_path.stat().st_size, "engine": "zipfile"}

    if fmt in ("tar.gz", "tgz", "tar.xz", "tar"):
        mode = "w:gz" if fmt in ("tar.gz", "tgz") else ("w:xz" if fmt == "tar.xz" else "w")
        with tarfile.open(output_path, mode) as tf:
            for src in sources:
                tf.add(src, arcname=src.name)
        return {"status": "created", "path": str(output_path), "size": output_path.stat().st_size, "engine": "tarfile"}

    if fmt == "7z":
        seven_z = find_7z_binary()
        if seven_z:
            cmd = [seven_z, "a", "-y", str(output_path)] + [str(s) for s in sources]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            if proc.returncode != 0:
                raise RuntimeError((proc.stderr or proc.stdout or "7-Zip compression failed").strip())
            return {"status": "created", "path": str(output_path), "size": output_path.stat().st_size, "engine": "7z"}
        if HAS_PY7ZR:
            with py7zr.SevenZipFile(output_path, "w") as z:
                for src in sources:
                    if src.is_dir():
                        z.writeall(src, arcname=src.name)
                    else:
                        z.write(src, arcname=src.name)
            return {"status": "created", "path": str(output_path), "size": output_path.stat().st_size, "engine": "py7zr"}
        raise RuntimeError("Install 7-Zip to create .7z archives.")

    raise ValueError(f"Unsupported archive format: {fmt}")
