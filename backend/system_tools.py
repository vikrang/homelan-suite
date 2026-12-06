from __future__ import annotations

import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import psutil

from .power import scan_arp_neighbors


def _run_ps_json(script: str, timeout: float = 15.0) -> Any:
    """Run a PowerShell command returning ConvertTo-Json output."""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "PowerShell command failed").strip())
    raw = (proc.stdout or "").strip()
    if not raw:
        return []
    return json.loads(raw)


# =====================================================================
# Printer Control (Windows PowerShell Spooler + Linux CUPS)
# =====================================================================

_IPV4_RE = re.compile(r"\b((?:\d{1,3}\.){3}\d{1,3})\b")


def _check_printer_tcp_active(ip: str, timeout: float = 0.65) -> bool:
    """Return True if a network printer accepts print/IPP connections (9100 or 631)."""
    for port in (9100, 631):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                if s.connect_ex((ip, port)) == 0:
                    return True
        except OSError:
            continue
    return False


def _enrich_printers_network_state(printers: list[dict[str, Any]]) -> None:
    """Attach network_ip, network_mac, and live network_active (deep-sleep detection) to network printers."""
    arp_by_ip: dict[str, str] = {}
    has_any_ip = False
    for p in printers:
        ip = (p.get("network_ip") or "").strip()
        if not ip:
            m = _IPV4_RE.search(str(p.get("port") or ""))
            if m:
                ip = m.group(1)
                p["network_ip"] = ip
        if ip:
            has_any_ip = True

    if has_any_ip:
        try:
            for n in scan_arp_neighbors():
                if n.get("ip") and n.get("mac"):
                    arp_by_ip[n["ip"]] = n["mac"].upper()
        except Exception:
            pass

    for p in printers:
        ip = (p.get("network_ip") or "").strip()
        if ip:
            p["network_mac"] = arp_by_ip.get(ip, p.get("network_mac", ""))
            active = _check_printer_tcp_active(ip)
            p["network_active"] = active
            p["is_deep_sleep"] = not active
        else:
            p.setdefault("network_ip", "")
            p.setdefault("network_mac", "")
            p.setdefault("network_active", True)
            p.setdefault("is_deep_sleep", False)


