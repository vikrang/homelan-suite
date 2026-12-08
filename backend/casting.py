from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import httpx
from fastapi import HTTPException

from .config import get_all_active_ipv4_interfaces, state_manager

SSDP_MCAST_GRP = "239.255.255.250"
SSDP_PORT = 1900

_AVT_DEFAULT_TYPE = "urn:schemas-upnp-org:service:AVTransport:1"
_RCS_DEFAULT_TYPE = "urn:schemas-upnp-org:service:RenderingControl:1"


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _xml_find_text(elem: ET.Element | None, local_name: str) -> str:
    if elem is None:
        return ""
    for node in elem.iter():
        if _strip_ns(node.tag).lower() == local_name.lower():
            return (node.text or "").strip()
    return ""


def _parse_hhmmss(raw: str) -> int:
    s = (raw or "").strip()
    if not s or s.upper() in ("NOT_IMPLEMENTED", "UNKNOWN"):
        return 0
    s = s.split(".", 1)[0]
    parts = s.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        return int(float(s))
    except ValueError:
        return 0


def _format_hhmmss(seconds: float | int) -> str:
    sec = max(0, int(round(float(seconds or 0))))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def _make_renderer_id(key: str) -> str:
    return "tv_" + hashlib.sha1(key.encode("utf-8", errors="replace")).hexdigest()[:12]


@dataclass
class CastDevice:
    id: str
    name: str
    location: str
    ip: str
    manufacturer: str = ""
    model: str = ""
    udn: str = ""
    avtransport_url: str = ""
    avtransport_type: str = _AVT_DEFAULT_TYPE
    rendering_url: str = ""
    rendering_type: str = _RCS_DEFAULT_TYPE
    icon_url: str = ""
    manual: bool = False
    manual_id: str = ""
    discovered_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "location": self.location,
            "ip": self.ip,
            "manufacturer": self.manufacturer,
            "model": self.model,
            "udn": self.udn,
            "has_avtransport": bool(self.avtransport_url),
            "has_volume": bool(self.rendering_url),
            "icon_url": self.icon_url,
            "manual": self.manual,
            "manual_id": self.manual_id,
        }


def _fetch_renderer_xml(location: str, manual: bool = False, manual_id: str = "", fallback_name: str = "") -> CastDevice | None:
    try:
        with httpx.Client(timeout=2.8, follow_redirects=True) as client:
            resp = client.get(location)
            if resp.status_code >= 400 or not resp.content:
                return None
            xml_bytes = resp.content
    except Exception:
        return None

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return None

    device_el = None
    for el in root.iter():
        if _strip_ns(el.tag) == "device":
            device_el = el
            break
    if device_el is None:
        return None

    avt_url = ""
    avt_type = _AVT_DEFAULT_TYPE
    rcs_url = ""
    rcs_type = _RCS_DEFAULT_TYPE

    for svc in root.iter():
        if _strip_ns(svc.tag) != "service":
            continue
        stype = _xml_find_text(svc, "serviceType")
        ctrl = _xml_find_text(svc, "controlURL")
        if not stype or not ctrl:
            continue
        full_ctrl = urllib.parse.urljoin(location, ctrl)
        low = stype.lower()
        if "avtransport" in low and not avt_url:
            avt_url = full_ctrl
            avt_type = stype
        elif "renderingcontrol" in low and not rcs_url:
            rcs_url = full_ctrl
            rcs_type = stype

    if not avt_url:
        return None

    friendly = _xml_find_text(device_el, "friendlyName") or fallback_name or urllib.parse.urlparse(location).hostname or "Smart TV"
    manufacturer = _xml_find_text(device_el, "manufacturer")
    model = _xml_find_text(device_el, "modelName")
    udn = _xml_find_text(device_el, "UDN")

    icon_url = ""
    for icon in device_el.iter():
        if _strip_ns(icon.tag) == "icon":
            u = _xml_find_text(icon, "url")
            if u:
                icon_url = urllib.parse.urljoin(location, u)
                break

    parsed = urllib.parse.urlparse(location)
    ip = parsed.hostname or ""
    dev_id = _make_renderer_id(udn or location)

    return CastDevice(
        id=dev_id,
        name=friendly,
        location=location,
        ip=ip,
        manufacturer=manufacturer,
        model=model,
        udn=udn,
        avtransport_url=avt_url,
        avtransport_type=avt_type,
        rendering_url=rcs_url,
        rendering_type=rcs_type,
        icon_url=icon_url,
        manual=manual,
        manual_id=manual_id,
    )


