"""Bidirectional Peer-to-Peer file & directory transfer across HomeLAN nodes.

Supports:
  - Remote Peer -> Local PC  (files & nested directories)
  - Local PC -> Remote Peer  (files & nested directories, zero URL switching!)
  - Remote Peer A -> Remote Peer B (stream relay via local staging)
  - Both Copy and Move (deletes source only after destination write succeeds)
"""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException

from .discovery import discovery_service
from .drives import safe_resolve
from .files import delete_items


def _unique_path(dst_dir: Path, name: str) -> Path:
    candidate = dst_dir / name
    if not candidate.exists():
        return candidate
    if candidate.is_dir():
        i = 1
        while (dst_dir / f"{name} ({i})").exists():
            i += 1
        return dst_dir / f"{name} ({i})"
    stem, suf = candidate.stem, candidate.suffix
    i = 1
    while (dst_dir / f"{stem} ({i}){suf}").exists():
        i += 1
    return dst_dir / f"{stem} ({i}){suf}"


def _extract_zip_into_dir(zip_path: Path, dst_dir: Path, src_name: str) -> tuple[Path, int, int]:
    """Safely extract a peer batch-download ZIP of a directory into dst_dir.

    Returns (target_dir, file_count, total_bytes).
    """
    target_dir = _unique_path(dst_dir, src_name)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_abs = os.path.abspath(str(target_dir))

    file_count = 0
    total_bytes = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        members = zf.infolist()
        if not members:
            return target_dir, 0, 0

        for info in members:
            raw_name = info.filename.replace("\\", "/")
            parts = [p for p in raw_name.split("/") if p and p not in (".", "..")]
            if not parts:
                continue
            # Batch-download zips directories with the folder's own name as the top segment.
            if parts[0].lower() == src_name.lower():
                rel_parts = parts[1:]
            else:
                rel_parts = parts

            if not rel_parts:
                continue

            dest_path = Path(os.path.abspath(os.path.join(target_abs, *rel_parts)))
            try:
                if os.path.commonpath([target_abs, str(dest_path)]) != target_abs:
                    continue
            except ValueError:
                continue

            if info.is_dir() or raw_name.endswith("/"):
                dest_path.mkdir(parents=True, exist_ok=True)
            else:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f, open(dest_path, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f, length=1024 * 1024)
                file_count += 1
                total_bytes += info.file_size

    return target_dir, file_count, total_bytes


async def pull_item_from_peer_to_dir(
    client: httpx.AsyncClient,
    src_base_url: str,
    src_root_id: str,
    src_rel_path: str,
    dst_dir: Path,
) -> dict[str, Any]:
    """Pull a single file OR an entire directory from a remote peer into dst_dir."""
    clean_rel = src_rel_path.strip().strip("/")
    item_name = Path(clean_rel).name or "pulled_item"

    # 1) Try direct file streaming first (fast path for files)
    async with client.stream(
        "GET",
        f"{src_base_url}/api/files/stream",
        params={"root_id": src_root_id, "rel_path": clean_rel, "download": "true"},
    ) as resp:
        if resp.status_code == 200:
            dst_file = _unique_path(dst_dir, item_name)
            total = 0
            with open(dst_file, "wb") as f:
                async for chunk in resp.aiter_bytes(chunk_size=1024 * 1024):
                    f.write(chunk)
                    total += len(chunk)
            return {"name": dst_file.name, "is_dir": False, "files": 1, "size": total}

        # Non-404/400 errors (e.g. 403/500) should surface immediately
        if resp.status_code not in (400, 404, 405):
            err_body = (await resp.aread()).decode("utf-8", errors="ignore")[:240]
            raise HTTPException(
                status_code=resp.status_code,
                detail=f"Failed to pull '{item_name}' from peer: {err_body or resp.status_code}",
            )

    # 2) Directory path: stream uncompressed ZIP bundle from source peer and extract
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_peer_pull_", suffix=".zip", delete=False)
    tmp.close()
    tmp_zip = Path(tmp.name)
    try:
        async with client.stream(
            "POST",
            f"{src_base_url}/api/files/batch-download",
            json={"root_id": src_root_id, "rel_paths": [clean_rel]},
        ) as zresp:
            if zresp.status_code >= 400:
                err_body = (await zresp.aread()).decode("utf-8", errors="ignore")[:240]
                raise HTTPException(
                    status_code=zresp.status_code,
                    detail=f"Failed to stream folder '{item_name}' from peer: {err_body or zresp.status_code}",
                )
            with open(tmp_zip, "wb") as zf:
                async for chunk in zresp.aiter_bytes(chunk_size=1024 * 1024):
                    zf.write(chunk)

        target_dir, file_count, total_bytes = _extract_zip_into_dir(tmp_zip, dst_dir, item_name)
        return {"name": target_dir.name, "is_dir": True, "files": file_count, "size": total_bytes}
    finally:
        tmp_zip.unlink(missing_ok=True)


