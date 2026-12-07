from __future__ import annotations

import base64
import email.utils
import mimetypes
import os
import re
import socket
import struct
import threading
import time
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from .config import state_manager
from .cover_fetcher import clean_album_query, get_cached_art_path, normalize_art_key
from .drives import list_storage_roots, safe_resolve
from .files import AUDIO_EXTS, SEARCH_SKIP_DIRS
from .media import _normalize_album_title, get_media_art, scan_music_albums
from .playlists import get_playlist_by_id, list_playlists_payload

SSDP_ADDR = "239.255.255.250"
SSDP_PORT = 1900

UPNP_DEVICE_TYPE = "urn:schemas-upnp-org:device:MediaServer:1"
UPNP_CDS_TYPE = "urn:schemas-upnp-org:service:ContentDirectory:1"
UPNP_CMS_TYPE = "urn:schemas-upnp-org:service:ConnectionManager:1"

DLNA_AUDIO_FLAGS = "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"

_AUDIO_MIME_MAP = {
    ".mp3": ("audio/mpeg", "DLNA.ORG_PN=MP3;"),
    ".flac": ("audio/flac", ""),
    ".m4a": ("audio/mp4", "DLNA.ORG_PN=AAC_ISO_320;"),
    ".mp4": ("audio/mp4", "DLNA.ORG_PN=AAC_ISO_320;"),
    ".aac": ("audio/aac", "DLNA.ORG_PN=AAC_ADTS_320;"),
    ".wav": ("audio/wav", "DLNA.ORG_PN=LPCM;"),
    ".ogg": ("audio/ogg", ""),
    ".opus": ("audio/ogg", ""),
    ".wma": ("audio/x-ms-wma", "DLNA.ORG_PN=WMABASE;"),
}

_PROTOCOL_INFO_SOURCE = ",".join([
    "http-get:*:audio/mpeg:DLNA.ORG_PN=MP3;DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    "http-get:*:audio/flac:DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    "http-get:*:audio/mp4:DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    "http-get:*:audio/aac:DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    "http-get:*:audio/wav:DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    "http-get:*:audio/ogg:DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    "http-get:*:audio/x-ms-wma:DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    "http-get:*:image/jpeg:DLNA.ORG_PN=JPEG_TN;DLNA.ORG_FLAGS=00f00000000000000000000000000000",
    "http-get:*:image/png:DLNA.ORG_PN=PNG_TN;DLNA.ORG_FLAGS=00f00000000000000000000000000000",
])


