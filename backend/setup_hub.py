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


def _run_git(args: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def get_git_status() -> dict[str, Any]:
    """Return current git branch, short commit hash, and commit message for this PC's HomeLAN checkout."""
    if not (BASE_DIR / ".git").exists() or not shutil.which("git"):
        return {
            "is_git_repo": False,
            "branch": "",
            "commit": "",
            "commit_subject": "",
            "dirty": False,
        }
    try:
        br = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], timeout=6)
        rev = _run_git(["log", "-1", "--format=%h|%s"], timeout=6)
        st = _run_git(["status", "--porcelain"], timeout=6)
        commit_hash, subject = "", ""
        if rev.returncode == 0 and "|" in rev.stdout:
            commit_hash, subject = rev.stdout.strip().split("|", 1)
        return {
            "is_git_repo": True,
            "branch": br.stdout.strip() if br.returncode == 0 else "",
            "commit": commit_hash.strip(),
            "commit_subject": subject.strip(),
            "dirty": bool(st.stdout.strip()) if st.returncode == 0 else False,
        }
    except Exception:
        return {
            "is_git_repo": True,
            "branch": "",
            "commit": "",
            "commit_subject": "",
            "dirty": False,
        }


def run_git_pull(install_deps: bool = False) -> dict[str, Any]:
    """Run `git pull` in BASE_DIR and optionally update Python dependencies if requirements.txt changed."""
    if not (BASE_DIR / ".git").exists():
        raise RuntimeError(f"This installation ({BASE_DIR}) is not a Git repository.")
    if not shutil.which("git"):
        raise RuntimeError("Git is not installed or not on PATH on this machine.")

    before = get_git_status()
    try:
        proc = _run_git(["pull"], timeout=90)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("git pull timed out after 90 seconds.") from exc

    after = get_git_status()
    updated = bool(before.get("commit") and after.get("commit") and before["commit"] != after["commit"])
    output_lines = [s for s in (proc.stdout.strip(), proc.stderr.strip()) if s]

    deps_output = ""
    if proc.returncode == 0 and (install_deps or (updated and "requirements.txt" in proc.stdout)):
        req_file = BASE_DIR / "requirements.txt"
        if req_file.is_file():
            try:
                p_pip = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-q", "-r", str(req_file)],
                    cwd=str(BASE_DIR),
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                if p_pip.returncode == 0:
                    deps_output = "Dependencies verified."
                else:
                    deps_output = f"Dependency check warning: {(p_pip.stderr or p_pip.stdout).strip()[:200]}"
            except Exception as exc:
                deps_output = f"Dependency check skipped: {exc}"

    if proc.returncode != 0:
        raise RuntimeError(f"git pull failed (exit {proc.returncode}): {' | '.join(output_lines)}")

    return {
        "status": "updated" if updated else "up_to_date",
        "updated": updated,
        "before_commit": before.get("commit", ""),
        "after_commit": after.get("commit", ""),
        "commit_subject": after.get("commit_subject", ""),
        "branch": after.get("branch", ""),
        "output": "\n".join(output_lines) or "Already up to date.",
        "deps_note": deps_output,
    }


def schedule_server_restart(delay_sec: float = 0.8) -> dict[str, Any]:
    """
    Spawn a detached helper that waits for the current HomeLAN process to release its port
    and then launches a fresh `backend.run --no-open` instance, then cleanly exits this process.
    Works on both Windows and Linux (and safely over remote LAN peer proxy).
    """
    import signal
    import threading
    import time

    port = int(state_manager.get("port", 8095) or 8095)
    old_pid = os.getpid()
    py_exe = sys.executable

    helper_code = (
        "import os, socket, subprocess, sys, time\n"
        f"old_pid = {old_pid}\n"
        f"port = {port}\n"
        f"cwd = {str(BASE_DIR)!r}\n"
        f"py = {py_exe!r}\n"
        "time.sleep(1.1)\n"
        "deadline = time.monotonic() + 10.0\n"
        "while time.monotonic() < deadline:\n"
        "    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:\n"
        "        s.settimeout(0.3)\n"
        "        if s.connect_ex(('127.0.0.1', port)) != 0:\n"
        "            break\n"
        "    time.sleep(0.3)\n"
        "env = os.environ.copy()\n"
        "env['HOMELAN_PORT'] = str(port)\n"
        "env['HOMELAN_NO_OPEN'] = '1'\n"
        "kw = {'cwd': cwd, 'env': env, 'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}\n"
        "if os.name == 'nt':\n"
        "    kw['creationflags'] = getattr(subprocess, 'DETACHED_PROCESS', 0x8) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x200) | getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)\n"
        "else:\n"
        "    kw['start_new_session'] = True\n"
        "subprocess.Popen([py, '-m', 'backend.run', '--no-open'], **kw)\n"
    )

    spawn_kw: dict[str, Any] = {
        "cwd": str(BASE_DIR),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        spawn_kw["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x8)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        spawn_kw["start_new_session"] = True

    subprocess.Popen([py_exe, "-c", helper_code], **spawn_kw)

    def _delayed_exit() -> None:
        time.sleep(max(0.4, delay_sec))
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        except Exception:
            pass
        time.sleep(1.2)
        os._exit(0)

    threading.Thread(target=_delayed_exit, name="homelan-self-restart", daemon=True).start()
    return {
        "restarting": True,
        "port": port,
        "message": f"HomeLAN Suite is restarting on port {port}…",
    }