async def _remote_mkdir(
    client: httpx.AsyncClient,
    dst_base_url: str,
    dst_root_id: str,
    parent_rel: str,
    folder_name: str,
) -> None:
    resp = await client.post(
        f"{dst_base_url}/api/files/mkdir",
        json={"root_id": dst_root_id, "rel_path": parent_rel, "name": folder_name},
    )
    # 409 Conflict = folder already exists, which is fine
    if resp.status_code not in (200, 201, 409):
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"Failed to create folder '{folder_name}' on destination peer: {resp.text[:200]}",
        )


async def _upload_single_file_to_peer(
    client: httpx.AsyncClient,
    dst_base_url: str,
    dst_root_id: str,
    dst_rel_path: str,
    local_file: Path,
    relative_path: str,
) -> int:
    size = local_file.stat().st_size
    with open(local_file, "rb") as fh:
        resp = await client.post(
            f"{dst_base_url}/api/files/upload",
            data={
                "root_id": dst_root_id,
                "rel_path": dst_rel_path,
                "relative_paths": relative_path,
            },
            files=[("files", (local_file.name, fh, "application/octet-stream"))],
        )
    if resp.status_code >= 400:
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"Failed to push '{relative_path}' to peer: {resp.text[:200]}",
        )
    return size


async def push_path_to_peer(
    client: httpx.AsyncClient,
    local_path: Path,
    dst_base_url: str,
    dst_root_id: str,
    dst_rel_path: str,
) -> dict[str, Any]:
    """Push a local file OR entire nested directory directly to a remote peer."""
    if not local_path.exists():
        raise HTTPException(status_code=404, detail=f"Source not found: {local_path.name}")

    if local_path.is_file():
        size = await _upload_single_file_to_peer(
            client, dst_base_url, dst_root_id, dst_rel_path, local_path, local_path.name
        )
        return {"name": local_path.name, "is_dir": False, "files": 1, "size": size}

    # Directory push: ensure root folder exists, preserve empty subfolders, upload every file
    top_name = local_path.name
    await _remote_mkdir(client, dst_base_url, dst_root_id, dst_rel_path, top_name)

    file_count = 0
    total_bytes = 0
    base_parent = local_path.parent
    dst_prefix = dst_rel_path.strip("/")

    for root_str, dirs, files in os.walk(local_path):
        cur_dir = Path(root_str)
        rel_dir_posix = str(cur_dir.relative_to(base_parent)).replace("\\", "/")

        # Create any empty subdirectories explicitly so folder structure stays intact
        if not files and not dirs and cur_dir != local_path:
            sub_parent = str(cur_dir.parent.relative_to(base_parent)).replace("\\", "/")
            full_parent = f"{dst_prefix}/{sub_parent}" if dst_prefix else sub_parent
            await _remote_mkdir(client, dst_base_url, dst_root_id, full_parent, cur_dir.name)

        for dname in dirs:
            dpath = cur_dir / dname
            # Ensure nested empty directories get created on destination
            try:
                if not any(dpath.iterdir()):
                    full_parent = f"{dst_prefix}/{rel_dir_posix}" if dst_prefix else rel_dir_posix
                    await _remote_mkdir(client, dst_base_url, dst_root_id, full_parent, dname)
            except OSError:
                pass

        for fname in files:
            fpath = cur_dir / fname
            rel_file_posix = f"{rel_dir_posix}/{fname}"
            sz = await _upload_single_file_to_peer(
                client, dst_base_url, dst_root_id, dst_rel_path, fpath, rel_file_posix
            )
            file_count += 1
            total_bytes += sz

    return {"name": top_name, "is_dir": True, "files": file_count, "size": total_bytes}


