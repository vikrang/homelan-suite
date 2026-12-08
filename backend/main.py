from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .android import (
    adb_connect_wireless,
    adb_pair_wireless,
    android_batch_zip_temp,
    android_delete,
    android_list_directory,
    android_mkdir,
    android_read_text,
    android_rename,
    android_save_text,
    android_search_files,
    android_stream_response,
    android_upload_files,
    get_android_capabilities,
    is_android_root,
    test_ftp_connection,
    transfer_with_android,
)
from .archives import create_archive, extract_archive, get_archive_capabilities, list_archive_entries
from .cloud import (
    cloud_batch_zip_temp,
    cloud_delete,
    cloud_list_directory,
    cloud_mkdir,
    cloud_read_text,
    cloud_rename,
    cloud_save_text,
    cloud_search_files,
    cloud_stream_response,
    cloud_upload_files,
    create_rclone_remote,
    get_cloud_status,
    install_rclone_helper,
    is_cloud_root,
    test_webdav_connection,
    transfer_with_cloud,
)
from .config import BASE_DIR, state_manager
from .discovery import discovery_service
from .dlna import CONNECTION_MANAGER_SCPD_XML, CONTENT_DIRECTORY_SCPD_XML, dlna_service
from .drives import (
    get_system_stats,
    list_storage_roots,
    mount_network_share,
    mount_removable_drive,
    safe_resolve,
    unmount_network_share,
    unmount_removable_drive,
)
from .files import (
    build_range_stream_response,
    copy_or_move_items,
    create_batch_zip_temp,
    create_folder,
    delete_items,
    list_directory,
    rename_item,
    save_uploaded_files,
    search_files,
)
from .cover_fetcher import (
    ART_CACHE_DIR,
    fetch_cover_for_album,
    remove_custom_cover,
    save_custom_cover,
    save_custom_cover_from_url,
)
from .media import fetch_missing_album_covers, get_media_art, invalidate_album_cache, scan_media_items, scan_music_albums
from .media_consolidator import (
    execute_media_consolidation,
    get_consolidator_defaults,
    scan_media_for_consolidation,
)
from .network_scan import list_smb_shares_for_host, scan_home_network
from .peer_transfer import execute_peer_transfer
from .playlists import (
    add_tracks_to_playlist,
    create_playlist,
    delete_playlist,
    export_playlist_m3u,
    import_m3u_playlist,
    list_playlists_payload,
    remove_track_from_playlist,
    toggle_favorite,
    update_playlist,
)
from .power import normalize_mac, scan_arp_neighbors, schedule_local_power_action, send_wol
from .casting import (
    cast_manager,
    find_sibling_subtitles,
    host_bluetooth_action,
    list_host_bluetooth_and_audio,
    srt_to_vtt,
)
from .projects import project_manager
from .readers import get_comic_info, get_comic_page_response, read_epub_book, read_office_document
from .runner import list_installed_apps, open_file_with_app, open_terminal_at_folder, run_script, run_shell_command
from .setup_hub import (
    check_and_update_from_git,
    create_suite_bundle_zip,
    find_built_android_apk,
    get_autostart_status,
    get_git_status,
    install_autostart,
    remove_autostart,
    run_git_pull,
    schedule_server_restart,
    update_notifier,
)
from .system_tools import (
    get_disk_health,
    list_printers,
    print_local_file,
    print_test_page,
    printer_queue_action,
    run_scandisk,
)
from .upnp_dlna import upnp_server

FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def lifespan(_: FastAPI):
    discovery_service.start()
    upnp_server.start()
    dlna_service.start()
    update_notifier.start()
    yield
    update_notifier.stop()
    project_manager.stop_all()
    dlna_service.stop()
    upnp_server.stop()
    discovery_service.stop()


