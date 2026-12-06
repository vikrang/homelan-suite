from __future__ import annotations

import concurrent.futures
import platform
import re
import socket
import subprocess
from typing import Any

from .config import get_primary_network_info
from .power import scan_arp_neighbors

PROBE_PORTS = (
    (445, "smb"),
    (2121, "android_ftp"),
    (21, "ftp"),
    (8095, "homelan"),
    (8096, "jellyfin"),
    (22, "ssh"),
    (9100, "printer"),
    (631, "ipp_printer"),
)


def _check_tcp_port(ip: str, port: int, timeout: float = 0.16) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((ip, port)) == 0
    except OSError:
        return False


def _resolve_hostname_fast(ip: str, timeout: float = 0.8) -> str:
    """Resolve hostname with a strict timeout so missing reverse DNS never stalls the scan."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        fut = ex.submit(socket.gethostbyaddr, ip)
        try:
            host, _, _ = fut.result(timeout=timeout)
            return host.split(".")[0]
        except Exception:
            return ""


def list_smb_shares_for_host(ip: str) -> list[str]:
    """
    Enumerate public/visible SMB share names on a Windows or Linux/Samba LAN host.
    Uses `net view \\\\<ip>` on Windows or `smbclient -L //<ip> -N` on Linux.
    """
    sys_os = platform.system()
    shares: list[str] = []
    try:
        if sys_os == "Windows":
            proc = subprocess.run(
                ["net", "view", f"\\\\{ip}"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if proc.returncode == 0:
                in_table = False
                for line in proc.stdout.splitlines():
                    if line.strip().startswith("---"):
                        in_table = True
                        continue
                    if not in_table:
                        continue
                    if not line.strip() or line.lower().startswith("the command completed"):
                        break
                    m = re.match(r"^(\S+(?:\s\S+)*?)\s{2,}(Disk|Print|IPC)", line)
                    if m and m.group(2) == "Disk":
                        name = m.group(1).strip()
                        if not name.endswith("$"):
                            shares.append(name)
        else:
            proc = subprocess.run(
                ["smbclient", "-L", f"//{ip}", "-N", "-g"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    parts = line.split("|")
                    if len(parts) >= 2 and parts[0] == "Disk" and not parts[1].endswith("$"):
                        shares.append(parts[1])
    except Exception:
        pass
    return shares


def scan_home_network() -> dict[str, Any]:
    """
    Actively scan the local /24 home LAN subnet (~2-3 seconds using parallel sockets)
    plus ARP neighbors to discover ANY machine offering SMB shares, Android FTP,
    HomeLAN Suite, Jellyfin, or SSH — even if HomeLAN isn't installed on it.
    """
    net = get_primary_network_info()
    my_ip = net.get("ip", "127.0.0.1")
    parts = my_ip.split(".")
    if len(parts) != 4 or my_ip.startswith("127."):
        return {"subnet": "", "self_ip": my_ip, "count": 0, "hosts": []}

    prefix = ".".join(parts[:3])
    candidates = [f"{prefix}.{i}" for i in range(1, 255) if f"{prefix}.{i}" != my_ip]

    found_by_ip: dict[str, dict[str, Any]] = {}

    # 1. Parallel TCP probe across all (ip, port) pairs
    def _probe_one(ip: str, port: int, svc: str):
        if _check_tcp_port(ip, port, timeout=0.16):
            return ip, port, svc
        return None

    tasks = [(ip, port, svc) for ip in candidates for (port, svc) in PROBE_PORTS]
    with concurrent.futures.ThreadPoolExecutor(max_workers=128) as pool:
        for res in pool.map(lambda t: _probe_one(*t), tasks):
            if not res:
                continue
            ip, port, svc = res
            entry = found_by_ip.setdefault(ip, {"ip": ip, "services": [], "ports": []})
            if svc not in entry["services"]:
                entry["services"].append(svc)
                entry["ports"].append(port)

    # 2. Merge ARP table (now freshly populated!) for MAC addresses & other live LAN devices
    arp_map: dict[str, str] = {}
    for nb in scan_arp_neighbors():
        ip = nb.get("ip", "")
        mac = nb.get("mac", "")
        if ip and ip != my_ip:
            arp_map[ip] = mac
            if ip not in found_by_ip and ip.startswith(prefix + "."):
                found_by_ip[ip] = {"ip": ip, "services": [], "ports": []}

    # 3. Enrich with fast hostname lookup & SMB share enumeration in parallel
    def _enrich(ip: str, info: dict[str, Any]) -> dict[str, Any]:
        has_svc = bool(info["services"])
        hostname = _resolve_hostname_fast(ip, timeout=0.7) if has_svc else ""
        shares = list_smb_shares_for_host(ip) if "smb" in info["services"] else []
        return {
            "ip": ip,
            "hostname": hostname or ip,
            "mac": arp_map.get(ip, ""),
            "services": info["services"],
            "ports": info["ports"],
            "smb_shares": shares,
            "has_smb": "smb" in info["services"],
            "has_ftp": ("android_ftp" in info["services"]) or ("ftp" in info["services"]),
            "ftp_port": 2121 if "android_ftp" in info["services"] else (21 if "ftp" in info["services"] else 2121),
            "has_homelan": "homelan" in info["services"],
            "has_jellyfin": "jellyfin" in info["services"],
        }

    enriched: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        futs = [pool.submit(_enrich, ip, info) for ip, info in found_by_ip.items()]
        for fut in concurrent.futures.as_completed(futs):
            try:
                enriched.append(fut.result())
            except Exception:
                continue

    def _sort_key(h: dict[str, Any]):
        priority = 0 if (h["has_homelan"] or h["has_smb"] or h["has_ftp"]) else 1
        ip_tuple = tuple(int(x) for x in h["ip"].split("."))
        return (priority, ip_tuple)

    enriched.sort(key=_sort_key)
    return {
        "subnet": f"{prefix}.0/24",
        "self_ip": my_ip,
        "count": len(enriched),
        "hosts": enriched,
    }