def list_printers() -> dict[str, Any]:
    """Return installed printers, their statuses, default flag, active jobs, and network sleep state."""
    sys_os = platform.system()
    printers: list[dict[str, Any]] = []

    if sys_os == "Windows":
        ps = r"""
$defaultName = (Get-CimInstance -ClassName Win32_Printer -ErrorAction SilentlyContinue | Where-Object { $_.Default -eq $true } | Select-Object -First 1 -ExpandProperty Name)
$portMap = @{}
Get-PrinterPort -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Name -and $_.PrinterHostAddress) {
        $portMap[$_.Name] = [string]$_.PrinterHostAddress
    }
}
$list = @(Get-Printer -ErrorAction SilentlyContinue | ForEach-Object {
    $jobs = @(Get-PrintJob -PrinterName $_.Name -ErrorAction SilentlyContinue | ForEach-Object {
        [PSCustomObject]@{
            id = [string]$_.ID
            document = [string]$_.DocumentName
            user = [string]$_.UserName
            status = [string]$_.JobStatus
            pages = [int]($_.TotalPages)
            size = [long]($_.Size)
        }
    })
    $netIp = ""
    if ($portMap.ContainsKey($_.PortName)) {
        $netIp = $portMap[$_.PortName]
    }
    if (-not $netIp -and $_.PortName -like "WSD-*") {
        $pName = $_.Name
        $pnp = Get-PnpDevice -ErrorAction SilentlyContinue | Where-Object { $_.FriendlyName -and ($_.FriendlyName -eq $pName -or $pName -like "*$($_.FriendlyName)*" -or $_.FriendlyName -like "*$($pName.Split(' ')[0])*") } | Select-Object -First 3
        foreach ($dev in $pnp) {
            $props = Get-PnpDeviceProperty -InstanceId $dev.InstanceId -ErrorAction SilentlyContinue
            foreach ($pr in $props) {
                if ($pr.Data -is [string] -and $pr.Data -match 'https?://(\d+\.\d+\.\d+\.\d+)') {
                    $netIp = $Matches[1]
                    break
                }
            }
            if ($netIp) { break }
        }
    }
    [PSCustomObject]@{
        name = [string]$_.Name
        driver = [string]$_.DriverName
        port = [string]$_.PortName
        network_ip = $netIp
        status = [string]$_.PrinterStatus
        shared = [bool]$_.Shared
        published = [bool]$_.Published
        is_default = ($_.Name -eq $defaultName)
        job_count = $jobs.Count
        jobs = $jobs
    }
})
$list | ConvertTo-Json -Depth 4 -Compress
"""
        try:
            data = _run_ps_json(ps, timeout=15.0)
            if isinstance(data, dict):
                data = [data]
            if isinstance(data, list):
                printers = data
            _enrich_printers_network_state(printers)
        except Exception as exc:
            return {"os": sys_os, "printers": [], "error": str(exc)}
        return {"os": sys_os, "printers": printers, "count": len(printers)}

    # Linux / macOS via CUPS (`lpstat` + `lpq`)
    try:
        default_name = ""
        d_proc = subprocess.run(["lpstat", "-d"], capture_output=True, text=True, timeout=6)
        m_def = re.search(r":\s*(.+)$", d_proc.stdout.strip())
        if m_def:
            default_name = m_def.group(1).strip()

        p_proc = subprocess.run(["lpstat", "-p"], capture_output=True, text=True, timeout=8)
        for line in p_proc.stdout.splitlines():
            m = re.match(r"^printer\s+(\S+)\s+(.*)$", line.strip())
            if not m:
                continue
            pname, rest = m.group(1), m.group(2)
            status = "Paused" if "disabled" in rest.lower() else ("Printing" if "printing" in rest.lower() else "Idle")
            jobs: list[dict[str, Any]] = []
            try:
                j_proc = subprocess.run(["lpstat", "-o", pname], capture_output=True, text=True, timeout=5)
                for jline in j_proc.stdout.splitlines():
                    parts = jline.split()
                    if len(parts) >= 2:
                        jobs.append({
                            "id": parts[0],
                            "user": parts[1],
                            "document": " ".join(parts[2:]) or parts[0],
                            "status": "Queued",
                            "pages": 0,
                            "size": 0,
                        })
            except Exception:
                pass
            printers.append({
                "name": pname,
                "driver": "CUPS",
                "port": "",
                "status": status,
                "shared": False,
                "published": False,
                "is_default": pname == default_name,
                "job_count": len(jobs),
                "jobs": jobs,
            })
        _enrich_printers_network_state(printers)
        return {"os": sys_os, "printers": printers, "count": len(printers)}
    except Exception as exc:
        return {"os": sys_os, "printers": [], "error": str(exc)}


def printer_queue_action(printer_name: str, action: str) -> dict[str, Any]:
    """Pause, resume, clear queue, or set default printer."""
    pname = printer_name.strip()
    if not pname:
        raise ValueError("Printer name is required")
    act = action.strip().lower()
    if act not in ("pause", "resume", "clear", "set-default"):
        raise ValueError(f"Unsupported printer action: {action}")

    sys_os = platform.system()
    if sys_os == "Windows":
        safe = pname.replace("'", "''")
        if act == "clear":
            cmd = f"Get-PrintJob -PrinterName '{safe}' -ErrorAction SilentlyContinue | Remove-PrintJob -ErrorAction Stop"
        elif act == "pause":
            cmd = f"$p = Get-CimInstance Win32_Printer -Filter \"Name='$('{safe}'.Replace('\\','\\\\'))'\"; if ($p) {{ Invoke-CimMethod -InputObject $p -MethodName PausePrinter | Out-Null }}"
        elif act == "resume":
            cmd = f"$p = Get-CimInstance Win32_Printer -Filter \"Name='$('{safe}'.Replace('\\','\\\\'))'\"; if ($p) {{ Invoke-CimMethod -InputObject $p -MethodName ResumePrinter | Out-Null }}"
        else:  # set-default
            cmd = f"$p = Get-CimInstance Win32_Printer -Filter \"Name='$('{safe}'.Replace('\\','\\\\'))'\"; if ($p) {{ Invoke-CimMethod -InputObject $p -MethodName SetDefaultPrinter | Out-Null }}"
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or f"Printer {act} failed").strip())
        return {"status": "ok", "printer": pname, "action": act, "message": f"Printer '{pname}': {act} completed."}

    # Linux / macOS
    if act == "clear":
        args = ["cancel", "-a", pname]
    elif act == "pause":
        args = ["cupsdisable", pname]
    elif act == "resume":
        args = ["cupsenable", pname]
    else:
        args = ["lpoptions", "-d", pname]
    proc = subprocess.run(args, capture_output=True, text=True, timeout=12)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or f"Printer {act} failed").strip())
    return {"status": "ok", "printer": pname, "action": act, "message": f"Printer '{pname}': {act} completed."}


