from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from .config import BASE_DIR, state_manager

BUNDLE_SKIP_DIRS = {
    ".venv", "venv", "data", "__pycache__", ".git", ".pytest_cache", "node_modules",
    "android-app", ".gradle", ".kotlin", "build", "dist",
}
BUNDLE_SKIP_EXTS = {".pyc", ".pyo", ".log"}


def find_built_android_apk() -> dict[str, Any] | None:
    """Locate the latest compiled Android APK under android-app/ (preferring release over debug)."""
    apk_root = BASE_DIR / "android-app"
    if not apk_root.exists():
        return None
    candidates: list[Path] = []
    for sub in (
        apk_root / "app" / "build" / "outputs" / "apk" / "release",
        apk_root / "app" / "build" / "outputs" / "apk" / "debug",
        apk_root,
    ):
        if sub.exists():
            candidates.extend(sorted(sub.glob("*.apk"), key=lambda p: p.stat().st_mtime, reverse=True))
            if candidates:
                break
    if not candidates:
        return None
    best = candidates[0]
    st = best.stat()
    return {
        "available": True,
        "filename": best.name,
        "path": str(best),
        "size": st.st_size,
    }


def create_suite_bundle_zip() -> Path:
    """
    Package the entire portable HomeLAN Suite (backend, frontend, launchers, scripts, docs)
    into a clean ZIP ready to unzip and run on any other Windows or Linux PC on the LAN.
    """
    tmp = tempfile.NamedTemporaryFile(prefix="homelan_suite_", suffix=".zip", delete=False)
    tmp.close()
    zip_path = Path(tmp.name)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(BASE_DIR):
            dirs[:] = [d for d in dirs if d not in BUNDLE_SKIP_DIRS and not d.startswith(".venv")]
            root_p = Path(root)
            for fname in files:
                if Path(fname).suffix.lower() in BUNDLE_SKIP_EXTS:
                    continue
                fp = root_p / fname
                rel = fp.relative_to(BASE_DIR)
                arcname = str(Path("homelan-suite") / rel).replace("\\", "/")
                zf.write(fp, arcname=arcname)
    return zip_path


def _win_startup_vbs_path() -> Path:
    appdata = os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "HomeLANSuite.vbs"


def _linux_user_service_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / "homelan.service"


def get_autostart_status() -> dict[str, Any]:
    sys_os = platform.system()
    if sys_os == "Windows":
        vbs = _win_startup_vbs_path()
        task_installed = False
        try:
            proc = subprocess.run(["schtasks", "/Query", "/TN", "HomeLANSuite"], capture_output=True, text=True, timeout=5)
            task_installed = proc.returncode == 0
        except Exception:
            pass
        return {
            "os": "Windows",
            "installed": vbs.exists() or task_installed,
            "user_startup_installed": vbs.exists(),
            "system_task_installed": task_installed,
            "path": str(vbs),
            "project_root": str(BASE_DIR),
        }

    svc = _linux_user_service_path()
    sys_svc = Path("/etc/systemd/system/homelan.service")
    return {
        "os": sys_os,
        "installed": svc.exists() or sys_svc.exists(),
        "user_service_installed": svc.exists(),
        "system_service_installed": sys_svc.exists(),
        "path": str(svc),
        "project_root": str(BASE_DIR),
    }


def install_autostart() -> dict[str, Any]:
    """
    Install non-invasive auto-start on login for this machine (works without Admin/root!).
    - Windows: Silent VBScript launcher in Startup folder.
    - Linux: systemd --user unit enabled and started.
    """
    sys_os = platform.system()
    port = int(state_manager.get("port", 8095) or 8095)

    if sys_os == "Windows":
        vbs = _win_startup_vbs_path()
        vbs.parent.mkdir(parents=True, exist_ok=True)
        pyw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
        py_exe = pyw if pyw.exists() else Path(sys.executable)
        cmd = f'"{py_exe}" -m backend.run --no-open'
        content = (
            'Set WshShell = CreateObject("WScript.Shell")\n'
            f'WshShell.CurrentDirectory = "{BASE_DIR}"\n'
            f'WshShell.Run "{cmd.replace(chr(34), chr(34) * 2)}", 0, False\n'
        )
        vbs.write_text(content, encoding="utf-8")
        return {
            "status": "installed",
            "os": "Windows",
            "path": str(vbs),
            "message": f"Installed Windows auto-start launcher at {vbs}. HomeLAN Suite will now start silently every time you sign in.",
        }

    # Linux user systemd service
    svc = _linux_user_service_path()
    svc.parent.mkdir(parents=True, exist_ok=True)
    py_exe = BASE_DIR / ".venv" / "bin" / "python"
    if not py_exe.exists():
        py_exe = Path(sys.executable)

    unit = (
        "[Unit]\n"
        "Description=HomeLAN Suite (User Auto-Start)\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={BASE_DIR}\n"
        f"Environment=HOMELAN_PORT={port}\n"
        f"ExecStart={py_exe} -m backend.run --no-open\n"
        "Restart=on-failure\n"
        "RestartSec=3\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )
    svc.write_text(unit, encoding="utf-8")
    enabled_note = ""
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=10)
        p = subprocess.run(["systemctl", "--user", "enable", "homelan.service"], capture_output=True, text=True, timeout=10)
        if p.returncode == 0:
            enabled_note = " and enabled via systemctl --user"
    return {
        "status": "installed",
        "os": sys_os,
        "path": str(svc),
        "message": f"Installed Linux user service at {svc}{enabled_note}.",
    }


def remove_autostart() -> dict[str, Any]:
    sys_os = platform.system()
    removed = False
    if sys_os == "Windows":
        vbs = _win_startup_vbs_path()
        if vbs.exists():
            vbs.unlink(missing_ok=True)
            removed = True
        return {
            "status": "removed" if removed else "not_found",
            "message": "Removed Windows auto-start launcher." if removed else "No user Startup launcher was installed.",
        }

    svc = _linux_user_service_path()
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "disable", "--now", "homelan.service"], capture_output=True, timeout=10)
    if svc.exists():
        svc.unlink(missing_ok=True)
        removed = True
    return {
        "status": "removed" if removed else "not_found",
        "message": "Removed Linux user auto-start service." if removed else "No user systemd service was installed.",
    }