app = FastAPI(title="HomeLAN Suite", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def no_cache_api_middleware(request: Request, call_next):
    response = await call_next(request)
    p = request.url.path
    if p.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    elif p in ("/", "/static/app.js", "/static/styles.css"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


# -------------------- Pydantic Models --------------------

class SettingsUpdate(BaseModel):
    node_name: str | None = None
    power_pin: str | None = None
    jellyfin_url: str | None = None
    allow_hidden_files: bool | None = None


class PinShareRequest(BaseModel):
    name: str
    path: str


class MountShareRequest(BaseModel):
    network_path: str
    drive_letter: str = ""
    mount_point: str = ""
    username: str = ""
    password: str = ""
    persistent: bool = False


class UnmountShareRequest(BaseModel):
    target: str


class RemovableMountRequest(BaseModel):
    target: str
    drive_letter: str = ""


class RemovableUnmountRequest(BaseModel):
    target: str
    eject: bool = False


class OpenWithRequest(BaseModel):
    root_id: str
    rel_path: str
    app_id: str = "default"
    custom_path: str = ""
    pin: str


class DeviceRegisterRequest(BaseModel):
    name: str
    mac: str
    ip: str = ""
    port: int = 8090
    os: str = "Unknown"
    notes: str = ""


class WolRequest(BaseModel):
    mac: str
    ip: str = ""


class PowerActionRequest(BaseModel):
    action: str  # sleep | shutdown | restart
    pin: str


class MkdirRequest(BaseModel):
    root_id: str
    rel_path: str = ""
    name: str


class RenameRequest(BaseModel):
    root_id: str
    rel_path: str
    new_name: str


class DeleteRequest(BaseModel):
    root_id: str
    rel_paths: list[str]


class TransferRequest(BaseModel):
    src_root_id: str
    src_rel_paths: list[str]
    dst_root_id: str
    dst_rel_path: str
    mode: str = "copy"  # copy | move


class SaveTextRequest(BaseModel):
    root_id: str
    rel_path: str
    content: str


class ExtractArchiveRequest(BaseModel):
    root_id: str
    rel_path: str
    dest_rel_path: str = ""
    into_subfolder: bool = True
    password: str = ""


class CompressArchiveRequest(BaseModel):
    root_id: str
    rel_paths: list[str]
    dest_rel_path: str = ""
    archive_name: str
    format: str = "zip"


class BatchDownloadRequest(BaseModel):
    root_id: str
    rel_paths: list[str]


class CrossNodeCopyRequest(BaseModel):
    src_node_id: str
    src_root_id: str
    src_rel_path: str
    dst_root_id: str
    dst_rel_path: str = ""


class PeerTransferRequest(BaseModel):
    src_node_id: str
    src_root_id: str
    src_rel_paths: list[str]
    dst_node_id: str
    dst_root_id: str
    dst_rel_path: str = ""
    mode: str = "copy"


class PlaylistCreateRequest(BaseModel):
    name: str
    tracks: list[dict[str, Any]] = []
    default_root: str = ""


class PlaylistUpdateRequest(BaseModel):
    name: str | None = None
    tracks: list[dict[str, Any]] | None = None
    default_root: str = ""


class PlaylistAddTracksRequest(BaseModel):
    tracks: list[dict[str, Any]]
    default_root: str = ""


class FavoriteToggleRequest(BaseModel):
    track: dict[str, Any]
    default_root: str = ""


class PlaylistImportM3URequest(BaseModel):
    name: str
    content: str
    default_root: str = ""  # copy | move


class AndroidFtpPairRequest(BaseModel):
    name: str
    host: str
    port: int = 2121
    username: str = ""
    password: str = ""
    root_path: str = "/"
    skip_test: bool = False


class AndroidAdbPairRequest(BaseModel):
    pair_address: str
    pair_code: str
    connect_address: str = ""
    name: str = ""


class AndroidAdbConnectRequest(BaseModel):
    connect_address: str
    name: str = ""


class CloudLocalMountRequest(BaseModel):
    name: str
    provider: str = "cloud"
    path: str


class CloudWebDavMountRequest(BaseModel):
    name: str
    provider: str = "webdav"
    url: str
    username: str = ""
    password: str = ""
    skip_test: bool = False


class CloudRcloneExistingRequest(BaseModel):
    name: str
    provider: str = "cloud"
    remote: str


class CloudRcloneCreateRequest(BaseModel):
    name: str
    remote_name: str
    provider: str
    params: dict[str, str] = {}


class RunScriptRequest(BaseModel):
    root_id: str
    rel_path: str
    args: str = ""
    interpreter: str = "system"  # system | venv (for .py)
    timeout: int = 60
    launch_terminal: bool = False
    pin: str


class OpenTerminalRequest(BaseModel):
    root_id: str
    rel_path: str = ""
    shell: str = "powershell"  # powershell | cmd | wt
    pin: str


class ExecCommandRequest(BaseModel):
    root_id: str
    rel_path: str = ""
    command: str
    timeout: int = 60
    pin: str


class AutoStartRequest(BaseModel):
    action: str = "install"  # install | remove
    pin: str


class UpdateRestartRequest(BaseModel):
    pin: str
    pull: bool = True
    restart: bool = True
    install_deps: bool = False
    source_peer_url: str = ""


class UpdateAllRequest(BaseModel):
    pin: str
    install_deps: bool = False
    restart_self: bool = True


class PrinterActionRequest(BaseModel):
    printer_name: str
    action: str  # pause | resume | clear | set-default
    pin: str = ""


class PrinterTestRequest(BaseModel):
    printer_name: str


class PrintStorageFileRequest(BaseModel):
    root_id: str
    rel_path: str
    printer_name: str = ""


class ScanDiskRequest(BaseModel):
    target: str
    mode: str = "scan"  # scan | online
    pin: str


class MediaServerSettingsRequest(BaseModel):
    enabled: bool | None = None
    friendly_name: str | None = None
    include_pinned_shares: bool | None = None


class MediaLibraryAddRequest(BaseModel):
    name: str
    path: str
    media_type: str = "all"  # all | audio | video | image


class MediaConsolidateScanRequest(BaseModel):
    source_root_ids: list[str] = []
    music_dest: str = ""
    movies_dest: str = ""
    include_audio: bool = True
    include_video: bool = True
    min_audio_kb: int = 200
    min_video_mb: int = 10
    extensions: list[str] = []
    name_filter: str = ""
    organize_mode: str = "preserve_parent"  # preserve_parent | tags | flat


class MediaConsolidateExecuteRequest(BaseModel):
    items: list[dict[str, Any]]
    music_dest: str
    movies_dest: str
    mode: str = "move"  # move | copy
    conflict_policy: str = "skip_same"  # skip_same | rename | overwrite
    include_companions: bool = True
    register_dlna_libraries: bool = True
    pin: str


# -------------------- Info, Settings & Devices --------------------

@app.get("/api/info")
def api_info() -> dict[str, Any]:
    return {
        "node": state_manager.public_settings(),
        "stats": get_system_stats(),
        "archives": get_archive_capabilities(),
    }


@app.put("/api/settings")
def api_update_settings(payload: SettingsUpdate) -> dict[str, Any]:
    return state_manager.update_settings(payload.model_dump())


@app.get("/api/devices")
def api_devices() -> dict[str, Any]:
    return {"devices": discovery_service.get_all_devices()}


@app.post("/api/devices")
def api_add_device(payload: DeviceRegisterRequest) -> dict[str, Any]:
    try:
        mac = normalize_mac(payload.mac)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rec = state_manager.upsert_known_device({
        "name": payload.name.strip() or payload.ip or mac,
        "mac": mac,
        "ip": payload.ip.strip(),
        "port": payload.port,
        "os": payload.os,
        "notes": payload.notes,
        "is_homelan": False,
    })
    return {"device": rec}


@app.delete("/api/devices/{device_id}")
def api_delete_device(device_id: str) -> dict[str, Any]:
    removed = state_manager.remove_known_device(device_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Device not found")
    return {"deleted": True}


@app.get("/api/devices/arp-scan")
def api_arp_scan() -> dict[str, Any]:
    return {"neighbors": scan_arp_neighbors()}


@app.get("/api/network/discover")
def api_network_discover() -> dict[str, Any]:
    return scan_home_network()


@app.get("/api/network/smb-shares")
def api_network_smb_shares(ip: str = Query(...)) -> dict[str, Any]:
    return {"ip": ip, "shares": list_smb_shares_for_host(ip.strip())}


@app.post("/api/wol")
def api_wol(payload: WolRequest) -> dict[str, Any]:
    try:
        return send_wol(payload.mac, ip_hint=payload.ip)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/power")
def api_power(payload: PowerActionRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Power PIN")
    try:
        return schedule_local_power_action(payload.action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# -------------------- Printers & Disk Health / ScanDisk --------------------

@app.get("/api/printers")
def api_list_printers() -> dict[str, Any]:
    return list_printers()


@app.post("/api/printers/test-page")
def api_printer_test_page(payload: PrinterTestRequest) -> dict[str, Any]:
    try:
        return print_test_page(payload.printer_name)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/printers/queue")
def api_printer_queue(payload: PrinterActionRequest) -> dict[str, Any]:
    if payload.pin and not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN")
    try:
        return printer_queue_action(payload.printer_name, payload.action)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/printers/print-file")
def api_print_storage_file(payload: PrintStorageFileRequest) -> dict[str, Any]:
    try:
        _, target = safe_resolve(payload.root_id, payload.rel_path)
        return print_local_file(target, printer_name=payload.printer_name)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/printers/upload-print")
async def api_upload_and_print(
    background_tasks: BackgroundTasks,
    printer_name: str = Form(""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    import tempfile

    suffix = Path(file.filename or "document.pdf").suffix or ".bin"
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_print_", suffix=suffix, delete=False)
    tmp_path = Path(tmp.name)
    try:
        with tmp:
            while True:
                chunk = await file.read(256 * 1024)
                if not chunk:
                    break
                tmp.write(chunk)
        result = print_local_file(tmp_path, printer_name=printer_name)
        result["file"] = file.filename or tmp_path.name
    except (FileNotFoundError, RuntimeError) as exc:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _delayed_cleanup(p: Path) -> None:
        import time
        time.sleep(25)
        p.unlink(missing_ok=True)

    background_tasks.add_task(_delayed_cleanup, tmp_path)
    return result


@app.get("/api/disks/health")
def api_disks_health() -> dict[str, Any]:
    return get_disk_health()


@app.post("/api/disks/scandisk")
def api_disks_scandisk(payload: ScanDiskRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN")
    try:
        return run_scandisk(payload.target, mode=payload.mode)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# -------------------- Drives & Share Mounter --------------------

@app.get("/api/drives")
def api_drives() -> dict[str, Any]:
    return {"drives": list_storage_roots()}


@app.post("/api/shares/pin")
def api_pin_share(payload: PinShareRequest) -> dict[str, Any]:
    try:
        item = state_manager.add_pinned_share(payload.name, payload.path)
        dlna_service.refresh_if_including_pinned()
        return {"share": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/shares/pin/{share_id}")
def api_unpin_share(share_id: str) -> dict[str, Any]:
    ok = state_manager.remove_pinned_share(share_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Pinned share not found")
    dlna_service.refresh_if_including_pinned()
    return {"deleted": True}


@app.post("/api/drives/mount")
def api_mount_share(payload: MountShareRequest) -> dict[str, Any]:
    try:
        return mount_network_share(
            network_path=payload.network_path,
            drive_letter=payload.drive_letter,
            mount_point=payload.mount_point,
            username=payload.username,
            password=payload.password,
            persistent=payload.persistent,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/drives/unmount")
def api_unmount_share(payload: UnmountShareRequest) -> dict[str, Any]:
    try:
        return unmount_network_share(payload.target)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/drives/removable/mount")
def api_mount_removable(payload: RemovableMountRequest) -> dict[str, Any]:
    try:
        return mount_removable_drive(payload.target, drive_letter=payload.drive_letter)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/drives/removable/unmount")
def api_unmount_removable(payload: RemovableUnmountRequest) -> dict[str, Any]:
    try:
        return unmount_removable_drive(payload.target, eject=payload.eject)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# -------------------- Android Pairing & Offline QR --------------------

@app.get("/api/android/status")
def api_android_status() -> dict[str, Any]:
    return {
        "capabilities": get_android_capabilities(),
        "paired": state_manager.list_android_devices(),
    }


@app.post("/api/android/pair-ftp")
def api_android_pair_ftp(payload: AndroidFtpPairRequest) -> dict[str, Any]:
    host = payload.host.strip()
    if host.lower().startswith("ftp://"):
        host = host[6:]
    if "/" in host:
        host = host.split("/", 1)[0]
    port = payload.port
    if ":" in host:
        h_part, p_part = host.rsplit(":", 1)
        host = h_part
        try:
            port = int(p_part)
        except ValueError:
            pass
    if not host:
        raise HTTPException(status_code=400, detail="Android IP / host is required")

    if not payload.skip_test:
        try:
            test_ftp_connection(host, port, payload.username, payload.password, payload.root_path)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    rec = state_manager.upsert_android_device({
        "name": payload.name.strip() or f"Android ({host})",
        "mode": "ftp",
        "host": host,
        "port": port,
        "username": payload.username.strip(),
        "password": payload.password,
        "root_path": payload.root_path.strip() or "/",
    })
    return {"status": "paired", "device": rec}


@app.post("/api/android/pair-adb")
def api_android_pair_adb(payload: AndroidAdbPairRequest) -> dict[str, Any]:
    try:
        pair_res = adb_pair_wireless(payload.pair_address, payload.pair_code)
        if payload.connect_address.strip():
            conn_res = adb_connect_wireless(payload.connect_address, name=payload.name)
            return {"status": "paired_and_connected", "pair": pair_res, **conn_res}
        return pair_res
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/android/connect-adb")
def api_android_connect_adb(payload: AndroidAdbConnectRequest) -> dict[str, Any]:
    try:
        return adb_connect_wireless(payload.connect_address, name=payload.name)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/android/{device_id}")
def api_android_unpair(device_id: str) -> dict[str, Any]:
    ok = state_manager.remove_android_device(device_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Paired Android device not found")
    return {"deleted": True}


@app.get("/api/qr.svg")
def api_qr_svg(text: str = Query("")):
    target = text.strip()
    if not target:
        s = state_manager.public_settings()
        target = f"http://{s['ip']}:{s['port']}"
    try:
        import io
        import segno  # type: ignore

        buf = io.BytesIO()
        qr = segno.make(target, error="m")
        qr.save(buf, kind="svg", scale=5, border=2, dark="#242b33", light="#ffffff", xmldecl=False)
        return Response(content=buf.getvalue(), media_type="image/svg+xml")
    except Exception:
        raise HTTPException(status_code=501, detail="QR generator (segno) not installed")


# -------------------- Cloud Drives (Google Drive, OneDrive, MEGA, Yandex, Dropbox, WebDAV) --------------------

@app.get("/api/cloud/status")
def api_cloud_status() -> dict[str, Any]:
    return get_cloud_status()


@app.post("/api/cloud/install-rclone")
def api_cloud_install_rclone() -> dict[str, Any]:
    try:
        return install_rclone_helper()
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/cloud/mount-local")
def api_cloud_mount_local(payload: CloudLocalMountRequest) -> dict[str, Any]:
    resolved = str(Path(payload.path).expanduser().resolve())
    if not os.path.isdir(resolved):
        raise HTTPException(status_code=400, detail=f"Folder does not exist: {resolved}")
    rec = state_manager.upsert_cloud_drive({
        "name": payload.name.strip() or Path(resolved).name,
        "provider": payload.provider.strip().lower() or "cloud",
        "mode": "local",
        "path": resolved,
    })
    return {"status": "mounted", "drive": rec}


@app.post("/api/cloud/mount-webdav")
def api_cloud_mount_webdav(payload: CloudWebDavMountRequest) -> dict[str, Any]:
    url = payload.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="WebDAV URL must start with https:// or http://")
    if not payload.skip_test:
        try:
            test_webdav_connection(url, payload.username, payload.password)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    rec = state_manager.upsert_cloud_drive({
        "name": payload.name.strip() or payload.provider.title(),
        "provider": payload.provider.strip().lower() or "webdav",
        "mode": "webdav",
        "url": url.rstrip("/"),
        "username": payload.username.strip(),
        "password": payload.password,
    })
    return {"status": "mounted", "drive": rec}


@app.post("/api/cloud/mount-rclone-existing")
def api_cloud_mount_rclone_existing(payload: CloudRcloneExistingRequest) -> dict[str, Any]:
    remote = payload.remote.strip()
    if not remote.endswith(":"):
        remote += ":"
    rec = state_manager.upsert_cloud_drive({
        "name": payload.name.strip() or remote.rstrip(":"),
        "provider": payload.provider.strip().lower() or "cloud",
        "mode": "rclone",
        "remote": remote,
    })
    return {"status": "mounted", "drive": rec}


@app.post("/api/cloud/create-rclone")
def api_cloud_create_rclone(payload: CloudRcloneCreateRequest) -> dict[str, Any]:
    try:
        created = create_rclone_remote(payload.remote_name, payload.provider, payload.params)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rec = state_manager.upsert_cloud_drive({
        "name": payload.name.strip() or created["name"],
        "provider": payload.provider.strip().lower(),
        "mode": "rclone",
        "remote": created["remote"],
    })
    return {"status": "mounted", "drive": rec}


@app.delete("/api/cloud/{cloud_id}")
def api_cloud_unmount(cloud_id: str) -> dict[str, Any]:
    ok = state_manager.remove_cloud_drive(cloud_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Cloud drive not found")
    return {"deleted": True}


# -------------------- Python Script Runner (Local & Cloud) --------------------

@app.post("/api/scripts/run")
def api_run_python_script(payload: RunScriptRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return run_script(
        root_id=payload.root_id,
        rel_path=payload.rel_path,
        args_str=payload.args,
        interpreter=payload.interpreter,
        timeout=payload.timeout,
        launch_terminal=payload.launch_terminal,
    )


@app.post("/api/terminal/open")
def api_open_terminal(payload: OpenTerminalRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return open_terminal_at_folder(payload.root_id, payload.rel_path, shell=payload.shell)


@app.post("/api/terminal/exec")
def api_exec_command(payload: ExecCommandRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return run_shell_command(payload.root_id, payload.rel_path, payload.command, timeout=payload.timeout)


@app.get("/api/files/open-with/apps")
def api_open_with_apps(rel_path: str = Query("")) -> dict[str, Any]:
    return {"apps": list_installed_apps(rel_path)}


@app.post("/api/files/open-with")
def api_open_with(payload: OpenWithRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return open_file_with_app(
        root_id=payload.root_id,
        rel_path=payload.rel_path,
        app_id=payload.app_id,
        custom_path=payload.custom_path,
    )


# -------------------- PC Projects Hub (Python & Node.js Runner) --------------------

class ProjectRootRequest(BaseModel):
    path: str


class ProjectSaveRequest(BaseModel):
    id: str = ""
    name: str = ""
    path: str
    kind: str = ""
    command: str = ""
    install_command: str = ""
    port: int = 0
    url_path: str = "/"
    auto_host_bind: bool = True
    env: dict[str, str] = {}
    notes: str = ""
    manual: bool = True


class ProjectPinActionRequest(BaseModel):
    pin: str
    command: str = ""
    port: int = 0


class ProjectCloneRequest(BaseModel):
    repo_url: str
    target_root: str = ""
    pin: str


def _request_host_ip(request: Request) -> str:
    host = (request.headers.get("host") or "").split(":", 1)[0].strip()
    if host and host not in ("localhost", "127.0.0.1", "0.0.0.0"):
        return host
    return str(state_manager.get("ip") or "127.0.0.1")


@app.get("/api/projects")
def api_projects_list(request: Request) -> dict[str, Any]:
    return project_manager.list_projects(request_host=_request_host_ip(request))


@app.post("/api/projects/roots")
def api_projects_add_root(payload: ProjectRootRequest) -> dict[str, Any]:
    p = Path(payload.path.strip()).expanduser()
    if not p.is_dir():
        raise HTTPException(status_code=400, detail=f"Folder does not exist on this PC: {p}")
    saved = state_manager.add_project_root(str(p))
    return {"status": "added", "root": saved, "roots": state_manager.list_project_roots()}


@app.delete("/api/projects/roots")
def api_projects_remove_root(path: str = Query(...)) -> dict[str, Any]:
    ok = state_manager.remove_project_root(path)
    if not ok:
        raise HTTPException(status_code=404, detail="Project root folder not found")
    return {"deleted": True, "roots": state_manager.list_project_roots()}


@app.post("/api/projects/save")
def api_projects_save(payload: ProjectSaveRequest) -> dict[str, Any]:
    p = Path(payload.path.strip()).expanduser()
    if not p.is_dir():
        raise HTTPException(status_code=400, detail=f"Project folder does not exist: {p}")
    rec = state_manager.upsert_project(payload.model_dump())
    return {"status": "saved", "project": rec}


@app.delete("/api/projects/{project_id}")
def api_projects_delete(project_id: str) -> dict[str, Any]:
    ok = state_manager.remove_project(project_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Saved project config not found")
    return {"deleted": True}


@app.post("/api/projects/{project_id}/start")
def api_projects_start(project_id: str, payload: ProjectPinActionRequest, request: Request) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return project_manager.start_project(
        project_id,
        command_override=payload.command,
        port_override=payload.port,
        request_host=_request_host_ip(request),
    )


@app.post("/api/projects/{project_id}/stop")
def api_projects_stop(project_id: str, payload: ProjectPinActionRequest, request: Request) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return project_manager.stop_project(project_id, request_host=_request_host_ip(request))


@app.post("/api/projects/{project_id}/restart")
def api_projects_restart(project_id: str, payload: ProjectPinActionRequest, request: Request) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return project_manager.restart_project(project_id, request_host=_request_host_ip(request))


@app.get("/api/projects/{project_id}/logs")
def api_projects_logs(project_id: str, request: Request, tail: int = Query(400, ge=20, le=1500)) -> dict[str, Any]:
    return project_manager.get_logs(project_id, tail=tail, request_host=_request_host_ip(request))


@app.post("/api/projects/{project_id}/logs/clear")
def api_projects_logs_clear(project_id: str, payload: ProjectPinActionRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return project_manager.clear_logs(project_id)


@app.post("/api/projects/{project_id}/git-pull")
def api_projects_git_pull(project_id: str, payload: ProjectPinActionRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return project_manager.git_pull(project_id)


@app.post("/api/projects/{project_id}/install")
def api_projects_install(project_id: str, payload: ProjectPinActionRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return project_manager.install_dependencies(project_id, command_override=payload.command)


@app.post("/api/projects/clone")
def api_projects_clone(payload: ProjectCloneRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return project_manager.clone_repository(payload.repo_url, payload.target_root)


@app.api_route("/api/projects/{project_id}/proxy", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
@app.api_route("/api/projects/{project_id}/proxy/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def api_projects_reverse_proxy(project_id: str, request: Request, subpath: str = ""):
    """
    Built-in zero-firewall HTTP reverse proxy to a locally running project on this PC.
    Allows Android/iPad/any device to view projects via HomeLAN's single port even when
    individual project ports are blocked by Windows Firewall.
    """
    port = project_manager.get_active_port(project_id)
    if not port:
        raise HTTPException(status_code=400, detail="No active listening port detected for this project. Start it or configure a Port.")

    target_url = f"http://127.0.0.1:{port}/{subpath}"
    skip_req_hdrs = {"host", "connection", "keep-alive", "transfer-encoding", "accept-encoding"}
    fwd_headers = {k: v for k, v in request.headers.items() if k.lower() not in skip_req_hdrs}
    body = await request.body() if request.method not in ("GET", "HEAD") else None

    try:
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as client:
            upstream = await client.request(
                request.method,
                target_url,
                params=request.query_params,
                headers=fwd_headers,
                content=body,
            )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Project on port {port} is not responding yet: {exc}") from exc

    skip_resp_hdrs = {"connection", "keep-alive", "transfer-encoding", "content-encoding", "content-length"}
    resp_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in skip_resp_hdrs}
    # Rewrite root-relative redirects so they stay inside the proxy prefix
    if "location" in resp_headers and resp_headers["location"].startswith("/"):
        resp_headers["location"] = f"/api/projects/{project_id}/proxy{resp_headers['location']}"
    ct = upstream.headers.get("content-type", "text/html; charset=utf-8")
    return Response(content=upstream.content, status_code=upstream.status_code, headers=resp_headers, media_type=ct)


# -------------------- UPnP/DLNA TV Casting, Bluetooth & Video Subtitles --------------------

class ManualCastRendererRequest(BaseModel):
    name: str = ""
    location: str


class CastPlayRequest(BaseModel):
    device_id: str
    media_url: str = ""
    root_id: str = ""
    rel_path: str = ""
    dlna_item_id: str = ""
    title: str = ""
    mime: str = ""
    category: str = "video"
    artist: str = ""
    album: str = ""
    art_url: str = ""


class CastControlRequest(BaseModel):
    device_id: str
    action: str  # play | pause | stop | seek | volume | mute
    value: Any = None


class BluetoothActionRequest(BaseModel):
    action: str  # connect | disconnect | set_audio_output | open_settings
    device_id: str
    pin: str


@app.get("/api/cast/devices")
def api_cast_devices(rescan: bool = Query(False)) -> dict[str, Any]:
    devices = cast_manager.discover(rescan=rescan)
    return {
        "devices": devices,
        "count": len(devices),
        "lan_ip": state_manager.get("ip", "127.0.0.1"),
        "port": int(state_manager.get("port", 8095)),
    }


@app.post("/api/cast/devices/manual")
def api_cast_add_manual(payload: ManualCastRendererRequest) -> dict[str, Any]:
    dev = cast_manager.add_manual_renderer(payload.name, payload.location)
    return {"status": "added", "device": dev}


@app.delete("/api/cast/devices/manual/{renderer_id}")
def api_cast_remove_manual(renderer_id: str) -> dict[str, Any]:
    ok = state_manager.remove_cast_renderer(renderer_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Manual cast renderer not found")
    return {"deleted": True}


@app.post("/api/cast/play")
def api_cast_play(payload: CastPlayRequest) -> dict[str, Any]:
    media_url = payload.media_url.strip()
    title = payload.title.strip()
    mime = payload.mime.strip()
    category = payload.category.strip() or "video"
    artist = payload.artist.strip()
    album = payload.album.strip()
    art_url = payload.art_url.strip()

    lan_ip = state_manager.get("ip", "127.0.0.1")
    port = int(state_manager.get("port", 8095))
    lan_base = f"http://{lan_ip}:{port}"

    if payload.dlna_item_id:
        item = dlna_service.index.get_item(payload.dlna_item_id)
        if not item:
            raise HTTPException(status_code=404, detail="DLNA media item not found")
        media_url = dlna_service.stream_url(item, lan_base)
        title = title or item.title or item.name
        mime = mime or item.mime
        category = item.category
        artist = artist or item.artist
        album = album or item.album
        if not art_url and item.art_id:
            art_url = dlna_service.art_url(item.art_id, item.art_mime, lan_base)
    elif payload.root_id and payload.rel_path and not media_url:
        from urllib.parse import urlencode
        q = urlencode({"root_id": payload.root_id, "rel_path": payload.rel_path})
        media_url = f"{lan_base}/api/files/stream?{q}"
        if not title:
            title = Path(payload.rel_path).stem
        if not mime:
            from .files import classify_file
            cat, m = classify_file(Path(payload.rel_path).name, False)
            mime = m
            if cat in ("audio", "video", "image"):
                category = cat

    return cast_manager.cast_media(
        device_id=payload.device_id,
        media_url=media_url,
        title=title,
        mime=mime,
        category=category,
        artist=artist,
        album=album,
        art_url=art_url,
    )


@app.post("/api/cast/control")
def api_cast_control(payload: CastControlRequest) -> dict[str, Any]:
    return cast_manager.control(payload.device_id, payload.action, payload.value)


@app.get("/api/cast/status")
def api_cast_status(device_id: str = Query("")) -> dict[str, Any]:
    return cast_manager.get_status(device_id=device_id)


@app.get("/api/bluetooth/devices")
def api_bluetooth_devices() -> dict[str, Any]:
    return list_host_bluetooth_and_audio()


@app.post("/api/bluetooth/action")
def api_bluetooth_action(payload: BluetoothActionRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    return host_bluetooth_action(payload.action, payload.device_id)


def _resolve_video_path(root_id: str, rel_path: str, dlna_item_id: str) -> Path | None:
    if dlna_item_id:
        item = dlna_service.index.get_item(dlna_item_id)
        return item.path if item and item.path.is_file() else None
    if root_id and rel_path and not is_android_root(root_id) and not is_cloud_root(root_id):
        try:
            _, target = safe_resolve(root_id, rel_path)
            return target if target.is_file() else None
        except HTTPException:
            return None
    return None


@app.get("/api/media/subtitles")
def api_media_subtitles(
    root_id: str = Query(""),
    rel_path: str = Query(""),
    dlna_item_id: str = Query(""),
) -> dict[str, Any]:
    vpath = _resolve_video_path(root_id, rel_path, dlna_item_id)
    if not vpath:
        return {"subtitles": []}
    subs = find_sibling_subtitles(vpath)
    out = []
    for s in subs:
        out.append({
            "name": s["name"],
            "label": s["label"],
            "ext": s["ext"],
        })
    return {"subtitles": out}


@app.get("/api/media/subtitle.vtt")
def api_media_subtitle_vtt(
    sub_name: str = Query(...),
    root_id: str = Query(""),
    rel_path: str = Query(""),
    dlna_item_id: str = Query(""),
):
    vpath = _resolve_video_path(root_id, rel_path, dlna_item_id)
    if not vpath:
        raise HTTPException(status_code=404, detail="Video not found")
    safe_sub = Path(sub_name).name
    sub_path = vpath.parent / safe_sub
    if not sub_path.is_file() or sub_path.suffix.lower() not in (".srt", ".vtt"):
        raise HTTPException(status_code=404, detail="Subtitle file not found")
    raw = sub_path.read_text(encoding="utf-8", errors="replace")
    vtt = raw if sub_path.suffix.lower() == ".vtt" else srt_to_vtt(raw)
    return Response(content=vtt, media_type="text/vtt; charset=utf-8")


# -------------------- Comic, E-Book & Office Inline Readers --------------------

@app.get("/api/comic/info")
def api_comic_info(root_id: str = Query(...), rel_path: str = Query(...)) -> dict[str, Any]:
    return get_comic_info(root_id, rel_path)


@app.get("/api/comic/page")
def api_comic_page(
    root_id: str = Query(...),
    rel_path: str = Query(...),
    page: int = Query(0, ge=0),
):
    return get_comic_page_response(root_id, rel_path, page)


@app.get("/api/ebook/read")
def api_ebook_read(root_id: str = Query(...), rel_path: str = Query(...)) -> dict[str, Any]:
    return read_epub_book(root_id, rel_path)


@app.get("/api/office/read")
def api_office_read(root_id: str = Query(...), rel_path: str = Query(...)) -> dict[str, Any]:
    return read_office_document(root_id, rel_path)


# -------------------- Setup, Installers, Suite Bundle & PWA Manifest --------------------

@app.get("/api/setup/status")
def api_setup_status() -> dict[str, Any]:
    node = state_manager.public_settings()
    lan_url = f"http://{node['ip']}:{node['port']}"
    apk = find_built_android_apk()
    return {
        "autostart": get_autostart_status(),
        "git": get_git_status(),
        "node": node,
        "lan_url": lan_url,
        "bundle_url": "/api/setup/download-suite",
        "android_apk": apk or {"available": False},
        "apk_download_url": f"{lan_url}/api/setup/download-apk" if apk else "",
    }


@app.get("/api/setup/download-apk")
def api_download_android_apk():
    apk = find_built_android_apk()
    if not apk:
        raise HTTPException(status_code=404, detail="No compiled Android APK found in android-app/app/build/outputs/apk/")
    return FileResponse(
        path=apk["path"],
        media_type="application/vnd.android.package-archive",
        filename="HomeLAN-Android.apk",
    )


@app.post("/api/setup/autostart")
def api_setup_autostart(payload: AutoStartRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    if payload.action == "remove":
        return remove_autostart()
    return install_autostart()


@app.get("/api/setup/update-status")
def api_setup_update_status(force: bool = Query(False)) -> dict[str, Any]:
    """Read-only check whether a newer GitHub commit is available (for update prompt banner)."""
    return update_notifier.get_status(force=force)


@app.post("/api/setup/check-update")
def api_setup_check_update() -> dict[str, Any]:
    """One-click Git check: fetches origin, compares commits, and only pulls & restarts if newer."""
    try:
        return check_and_update_from_git(auto_restart=True)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/setup/update-restart")
def api_setup_update_restart(payload: UpdateRestartRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    result: dict[str, Any] = {"pull": None, "restart": None}
    if payload.pull:
        try:
            result["pull"] = run_git_pull(
                install_deps=payload.install_deps,
                peer_url=payload.source_peer_url,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.restart:
        result["restart"] = schedule_server_restart(delay_sec=0.8)
    return result


@app.post("/api/setup/update-all")
async def api_setup_update_all(payload: UpdateAllRequest) -> dict[str, Any]:
    """
    1-click fleet update: updates This PC from GitHub (git pull or ZIP), then updates & restarts
    every online HomeLAN peer on the LAN (falling back to syncing This PC's bundle if a peer has no Git),
    and finally restarts This PC.
    """
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")

    me = state_manager.public_settings()
    my_base = f"http://{me['ip']}:{me['port']}"
    results: list[dict[str, Any]] = []

    # 1. Update local PC first so its /api/setup/download-suite bundle has the newest code for peers
    local_entry: dict[str, Any] = {
        "name": me["node_name"],
        "ip": me["ip"],
        "is_self": True,
        "ok": True,
        "detail": "",
    }
    try:
        pull_res = run_git_pull(install_deps=payload.install_deps)
        local_entry["status"] = pull_res.get("status", "updated")
        local_entry["method"] = pull_res.get("method", "git")
        local_entry["detail"] = pull_res.get("output", "")
    except RuntimeError as exc:
        local_entry["ok"] = False
        local_entry["status"] = "error"
        local_entry["detail"] = str(exc)
    results.append(local_entry)

    # 2. Update & restart every online HomeLAN peer (passing my_base for automatic no-Git peer sync)
    peers = [
        d for d in discovery_service.get_all_devices()
        if not d.get("is_self") and d.get("homelan_online") and d.get("base_url")
    ]
    if peers:
        async with httpx.AsyncClient(timeout=120.0) as client:
            for peer in peers:
                p_rec: dict[str, Any] = {
                    "name": peer.get("name") or peer.get("ip", ""),
                    "ip": peer.get("ip", ""),
                    "is_self": False,
                    "ok": False,
                    "status": "error",
                    "detail": "",
                }
                try:
                    resp = await client.post(
                        f"{peer['base_url']}/api/setup/update-restart",
                        json={
                            "pin": payload.pin,
                            "pull": True,
                            "restart": True,
                            "install_deps": payload.install_deps,
                            "source_peer_url": my_base,
                        },
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        p_pull = data.get("pull") or {}
                        p_rec["ok"] = True
                        p_rec["status"] = p_pull.get("status", "updated")
                        p_rec["method"] = p_pull.get("method", "git")
                        p_rec["detail"] = p_pull.get("output") or "Updated & restarting"
                    else:
                        try:
                            detail = resp.json().get("detail", resp.text)
                        except Exception:
                            detail = resp.text[:200]
                        p_rec["detail"] = f"HTTP {resp.status_code}: {detail}"
                except Exception as exc:
                    p_rec["detail"] = str(exc)
                results.append(p_rec)

    # 3. Schedule local restart after all peers have already received/downloaded the update
    self_restart = schedule_server_restart(delay_sec=1.0) if payload.restart_self else None
    return {
        "devices": results,
        "updated_count": sum(1 for r in results if r["ok"]),
        "total_count": len(results),
        "restart": self_restart,
    }


@app.get("/api/setup/download-suite")
def api_download_suite(background_tasks: BackgroundTasks):
    zip_path = create_suite_bundle_zip()

    def _cleanup(p: Path) -> None:
        p.unlink(missing_ok=True)

    background_tasks.add_task(_cleanup, zip_path)
    return FileResponse(
        path=str(zip_path),
        media_type="application/zip",
        filename="homelan-suite.zip",
    )


@app.get("/api/setup/download/{script_name}")
def api_download_script(script_name: str):
    allowed = {
        "windows-setup": (BASE_DIR / "scripts" / "setup-windows.ps1", "setup-windows.ps1"),
        "linux-setup": (BASE_DIR / "scripts" / "setup-linux.sh", "setup-linux.sh"),
        "windows-autostart-bat": (BASE_DIR / "scripts" / "install-autostart-windows.bat", "install-autostart-windows.bat"),
        "windows-autostart-ps1": (BASE_DIR / "scripts" / "install-autostart-windows.ps1", "install-autostart-windows.ps1"),
        "linux-autostart": (BASE_DIR / "scripts" / "install-autostart-linux.sh", "install-autostart-linux.sh"),
        "windows-start": (BASE_DIR / "start-windows.bat", "start-windows.bat"),
        "linux-start": (BASE_DIR / "start-linux.sh", "start-linux.sh"),
        "router-guide": (BASE_DIR / "docs" / "ROUTER-AND-NETWORK-GUIDE.md", "ROUTER-AND-NETWORK-GUIDE.md"),
        "user-manual": (BASE_DIR / "docs" / "USER-MANUAL.md", "HomeLAN-User-Manual.md"),
        "guide-docx": (BASE_DIR / "docs" / "HomeLAN-Complete-Guide.docx", "HomeLAN-Complete-Guide.docx"),
        "cheatsheet-txt": (BASE_DIR / "docs" / "HOMELAN-MASTER-CHEATSHEET.txt", "HOMELAN-MASTER-CHEATSHEET.txt"),
        "clone-all-windows": (BASE_DIR / "scripts" / "clone-all-windows.ps1", "clone-all-windows.ps1"),
        "clone-all-linux": (BASE_DIR / "scripts" / "clone-all-linux.sh", "clone-all-linux.sh"),
        "sync-github": (BASE_DIR / "scripts" / "sync-projects-to-github.ps1", "sync-projects-to-github.ps1"),
    }
    if script_name not in allowed:
        raise HTTPException(status_code=404, detail="Unknown setup file")
    fp, fname = allowed[script_name]
    if not fp.exists():
        raise HTTPException(status_code=404, detail=f"File missing: {fname}")
    return FileResponse(path=str(fp), filename=fname)


@app.get("/api/setup/manual")
def api_setup_manual() -> dict[str, Any]:
    fp = BASE_DIR / "docs" / "USER-MANUAL.md"
    if not fp.exists():
        raise HTTPException(status_code=404, detail="User manual not found")
    return {"title": "HomeLAN Suite — Complete User Manual", "markdown": fp.read_text(encoding="utf-8")}


@app.get("/manifest.webmanifest")
def serve_manifest():
    return JSONResponse(
        content={
            "name": "HomeLAN Suite",
            "short_name": "HomeLAN",
            "description": "Non-Invasive Home Storage Pool, File Manager, Media Server & Wake-on-LAN",
            "start_url": "/",
            "display": "standalone",
            "background_color": "#f5f6f8",
            "theme_color": "#4e6b88",
            "icons": [
                {"src": "/static/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}
            ],
        },
        media_type="application/manifest+json",
    )


# -------------------- File Operations --------------------

@app.get("/api/files/list")
def api_files_list(
    root_id: str = Query(...),
    rel_path: str = Query(""),
    show_hidden: bool | None = Query(None),
) -> dict[str, Any]:
    if is_android_root(root_id):
        return android_list_directory(root_id, rel_path, show_hidden=show_hidden)
    if is_cloud_root(root_id):
        return cloud_list_directory(root_id, rel_path, show_hidden=show_hidden)
    try:
        return list_directory(root_id, rel_path, show_hidden=show_hidden)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.get("/api/files/search")
def api_files_search(
    root_id: str = Query(...),
    q: str = Query(...),
    rel_path: str = Query(""),
) -> dict[str, Any]:
    if is_android_root(root_id):
        return {"results": android_search_files(root_id, q, rel_path=rel_path)}
    if is_cloud_root(root_id):
        return {"results": cloud_search_files(root_id, q, rel_path=rel_path)}
    try:
        return {"results": search_files(root_id, q, rel_path=rel_path)}
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.api_route("/api/files/stream", methods=["GET", "HEAD"])
def api_files_stream(
    request: Request,
    background_tasks: BackgroundTasks,
    root_id: str = Query(...),
    rel_path: str = Query(...),
    download: bool = Query(False),
):
    if is_android_root(root_id):
        return android_stream_response(root_id, rel_path, request, background_tasks, download=download)
    if is_cloud_root(root_id):
        return cloud_stream_response(root_id, rel_path, request, background_tasks, download=download, resolve_local_fn=safe_resolve)
    try:
        _, target = safe_resolve(root_id, rel_path)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return build_range_stream_response(target, request, download=download, dlna_headers=True)


@app.get("/api/files/text")
def api_files_text(
    root_id: str = Query(...),
    rel_path: str = Query(...),
    max_bytes: int = Query(1_500_000),
) -> dict[str, Any]:
    if is_android_root(root_id):
        return android_read_text(root_id, rel_path, max_bytes=max_bytes)
    if is_cloud_root(root_id):
        return cloud_read_text(root_id, rel_path, max_bytes=max_bytes, resolve_local_fn=safe_resolve)
    try:
        _, target = safe_resolve(root_id, rel_path)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    size = target.stat().st_size
    truncated = size > max_bytes
    with open(target, "rb") as f:
        raw = f.read(max_bytes)
    text = raw.decode("utf-8", errors="replace")
    return {"name": target.name, "size": size, "truncated": truncated, "content": text}


@app.put("/api/files/text")
def api_save_text(payload: SaveTextRequest) -> dict[str, Any]:
    if is_android_root(payload.root_id):
        return android_save_text(payload.root_id, payload.rel_path, payload.content)
    if is_cloud_root(payload.root_id):
        return cloud_save_text(payload.root_id, payload.rel_path, payload.content, resolve_local_fn=safe_resolve)
    try:
        _, target = safe_resolve(payload.root_id, payload.rel_path)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    target.write_text(payload.content, encoding="utf-8")
    return {"status": "saved", "size": target.stat().st_size}


@app.post("/api/files/upload")
async def api_files_upload(
    root_id: str = Form(...),
    rel_path: str = Form(""),
    relative_paths: list[str] | None = Form(None),
    files: list[UploadFile] = File(...),
) -> dict[str, Any]:
    if is_android_root(root_id):
        saved = await android_upload_files(root_id, rel_path, files, relative_paths=relative_paths)
        return {"uploaded": saved, "count": len(saved)}
    if is_cloud_root(root_id):
        saved = await cloud_upload_files(root_id, rel_path, files, relative_paths=relative_paths)
        return {"uploaded": saved, "count": len(saved)}
    try:
        saved = await save_uploaded_files(root_id, rel_path, files, relative_paths=relative_paths)
        return {"uploaded": saved, "count": len(saved)}
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/files/mkdir")
def api_mkdir(payload: MkdirRequest) -> dict[str, Any]:
    if is_android_root(payload.root_id):
        return android_mkdir(payload.root_id, payload.rel_path, payload.name)
    if is_cloud_root(payload.root_id):
        return cloud_mkdir(payload.root_id, payload.rel_path, payload.name)
    try:
        return create_folder(payload.root_id, payload.rel_path, payload.name)
    except FileExistsError:
        raise HTTPException(status_code=409, detail="Folder already exists")
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/files/rename")
def api_rename(payload: RenameRequest) -> dict[str, Any]:
    if is_android_root(payload.root_id):
        return android_rename(payload.root_id, payload.rel_path, payload.new_name)
    if is_cloud_root(payload.root_id):
        return cloud_rename(payload.root_id, payload.rel_path, payload.new_name)
    try:
        return rename_item(payload.root_id, payload.rel_path, payload.new_name)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/files/delete")
def api_delete(payload: DeleteRequest) -> dict[str, Any]:
    if is_android_root(payload.root_id):
        return android_delete(payload.root_id, payload.rel_paths)
    if is_cloud_root(payload.root_id):
        return cloud_delete(payload.root_id, payload.rel_paths)
    try:
        return delete_items(payload.root_id, payload.rel_paths)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/files/transfer")
def api_transfer(payload: TransferRequest) -> dict[str, Any]:
    if is_android_root(payload.src_root_id) or is_android_root(payload.dst_root_id):
        return transfer_with_android(
            payload.src_root_id,
            payload.src_rel_paths,
            payload.dst_root_id,
            payload.dst_rel_path,
            payload.mode,
            safe_resolve,
        )
    if is_cloud_root(payload.src_root_id) or is_cloud_root(payload.dst_root_id):
        return transfer_with_cloud(
            payload.src_root_id,
            payload.src_rel_paths,
            payload.dst_root_id,
            payload.dst_rel_path,
            payload.mode,
            safe_resolve,
        )
    try:
        return copy_or_move_items(
            payload.src_root_id,
            payload.src_rel_paths,
            payload.dst_root_id,
            payload.dst_rel_path,
            mode=payload.mode,
        )
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/files/batch-download")
def api_batch_download(payload: BatchDownloadRequest, background_tasks: BackgroundTasks):
    if is_android_root(payload.root_id):
        tmp_zip = android_batch_zip_temp(payload.root_id, payload.rel_paths)
    elif is_cloud_root(payload.root_id):
        tmp_zip = cloud_batch_zip_temp(payload.root_id, payload.rel_paths)
    else:
        try:
            tmp_zip = create_batch_zip_temp(payload.root_id, payload.rel_paths)
        except (KeyError, PermissionError) as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    def _cleanup(p: Path) -> None:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass

    background_tasks.add_task(_cleanup, tmp_zip)
    return FileResponse(
        path=str(tmp_zip),
        media_type="application/zip",
        filename="homelan-download.zip",
    )


@app.post("/api/files/pull-from-peer")
async def api_pull_from_peer(payload: CrossNodeCopyRequest) -> dict[str, Any]:
    """Stream a file or entire directory over LAN from another HomeLAN peer into a local drive/folder."""
    res = await execute_peer_transfer(
        src_node_id=payload.src_node_id,
        src_root_id=payload.src_root_id,
        src_rel_paths=[payload.src_rel_path],
        dst_node_id="local",
        dst_root_id=payload.dst_root_id,
        dst_rel_path=payload.dst_rel_path,
        mode="copy",
    )
    first = (res.get("details") or [{}])[0]
    return {"status": "copied", "file": first.get("name", ""), "is_dir": first.get("is_dir", False), "files": res.get("files", 0), "size": res.get("size", 0)}


@app.post("/api/files/peer-transfer")
async def api_peer_transfer(payload: PeerTransferRequest) -> dict[str, Any]:
    """Copy or move files and directories across any two HomeLAN PCs (Peer->Local, Local->Peer, Peer->Peer)."""
    return await execute_peer_transfer(
        src_node_id=payload.src_node_id,
        src_root_id=payload.src_root_id,
        src_rel_paths=payload.src_rel_paths,
        dst_node_id=payload.dst_node_id,
        dst_root_id=payload.dst_root_id,
        dst_rel_path=payload.dst_rel_path,
        mode=payload.mode,
    )


# -------------------- Archives --------------------

@app.get("/api/archives/list")
def api_archive_list(root_id: str = Query(...), rel_path: str = Query(...)) -> dict[str, Any]:
    try:
        _, target = safe_resolve(root_id, rel_path)
        entries = list_archive_entries(target)
        return {"name": target.name, "entries": entries, "count": len(entries)}
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/archives/extract")
def api_archive_extract(payload: ExtractArchiveRequest) -> dict[str, Any]:
    try:
        _, archive_file = safe_resolve(payload.root_id, payload.rel_path)
        parent_str = str(Path(payload.rel_path).parent).replace("\\", "/")
        if parent_str == ".":
            parent_str = ""
        _, base_dest = safe_resolve(
            payload.root_id,
            payload.dest_rel_path if payload.dest_rel_path else parent_str,
        )
        folder_name = archive_file.name
        for compound in (".tar.gz", ".tar.bz2", ".tar.xz"):
            if folder_name.lower().endswith(compound):
                folder_name = folder_name[: -len(compound)]
                break
        else:
            folder_name = archive_file.stem
        dest_dir = base_dest / folder_name if payload.into_subfolder else base_dest
        return extract_archive(archive_file, dest_dir, password=payload.password)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/archives/compress")
def api_archive_compress(payload: CompressArchiveRequest) -> dict[str, Any]:
    try:
        sources = [safe_resolve(payload.root_id, rp)[1] for rp in payload.rel_paths]
        _, dest_dir = safe_resolve(payload.root_id, payload.dest_rel_path)
        clean_name = Path(payload.archive_name.strip()).name
        ext_map = {"zip": ".zip", "tar.gz": ".tar.gz", "tar.xz": ".tar.xz", "7z": ".7z"}
        ext = ext_map.get(payload.format.lower(), ".zip")
        if not clean_name.lower().endswith(ext):
            clean_name += ext
        out_path = dest_dir / clean_name
        return create_archive(sources, out_path, fmt=payload.format)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# -------------------- Media Scanner & Built-In UPnP/DLNA Media Server --------------------

def _dlna_request_base(request: Request) -> str:
    host = request.headers.get("host", "").strip()
    return dlna_service.get_base_url(host)


@app.get("/api/media/scan")
def api_media_scan(
    root_id: str = Query(...),
    rel_path: str = Query(""),
    media_type: str = Query("all"),
    limit: int = Query(240),
) -> dict[str, Any]:
    try:
        items = scan_media_items(root_id, rel_path=rel_path, media_type=media_type, limit=min(limit, 500))
        return {"items": items, "count": len(items)}
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.get("/api/media/albums")
def api_media_albums(
    root_id: str = Query(...),
    rel_path: str = Query(""),
    limit: int = Query(500),
    rescan: bool = Query(False),
) -> dict[str, Any]:
    try:
        return scan_music_albums(root_id, rel_path=rel_path, limit_albums=min(limit, 1000), rescan=rescan)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/media/fetch-covers")
def api_media_fetch_covers(
    root_id: str = Query(...),
    rel_path: str = Query(""),
    force: bool = Query(False),
    include_compilation_tracks: bool = Query(True),
) -> dict[str, Any]:
    try:
        res = fetch_missing_album_covers(
            root_id,
            rel_path=rel_path,
            force=force,
            include_compilation_tracks=include_compilation_tracks,
        )
        upnp_server.bump_update_id()
        return res
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.get("/api/media/art")
def api_media_art(
    root_id: str = Query(""),
    rel_path: str = Query(""),
    cache_file: str = Query(""),
) -> Response:
    try:
        art = get_media_art(root_id, rel_path=rel_path, cache_file=cache_file)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not art:
        raise HTTPException(status_code=404, detail="No cover art found")
    data, mime = art
    return Response(
        content=data,
        media_type=mime,
        headers={"Cache-Control": "public, max-age=86400"},
    )


class CoverUrlRequest(BaseModel):
    url: str
    title: str = ""
    container_id: str = ""
    artist: str = ""
    folder: str = ""


class CoverTargetRequest(BaseModel):
    title: str = ""
    container_id: str = ""
    artist: str = ""
    folder: str = ""


@app.post("/api/media/cover/upload")
async def api_media_cover_upload(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(""),
    container_id: str = Form(""),
    artist: str = Form(""),
    folder: str = Form(""),
) -> dict[str, Any]:
    raw = await file.read()
    try:
        saved = save_custom_cover(
            raw,
            title=title,
            container_id=container_id,
            artist=artist,
            folder_key=folder,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    art_id, art_mime = dlna_service.index.update_container_art(
        container_id=container_id,
        album_title=title,
        img_path=saved["path"],
        mime=saved["mime"],
    )
    invalidate_album_cache()
    upnp_server.bump_update_id()
    base_url = dlna_service.get_base_url(request.headers.get("host", ""))
    art_url = dlna_service.art_url(art_id, art_mime, base_url) if art_id else f"/api/media/art?cache_file={saved['file']}"
    return {
        "ok": True,
        "cache_file": saved["file"],
        "art_url": art_url,
        "bytes": saved["bytes"],
    }


@app.post("/api/media/cover/url")
def api_media_cover_url(payload: CoverUrlRequest, request: Request) -> dict[str, Any]:
    try:
        saved = save_custom_cover_from_url(
            payload.url,
            title=payload.title,
            container_id=payload.container_id,
            artist=payload.artist,
            folder_key=payload.folder,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    art_id, art_mime = dlna_service.index.update_container_art(
        container_id=payload.container_id,
        album_title=payload.title,
        img_path=saved["path"],
        mime=saved["mime"],
    )
    invalidate_album_cache()
    upnp_server.bump_update_id()
    base_url = dlna_service.get_base_url(request.headers.get("host", ""))
    art_url = dlna_service.art_url(art_id, art_mime, base_url) if art_id else f"/api/media/art?cache_file={saved['file']}"
    return {
        "ok": True,
        "cache_file": saved["file"],
        "art_url": art_url,
        "bytes": saved["bytes"],
    }


@app.post("/api/media/cover/fetch")
def api_media_cover_fetch_single(payload: CoverTargetRequest, request: Request) -> dict[str, Any]:
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Album title is required")
    res = fetch_cover_for_album(
        album_title=payload.title,
        artist=payload.artist,
        folder_key=payload.folder or payload.title,
        force=True,
    )
    if res.get("status") not in ("fetched", "cached") or not res.get("file"):
        raise HTTPException(status_code=404, detail=f"No matching online cover found for '{payload.title}'")

    img_path = ART_CACHE_DIR / res["file"]
    art_id, art_mime = dlna_service.index.update_container_art(
        container_id=payload.container_id,
        album_title=payload.title,
        img_path=img_path,
        mime="image/jpeg",
    )
    invalidate_album_cache()
    upnp_server.bump_update_id()
    base_url = dlna_service.get_base_url(request.headers.get("host", ""))
    art_url = dlna_service.art_url(art_id, art_mime, base_url) if art_id else f"/api/media/art?cache_file={res['file']}"
    return {
        "ok": True,
        "cache_file": res["file"],
        "art_url": art_url,
        "matched": res.get("matched", ""),
    }


@app.post("/api/media/cover/clear")
def api_media_cover_clear(payload: CoverTargetRequest) -> dict[str, Any]:
    remove_custom_cover(
        title=payload.title,
        container_id=payload.container_id,
        folder_key=payload.folder,
    )
    dlna_service.index.update_container_art(
        container_id=payload.container_id,
        album_title=payload.title,
        img_path=None,
    )
    invalidate_album_cache()
    upnp_server.bump_update_id()
    return {"ok": True, "art_url": ""}


# -------------------- Saved Playlists & Favorites --------------------

@app.get("/api/playlists")
def api_playlists_list() -> dict[str, Any]:
    return list_playlists_payload()


@app.post("/api/playlists")
def api_playlists_create(payload: PlaylistCreateRequest) -> dict[str, Any]:
    try:
        pl = create_playlist(payload.name, tracks=payload.tracks, default_root=payload.default_root)
        upnp_server.bump_update_id()
        return {"playlist": pl}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/playlists/{playlist_id}")
def api_playlists_update(playlist_id: str, payload: PlaylistUpdateRequest) -> dict[str, Any]:
    try:
        pl = update_playlist(playlist_id, name=payload.name, tracks=payload.tracks, default_root=payload.default_root)
        upnp_server.bump_update_id()
        return {"playlist": pl}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/playlists/{playlist_id}")
def api_playlists_delete(playlist_id: str) -> dict[str, Any]:
    if not delete_playlist(playlist_id):
        raise HTTPException(status_code=404, detail="Playlist not found")
    upnp_server.bump_update_id()
    return {"deleted": True}


@app.post("/api/playlists/{playlist_id}/tracks")
def api_playlists_add_tracks(playlist_id: str, payload: PlaylistAddTracksRequest) -> dict[str, Any]:
    try:
        pl = add_tracks_to_playlist(playlist_id, payload.tracks, default_root=payload.default_root)
        upnp_server.bump_update_id()
        return {"playlist": pl}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/playlists/{playlist_id}/tracks/{index}")
def api_playlists_remove_track(playlist_id: str, index: int) -> dict[str, Any]:
    try:
        pl = remove_track_from_playlist(playlist_id, index)
        upnp_server.bump_update_id()
        return {"playlist": pl}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/playlists/favorites/toggle")
def api_playlists_toggle_favorite(payload: FavoriteToggleRequest) -> dict[str, Any]:
    try:
        res = toggle_favorite(payload.track, default_root=payload.default_root)
        upnp_server.bump_update_id()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/playlists/{playlist_id}/m3u")
def api_playlists_export_m3u(playlist_id: str, request: Request) -> Response:
    base_url = upnp_server.get_base_url(host_header=request.headers.get("host", ""))
    try:
        fname, m3u_body = export_playlist_m3u(playlist_id, base_url=base_url)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(
        content=m3u_body.encode("utf-8"),
        media_type="audio/x-mpegurl; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/playlists/import-m3u")
def api_playlists_import_m3u(payload: PlaylistImportM3URequest) -> dict[str, Any]:
    try:
        pl = import_m3u_playlist(payload.name, payload.content, default_root_id=payload.default_root)
        upnp_server.bump_update_id()
        return {"playlist": pl}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# -------------------- Built-in UPnP / DLNA Music Server --------------------

@app.get("/api/upnp/status")
def api_upnp_status() -> dict[str, Any]:
    return upnp_server.status()


@app.get("/upnp/device.xml")
def upnp_device_xml(request: Request) -> Response:
    xml = upnp_server.build_device_xml(host_header=request.headers.get("host", ""))
    return Response(content=xml, media_type="text/xml; charset=utf-8")


@app.get("/upnp/cds_scpd.xml")
def upnp_cds_scpd_xml() -> Response:
    return Response(content=upnp_server.build_cds_scpd_xml(), media_type="text/xml; charset=utf-8")


@app.get("/upnp/cms_scpd.xml")
def upnp_cms_scpd_xml() -> Response:
    return Response(content=upnp_server.build_cms_scpd_xml(), media_type="text/xml; charset=utf-8")


@app.post("/upnp/cds_control")
async def upnp_cds_control(request: Request) -> Response:
    body = await request.body()
    soap_action = request.headers.get("soapaction", "")
    xml = upnp_server.handle_cds_soap(soap_action, body, host_header=request.headers.get("host", ""))
    return Response(content=xml, media_type="text/xml; charset=utf-8", headers={"EXT": ""})


@app.post("/upnp/cms_control")
async def upnp_cms_control(request: Request) -> Response:
    body = await request.body()
    soap_action = request.headers.get("soapaction", "")
    xml = upnp_server.handle_cms_soap(soap_action, body)
    return Response(content=xml, media_type="text/xml; charset=utf-8", headers={"EXT": ""})


@app.api_route("/upnp/cds_event", methods=["SUBSCRIBE", "UNSUBSCRIBE", "GET"])
@app.api_route("/upnp/cms_event", methods=["SUBSCRIBE", "UNSUBSCRIBE", "GET"])
def upnp_event_sub(request: Request) -> Response:
    return Response(
        content=b"",
        status_code=200,
        headers={
            "SID": f"uuid:homelan-sub-{os.getpid()}",
            "TIMEOUT": "Second-1800",
        },
    )


@app.api_route("/upnp/media/{root_id}/{rel_path:path}", methods=["GET", "HEAD"])
def upnp_stream_media(root_id: str, rel_path: str, request: Request):
    try:
        _, target = safe_resolve(root_id, rel_path)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found")
    resp = build_range_stream_response(target, request, download=False)
    resp.headers["transferMode.dlna.org"] = "Streaming"
    resp.headers["contentFeatures.dlna.org"] = "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"
    if request.method == "HEAD":
        return Response(content=b"", status_code=200, headers=dict(resp.headers))
    return resp


@app.api_route("/upnp/art/cache/{cache_file}", methods=["GET", "HEAD"])
def upnp_art_cache(cache_file: str, request: Request) -> Response:
    art = get_media_art("", rel_path="", cache_file=cache_file)
    if not art:
        raise HTTPException(status_code=404, detail="Cover art not found")
    data, mime = art
    headers = {
        "Content-Length": str(len(data)),
        "Cache-Control": "public, max-age=86400",
        "transferMode.dlna.org": "Interactive",
        "contentFeatures.dlna.org": "DLNA.ORG_PN=JPEG_TN;DLNA.ORG_FLAGS=00f00000000000000000000000000000",
    }
    if request.method == "HEAD":
        return Response(content=b"", media_type=mime, headers=headers)
    return Response(content=data, media_type=mime, headers=headers)


@app.api_route("/upnp/art/file/{root_id}/{rel_path:path}", methods=["GET", "HEAD"])
def upnp_art_file(root_id: str, rel_path: str, request: Request) -> Response:
    try:
        art = get_media_art(root_id, rel_path=rel_path, cache_file="")
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not art:
        raise HTTPException(status_code=404, detail="Cover art not found")
    data, mime = art
    headers = {
        "Content-Length": str(len(data)),
        "Cache-Control": "public, max-age=86400",
        "transferMode.dlna.org": "Interactive",
        "contentFeatures.dlna.org": "DLNA.ORG_PN=JPEG_TN;DLNA.ORG_FLAGS=00f00000000000000000000000000000",
    }
    if request.method == "HEAD":
        return Response(content=b"", media_type=mime, headers=headers)
    return Response(content=data, media_type=mime, headers=headers)


# -------------------- DLNA Media Server & Cross-Drive Media Consolidator --------------------

@app.get("/api/media/server/status")
def api_media_server_status(request: Request) -> dict[str, Any]:
    return dlna_service.get_status(request.headers.get("host", ""))


@app.put("/api/media/server/settings")
def api_media_server_settings(payload: MediaServerSettingsRequest) -> dict[str, Any]:
    return dlna_service.apply_settings(payload.model_dump())


@app.post("/api/media/server/libraries")
def api_media_server_add_library(payload: MediaLibraryAddRequest) -> dict[str, Any]:
    try:
        lib = state_manager.add_media_library(payload.name, payload.path, payload.media_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    stats = dlna_service.index.rebuild(clear_caches=False)
    return {"library": lib, "stats": stats}


@app.delete("/api/media/server/libraries/{lib_id}")
def api_media_server_remove_library(lib_id: str) -> dict[str, Any]:
    ok = state_manager.remove_media_library(lib_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Media library not found")
    stats = dlna_service.index.rebuild(clear_caches=False)
    return {"deleted": True, "stats": stats}


@app.post("/api/media/server/rescan")
def api_media_server_rescan() -> dict[str, Any]:
    stats = dlna_service.index.rebuild(clear_caches=True)
    return {"status": "rescanned", "stats": stats}


@app.get("/api/media/library/browse")
def api_media_library_browse(
    request: Request,
    container_id: str = Query("0"),
    q: str = Query(""),
    offset: int = Query(0, ge=0),
    limit: int = Query(250, ge=1, le=1000),
) -> dict[str, Any]:
    return dlna_service.browse_json(
        container_id=container_id,
        query=q,
        offset=offset,
        limit=limit,
        base_url=_dlna_request_base(request),
    )


@app.api_route("/api/media/playlist.m3u", methods=["GET", "HEAD"])
@app.api_route("/api/media/playlist.m3u8", methods=["GET", "HEAD"])
def api_media_playlist_m3u(
    request: Request,
    container_id: str = Query("0"),
    media_type: str = Query(""),
    download: bool = Query(False),
):
    content = dlna_service.build_m3u_playlist(
        container_id=container_id,
        base_url=_dlna_request_base(request),
        media_filter=media_type,
    ).encode("utf-8")
    disp = "attachment" if download else "inline"
    headers = {
        "Content-Length": str(len(content)),
        "Content-Disposition": f'{disp}; filename="homelan-media.m3u8"',
    }
    if request.method.upper() == "HEAD":
        return Response(status_code=200, media_type="audio/x-mpegurl; charset=utf-8", headers=headers)
    return Response(content=content, media_type="audio/x-mpegurl; charset=utf-8", headers=headers)


@app.api_route("/api/media/playlist.xspf", methods=["GET", "HEAD"])
def api_media_playlist_xspf(
    request: Request,
    container_id: str = Query("0"),
    media_type: str = Query(""),
    download: bool = Query(False),
):
    content = dlna_service.build_xspf_playlist(
        container_id=container_id,
        base_url=_dlna_request_base(request),
        media_filter=media_type,
    ).encode("utf-8")
    disp = "attachment" if download else "inline"
    headers = {
        "Content-Length": str(len(content)),
        "Content-Disposition": f'{disp}; filename="homelan-media.xspf"',
    }
    if request.method.upper() == "HEAD":
        return Response(status_code=200, media_type="application/xspf+xml; charset=utf-8", headers=headers)
    return Response(content=content, media_type="application/xspf+xml; charset=utf-8", headers=headers)


# -------------------- Cross-Drive Media Consolidator (Music & Movies) --------------------

@app.get("/api/media/consolidate/defaults")
def api_media_consolidate_defaults() -> dict[str, Any]:
    return get_consolidator_defaults()


@app.post("/api/media/consolidate/scan")
def api_media_consolidate_scan(payload: MediaConsolidateScanRequest) -> dict[str, Any]:
    return scan_media_for_consolidation(
        source_root_ids=payload.source_root_ids or None,
        music_dest=payload.music_dest,
        movies_dest=payload.movies_dest,
        include_audio=payload.include_audio,
        include_video=payload.include_video,
        min_audio_kb=payload.min_audio_kb,
        min_video_mb=payload.min_video_mb,
        extensions=payload.extensions or None,
        name_filter=payload.name_filter,
        organize_mode=payload.organize_mode,
    )


@app.post("/api/media/consolidate/execute")
def api_media_consolidate_execute(payload: MediaConsolidateExecuteRequest) -> dict[str, Any]:
    if not state_manager.verify_pin(payload.pin):
        raise HTTPException(status_code=403, detail="Incorrect Security PIN (default is 1234)")
    try:
        res = execute_media_consolidation(
            items=payload.items,
            music_dest=payload.music_dest,
            movies_dest=payload.movies_dest,
            mode=payload.mode,
            conflict_policy=payload.conflict_policy,
            include_companions=payload.include_companions,
            register_dlna_libraries=payload.register_dlna_libraries,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.register_dlna_libraries or res.get("transferred_count", 0) > 0:
        res["dlna_stats"] = dlna_service.index.rebuild(clear_caches=False)
    return res


# -------------------- UPnP / DLNA MediaServer:1 Endpoints (VLC / Libraries) --------------------

@app.api_route("/dlna/device.xml", methods=["GET", "HEAD"])
def dlna_device_xml(request: Request):
    body = dlna_service.build_device_xml(_dlna_request_base(request)).encode("utf-8")
    headers = {"Content-Length": str(len(body))}
    if request.method.upper() == "HEAD":
        return Response(status_code=200, media_type='text/xml; charset="utf-8"', headers=headers)
    return Response(content=body, media_type='text/xml; charset="utf-8"', headers=headers)


@app.api_route("/dlna/ContentDirectory.xml", methods=["GET", "HEAD"])
def dlna_content_directory_scpd(request: Request):
    body = CONTENT_DIRECTORY_SCPD_XML.encode("utf-8")
    headers = {"Content-Length": str(len(body))}
    if request.method.upper() == "HEAD":
        return Response(status_code=200, media_type='text/xml; charset="utf-8"', headers=headers)
    return Response(content=body, media_type='text/xml; charset="utf-8"', headers=headers)


@app.api_route("/dlna/ConnectionManager.xml", methods=["GET", "HEAD"])
def dlna_connection_manager_scpd(request: Request):
    body = CONNECTION_MANAGER_SCPD_XML.encode("utf-8")
    headers = {"Content-Length": str(len(body))}
    if request.method.upper() == "HEAD":
        return Response(status_code=200, media_type='text/xml; charset="utf-8"', headers=headers)
    return Response(content=body, media_type='text/xml; charset="utf-8"', headers=headers)


@app.api_route("/dlna/icon.png", methods=["GET", "HEAD"])
def dlna_server_icon(request: Request):
    body = dlna_service.icon_png_bytes()
    headers = {"Content-Length": str(len(body)), "Cache-Control": "public, max-age=86400"}
    if request.method.upper() == "HEAD":
        return Response(status_code=200, media_type="image/png", headers=headers)
    return Response(content=body, media_type="image/png", headers=headers)


@app.post("/dlna/control/ContentDirectory")
async def dlna_control_content_directory(request: Request):
    raw = await request.body()
    soap_action = request.headers.get("soapaction", "")
    status, xml_text = dlna_service.handle_content_directory_soap(
        soap_action, raw, _dlna_request_base(request)
    )
    body = xml_text.encode("utf-8")
    return Response(
        content=body,
        status_code=status,
        media_type='text/xml; charset="utf-8"',
        headers={"EXT": "", "Server": "HomeLAN/1.0 UPnP/1.0 HomeLAN-DLNA/1.0"},
    )


@app.post("/dlna/control/ConnectionManager")
async def dlna_control_connection_manager(request: Request):
    raw = await request.body()
    soap_action = request.headers.get("soapaction", "")
    status, xml_text = dlna_service.handle_connection_manager_soap(soap_action, raw)
    body = xml_text.encode("utf-8")
    return Response(
        content=body,
        status_code=status,
        media_type='text/xml; charset="utf-8"',
        headers={"EXT": "", "Server": "HomeLAN/1.0 UPnP/1.0 HomeLAN-DLNA/1.0"},
    )


@app.api_route("/dlna/event/{service_name}", methods=["SUBSCRIBE", "UNSUBSCRIBE", "GET"])
def dlna_event_subscription(service_name: str, request: Request):
    import uuid as _uuid

    sid = request.headers.get("sid") or f"uuid:{_uuid.uuid4()}"
    return Response(
        status_code=200,
        headers={
            "SID": sid,
            "TIMEOUT": "Second-1800",
            "Server": "HomeLAN/1.0 UPnP/1.0 HomeLAN-DLNA/1.0",
        },
    )


@app.api_route("/dlna/stream/{item_id}", methods=["GET", "HEAD"])
@app.api_route("/dlna/stream/{item_id}/{filename:path}", methods=["GET", "HEAD"])
def dlna_stream_item(item_id: str, request: Request, filename: str = ""):
    item = dlna_service.index.get_item(item_id)
    if not item or not item.path.is_file():
        raise HTTPException(status_code=404, detail="Media item not found")
    return build_range_stream_response(item.path, request, download=False, dlna_headers=True)


@app.api_route("/dlna/art/{art_id}", methods=["GET", "HEAD"])
def dlna_album_art(art_id: str, request: Request):
    res = dlna_service.index.get_art_bytes(art_id)
    if not res:
        raise HTTPException(status_code=404, detail="Album art not found")
    data, mime = res
    pn = "PNG_TN" if "png" in mime.lower() else "JPEG_TN"
    headers = {
        "Content-Length": str(len(data)),
        "Cache-Control": "public, max-age=3600",
        "Accept-Ranges": "bytes",
        "transferMode.dlna.org": "Interactive",
        "contentFeatures.dlna.org": f"DLNA.ORG_PN={pn};DLNA.ORG_OP=01;DLNA.ORG_CI=1",
    }
    if request.method.upper() == "HEAD":
        return Response(status_code=200, media_type=mime, headers=headers)
    return Response(content=data, media_type=mime, headers=headers)


# -------------------- Seamless Peer Proxy --------------------

@app.api_route("/api/peer/{node_id}/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def api_peer_proxy(node_id: str, subpath: str, request: Request):
    """
    Transparently proxy API calls to another online HomeLAN peer on the LAN so any
    browser/iPad/Android can manage every PC from one single portal without CORS issues.
    """
    try:
        base_url = discovery_service.get_peer_base_url(node_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not base_url:
        raise HTTPException(status_code=400, detail="Use local API directly for local node")

    target_url = f"{base_url}/api/{subpath}"
    forward_headers = {}
    for hdr in ("content-type", "range", "accept"):
        if hdr in request.headers:
            forward_headers[hdr] = request.headers[hdr]

    is_stream = (
        subpath.startswith("files/stream")
        or subpath.startswith("files/batch-download")
        or subpath.startswith("media/art")
    )

    if is_stream:
        client = httpx.AsyncClient(timeout=None)
        body = await request.body() if request.method in ("POST", "PUT") else None
        req = client.build_request(
            request.method,
            target_url,
            params=request.query_params,
            headers=forward_headers,
            content=body,
        )
        upstream = await client.send(req, stream=True)

        async def _stream_body():
            try:
                async for chunk in upstream.aiter_bytes(chunk_size=1024 * 1024):
                    yield chunk
            finally:
                await upstream.aclose()
                await client.aclose()

        resp_headers = {}
        for h in ("content-type", "content-length", "content-range", "accept-ranges", "content-disposition"):
            if h in upstream.headers:
                resp_headers[h] = upstream.headers[h]
        return StreamingResponse(_stream_body(), status_code=upstream.status_code, headers=resp_headers)

    body = await request.body()
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            upstream = await client.request(
                request.method,
                target_url,
                params=request.query_params,
                headers=forward_headers,
                content=body,
            )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Peer unreachable: {exc}") from exc

    ct = upstream.headers.get("content-type", "application/json")
    return Response(content=upstream.content, status_code=upstream.status_code, media_type=ct)


# -------------------- Static Frontend --------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse({"message": "HomeLAN Suite API running. Frontend not built yet."})
    return FileResponse(str(index_file))