def _ssdp_discover_locations(timeout: float = 2.0) -> set[str]:
    """Broadcast SSDP M-SEARCH for UPnP/DLNA Smart TVs and MediaRenderers across active LAN interfaces."""
    targets = [
        "urn:schemas-upnp-org:device:MediaRenderer:1",
        "urn:schemas-upnp-org:service:AVTransport:1",
    ]
    ifaces = get_all_active_ipv4_interfaces()
    bind_ips = [info["ip"] for info in ifaces if info.get("ip")] or ["0.0.0.0"]

    locations: set[str] = set()
    loc_lock = threading.Lock()

    def _probe_iface(bind_ip: str) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 3)
            if bind_ip != "0.0.0.0":
                try:
                    sock.bind((bind_ip, 0))
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(bind_ip))
                except OSError:
                    pass
            sock.settimeout(0.35)
            for st in targets:
                msg = (
                    "M-SEARCH * HTTP/1.1\r\n"
                    f"HOST: {SSDP_MCAST_GRP}:{SSDP_PORT}\r\n"
                    'MAN: "ssdp:discover"\r\n'
                    "MX: 2\r\n"
                    f"ST: {st}\r\n"
                    "USER-AGENT: HomeLAN-Suite/1.0 UPnP/1.1\r\n"
                    "\r\n"
                ).encode("utf-8")
                try:
                    sock.sendto(msg, (SSDP_MCAST_GRP, SSDP_PORT))
                except OSError:
                    continue

            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    data, _ = sock.recvfrom(8192)
                except socket.timeout:
                    continue
                except OSError:
                    break
                text = data.decode("utf-8", errors="ignore")
                for line in text.splitlines():
                    if line.lower().startswith("location:"):
                        loc = line.split(":", 1)[1].strip()
                        if loc.startswith(("http://", "https://")):
                            with loc_lock:
                                locations.add(loc)
        finally:
            try:
                sock.close()
            except OSError:
                pass

    threads = [threading.Thread(target=_probe_iface, args=(ip,), daemon=True) for ip in bind_ips[:6]]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=timeout + 0.8)

    return locations


def _send_soap(control_url: str, service_type: str, action: str, args: dict[str, Any]) -> ET.Element:
    arg_xml = "".join(f"<{k}>{xml_escape(str(v))}</{k}>" for k, v in args.items())
    envelope = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        "<s:Body>"
        f'<u:{action} xmlns:u="{xml_escape(service_type)}">{arg_xml}</u:{action}>'
        "</s:Body>"
        "</s:Envelope>"
    )
    headers = {
        "Content-Type": 'text/xml; charset="utf-8"',
        "SOAPAction": f'"{service_type}#{action}"',
        "Connection": "close",
    }
    try:
        with httpx.Client(timeout=8.0) as client:
            resp = client.post(control_url, content=envelope.encode("utf-8"), headers=headers)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Smart TV / Renderer unreachable: {exc}") from exc

    if resp.status_code >= 400:
        detail = resp.text[:300] if resp.text else f"HTTP {resp.status_code}"
        raise HTTPException(status_code=502, detail=f"TV rejected '{action}': {detail}")

    try:
        return ET.fromstring(resp.content)
    except ET.ParseError:
        return ET.Element("empty")


def _build_didl_metadata(
    media_url: str,
    title: str,
    mime: str,
    category: str = "video",
    artist: str = "",
    album: str = "",
    art_url: str = "",
) -> str:
    cat = (category or "").lower()
    if cat == "audio" or mime.startswith("audio/"):
        upnp_class = "object.item.audioItem.musicTrack"
        mime = mime or "audio/mpeg"
    elif cat == "image" or mime.startswith("image/"):
        upnp_class = "object.item.imageItem.photo"
        mime = mime or "image/jpeg"
    else:
        upnp_class = "object.item.videoItem"
        mime = mime or "video/mp4"

    proto = f"http-get:*:{mime}:DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"
    parts = [
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
        'xmlns:dlna="urn:schemas-dlna-org:metadata-1-0/">',
        '<item id="0" parentID="-1" restricted="1">',
        f"<dc:title>{xml_escape(title or 'HomeLAN Media')}</dc:title>",
        f"<upnp:class>{upnp_class}</upnp:class>",
    ]
    if artist:
        parts.append(f"<upnp:artist>{xml_escape(artist)}</upnp:artist>")
        parts.append(f"<dc:creator>{xml_escape(artist)}</dc:creator>")
    if album:
        parts.append(f"<upnp:album>{xml_escape(album)}</upnp:album>")
    if art_url:
        parts.append(f"<upnp:albumArtURI>{xml_escape(art_url)}</upnp:albumArtURI>")
    parts.append(f'<res protocolInfo="{xml_escape(proto)}">{xml_escape(media_url)}</res>')
    parts.append("</item></DIDL-Lite>")
    return "".join(parts)


