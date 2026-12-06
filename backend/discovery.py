from __future__ import annotations

import concurrent.futures
import json
import platform
import socket
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any

from .config import get_all_broadcast_addresses, state_manager

PEER_TTL_SECONDS = 20.0
ANNOUNCE_INTERVAL_SECONDS = 5.0
PROBE_INTERVAL_SECONDS = 7.0


def _tcp_open(ip: str, port: int, timeout: float = 0.6) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((ip, port)) == 0
    except OSError:
        return False


def _icmp_ping(ip: str) -> bool:
    flag = "-n" if platform.system() == "Windows" else "-c"
    w_flag = "-w" if platform.system() == "Windows" else "-W"
    w_val = "600" if platform.system() == "Windows" else "1"
    try:
        proc = subprocess.run(
            ["ping", flag, "1", w_flag, w_val, ip],
            capture_output=True,
            timeout=2.0,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _probe_homelan_http(ip: str, ports: list[int]) -> dict[str, Any] | None:
    seen: set[int] = set()
    for p in ports:
        if not p or p in seen:
            continue
        seen.add(p)
        try:
            with urllib.request.urlopen(f"http://{ip}:{p}/api/info", timeout=1.2) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                    node = data.get("node")
                    if isinstance(node, dict) and node.get("node_id"):
                        return {
                            "node_id": node["node_id"],
                            "name": node.get("node_name") or ip,
                            "ip": ip,
                            "mac": (node.get("mac") or "").upper(),
                            "port": int(node.get("port") or p),
                            "os": node.get("os") or "Unknown",
                        }
        except Exception:
            continue
    return None


class PeerDiscoveryService:
    """
    Hybrid LAN peer discovery:
    1. Zero-config UDP broadcast on port 8091 (auto-discovers new HomeLAN peers).
    2. Direct unicast HTTP + LAN reachability probes (SMB/SSH/Ping) so online PCs
       are ALWAYS detected accurately even if UDP broadcast is blocked by firewall/routers.
    """

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._live_peers: dict[str, dict[str, Any]] = {}
        self._lan_reach: dict[str, dict[str, Any]] = {}
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        if self._threads:
            return
        self._stop_event.clear()
        t_listen = threading.Thread(target=self._listen_loop, name="homelan-udp-listen", daemon=True)
        t_announce = threading.Thread(target=self._announce_loop, name="homelan-udp-announce", daemon=True)
        t_probe = threading.Thread(target=self._probe_known_loop, name="homelan-unicast-probe", daemon=True)
        t_listen.start()
        t_announce.start()
        t_probe.start()
        self._threads = [t_listen, t_announce, t_probe]

    def stop(self) -> None:
        self._stop_event.set()

    def _build_beacon(self) -> bytes:
        s = state_manager.public_settings()
        known_subset = [
            {
                "id": d.get("id"),
                "name": d.get("name"),
                "ip": d.get("ip"),
                "mac": d.get("mac"),
                "port": d.get("port", 8095),
                "os": d.get("os", "Unknown"),
                "is_homelan": d.get("is_homelan", False),
            }
            for d in state_manager.list_known_devices()[:12]
        ]
        payload = {
            "magic": "HOMELAN_V1",
            "node_id": s["node_id"],
            "name": s["node_name"],
            "ip": s["ip"],
            "mac": s["mac"],
            "port": s["port"],
            "os": s["os"],
            "known": known_subset,
        }
        return json.dumps(payload).encode("utf-8")

    def _announce_loop(self) -> None:
        port = int(state_manager.get("discovery_port", 8091))
        while not self._stop_event.is_set():
            try:
                data = self._build_beacon()
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    for bcast in get_all_broadcast_addresses():
                        try:
                            sock.sendto(data, (bcast, port))
                        except OSError:
                            continue
            except Exception:
                pass
            self._stop_event.wait(ANNOUNCE_INTERVAL_SECONDS)

    def _listen_loop(self) -> None:
        port = int(state_manager.get("discovery_port", 8091))
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("", port))
        except OSError:
            sock.close()
            return
        sock.settimeout(1.5)

        try:
            while not self._stop_event.is_set():
                try:
                    raw, (sender_ip, _) = sock.recvfrom(65535)
                except socket.timeout:
                    continue
                except OSError:
                    break

                try:
                    msg = json.loads(raw.decode("utf-8"))
                except Exception:
                    continue

                if msg.get("magic") != "HOMELAN_V1":
                    continue

                my_id = state_manager.get("node_id")
                peer_id = msg.get("node_id")
                if not peer_id or peer_id == my_id:
                    continue

                peer_ip = sender_ip or msg.get("ip", "")
                now_iso = datetime.now(timezone.utc).isoformat()
                record = {
                    "id": peer_id,
                    "name": msg.get("name") or peer_ip,
                    "ip": peer_ip,
                    "mac": (msg.get("mac") or "").upper(),
                    "port": int(msg.get("port") or 8095),
                    "os": msg.get("os", "Unknown"),
                    "is_homelan": True,
                    "last_seen": now_iso,
                }

                with self._lock:
                    self._live_peers[peer_id] = {**record, "_seen_ts": time.monotonic()}

                state_manager.upsert_known_device(record)

                for kdev in msg.get("known") or []:
                    if isinstance(kdev, dict) and kdev.get("mac"):
                        state_manager.upsert_known_device(kdev)
        finally:
            sock.close()

    def _probe_single_known(self, kd: dict[str, Any]) -> None:
        dev_id = kd.get("id", "")
        ip = (kd.get("ip") or "").strip()
        if not dev_id or not ip:
            return

        saved_port = int(kd.get("port") or 8095)
        now_ts = time.monotonic()
        now_iso = datetime.now(timezone.utc).isoformat()

        # 1. Try direct HTTP unicast to HomeLAN API (works even when UDP broadcast is blocked)
        hl = _probe_homelan_http(ip, [saved_port, 8095, 8090])
        if hl:
            rec = {
                "id": dev_id,
                "name": kd.get("name") or hl["name"],
                "ip": ip,
                "mac": hl["mac"] or kd.get("mac", ""),
                "port": hl["port"],
                "os": hl["os"],
                "is_homelan": True,
                "last_seen": now_iso,
            }
            with self._lock:
                self._live_peers[dev_id] = {**rec, "_seen_ts": now_ts}
                self._lan_reach[dev_id] = {"online": True, "has_smb": _tcp_open(ip, 445, 0.4), "homelan_live": True, "_ts": now_ts}
            state_manager.upsert_known_device(rec)
            return

        # 2. Fallback: check LAN reachability (SMB 445 / SSH 22 / ICMP ping) so online PCs without HomeLAN running show accurately
        has_smb = _tcp_open(ip, 445, 0.5)
        has_ssh = _tcp_open(ip, 22, 0.4) if not has_smb else False
        reachable = has_smb or has_ssh or _icmp_ping(ip)

        with self._lock:
            self._lan_reach[dev_id] = {
                "online": reachable,
                "has_smb": has_smb,
                "homelan_live": False,
                "_ts": now_ts,
            }
            if reachable:
                state_manager.upsert_known_device({"id": dev_id, "ip": ip, "last_seen": now_iso})

    def _probe_known_loop(self) -> None:
        # Short initial delay so startup is instant
        self._stop_event.wait(0.8)
        while not self._stop_event.is_set():
            known = state_manager.list_known_devices()
            if known:
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    futs = [pool.submit(self._probe_single_known, kd) for kd in known]
                    for fut in concurrent.futures.as_completed(futs):
                        try:
                            fut.result()
                        except Exception:
                            continue
            self._stop_event.wait(PROBE_INTERVAL_SECONDS)

    def get_all_devices(self) -> list[dict[str, Any]]:
        """Return self + all known devices with live online/offline & HomeLAN/SMB status."""
        now_ts = time.monotonic()
        me = state_manager.public_settings()
        self_entry = {
            "id": "local",
            "node_id": me["node_id"],
            "name": me["node_name"],
            "ip": me["ip"],
            "mac": me["mac"],
            "port": me["port"],
            "os": me["os"],
            "is_self": True,
            "is_homelan": True,
            "homelan_online": True,
            "has_smb": True,
            "online": True,
            "last_seen": datetime.now(timezone.utc).isoformat(),
            "base_url": f"http://{me['ip']}:{me['port']}",
        }

        with self._lock:
            live_snapshot = {
                pid: info
                for pid, info in self._live_peers.items()
                if (now_ts - info.get("_seen_ts", 0)) <= PEER_TTL_SECONDS
            }
            reach_snapshot = {
                pid: info
                for pid, info in self._lan_reach.items()
                if (now_ts - info.get("_ts", 0)) <= (PEER_TTL_SECONDS + 10)
            }

        devices = [self_entry]
        for kd in state_manager.list_known_devices():
            dev_id = kd["id"]
            homelan_live = dev_id in live_snapshot
            reach = reach_snapshot.get(dev_id, {})
            is_online = homelan_live or bool(reach.get("online", False))
            live = live_snapshot.get(dev_id, {})
            ip = live.get("ip") or kd.get("ip", "")
            port = int(live.get("port") or kd.get("port") or 8095)
            devices.append({
                "id": dev_id,
                "node_id": dev_id,
                "name": live.get("name") or kd.get("name") or ip,
                "ip": ip,
                "mac": live.get("mac") or kd.get("mac", ""),
                "port": port,
                "os": live.get("os") or kd.get("os", "Unknown"),
                "is_self": False,
                "is_homelan": homelan_live,
                "homelan_online": homelan_live,
                "has_smb": bool(reach.get("has_smb", False)),
                "online": is_online,
                "last_seen": live.get("last_seen") or kd.get("last_seen", ""),
                "notes": kd.get("notes", ""),
                "base_url": f"http://{ip}:{port}" if ip else "",
            })

        return devices

    def get_peer_base_url(self, node_id: str) -> str:
        if node_id in ("", "local", state_manager.get("node_id")):
            return ""
        for d in self.get_all_devices():
            if d["id"] == node_id or d.get("node_id") == node_id:
                if not d.get("ip"):
                    raise ValueError(f"Peer {node_id} has no known IP address")
                return f"http://{d['ip']}:{d['port']}"
        raise KeyError(f"Unknown peer node: {node_id}")


discovery_service = PeerDiscoveryService()