async def execute_peer_transfer(
    src_node_id: str,
    src_root_id: str,
    src_rel_paths: list[str],
    dst_node_id: str,
    dst_root_id: str,
    dst_rel_path: str = "",
    mode: str = "copy",
) -> dict[str, Any]:
    """Transfer files and/or directories across any pair of HomeLAN nodes."""
    if not src_rel_paths:
        raise HTTPException(status_code=400, detail="No source items selected")

    src_is_local = src_node_id == "local"
    dst_is_local = dst_node_id == "local"
    if src_is_local and dst_is_local:
        raise HTTPException(status_code=400, detail="Use /api/files/transfer for same-PC copies")

    src_base = "" if src_is_local else discovery_service.get_peer_base_url(src_node_id)
    dst_base = "" if dst_is_local else discovery_service.get_peer_base_url(dst_node_id)

    if not src_is_local and not src_base:
        raise HTTPException(status_code=404, detail="Source peer is offline or unreachable")
    if not dst_is_local and not dst_base:
        raise HTTPException(status_code=404, detail="Destination peer is offline or unreachable")

    transferred: list[dict[str, Any]] = []
    total_files = 0
    total_bytes = 0

    try:
        async with httpx.AsyncClient(timeout=None) as client:
            if not src_is_local and dst_is_local:
                # Case 1: Remote Peer -> Local PC
                try:
                    _, dst_dir = safe_resolve(dst_root_id, dst_rel_path)
                except (KeyError, ValueError, PermissionError) as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                if not dst_dir.is_dir():
                    raise HTTPException(status_code=404, detail="Destination folder not found")

                for rp in src_rel_paths:
                    info = await pull_item_from_peer_to_dir(client, src_base, src_root_id, rp, dst_dir)
                    transferred.append(info)
                    total_files += info["files"]
                    total_bytes += info["size"]

                if mode == "move":
                    await client.post(
                        f"{src_base}/api/files/delete",
                        json={"root_id": src_root_id, "rel_paths": src_rel_paths},
                    )

            elif src_is_local and not dst_is_local:
                # Case 2: Local PC -> Remote Peer (no URL switching!)
                for rp in src_rel_paths:
                    try:
                        _, src_path = safe_resolve(src_root_id, rp)
                    except (KeyError, ValueError, PermissionError) as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
                    info = await push_path_to_peer(client, src_path, dst_base, dst_root_id, dst_rel_path)
                    transferred.append(info)
                    total_files += info["files"]
                    total_bytes += info["size"]

                if mode == "move":
                    delete_items(src_root_id, src_rel_paths)

            else:
                # Case 3: Remote Peer A -> Remote Peer B (relay via temporary staging dir)
                stage_dir = Path(tempfile.mkdtemp(prefix="homelan_peer_relay_"))
                try:
                    for rp in src_rel_paths:
                        pulled = await pull_item_from_peer_to_dir(client, src_base, src_root_id, rp, stage_dir)
                        staged_item = stage_dir / pulled["name"]
                        pushed = await push_path_to_peer(client, staged_item, dst_base, dst_root_id, dst_rel_path)
                        transferred.append(pushed)
                        total_files += pushed["files"]
                        total_bytes += pushed["size"]

                    if mode == "move":
                        await client.post(
                            f"{src_base}/api/files/delete",
                            json={"root_id": src_root_id, "rel_paths": src_rel_paths},
                        )
                finally:
                    shutil.rmtree(stage_dir, ignore_errors=True)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Peer connection failed during transfer: {exc}") from exc

    return {
        "status": mode,
        "items": len(transferred),
        "files": total_files,
        "size": total_bytes,
        "details": transferred,
    }