def _ensure_lan_url(raw_url: str) -> str:
    """Rewrite relative or loopback URLs to the PC's LAN IP so Smart TVs can fetch them."""
    lan_ip = state_manager.get("ip") or "127.0.0.1"
    port = int(state_manager.get("port") or 8095)
    u = (raw_url or "").strip()
    if not u:
        return ""
    if u.startswith("/"):
        return f"http://{lan_ip}:{port}{u}"
    parsed = urllib.parse.urlparse(u)
    if parsed.hostname in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
        netloc = f"{lan_ip}:{parsed.port or port}"
        return urllib.parse.urlunparse(parsed._replace(netloc=netloc))
    return u


class CastManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._devices: dict[str, CastDevice] = {}
        self._last_scan: float = 0.0
        self._active_session: dict[str, Any] | None = None

    def discover(self, rescan: bool = False, timeout: float = 2.0) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            if not rescan and self._devices and (now - self._last_scan) < 25.0:
                return [d.to_dict() for d in self._devices.values()]

        found_locations = _ssdp_discover_locations(timeout=timeout)
        manual_entries = state_manager.list_cast_renderers()
        manual_by_loc = {m["location"]: m for m in manual_entries if m.get("location")}

        all_locs: list[tuple[str, bool, str, str]] = []
        seen: set[str] = set()
        for loc, m in manual_by_loc.items():
            seen.add(loc)
            all_locs.append((loc, True, m.get("id", ""), m.get("name", "")))
        for loc in sorted(found_locations):
            if loc not in seen:
                seen.add(loc)
                all_locs.append((loc, False, "", ""))

        resolved: dict[str, CastDevice] = {}
        if all_locs:
            with ThreadPoolExecutor(max_workers=min(8, len(all_locs))) as pool:
                futs = {
                    pool.submit(_fetch_renderer_xml, loc, is_m, mid, fname): (loc, is_m, mid, fname)
                    for loc, is_m, mid, fname in all_locs
                }
                for fut in as_completed(futs):
                    dev = fut.result()
                    if dev:
                        resolved[dev.id] = dev

        with self._lock:
            self._devices = resolved
            self._last_scan = time.time()
            return [d.to_dict() for d in self._devices.values()]

    def add_manual_renderer(self, name: str, location: str) -> dict[str, Any]:
        loc = location.strip()
        if not loc.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Renderer description URL must start with http:// or https://")
        dev = _fetch_renderer_xml(loc, manual=True, fallback_name=name)
        if not dev:
            raise HTTPException(
                status_code=400,
                detail="Could not find UPnP AVTransport service at that URL. Make sure the TV/DLNA Renderer is powered on and on the same LAN.",
            )
        saved = state_manager.upsert_cast_renderer(name or dev.name, loc)
        dev.manual_id = saved["id"]
        if name.strip():
            dev.name = name.strip()
        with self._lock:
            self._devices[dev.id] = dev
        return dev.to_dict()

    def _get_device_or_404(self, device_id: str) -> CastDevice:
        with self._lock:
            dev = self._devices.get(device_id)
        if not dev:
            self.discover(rescan=True, timeout=1.6)
            with self._lock:
                dev = self._devices.get(device_id)
        if not dev:
            raise HTTPException(status_code=404, detail="Cast TV / DLNA Renderer not found. Click Scan TVs and try again.")
        return dev

    def cast_media(
        self,
        device_id: str,
        media_url: str,
        title: str = "",
        mime: str = "",
        category: str = "video",
        artist: str = "",
        album: str = "",
        art_url: str = "",
    ) -> dict[str, Any]:
        dev = self._get_device_or_404(device_id)
        lan_media_url = _ensure_lan_url(media_url)
        lan_art_url = _ensure_lan_url(art_url) if art_url else ""
        if not lan_media_url:
            raise HTTPException(status_code=400, detail="media_url is required")

        didl = _build_didl_metadata(
            media_url=lan_media_url,
            title=title,
            mime=mime,
            category=category,
            artist=artist,
            album=album,
            art_url=lan_art_url,
        )

        # Best-effort stop current playback before loading new URI
        try:
            _send_soap(dev.avtransport_url, dev.avtransport_type, "Stop", {"InstanceID": "0"})
        except Exception:
            pass

        _send_soap(
            dev.avtransport_url,
            dev.avtransport_type,
            "SetAVTransportURI",
            {
                "InstanceID": "0",
                "CurrentURI": lan_media_url,
                "CurrentURIMetaData": didl,
            },
        )
        _send_soap(
            dev.avtransport_url,
            dev.avtransport_type,
            "Play",
            {"InstanceID": "0", "Speed": "1"},
        )

        session = {
            "device_id": dev.id,
            "device_name": dev.name,
            "device_ip": dev.ip,
            "title": title or "HomeLAN Media",
            "category": category,
            "media_url": lan_media_url,
            "art_url": lan_art_url,
            "started_at": time.time(),
        }
        with self._lock:
            self._active_session = session
        return {"status": "playing", "session": session, "device": dev.to_dict()}

    def control(self, device_id: str, action: str, value: Any = None) -> dict[str, Any]:
        dev = self._get_device_or_404(device_id)
        act = (action or "").strip().lower()

        if act == "play":
            _send_soap(dev.avtransport_url, dev.avtransport_type, "Play", {"InstanceID": "0", "Speed": "1"})
        elif act == "pause":
            _send_soap(dev.avtransport_url, dev.avtransport_type, "Pause", {"InstanceID": "0"})
        elif act == "stop":
            _send_soap(dev.avtransport_url, dev.avtransport_type, "Stop", {"InstanceID": "0"})
            with self._lock:
                if self._active_session and self._active_session.get("device_id") == device_id:
                    self._active_session = None
        elif act == "seek":
            target = str(value) if isinstance(value, str) and ":" in value else _format_hhmmss(value or 0)
            _send_soap(
                dev.avtransport_url,
                dev.avtransport_type,
                "Seek",
                {"InstanceID": "0", "Unit": "REL_TIME", "Target": target},
            )
        elif act == "volume":
            if not dev.rendering_url:
                raise HTTPException(status_code=400, detail="This TV/Renderer does not expose UPnP volume control")
            vol = max(0, min(100, int(round(float(value or 0)))))
            _send_soap(
                dev.rendering_url,
                dev.rendering_type,
                "SetVolume",
                {"InstanceID": "0", "Channel": "Master", "DesiredVolume": str(vol)},
            )
        elif act == "mute":
            if not dev.rendering_url:
                raise HTTPException(status_code=400, detail="This TV/Renderer does not expose UPnP mute control")
            mute_flag = "1" if str(value).lower() in ("1", "true", "yes", "on") else "0"
            _send_soap(
                dev.rendering_url,
                dev.rendering_type,
                "SetMute",
                {"InstanceID": "0", "Channel": "Master", "DesiredMute": mute_flag},
            )
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported cast action: {action}")

        return {"status": "ok", "action": act, "device_id": device_id}

    def get_status(self, device_id: str = "") -> dict[str, Any]:
        with self._lock:
            session = dict(self._active_session) if self._active_session else None
        target_id = device_id or (session["device_id"] if session else "")
        if not target_id:
            return {"active": False, "session": None}

        try:
            dev = self._get_device_or_404(target_id)
        except HTTPException:
            return {"active": False, "session": session}

        transport_state = "UNKNOWN"
        rel_time = "00:00:00"
        duration = "00:00:00"
        volume = None
        muted = None

        try:
            ti = _send_soap(dev.avtransport_url, dev.avtransport_type, "GetTransportInfo", {"InstanceID": "0"})
            transport_state = _xml_find_text(ti, "CurrentTransportState") or "UNKNOWN"
        except Exception:
            pass

        try:
            pi = _send_soap(dev.avtransport_url, dev.avtransport_type, "GetPositionInfo", {"InstanceID": "0"})
            rel_time = _xml_find_text(pi, "RelTime") or "00:00:00"
            duration = _xml_find_text(pi, "TrackDuration") or "00:00:00"
        except Exception:
            pass

        if dev.rendering_url:
            try:
                vi = _send_soap(dev.rendering_url, dev.rendering_type, "GetVolume", {"InstanceID": "0", "Channel": "Master"})
                vtxt = _xml_find_text(vi, "CurrentVolume")
                if vtxt.isdigit():
                    volume = int(vtxt)
            except Exception:
                pass
            try:
                mi = _send_soap(dev.rendering_url, dev.rendering_type, "GetMute", {"InstanceID": "0", "Channel": "Master"})
                mtxt = _xml_find_text(mi, "CurrentMute").lower()
                if mtxt in ("1", "true"):
                    muted = True
                elif mtxt in ("0", "false"):
                    muted = False
            except Exception:
                pass

        return {
            "active": transport_state not in ("STOPPED", "NO_MEDIA_PRESENT"),
            "device": dev.to_dict(),
            "session": session,
            "transport_state": transport_state,
            "position_sec": _parse_hhmmss(rel_time),
            "duration_sec": _parse_hhmmss(duration),
            "rel_time": rel_time,
            "duration": duration,
            "volume": volume,
            "muted": muted,
        }