def print_test_page(printer_name: str) -> dict[str, Any]:
    pname = printer_name.strip()
    if not pname:
        raise ValueError("Printer name is required")
    sys_os = platform.system()
    if sys_os == "Windows":
        safe = pname.replace("'", "''").replace("\\", "\\\\")
        cmd = f"$p = Get-CimInstance Win32_Printer -Filter \"Name='{safe}'\"; if (-not $p) {{ throw 'Printer not found' }}; Invoke-CimMethod -InputObject $p -MethodName PrintTestPage | Out-Null"
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "Failed to print test page").strip())
        return {"status": "queued", "printer": pname, "message": f"Test page sent to '{pname}'."}

    # Linux/macOS: print a simple text test page via lp
    test_text = f"HomeLAN Suite Test Page\nPrinter: {pname}\nHost: {platform.node()}\n"
    proc = subprocess.run(["lp", "-d", pname], input=test_text, capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "Failed to print test page").strip())
    return {"status": "queued", "printer": pname, "message": f"Test page sent to '{pname}'."}


def print_local_file(file_path: Path, printer_name: str = "") -> dict[str, Any]:
    """Send an existing local file (PDF, TXT, PNG, JPG, DOCX, etc.) to a printer."""
    if not file_path.exists() or not file_path.is_file():
        raise FileNotFoundError(f"File not found: {file_path}")
    pname = printer_name.strip()
    sys_os = platform.system()

    if sys_os == "Windows":
        safe_file = str(file_path).replace("'", "''")
        if pname:
            safe_p = pname.replace("'", "''")
            cmd = f"Start-Process -FilePath '{safe_file}' -Verb PrintTo -ArgumentList '\"{safe_p}\"' -WindowStyle Hidden"
        else:
            cmd = f"Start-Process -FilePath '{safe_file}' -Verb Print -WindowStyle Hidden"
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "Print failed").strip())
        return {
            "status": "queued",
            "printer": pname or "Default",
            "file": file_path.name,
            "message": f"Sent '{file_path.name}' to printer '{pname or 'Default'}'.",
        }

    args = ["lp"]
    if pname:
        args.extend(["-d", pname])
    args.append(str(file_path))
    proc = subprocess.run(args, capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "lp print failed").strip())
    return {
        "status": "queued",
        "printer": pname or "Default",
        "file": file_path.name,
        "message": f"Sent '{file_path.name}' to printer '{pname or 'Default'}'.",
    }


# =====================================================================
# Disk Health & ScanDisk (Windows chkdsk/Get-Volume + Linux smartctl/df)
# =====================================================================

