"""
HomeLAN Suite — Boot Supervisor for HomeLAN & Custom Python Scripts.

Launched automatically at OS boot (even before desktop login) by:
  - Windows: scripts/install-autostart-windows.bat  (Scheduled Task `HomeLANSuite-Boot`)
  - Linux:   scripts/install-autostart-linux.sh     (systemd `homelan-suite.service`)

What it does on boot:
  1. Waits briefly for the LAN network interface to obtain an IPv4 address (crucial after WOL).
  2. Launches HomeLAN Suite (`python -m backend.run --no-open`) and keeps it alive.
  3. Launches any custom `.py` scripts placed in `scripts/autostart_py/` OR listed in
     `scripts/autostart_scripts.txt` (one script path + optional args per line).
  4. Captures stdout/stderr of every process into `data/logs/<name>.log`.
"""
from __future__ import annotations

import os
import shlex
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LOGS_DIR = BASE_DIR / "data" / "logs"
AUTOSTART_PY_DIR = BASE_DIR / "scripts" / "autostart_py"
AUTOSTART_LIST_FILE = BASE_DIR / "scripts" / "autostart_scripts.txt"

_STOP = False


def _ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _log(msg: str) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    line = f"[{_ts()}] {msg}\n"
    try:
        with open(LOGS_DIR / "boot-supervisor.log", "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    try:
        sys.stdout.write(line)
        sys.stdout.flush()
    except Exception:
        pass


def _wait_for_lan_ip(timeout_sec: int = 30) -> str:
    """Wait up to `timeout_sec` for a non-loopback IPv4 interface after cold WOL boot."""
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline and not _STOP:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                ip = s.getsockname()[0]
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            pass
        time.sleep(1.5)
    return "127.0.0.1"


def _discover_custom_py_tasks() -> list[tuple[str, list[str], Path]]:
    """
    Collect custom Python scripts to auto-start from:
      1. `scripts/autostart_py/*.py`
      2. `scripts/autostart_scripts.txt` (each non-comment line: `<path.py> [args...]`)
    """
    tasks: list[tuple[str, list[str], Path]] = []
    seen: set[str] = set()
    py_exe = sys.executable

    if AUTOSTART_PY_DIR.is_dir():
        for script in sorted(AUTOSTART_PY_DIR.glob("*.py")):
            if script.name.startswith("_"):
                continue
            key = str(script.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            tasks.append((script.stem, [py_exe, str(script.resolve())], script.parent))

    if AUTOSTART_LIST_FILE.is_file():
        for raw_line in AUTOSTART_LIST_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                parts = shlex.split(line, posix=(os.name != "nt"))
            except ValueError:
                parts = line.split()
            if not parts:
                continue
            raw_path = parts[0].strip('"').strip("'")
            p = Path(raw_path)
            if not p.is_absolute():
                p = (BASE_DIR / p).resolve()
            if not p.is_file():
                _log(f"Skipping missing autostart script: {p}")
                continue
            key = f"{str(p).lower()}::{' '.join(parts[1:])}"
            if key in seen:
                continue
            seen.add(key)
            tasks.append((p.stem, [py_exe, str(p), *parts[1:]], p.parent))

    return tasks


def _spawn_logged(name: str, cmd: list[str], cwd: Path) -> tuple[subprocess.Popen, object]:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in name)
    log_fp = open(LOGS_DIR / f"{safe_name}.log", "a", encoding="utf-8")
    log_fp.write(f"\n=== [{_ts()}] Starting: {' '.join(cmd)} ===\n")
    log_fp.flush()

    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["HOMELAN_NO_OPEN"] = "1"

    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=log_fp,
        stderr=subprocess.STDOUT,
        env=env,
        creationflags=creationflags,
    )
    _log(f"Started '{name}' (PID {proc.pid})")
    return proc, log_fp


def main() -> None:
    global _STOP

    def _handle_stop(signum, _frame):
        global _STOP
        _log(f"Received stop signal ({signum}); shutting down supervised scripts...")
        _STOP = True

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    lan_ip = _wait_for_lan_ip(timeout_sec=25)
    _log(f"Boot supervisor ready (detected LAN IP: {lan_ip})")

    # 1. Always supervise HomeLAN Suite backend (auto-restarts on unexpected crash)
    homelan_cmd = [sys.executable, "-m", "backend.run", "--no-open"]
    homelan_proc, homelan_fp = _spawn_logged("homelan-suite", homelan_cmd, BASE_DIR)

    # 2. Launch user custom .py scripts once at boot
    custom_procs: list[tuple[str, subprocess.Popen, object]] = []
    for name, cmd, cwd in _discover_custom_py_tasks():
        try:
            proc, fp = _spawn_logged(f"py_{name}", cmd, cwd)
            custom_procs.append((name, proc, fp))
        except Exception as exc:
            _log(f"Failed to start custom script '{name}': {exc}")

    try:
        while not _STOP:
            rc = homelan_proc.poll()
            if rc is not None:
                # Exit code 0 can happen if another instance is already running on the port
                if rc == 0:
                    _log("HomeLAN Suite exited cleanly (possibly already running). Checking again in 15s...")
                    time.sleep(15)
                else:
                    _log(f"HomeLAN Suite exited with code {rc}; restarting in 5s...")
                    time.sleep(5)
                if not _STOP:
                    try:
                        homelan_fp.close()
                    except Exception:
                        pass
                    homelan_proc, homelan_fp = _spawn_logged("homelan-suite", homelan_cmd, BASE_DIR)
            time.sleep(3)
    finally:
        for proc in [homelan_proc, *[p for _, p, _ in custom_procs]]:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
        time.sleep(1.5)
        for proc in [homelan_proc, *[p for _, p, _ in custom_procs]]:
            if proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass
        for fp in [homelan_fp, *[f for _, _, f in custom_procs]]:
            try:
                fp.close()
            except Exception:
                pass
        _log("Boot supervisor stopped.")


if __name__ == "__main__":
    main()