cast_manager = CastManager()


# =====================================================================
# Host PC Bluetooth & Audio Output Devices (Windows + Linux)
# =====================================================================

def list_host_bluetooth_and_audio() -> dict[str, Any]:
    """List paired/connected Bluetooth devices and audio output endpoints on the host PC."""
    sys_os = platform.system()
    bt_devices: list[dict[str, Any]] = []
    audio_outputs: list[dict[str, Any]] = []
    can_control_bt = False

    if sys_os == "Linux":
        btctl = shutil.which("bluetoothctl")
        if btctl:
            can_control_bt = True
            connected_macs: set[str] = set()
            try:
                c_proc = subprocess.run([btctl, "devices", "Connected"], capture_output=True, text=True, timeout=4)
                for line in (c_proc.stdout or "").splitlines():
                    m = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.*)", line.strip())
                    if m:
                        connected_macs.add(m.group(1).upper())
            except Exception:
                pass
            try:
                d_proc = subprocess.run([btctl, "devices"], capture_output=True, text=True, timeout=4)
                for line in (d_proc.stdout or "").splitlines():
                    m = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.*)", line.strip())
                    if m:
                        mac = m.group(1).upper()
                        name = m.group(2).strip() or mac
                        bt_devices.append({
                            "id": mac,
                            "mac": mac,
                            "name": name,
                            "connected": mac in connected_macs,
                            "kind": "bluetooth",
                        })
            except Exception:
                pass

        pactl = shutil.which("pactl")
        if pactl:
            default_sink = ""
            try:
                dp = subprocess.run([pactl, "get-default-sink"], capture_output=True, text=True, timeout=3)
                default_sink = (dp.stdout or "").strip()
            except Exception:
                pass
            try:
                sp = subprocess.run([pactl, "list", "short", "sinks"], capture_output=True, text=True, timeout=3)
                for line in (sp.stdout or "").splitlines():
                    parts = line.split("\t")
                    if len(parts) >= 2:
                        sname = parts[1].strip()
                        audio_outputs.append({
                            "id": sname,
                            "name": sname.replace("bluez_output.", "Bluetooth: ").replace("_", " "),
                            "is_bluetooth": "bluez" in sname.lower(),
                            "is_default": sname == default_sink,
                            "state": parts[4].strip() if len(parts) > 4 else "",
                        })
            except Exception:
                pass

    elif sys_os == "Windows":
        pwsh = shutil.which("pwsh") or shutil.which("powershell")
        if pwsh:
            ps_script = (
                "$bt = @(Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | "
                "Where-Object { $_.FriendlyName -and $_.FriendlyName -notmatch 'Enumerator|Adapter|Radio|RFCOMM|Protocol' } | "
                "Select-Object InstanceId, FriendlyName, Status); "
                "$au = @(Get-PnpDevice -Class AudioEndpoint -Status OK -ErrorAction SilentlyContinue | "
                "Select-Object InstanceId, FriendlyName, Status); "
                "@{ bt = $bt; audio = $au } | ConvertTo-Json -Depth 3 -Compress"
            )
            try:
                proc = subprocess.run(
                    [pwsh, "-NoProfile", "-Command", ps_script],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=8,
                )
                raw = (proc.stdout or "").strip()
                if raw.startswith("{"):
                    parsed = json.loads(raw)
                    for item in parsed.get("bt") or []:
                        if isinstance(item, dict) and item.get("FriendlyName"):
                            bt_devices.append({
                                "id": item.get("InstanceId", ""),
                                "mac": "",
                                "name": item.get("FriendlyName", ""),
                                "connected": str(item.get("Status", "")).upper() == "OK",
                                "kind": "bluetooth",
                            })
                    for item in parsed.get("audio") or []:
                        if isinstance(item, dict) and item.get("FriendlyName"):
                            fn = item.get("FriendlyName", "")
                            audio_outputs.append({
                                "id": item.get("InstanceId", ""),
                                "name": fn,
                                "is_bluetooth": any(w in fn.lower() for w in ("bluetooth", "hands-free", "headset", "airpods", "buds", "jbl", "sony", "bose")),
                                "is_default": False,
                                "state": item.get("Status", ""),
                            })
            except Exception:
                pass

    return {
        "os": sys_os,
        "can_control_bt": can_control_bt,
        "bluetooth_devices": bt_devices,
        "audio_outputs": audio_outputs,
    }