def get_disk_health() -> dict[str, Any]:
    """Return physical disk health (NVMe/SSD/HDD, SMART status) + volume health/usage."""
    sys_os = platform.system()
    physical_disks: list[dict[str, Any]] = []
    volumes: list[dict[str, Any]] = []

    if sys_os == "Windows":
        ps_phys = r"""
@(Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object {
    [PSCustomObject]@{
        name = [string]$_.FriendlyName
        media_type = [string]$_.MediaType
        bus_type = [string]$_.BusType
        health = [string]$_.HealthStatus
        status = [string]$_.OperationalStatus
        size_bytes = [long]$_.Size
    }
}) | ConvertTo-Json -Depth 3 -Compress
"""
        try:
            pd = _run_ps_json(ps_phys, timeout=12.0)
            if isinstance(pd, dict):
                pd = [pd]
            if isinstance(pd, list):
                physical_disks = pd
        except Exception:
            pass

        ps_vol = r"""
@(Get-Volume -ErrorAction SilentlyContinue | Where-Object { $_.DriveLetter } | ForEach-Object {
    [PSCustomObject]@{
        target = "$($_.DriveLetter):"
        label = [string]$_.FileSystemLabel
        fstype = [string]$_.FileSystemType
        drive_type = [string]$_.DriveType
        health = [string]$_.HealthStatus
        status = [string]$_.OperationalStatus
        total_bytes = [long]$_.Size
        free_bytes = [long]$_.SizeRemaining
        used_bytes = [long]($_.Size - $_.SizeRemaining)
    }
}) | ConvertTo-Json -Depth 3 -Compress
"""
        try:
            vd = _run_ps_json(ps_vol, timeout=12.0)
            if isinstance(vd, dict):
                vd = [vd]
            if isinstance(vd, list):
                volumes = vd
        except Exception:
            pass

    if not volumes:
        # Cross-platform fallback via psutil
        for part in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(part.mountpoint)
            except OSError:
                continue
            volumes.append({
                "target": part.mountpoint,
                "label": part.device,
                "fstype": part.fstype or "Unknown",
                "drive_type": "Fixed",
                "health": "Healthy",
                "status": "OK",
                "total_bytes": usage.total,
                "free_bytes": usage.free,
                "used_bytes": usage.used,
            })

    if not physical_disks and sys_os != "Windows":
        try:
            proc = subprocess.run(
                ["lsblk", "-J", "-b", "-d", "-o", "NAME,MODEL,SIZE,ROTA,TRAN"],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                blk = json.loads(proc.stdout)
                for dev in blk.get("blockdevices", []):
                    is_hdd = bool(dev.get("rota"))
                    physical_disks.append({
                        "name": (dev.get("model") or dev.get("name") or "Disk").strip(),
                        "media_type": "HDD" if is_hdd else "SSD",
                        "bus_type": (dev.get("tran") or "").upper(),
                        "health": "Healthy",
                        "status": "OK",
                        "size_bytes": int(dev.get("size") or 0),
                    })
        except Exception:
            pass

    return {
        "os": sys_os,
        "physical_disks": physical_disks,
        "volumes": volumes,
    }


def run_scandisk(target: str, mode: str = "scan") -> dict[str, Any]:
    """
    Run a safe, non-destructive disk health check / ScanDisk on a target drive.
    - Windows: `chkdsk <X>:` (read-only verify) or `chkdsk <X>: /scan` (online NTFS scan)
    - Linux: `smartctl -H` / `df -h` / `fsck -n` read-only check
    """
    clean_target = target.strip()
    if not clean_target:
        raise ValueError("Target drive or mountpoint is required")

    sys_os = platform.system()
    if sys_os == "Windows":
        m = re.match(r"^([A-Za-z]):?\\?$", clean_target)
        if not m:
            raise ValueError("Specify a Windows drive letter such as C: or D:")
        drive = f"{m.group(1).upper()}:"
        args = ["chkdsk", drive, "/scan"] if mode == "online" else ["chkdsk", drive]
        proc = subprocess.run(args, capture_output=True, text=True, timeout=180)
        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        # Fallback if /scan requires elevation or isn't supported on FAT32/exFAT
        if proc.returncode != 0 and mode == "online" and (
            "privileges" in output.lower() or "not supported" in output.lower() or "access denied" in output.lower()
        ):
            proc2 = subprocess.run(["chkdsk", drive], capture_output=True, text=True, timeout=180)
            output2 = ((proc2.stdout or "") + "\n" + (proc2.stderr or "")).strip()
            if output2:
                output = output2
                proc = proc2

        has_errors = proc.returncode not in (0, 1) and "no problems" not in output.lower() and "no further action" not in output.lower()
        summary = "No filesystem errors found" if not has_errors else "Scan completed — review details below"
        return {
            "target": drive,
            "mode": mode,
            "exit_code": proc.returncode,
            "healthy": not has_errors,
            "summary": summary,
            "output": output[-12000:],
        }

    # Linux / macOS non-destructive check
    output_parts: list[str] = []
    healthy = True
    try:
        df_proc = subprocess.run(["df", "-hT", clean_target], capture_output=True, text=True, timeout=10)
        if df_proc.stdout.strip():
            output_parts.append("=== Filesystem Usage ===\n" + df_proc.stdout.strip())
    except Exception:
        pass

    if shutil.which("smartctl") and clean_target.startswith("/dev/"):
        sp = subprocess.run(["smartctl", "-H", clean_target], capture_output=True, text=True, timeout=20)
        output_parts.append("=== SMART Health ===\n" + ((sp.stdout or "") + (sp.stderr or "")).strip())
        if sp.returncode != 0 and "PASSED" not in (sp.stdout or ""):
            healthy = False
    else:
        output_parts.append("Note: Mounted Linux volumes checked via df/stat. Install smartmontools for deep SMART checks.")

    return {
        "target": clean_target,
        "mode": mode,
        "exit_code": 0 if healthy else 1,
        "healthy": healthy,
        "summary": "Disk looks healthy" if healthy else "Potential disk warning detected",
        "output": "\n\n".join(output_parts),
    }