def _b64_encode(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _b64_decode(token: str) -> str:
    pad = "=" * ((4 - len(token) % 4) % 4)
    return base64.urlsafe_b64decode((token + pad).encode("ascii")).decode("utf-8")


def _detect_lan_ip() -> str:
    ip = state_manager.get("ip", "")
    if ip and not ip.startswith("127."):
        return ip
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            found = s.getsockname()[0]
            if found and not found.startswith("127."):
                return found
    except OSError:
        pass
    return ip or "127.0.0.1"


def _audio_protocol_info(ext: str) -> tuple[str, str]:
    mime, pn = _AUDIO_MIME_MAP.get(ext.lower(), ("audio/mpeg", ""))
    return mime, f"http-get:*:{mime}:{pn}{DLNA_AUDIO_FLAGS}"


def _find_primary_music_root() -> tuple[str, str]:
    """Locate the primary music root (pinned Music share, or D:\\Music on drive_D)."""
    roots = list_storage_roots()
    # 1. Prefer a pinned share named Music or pointing to a Music folder
    for r in roots:
        if r.get("kind") == "pinned":
            name = (r.get("name") or "").lower()
            path = (r.get("path") or "").lower()
            if "music" in name or path.endswith("\\music") or path.endswith("/music"):
                return r["id"], ""
    # 2. Check drive_D / Music directly
    for r in roots:
        if r.get("id") == "drive_D":
            p = Path(r.get("path", "D:\\")) / "Music"
            if p.is_dir():
                return "drive_D", "Music"
            return "drive_D", ""
    # 3. Any fixed drive with a Music subfolder
    for r in roots:
        if r.get("kind") == "fixed" and r.get("mounted"):
            p = Path(r.get("path", "")) / "Music"
            if p.is_dir():
                return r["id"], "Music"
    return (roots[0]["id"], "") if roots else ("", "")


def _build_art_url(base_url: str, root_id: str, rel_path: str = "", cache_file: str = "") -> str:
    if cache_file:
        return f"{base_url}/upnp/art/cache/{urllib.parse.quote(cache_file)}"
    if rel_path and root_id:
        encoded_rel = urllib.parse.quote(rel_path.replace("\\", "/"), safe="/")
        return f"{base_url}/upnp/art/file/{urllib.parse.quote(root_id)}/{encoded_rel}"
    return ""


def _build_media_url(base_url: str, root_id: str, rel_path: str) -> str:
    encoded_rel = urllib.parse.quote(rel_path.replace("\\", "/"), safe="/")
    return f"{base_url}/upnp/media/{urllib.parse.quote(root_id)}/{encoded_rel}"


def _xml_container(
    obj_id: str,
    parent_id: str,
    title: str,
    child_count: int | None = None,
    upnp_class: str = "object.container.storageFolder",
    artist: str = "",
    art_url: str = "",
) -> str:
    cc_attr = f' childCount="{child_count}"' if child_count is not None else ""
    parts = [
        f'<container id="{xml_escape(obj_id)}" parentID="{xml_escape(parent_id)}" restricted="1"{cc_attr}>',
        f"<dc:title>{xml_escape(title)}</dc:title>",
        f"<upnp:class>{xml_escape(upnp_class)}</upnp:class>",
    ]
    if artist:
        parts.append(f"<upnp:artist>{xml_escape(artist)}</upnp:artist>")
        parts.append(f"<dc:creator>{xml_escape(artist)}</dc:creator>")
    if art_url:
        parts.append(f'<upnp:albumArtURI dlna:profileID="JPEG_TN">{xml_escape(art_url)}</upnp:albumArtURI>')
    parts.append("</container>")
    return "".join(parts)


def _xml_audio_item(
    obj_id: str,
    parent_id: str,
    title: str,
    artist: str,
    album: str,
    year: str,
    size: int,
    ext: str,
    media_url: str,
    art_url: str = "",
    track_no: int | None = None,
) -> str:
    _, proto = _audio_protocol_info(ext)
    parts = [
        f'<item id="{xml_escape(obj_id)}" parentID="{xml_escape(parent_id)}" restricted="1">',
        f"<dc:title>{xml_escape(title)}</dc:title>",
        "<upnp:class>object.item.audioItem.musicTrack</upnp:class>",
    ]
    if artist:
        parts.append(f"<upnp:artist>{xml_escape(artist)}</upnp:artist>")
        parts.append(f"<dc:creator>{xml_escape(artist)}</dc:creator>")
    if album:
        parts.append(f"<upnp:album>{xml_escape(album)}</upnp:album>")
    if year:
        parts.append(f"<dc:date>{xml_escape(year)}-01-01</dc:date>")
    if track_no is not None:
        parts.append(f"<upnp:originalTrackNumber>{track_no}</upnp:originalTrackNumber>")
    if art_url:
        parts.append(f'<upnp:albumArtURI dlna:profileID="JPEG_TN">{xml_escape(art_url)}</upnp:albumArtURI>')
    size_attr = f' size="{size}"' if size > 0 else ""
    parts.append(f'<res protocolInfo="{xml_escape(proto)}"{size_attr}>{xml_escape(media_url)}</res>')
    parts.append("</item>")
    return "".join(parts)


def _wrap_didl(inner_items: list[str]) -> str:
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
        'xmlns:dlna="urn:schemas-dlna-org:metadata-1-0/">'
        + "".join(inner_items)
        + "</DIDL-Lite>"
    )


def _soap_envelope(action_name: str, service_type: str, body_fields: dict[str, Any]) -> str:
    inner = "".join(f"<{k}>{xml_escape(str(v))}</{k}>" for k, v in body_fields.items())
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        "<s:Body>"
        f'<u:{action_name}Response xmlns:u="{service_type}">'
        f"{inner}"
        f"</u:{action_name}Response>"
        "</s:Body>"
        "</s:Envelope>"
    )