def host_bluetooth_action(action: str, device_id: str) -> dict[str, Any]:
    """Connect/disconnect a Bluetooth device or switch default audio sink on the host PC."""
    sys_os = platform.system()
    act = (action or "").strip().lower()
    dev = (device_id or "").strip()
    if not dev:
        raise HTTPException(status_code=400, detail="device_id is required")

    if sys_os == "Linux":
        if act in ("connect", "disconnect"):
            btctl = shutil.which("bluetoothctl")
            if not btctl:
                raise HTTPException(status_code=400, detail="bluetoothctl is not installed on this Linux PC")
            if not re.fullmatch(r"[0-9A-Fa-f:]{17}", dev):
                raise HTTPException(status_code=400, detail="Invalid Bluetooth MAC address")
            proc = subprocess.run([btctl, act, dev], capture_output=True, text=True, timeout=15)
            out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            if proc.returncode != 0:
                raise HTTPException(status_code=400, detail=out or f"bluetoothctl {act} failed")
            return {"status": "ok", "action": act, "output": out}
        if act == "set_audio_output":
            pactl = shutil.which("pactl")
            if not pactl:
                raise HTTPException(status_code=400, detail="pactl (PulseAudio/PipeWire) not available")
            proc = subprocess.run([pactl, "set-default-sink", dev], capture_output=True, text=True, timeout=5)
            if proc.returncode != 0:
                raise HTTPException(status_code=400, detail=(proc.stderr or "Failed to switch audio sink").strip())
            return {"status": "ok", "action": act, "output": f"Switched PC audio output to {dev}"}

    if sys_os == "Windows" and act == "open_settings":
        try:
            os.startfile("ms-settings:bluetooth")  # type: ignore[attr-defined]
            return {"status": "ok", "action": act, "output": "Opened Windows Bluetooth & Devices settings on PC"}
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    raise HTTPException(
        status_code=400,
        detail="Use the Browser Audio / Bluetooth Output picker to route audio directly to Bluetooth speakers/headphones connected to your device.",
    )


