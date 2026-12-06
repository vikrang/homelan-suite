from __future__ import annotations

import platform
import re
import socket
import subprocess
import threading
import time
from typing import Any

from .config import get_all_broadcast_addresses

MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(?:[:-]?[0-9A-Fa-f]{2}){5}$")


def normalize_mac(mac: str) -> str:
    cleaned = mac.strip().upper().replace("-", ":")
    if not MAC_RE.match(cleaned):
        raise ValueError(f"Invalid MAC address: {mac}")
    hex_only = re.sub(r"[^0-9A-F]", "", cleaned)
    return ":".join(hex_only[i : i + 2] for i in range(0, 12, 2))


def send_wol(mac: str, ip_hint: str = "") -> dict[str, Any]:
    """
    Send IEEE 802.3 Wake-on-LAN Magic Packet across every active subnet broadcast
    address on UDP ports 9 and 7 so it reaches wired machines reliably on a flat LAN.
    """
    norm_mac = normalize_mac(mac)
    mac_bytes = bytes.fromhex(norm_mac.replace(":", ""))
    magic_packet = b"\xff" * 6 + mac_bytes * 16

    targets = set(get_all_broadcast_addresses())
    if ip_hint:
        # Also compute /24 broadcast from ip_hint as extra insurance
        parts = ip_hint.strip().split(".")
        if len(parts) == 4:
            targets.add(f"{parts[0]}.{parts[1]}.{parts[2]}.255")

    sent_to: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for addr in sorted(targets):
            for port in (9, 7):
                try:
                    sock.sendto(magic_packet, (addr, port))
                    sent_to.append(f"{addr}:{port}")
                except OSError:
                    continue

    return {
        "status": "sent",
        "mac": norm_mac,
        "broadcasts": sent_to,
        "message": f"Magic packet sent to {norm_mac} across {len(targets)} broadcast target(s).",
    }


def scan_arp_neighbors() -> list[dict[str, str]]:
    """
    Read the OS ARP neighbor table to quickly discover LAN devices (IP + MAC)
    so the user can register desktops/laptops for WOL with 1 click.
    """
    sys_os = platform.system()
    results: list[dict[str, str]] = []
    seen: set[str] = set()

    try:
        if sys_os == "Windows":
            proc = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=10)
            for line in proc.stdout.splitlines():
                m = re.search(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s+(\w+)", line)
                if not m:
                    continue
                ip, mac, kind = m.group(1), m.group(2).replace("-", ":").upper(), m.group(3).lower()
                if mac.startswith(("FF:FF", "01:00:5E", "33:33")) or ip.endswith(".255") or ip.startswith(("224.", "239.")):
                    continue
                if ip not in seen:
                    seen.add(ip)
                    results.append({"ip": ip, "mac": mac, "type": kind})
        else:
            # Linux: `ip neigh` or fallback to `arp -an`
            proc = subprocess.run(["ip", "neigh"], capture_output=True, text=True, timeout=10)
            out = proc.stdout
            if proc.returncode != 0 or not out.strip():
                proc = subprocess.run(["arp", "-an"], capture_output=True, text=True, timeout=10)
                out = proc.stdout
            for line in out.splitlines():
                ip_m = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
                mac_m = re.search(r"([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})", line)
                if ip_m and mac_m:
                    ip = ip_m.group(1)
                    mac = mac_m.group(1).upper()
                    if mac.startswith(("FF:FF", "01:00:5E", "33:33")) or ip.endswith(".255"):
                        continue
                    if ip not in seen:
                        seen.add(ip)
                        results.append({"ip": ip, "mac": mac, "type": "lan"})
    except Exception:
        pass

    return results


def _execute_power_action_delayed(action: str, delay_sec: float = 2.0) -> None:
    time.sleep(delay_sec)
    sys_os = platform.system()
    if sys_os == "Windows":
        if action == "sleep":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        elif action == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "1"])
        elif action == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "1"])
    else:
        if action == "sleep":
            subprocess.Popen(["systemctl", "suspend"])
        elif action == "shutdown":
            subprocess.Popen(["systemctl", "poweroff"])
        elif action == "restart":
            subprocess.Popen(["systemctl", "reboot"])


def schedule_local_power_action(action: str) -> dict[str, str]:
    if action not in ("sleep", "shutdown", "restart"):
        raise ValueError(f"Unsupported power action: {action}")
    t = threading.Thread(target=_execute_power_action_delayed, args=(action, 1.5), daemon=True)
    t.start()
    return {
        "status": "scheduled",
        "action": action,
        "message": f"Local machine will {action} in ~2 seconds.",
    }