class HomeLANUPnPServer:
    """Built-in lightweight UPnP / DLNA MediaServer (SSDP + ContentDirectory:1)."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._listen_thread: threading.Thread | None = None
        self._announce_thread: threading.Thread | None = None
        self._running = False
        self._last_error = ""
        self._msearch_hits = 0
        self._system_update_id = 1

    @property
    def udn(self) -> str:
        node_id = str(state_manager.get("node_id", "homelan-default"))
        u = uuid.uuid5(uuid.NAMESPACE_DNS, f"homelan-upnp-mediaserver-{node_id}")
        return f"uuid:{u}"

    @property
    def friendly_name(self) -> str:
        node_name = state_manager.get("node_name", "HomeLAN")
        return f"HomeLAN Music ({node_name})"

    def get_base_url(self, host_header: str = "") -> str:
        if host_header:
            return f"http://{host_header}"
        ip = _detect_lan_ip()
        port = int(state_manager.get("port", 8095) or 8095)
        return f"http://{ip}:{port}"

    def bump_update_id(self) -> None:
        self._system_update_id += 1

    def status(self) -> dict[str, Any]:
        root_id, rel_path = _find_primary_music_root()
        album_count = 0
        track_count = 0
        if root_id:
            try:
                data = scan_music_albums(root_id, rel_path=rel_path)
                album_count = data.get("album_count", 0)
                track_count = data.get("track_count", 0)
            except Exception:
                pass
        base_url = self.get_base_url()
        return {
            "running": self._running,
            "friendly_name": self.friendly_name,
            "udn": self.udn,
            "device_xml_url": f"{base_url}/upnp/device.xml",
            "primary_music_root": root_id,
            "primary_music_rel": rel_path,
            "album_count": album_count,
            "track_count": track_count,
            "msearch_hits": self._msearch_hits,
            "last_error": self._last_error,
        }

    # -------------------- SSDP Multicast Discovery --------------------

    def start(self) -> None:
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._last_error = ""
        self._listen_thread = threading.Thread(target=self._ssdp_listener, name="homelan-upnp-ssdp", daemon=True)
        self._announce_thread = threading.Thread(target=self._ssdp_announcer, name="homelan-upnp-announce", daemon=True)
        self._listen_thread.start()
        self._announce_thread.start()

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        try:
            self._send_notify("ssdp:byebye")
        except Exception:
            pass

    def _service_targets(self) -> list[tuple[str, str]]:
        u = self.udn
        return [
            ("upnp:rootdevice", f"{u}::upnp:rootdevice"),
            (u, u),
            (UPNP_DEVICE_TYPE, f"{u}::{UPNP_DEVICE_TYPE}"),
            (UPNP_CDS_TYPE, f"{u}::{UPNP_CDS_TYPE}"),
            (UPNP_CMS_TYPE, f"{u}::{UPNP_CMS_TYPE}"),
        ]

    def _send_notify(self, nts: str = "ssdp:alive") -> None:
        ip = _detect_lan_ip()
        location = f"{self.get_base_url()}/upnp/device.xml"
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, struct.pack("b", 4))
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            except OSError:
                pass
            for nt, usn in self._service_targets():
                if nts == "ssdp:alive":
                    msg = (
                        "NOTIFY * HTTP/1.1\r\n"
                        f"HOST: {SSDP_ADDR}:{SSDP_PORT}\r\n"
                        "CACHE-CONTROL: max-age=1800\r\n"
                        f"LOCATION: {location}\r\n"
                        f"NT: {nt}\r\n"
                        "NTS: ssdp:alive\r\n"
                        "SERVER: HomeLANSuite/1.0 UPnP/1.0 DLNADOC/1.50\r\n"
                        f"USN: {usn}\r\n"
                        "\r\n"
                    )
                else:
                    msg = (
                        "NOTIFY * HTTP/1.1\r\n"
                        f"HOST: {SSDP_ADDR}:{SSDP_PORT}\r\n"
                        f"NT: {nt}\r\n"
                        "NTS: ssdp:byebye\r\n"
                        f"USN: {usn}\r\n"
                        "\r\n"
                    )
                sock.sendto(msg.encode("utf-8"), (SSDP_ADDR, SSDP_PORT))
        finally:
            sock.close()

    def _ssdp_announcer(self) -> None:
        # Initial burst on startup so controllers on LAN spot us right away
        for delay in (1.0, 2.0, 4.0):
            if self._stop_event.wait(delay):
                return
            try:
                self._send_notify("ssdp:alive")
            except Exception as exc:
                self._last_error = f"SSDP notify error: {exc}"
        while not self._stop_event.wait(120.0):
            try:
                self._send_notify("ssdp:alive")
            except Exception as exc:
                self._last_error = f"SSDP notify error: {exc}"

    def _ssdp_listener(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", SSDP_PORT))
            ip = _detect_lan_ip()
            try:
                mreq = struct.pack("4s4s", socket.inet_aton(SSDP_ADDR), socket.inet_aton(ip))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            except OSError:
                mreq = struct.pack("4s4s", socket.inet_aton(SSDP_ADDR), socket.inet_aton("0.0.0.0"))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            sock.settimeout(1.5)
        except OSError as exc:
            self._last_error = f"SSDP bind failed: {exc}"
            sock.close()
            return

        try:
            while not self._stop_event.is_set():
                try:
                    data, addr = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                text = data.decode("utf-8", errors="ignore")
                if not text.upper().startswith("M-SEARCH"):
                    continue
                st_match = re.search(r"^ST:\s*(.+?)\s*$", text, re.IGNORECASE | re.MULTILINE)
                if not st_match:
                    continue
                st = st_match.group(1).strip()
                targets = self._service_targets()
                matched: list[tuple[str, str]] = []
                if st == "ssdp:all":
                    matched = targets
                else:
                    for nt, usn in targets:
                        if st.lower() == nt.lower():
                            matched.append((nt, usn))
                if not matched:
                    continue
                self._msearch_hits += 1
                location = f"{self.get_base_url()}/upnp/device.xml"
                date_hdr = email.utils.formatdate(timeval=None, localtime=False, usegmt=True)
                for nt, usn in matched:
                    resp = (
                        "HTTP/1.1 200 OK\r\n"
                        "CACHE-CONTROL: max-age=1800\r\n"
                        f"DATE: {date_hdr}\r\n"
                        "EXT:\r\n"
                        f"LOCATION: {location}\r\n"
                        "SERVER: HomeLANSuite/1.0 UPnP/1.0 DLNADOC/1.50\r\n"
                        f"ST: {nt}\r\n"
                        f"USN: {usn}\r\n"
                        "\r\n"
                    )
                    try:
                        sock.sendto(resp.encode("utf-8"), addr)
                    except OSError:
                        pass
        finally:
            sock.close()

    # -------------------- UPnP Device & Service XML --------------------

    def build_device_xml(self, host_header: str = "") -> str:
        base_url = self.get_base_url(host_header)
        return f'''<?xml version="1.0" encoding="utf-8"?>
<root xmlns="urn:schemas-upnp-org:device-1-0" xmlns:dlna="urn:schemas-dlna-org:device-1-0">
  <specVersion>
    <major>1</major>
    <minor>0</minor>
  </specVersion>
  <device>
    <deviceType>{UPNP_DEVICE_TYPE}</deviceType>
    <dlna:X_DLNADOC xmlns:dlna="urn:schemas-dlna-org:device-1-0">DMS-1.50</dlna:X_DLNADOC>
    <friendlyName>{xml_escape(self.friendly_name)}</friendlyName>
    <manufacturer>HomeLAN Suite</manufacturer>
    <manufacturerURL>{xml_escape(base_url)}</manufacturerURL>
    <modelDescription>Non-Invasive HomeLAN Music &amp; Media Server</modelDescription>
    <modelName>HomeLAN MediaServer</modelName>
    <modelNumber>1.0</modelNumber>
    <serialNumber>{xml_escape(str(state_manager.get("node_id", "homelan")))}</serialNumber>
    <UDN>{xml_escape(self.udn)}</UDN>
    <presentationURL>{xml_escape(base_url)}</presentationURL>
    <serviceList>
      <service>
        <serviceType>{UPNP_CDS_TYPE}</serviceType>
        <serviceId>urn:upnp-org:serviceId:ContentDirectory</serviceId>
        <SCPDURL>/upnp/cds_scpd.xml</SCPDURL>
        <controlURL>/upnp/cds_control</controlURL>
        <eventSubURL>/upnp/cds_event</eventSubURL>
      </service>
      <service>
        <serviceType>{UPNP_CMS_TYPE}</serviceType>
        <serviceId>urn:upnp-org:serviceId:ConnectionManager</serviceId>
        <SCPDURL>/upnp/cms_scpd.xml</SCPDURL>
        <controlURL>/upnp/cms_control</controlURL>
        <eventSubURL>/upnp/cms_event</eventSubURL>
      </service>
    </serviceList>
  </device>
</root>'''

    def build_cds_scpd_xml(self) -> str:
        return '''<?xml version="1.0" encoding="utf-8"?>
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
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_BrowseFlag</name><dataType>string</dataType><allowedValueList><allowedValue>BrowseMetadata</allowedValue><allowedValue>BrowseDirectChildren</allowedValue></allowedValueList></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_Filter</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_SortCriteria</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_Index</name><dataType>ui4</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_Count</name><dataType>ui4</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>A_ARG_TYPE_UpdateID</name><dataType>ui4</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>SearchCapabilities</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="no"><name>SortCapabilities</name><dataType>string</dataType></stateVariable>
    <stateVariable sendEvents="yes"><name>SystemUpdateID</name><dataType>ui4</dataType></stateVariable>
  </serviceStateTable>
</scpd>'''

    def build_cms_scpd_xml(self) -> str:
        return '''<?xml version="1.0" encoding="utf-8"?>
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
</scpd>'''

    # -------------------- ContentDirectory Browse & Search --------------------

    def _build_artist_albums(self, albums: list[dict[str, Any]], artist_name: str) -> list[dict[str, Any]]:
        """Group an artist's tracks into individual album folders (dedicated folders + movie albums from compilations)."""
        target_low = artist_name.strip().lower()
        grouped: dict[str, dict[str, Any]] = {}

        for alb in albums:
            for trk in alb.get("tracks", []):
                if (trk.get("artist") or "").strip().lower() != target_low:
                    continue
                alb_title = (trk.get("album") or alb.get("title") or "Unknown Album").strip()
                clean_title = _normalize_album_title(clean_album_query(alb_title) or alb_title) or alb["title"]
                norm_key = normalize_art_key(clean_title) or normalize_art_key(alb["title"])
                if norm_key not in grouped:
                    # Prefer dedicated album art or cached cover for this movie/album
                    art_cache = trk.get("art_cache_file", "")
                    art_rel = trk.get("art_rel_path", "")
                    if not art_cache:
                        cp = get_cached_art_path(clean_title) or get_cached_art_path(alb_title)
                        if cp:
                            art_cache = cp.name
                            art_rel = ""
                    if not art_cache and not art_rel and not alb.get("is_compilation"):
                        art_cache = alb.get("art_cache_file", "")
                        art_rel = alb.get("art_rel_path", "")
                    grouped[norm_key] = {
                        "key": norm_key,
                        "title": clean_title if alb.get("is_compilation") else alb["title"],
                        "artist": artist_name,
                        "art_cache_file": art_cache,
                        "art_rel_path": art_rel,
                        "tracks": [],
                    }
                elif not alb.get("is_compilation"):
                    # Prefer canonical folder album title & art over compilation tag spelling
                    grouped[norm_key]["title"] = alb["title"]
                    if alb.get("art_cache_file"):
                        grouped[norm_key]["art_cache_file"] = alb["art_cache_file"]
                        grouped[norm_key]["art_rel_path"] = ""
                grouped[norm_key]["tracks"].append(trk)

        result = list(grouped.values())
        result.sort(key=lambda g: g["title"].lower())
        return result

    def _get_music_library(self) -> tuple[str, dict[str, Any]]:
        root_id, rel_path = _find_primary_music_root()
        if not root_id:
            return "", {"albums": [], "categories": [], "artists": []}
        return root_id, scan_music_albums(root_id, rel_path=rel_path)

    def _track_to_xml(self, base_url: str, root_id: str, track: dict[str, Any], parent_id: str, idx: int) -> str:
        rel = track["rel_path"]
        tid = f"trk:{root_id}:{_b64_encode(rel)}"
        art_url = _build_art_url(
            base_url,
            root_id,
            rel_path=track.get("art_rel_path", ""),
            cache_file=track.get("art_cache_file", ""),
        )
        media_url = _build_media_url(base_url, root_id, rel)
        return _xml_audio_item(
            obj_id=tid,
            parent_id=parent_id,
            title=track.get("title") or track.get("name", "Track"),
            artist=track.get("artist", ""),
            album=track.get("album") or track.get("folder_album", ""),
            year=track.get("year", ""),
            size=int(track.get("size", 0) or 0),
            ext=track.get("ext", ".mp3"),
            media_url=media_url,
            art_url=art_url,
            track_no=idx,
        )

    def _album_to_container_xml(self, base_url: str, root_id: str, alb: dict[str, Any], parent_id: str) -> str:
        aid = f"alb:{_b64_encode(alb['id'])}"
        art_url = _build_art_url(
            base_url,
            root_id,
            rel_path=alb.get("art_rel_path", ""),
            cache_file=alb.get("art_cache_file", ""),
        )
        return _xml_container(
            obj_id=aid,
            parent_id=parent_id,
            title=alb["title"],
            child_count=alb.get("track_count", len(alb.get("tracks", []))),
            upnp_class="object.container.album.musicAlbum",
            artist=alb.get("artist", ""),
            art_url=art_url,
        )

    def _browse_folder_children(self, base_url: str, root_id: str, rel_path: str, parent_id: str) -> list[str]:
        try:
            root_path, target = safe_resolve(root_id, rel_path)
        except Exception:
            return []
        if not target.is_dir():
            return []

        subdirs: list[Path] = []
        audio_files: list[tuple[Path, int]] = []
        try:
            with os.scandir(target) as it:
                for entry in it:
                    low = entry.name.lower()
                    if low.startswith(".") or low in SEARCH_SKIP_DIRS:
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            subdirs.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False) and Path(entry.name).suffix.lower() in AUDIO_EXTS:
                            audio_files.append((Path(entry.path), entry.stat(follow_symlinks=False).st_size))
                    except OSError:
                        continue
        except (PermissionError, OSError):
            return []

        subdirs.sort(key=lambda p: p.name.lower())
        audio_files.sort(key=lambda pair: pair[0].name.lower())

        items: list[str] = []
        for sd in subdirs:
            sub_rel = str(sd.relative_to(root_path)).replace("\\", "/")
            cid = f"dir:{root_id}:{_b64_encode(sub_rel)}"
            art_url = _build_art_url(base_url, root_id, rel_path=sub_rel)
            items.append(
                _xml_container(
                    obj_id=cid,
                    parent_id=parent_id,
                    title=sd.name,
                    upnp_class="object.container.storageFolder",
                    art_url=art_url,
                )
            )
        for idx, (fp, fsize) in enumerate(audio_files, start=1):
            frel = str(fp.relative_to(root_path)).replace("\\", "/")
            tid = f"trk:{root_id}:{_b64_encode(frel)}"
            art_url = _build_art_url(base_url, root_id, rel_path=frel)
            media_url = _build_media_url(base_url, root_id, frel)
            items.append(
                _xml_audio_item(
                    obj_id=tid,
                    parent_id=parent_id,
                    title=fp.stem,
                    artist="",
                    album=target.name,
                    year="",
                    size=fsize,
                    ext=fp.suffix.lower(),
                    media_url=media_url,
                    art_url=art_url,
                    track_no=idx,
                )
            )
        return items

    def handle_browse(
        self,
        object_id: str,
        browse_flag: str,
        start_index: int,
        requested_count: int,
        host_header: str = "",
    ) -> dict[str, Any]:
        base_url = self.get_base_url(host_header)
        root_id, lib = self._get_music_library()
        albums = lib.get("albums", [])
        categories = lib.get("categories", [])
        artists = lib.get("artists", [])

        # BrowseMetadata for container/root
        if browse_flag == "BrowseMetadata":
            if object_id == "0":
                xml = _wrap_didl([_xml_container("0", "-1", self.friendly_name, child_count=6)])
            elif object_id == "music:playlists":
                pl_data = list_playlists_payload()
                pcount = len(pl_data["playlists"]) + (1 if pl_data["favorites_count"] > 0 else 0)
                xml = _wrap_didl([_xml_container("music:playlists", "0", "Playlists & Favorites", child_count=pcount)])
            elif object_id.startswith("pl:"):
                pid = object_id[3:]
                pl = get_playlist_by_id(pid)
                if pl:
                    art_url = _build_art_url(base_url, pl.get("art_root_id") or root_id, pl.get("art_rel_path", ""), pl.get("art_cache_file", ""))
                    xml = _wrap_didl([
                        _xml_container(
                            object_id,
                            "music:playlists",
                            f"♥ {pl['name']}" if pid == "favorites" else pl["name"],
                            child_count=pl.get("track_count", 0),
                            upnp_class="object.container.playlistContainer",
                            art_url=art_url,
                        )
                    ])
                else:
                    xml = _wrap_didl([])
            elif object_id == "music:albums":
                xml = _wrap_didl([_xml_container("music:albums", "0", "All Albums", child_count=len(albums))])
            elif object_id == "music:categories":
                xml = _wrap_didl([_xml_container("music:categories", "0", "Categories", child_count=len(categories))])
            elif object_id == "music:artists":
                xml = _wrap_didl([_xml_container("music:artists", "0", "Artists & Composers", child_count=len(artists))])
            elif object_id == "music:tracks":
                xml = _wrap_didl([_xml_container("music:tracks", "0", "All Tracks", child_count=lib.get("track_count", 0))])
            elif object_id == "music:folders":
                xml = _wrap_didl([_xml_container("music:folders", "0", "Folders (Drive D & Shares)")])
            elif object_id.startswith("alb:"):
                raw_id = _b64_decode(object_id[4:])
                alb = next((a for a in albums if a["id"] == raw_id), None)
                xml = _wrap_didl([self._album_to_container_xml(base_url, root_id, alb, "music:albums")]) if alb else _wrap_didl([])
            elif object_id.startswith("cat:"):
                cname = _b64_decode(object_id[4:])
                cnt = sum(1 for a in albums if a.get("category_label") == cname)
                xml = _wrap_didl([_xml_container(object_id, "music:categories", cname, child_count=cnt, upnp_class="object.container.genre.musicGenre")])
            elif object_id.startswith("artalb:"):
                parts = object_id.split(":", 2)
                aname = _b64_decode(parts[1])
                akey = _b64_decode(parts[2])
                art_albs = self._build_artist_albums(albums, aname)
                found = next((g for g in art_albs if g["key"] == akey), None)
                if found:
                    art_url = _build_art_url(base_url, root_id, found.get("art_rel_path", ""), found.get("art_cache_file", ""))
                    xml = _wrap_didl([
                        _xml_container(
                            object_id,
                            f"art:{parts[1]}",
                            found["title"],
                            child_count=len(found["tracks"]),
                            upnp_class="object.container.album.musicAlbum",
                            artist=aname,
                            art_url=art_url,
                        )
                    ])
                else:
                    xml = _wrap_didl([])
            elif object_id.startswith("art:"):
                aname = _b64_decode(object_id[4:])
                art_obj = next((a for a in artists if a["name"].lower() == aname.lower()), None)
                art_albs = self._build_artist_albums(albums, aname)
                art_url = _build_art_url(base_url, root_id, art_obj.get("art_rel_path", ""), art_obj.get("art_cache_file", "")) if art_obj else ""
                xml = _wrap_didl([
                    _xml_container(
                        object_id,
                        "music:artists",
                        aname,
                        child_count=len(art_albs),
                        upnp_class="object.container.person.musicArtist",
                        art_url=art_url,
                    )
                ])
            elif object_id.startswith("dir:"):
                _, r_id, tok = object_id.split(":", 2)
                rel = _b64_decode(tok) if tok else ""
                title = Path(rel).name if rel else r_id
                xml = _wrap_didl([_xml_container(object_id, "music:folders", title)])
            else:
                xml = _wrap_didl([_xml_container(object_id, "0", object_id)])
            return {
                "Result": xml,
                "NumberReturned": 1,
                "TotalMatches": 1,
                "UpdateID": self._system_update_id,
            }

        # BrowseDirectChildren
        children: list[str] = []

        if object_id == "0":
            pl_data = list_playlists_payload()
            pcount = len(pl_data["playlists"]) + (1 if pl_data["favorites_count"] > 0 else 0)
            children = [
                _xml_container("music:playlists", "0", "Playlists & Favorites", child_count=pcount, upnp_class="object.container.storageFolder"),
                _xml_container("music:categories", "0", "Categories", child_count=len(categories), upnp_class="object.container.storageFolder"),
                _xml_container("music:albums", "0", "All Albums", child_count=len(albums), upnp_class="object.container.storageFolder"),
                _xml_container("music:artists", "0", "Artists & Composers", child_count=len(artists), upnp_class="object.container.storageFolder"),
                _xml_container("music:tracks", "0", "All Tracks", child_count=lib.get("track_count", 0), upnp_class="object.container.storageFolder"),
                _xml_container("music:folders", "0", "Drive D & Music Folders", upnp_class="object.container.storageFolder"),
            ]
        elif object_id == "music:playlists":
            pl_data = list_playlists_payload()
            if pl_data["favorites_count"] > 0:
                fp = pl_data["favorites_playlist"]
                art_url = _build_art_url(base_url, fp.get("art_root_id") or root_id, fp.get("art_rel_path", ""), fp.get("art_cache_file", ""))
                children.append(
                    _xml_container(
                        "pl:favorites",
                        "music:playlists",
                        "Favorites",
                        child_count=fp["track_count"],
                        upnp_class="object.container.playlistContainer",
                        art_url=art_url,
                    )
                )
            for pl in pl_data["playlists"]:
                art_url = _build_art_url(base_url, pl.get("art_root_id") or root_id, pl.get("art_rel_path", ""), pl.get("art_cache_file", ""))
                children.append(
                    _xml_container(
                        f"pl:{pl['id']}",
                        "music:playlists",
                        pl["name"],
                        child_count=pl["track_count"],
                        upnp_class="object.container.playlistContainer",
                        art_url=art_url,
                    )
                )
        elif object_id.startswith("pl:"):
            pid = object_id[3:]
            pl = get_playlist_by_id(pid)
            if pl:
                for idx, trk in enumerate(pl.get("tracks", []), start=1):
                    t_root = trk.get("root_id") or root_id
                    children.append(self._track_to_xml(base_url, t_root, trk, object_id, idx))
        elif object_id == "music:categories":
            for c in categories:
                cid = f"cat:{_b64_encode(c['name'])}"
                first_alb = next((a for a in albums if a.get("category_label") == c["name"] and a.get("has_art")), None)
                art_url = ""
                if first_alb:
                    art_url = _build_art_url(base_url, root_id, first_alb.get("art_rel_path", ""), first_alb.get("art_cache_file", ""))
                children.append(
                    _xml_container(
                        cid,
                        "music:categories",
                        c["name"],
                        child_count=c["count"],
                        upnp_class="object.container.genre.musicGenre",
                        art_url=art_url,
                    )
                )
        elif object_id.startswith("cat:"):
            cname = _b64_decode(object_id[4:])
            for alb in albums:
                if alb.get("category_label") == cname:
                    children.append(self._album_to_container_xml(base_url, root_id, alb, object_id))
        elif object_id == "music:albums":
            for alb in albums:
                children.append(self._album_to_container_xml(base_url, root_id, alb, "music:albums"))
        elif object_id.startswith("alb:"):
            raw_id = _b64_decode(object_id[4:])
            alb = next((a for a in albums if a["id"] == raw_id), None)
            if alb:
                for idx, trk in enumerate(alb.get("tracks", []), start=1):
                    children.append(self._track_to_xml(base_url, root_id, trk, object_id, idx))
        elif object_id == "music:artists":
            for a in artists:
                aid = f"art:{_b64_encode(a['name'])}"
                art_url = _build_art_url(base_url, root_id, a.get("art_rel_path", ""), a.get("art_cache_file", ""))
                children.append(
                    _xml_container(
                        aid,
                        "music:artists",
                        a["name"],
                        child_count=a.get("album_count", a.get("track_count", 0)),
                        upnp_class="object.container.person.musicArtist",
                        art_url=art_url,
                    )
                )
        elif object_id.startswith("art:"):
            aname = _b64_decode(object_id[4:])
            a_tok = _b64_encode(aname)
            art_albs = self._build_artist_albums(albums, aname)
            for g in art_albs:
                cid = f"artalb:{a_tok}:{_b64_encode(g['key'])}"
                art_url = _build_art_url(base_url, root_id, g.get("art_rel_path", ""), g.get("art_cache_file", ""))
                children.append(
                    _xml_container(
                        cid,
                        object_id,
                        g["title"],
                        child_count=len(g["tracks"]),
                        upnp_class="object.container.album.musicAlbum",
                        artist=aname,
                        art_url=art_url,
                    )
                )
        elif object_id.startswith("artalb:"):
            parts = object_id.split(":", 2)
            aname = _b64_decode(parts[1])
            akey = _b64_decode(parts[2])
            art_albs = self._build_artist_albums(albums, aname)
            found = next((g for g in art_albs if g["key"] == akey), None)
            if found:
                for idx, trk in enumerate(found["tracks"], start=1):
                    children.append(self._track_to_xml(base_url, root_id, trk, object_id, idx))
        elif object_id == "music:tracks":
            idx = 1
            for alb in albums:
                for trk in alb.get("tracks", []):
                    children.append(self._track_to_xml(base_url, root_id, trk, "music:tracks", idx))
                    idx += 1
        elif object_id == "music:folders":
            roots = list_storage_roots()
            # Put pinned Music share & Drive D right at the top
            roots_sorted = sorted(
                roots,
                key=lambda r: (
                    0 if r.get("kind") == "pinned" else (1 if r.get("id") == "drive_D" else 2),
                    (r.get("name") or "").lower(),
                ),
            )
            for r in roots_sorted:
                if not r.get("mounted", True):
                    continue
                if r.get("kind") in ("pinned", "fixed", "removable"):
                    cid = f"dir:{r['id']}:"
                    children.append(_xml_container(cid, "music:folders", f"{r['name']} ({r['path']})"))
        elif object_id.startswith("dir:"):
            parts = object_id.split(":", 2)
            r_id = parts[1]
            rel = _b64_decode(parts[2]) if len(parts) > 2 and parts[2] else ""
            children = self._browse_folder_children(base_url, r_id, rel, object_id)

        total = len(children)
        start = max(0, start_index)
        if requested_count and requested_count > 0:
            sliced = children[start : start + requested_count]
        else:
            sliced = children[start:]

        return {
            "Result": _wrap_didl(sliced),
            "NumberReturned": len(sliced),
            "TotalMatches": total,
            "UpdateID": self._system_update_id,
        }

    def handle_search(
        self,
        search_criteria: str,
        start_index: int,
        requested_count: int,
        host_header: str = "",
    ) -> dict[str, Any]:
        base_url = self.get_base_url(host_header)
        root_id, lib = self._get_music_library()
        albums = lib.get("albums", [])

        # Extract quoted query value from UPnP SearchCriteria like: dc:title contains "roja"
        m = re.search(r'"([^"]+)"', search_criteria or "")
        q = (m.group(1) if m else "").strip().lower()
        want_album = "musicAlbum" in (search_criteria or "")

        matches: list[str] = []
        if want_album:
            for alb in albums:
                hay = f"{alb['title']} {alb.get('artist', '')} {alb.get('folder_name', '')}".lower()
                if not q or q in hay:
                    matches.append(self._album_to_container_xml(base_url, root_id, alb, "music:albums"))
        else:
            idx = 1
            for alb in albums:
                for trk in alb.get("tracks", []):
                    hay = f"{trk.get('title', '')} {trk.get('artist', '')} {trk.get('album', '')} {alb['title']}".lower()
                    if not q or q in hay:
                        matches.append(self._track_to_xml(base_url, root_id, trk, "music:tracks", idx))
                        idx += 1

        total = len(matches)
        start = max(0, start_index)
        sliced = matches[start : start + requested_count] if requested_count > 0 else matches[start:]
        return {
            "Result": _wrap_didl(sliced),
            "NumberReturned": len(sliced),
            "TotalMatches": total,
            "UpdateID": self._system_update_id,
        }

    # -------------------- SOAP Dispatchers --------------------

    def handle_cds_soap(self, soap_action: str, body: bytes, host_header: str = "") -> str:
        action = (soap_action or "").strip().strip('"').split("#")[-1]
        args: dict[str, str] = {}
        try:
            root = ET.fromstring(body)
            for elem in root.iter():
                tag = elem.tag.split("}", 1)[-1]
                if not action and tag in ("Browse", "Search", "GetSearchCapabilities", "GetSortCapabilities", "GetSystemUpdateID"):
                    action = tag
                if elem.text is not None:
                    args[tag] = elem.text
        except ET.ParseError:
            pass

        if action == "GetSearchCapabilities":
            return _soap_envelope(action, UPNP_CDS_TYPE, {"SearchCaps": "dc:title,upnp:artist,upnp:album,upnp:class"})
        if action == "GetSortCapabilities":
            return _soap_envelope(action, UPNP_CDS_TYPE, {"SortCaps": "dc:title,upnp:artist,upnp:album"})
        if action == "GetSystemUpdateID":
            return _soap_envelope(action, UPNP_CDS_TYPE, {"Id": self._system_update_id})
        if action == "Search":
            res = self.handle_search(
                search_criteria=args.get("SearchCriteria", ""),
                start_index=int(args.get("StartingIndex", "0") or "0"),
                requested_count=int(args.get("RequestedCount", "0") or "0"),
                host_header=host_header,
            )
            return _soap_envelope("Search", UPNP_CDS_TYPE, res)

        # Default: Browse
        res = self.handle_browse(
            object_id=args.get("ObjectID", "0") or "0",
            browse_flag=args.get("BrowseFlag", "BrowseDirectChildren") or "BrowseDirectChildren",
            start_index=int(args.get("StartingIndex", "0") or "0"),
            requested_count=int(args.get("RequestedCount", "0") or "0"),
            host_header=host_header,
        )
        return _soap_envelope("Browse", UPNP_CDS_TYPE, res)

    def handle_cms_soap(self, soap_action: str, body: bytes) -> str:
        action = (soap_action or "").strip().strip('"').split("#")[-1]
        if not action:
            try:
                root = ET.fromstring(body)
                for elem in root.iter():
                    tag = elem.tag.split("}", 1)[-1]
                    if tag in ("GetProtocolInfo", "GetCurrentConnectionIDs", "GetCurrentConnectionInfo"):
                        action = tag
                        break
            except ET.ParseError:
                action = "GetProtocolInfo"

        if action == "GetCurrentConnectionIDs":
            return _soap_envelope(action, UPNP_CMS_TYPE, {"ConnectionIDs": "0"})
        if action == "GetCurrentConnectionInfo":
            return _soap_envelope(
                action,
                UPNP_CMS_TYPE,
                {
                    "RcsID": "-1",
                    "AVTransportID": "-1",
                    "ProtocolInfo": "",
                    "PeerConnectionManager": "",
                    "PeerConnectionID": "-1",
                    "Direction": "Output",
                    "Status": "OK",
                },
            )
        return _soap_envelope(
            "GetProtocolInfo",
            UPNP_CMS_TYPE,
            {"Source": _PROTOCOL_INFO_SOURCE, "Sink": ""},
        )


upnp_server = HomeLANUPnPServer()