# =====================================================================
# Video Subtitle Discovery & SRT -> WebVTT On-the-Fly Converter
# =====================================================================

_SRT_TIME_RE = re.compile(r"(\d{2}:\d{2}:\d{2}),(\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}),(\d{3})")


def srt_to_vtt(srt_text: str) -> str:
    """Convert SubRip (.srt) content cleanly into WebVTT for HTML5 <video> <track>."""
    text = srt_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if text.lstrip().startswith("WEBVTT"):
        return text
    converted = _SRT_TIME_RE.sub(r"\1.\2 --> \3.\4", text)
    return "WEBVTT\n\n" + converted


def find_sibling_subtitles(video_path: Path) -> list[dict[str, str]]:
    """Find matching .vtt or .srt subtitle files in the same folder as `video_path`."""
    if not video_path.is_file():
        return []
    parent = video_path.parent
    stem_low = video_path.stem.lower()
    subs: list[dict[str, str]] = []
    try:
        for entry in sorted(os.scandir(parent), key=lambda e: e.name.lower()):
            if not entry.is_file():
                continue
            p = Path(entry.path)
            ext = p.suffix.lower()
            if ext not in (".vtt", ".srt"):
                continue
            p_stem = p.stem.lower()
            if p_stem == stem_low or p_stem.startswith(stem_low + ".") or p_stem.startswith(stem_low + "_"):
                lang = p.stem[len(video_path.stem):].lstrip("._- ") or "Default"
                subs.append({
                    "name": entry.name,
                    "label": f"{lang} ({ext[1:].upper()})",
                    "path": str(p),
                    "ext": ext,
                })
    except OSError:
        pass
    return subs
