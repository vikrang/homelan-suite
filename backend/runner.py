from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from .android import _adb_download_to_temp, _ftp_download_to_temp, _get_dev_or_404, is_android_root
from .cloud import (
    _get_cloud_or_404,
    _rclone_download_to_temp,
    _webdav_download_to_temp,
    is_cloud_root,
    is_local_cloud_root,
)
from .drives import safe_resolve

RUNNABLE_EXTS = {".py", ".bat", ".cmd", ".ps1", ".sh"}


def _pick_python(interpreter: str = "system") -> str:
    if interpreter == "venv":
        return sys.executable
    venv_dir = os.path.normcase(str(Path(sys.executable).parent))
    for name in ("python", "python3", "py"):
        found = shutil.which(name)
        if found and os.path.normcase(str(Path(found).parent)) != venv_dir:
            return found
    return sys.executable


def _win_visible_startupinfo():
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 1  # SW_SHOWNORMAL — force visible foreground window even from background daemon
    return si


def _build_command(script_path: Path, extra_args: list[str], interpreter: str = "system") -> list[str]:
    ext = script_path.suffix.lower()
    sys_os = platform.system()

    if ext == ".py":
        return [_pick_python(interpreter), str(script_path)] + extra_args

    if ext in (".bat", ".cmd"):
        if sys_os != "Windows":
            raise HTTPException(status_code=400, detail=".bat/.cmd scripts can only run on Windows")
        return ["cmd.exe", "/c", str(script_path)] + extra_args

    if ext == ".ps1":
        pwsh = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
        return [pwsh, "-ExecutionPolicy", "Bypass", "-File", str(script_path)] + extra_args

    if ext == ".sh":
        bash = shutil.which("bash") or (r"C:\Program Files\Git\bin\bash.exe" if os.path.isfile(r"C:\Program Files\Git\bin\bash.exe") else None)
        if not bash:
            raise HTTPException(status_code=400, detail="bash is not installed on this machine (install Git for Windows or WSL to run .sh scripts on Windows)")
        return [bash, str(script_path)] + extra_args

    raise HTTPException(status_code=400, detail=f"Unsupported script extension: {ext}")


def run_script(
    root_id: str,
    rel_path: str,
    args_str: str = "",
    interpreter: str = "system",
    timeout: int = 60,
    launch_terminal: bool = False,
) -> dict[str, Any]:
    """
    Execute .py, .bat, .cmd, .ps1, or .sh scripts from Local drives, Local-Sync Cloud drives
    (Google Drive D:, OneDrive), Remote Cloud drives (rclone / WebDAV), or Paired Android.
    """
    ext = Path(rel_path).suffix.lower()
    if ext not in RUNNABLE_EXTS:
        raise HTTPException(status_code=400, detail=f"Only {', '.join(sorted(RUNNABLE_EXTS))} scripts can be executed")

    timeout = max(5, min(int(timeout or 60), 300))
    extra_args = shlex.split(args_str, posix=(os.name != "nt")) if args_str.strip() else []

    cleanup_path: Path | None = None
    is_remote = False

    if is_android_root(root_id):
        is_remote = True
        dev = _get_dev_or_404(root_id)
        tmp_f, _ = (
            _adb_download_to_temp(dev, rel_path)
            if dev["mode"] == "adb"
            else _ftp_download_to_temp(dev, rel_path)
        )
        script_path = tmp_f
        cwd = tmp_f.parent
        cleanup_path = tmp_f
    elif is_cloud_root(root_id) and not is_local_cloud_root(root_id):
        is_remote = True
        dev = _get_cloud_or_404(root_id)
        tmp_f, _ = (
            _webdav_download_to_temp(dev, rel_path)
            if dev["mode"] == "webdav"
            else _rclone_download_to_temp(dev, rel_path)
        )
        script_path = tmp_f
        cwd = tmp_f.parent
        cleanup_path = tmp_f
    else:
        _, target = safe_resolve(root_id, rel_path)
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="Script not found")
        script_path = target
        cwd = target.parent

    if is_remote and ext in (".bat", ".cmd", ".ps1", ".sh") and launch_terminal:
        raise HTTPException(
            status_code=400,
            detail="Multi-file start scripts on remote-only rclone/WebDAV clouds need sibling project files locally. Use Google Drive (D:) / OneDrive Local Sync, or copy the project folder to a local drive first.",
        )

    cmd = _build_command(script_path, extra_args, interpreter=interpreter)
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"

    # Mode 1: Launch in a detached interactive terminal window on the host PC (ideal for start.bat / start.sh!)
    if launch_terminal:
        sys_os = platform.system()
        if sys_os == "Windows":
            creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010) | getattr(subprocess, "DETACHED_PROCESS", 0)
            # Use CREATE_NEW_CONSOLE without DETACHED_PROCESS so console attaches visibly with SW_SHOWNORMAL
            creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            if ext in (".bat", ".cmd"):
                launch_cmd = ["cmd.exe", "/k", str(script_path)] + extra_args
            else:
                launch_cmd = cmd
            proc = subprocess.Popen(
                launch_cmd,
                cwd=str(cwd),
                env=env,
                creationflags=creationflags,
                startupinfo=_win_visible_startupinfo(),
            )
        else:
            term = shutil.which("x-terminal-emulator") or shutil.which("gnome-terminal") or shutil.which("konsole")
            if term and "gnome-terminal" in term:
                proc = subprocess.Popen([term, "--"] + cmd, cwd=str(cwd), env=env, start_new_session=True)
            elif term:
                proc = subprocess.Popen([term, "-e"] + cmd, cwd=str(cwd), env=env, start_new_session=True)
            else:
                proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, start_new_session=True)

        return {
            "launched": True,
            "pid": proc.pid,
            "returncode": 0,
            "timed_out": False,
            "duration_ms": 0,
            "cwd": str(cwd),
            "stdout": f"Launched '{script_path.name}' in a new terminal window on this PC (PID {proc.pid}).\nWorking directory: {cwd}",
            "stderr": "",
        }

    # Mode 2: Run & capture stdout/stderr inside browser
    t0 = time.monotonic()
    timed_out = False
    stdout = ""
    stderr = ""
    returncode = -1

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        returncode = proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else (exc.stdout.decode("utf-8", errors="replace") if exc.stdout else "")
        stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else (exc.stderr.decode("utf-8", errors="replace") if exc.stderr else "")
        stderr += f"\n[HomeLAN] Script timed out after {timeout}s. Tip: use 'Launch in Terminal Window' for start.bat / servers."
    finally:
        if cleanup_path:
            cleanup_path.unlink(missing_ok=True)

    max_chars = 200_000
    if len(stdout) > max_chars:
        stdout = stdout[:max_chars] + "\n... [stdout truncated at 200 KB]"
    if len(stderr) > max_chars:
        stderr = stderr[:max_chars] + "\n... [stderr truncated at 200 KB]"

    return {
        "launched": False,
        "returncode": returncode,
        "timed_out": timed_out,
        "duration_ms": int((time.monotonic() - t0) * 1000),
        "cwd": str(cwd),
        "stdout": stdout,
        "stderr": stderr,
    }


# Backward-compatible alias
run_python_script = run_script


def _resolve_local_dir(root_id: str, rel_path: str) -> Path:
    if is_android_root(root_id) or (is_cloud_root(root_id) and not is_local_cloud_root(root_id)):
        raise HTTPException(
            status_code=400,
            detail="Terminal can open on local drives and Local-Sync cloud folders (Google Drive D:, OneDrive), not remote-only FTP/rclone mounts.",
        )
    _, target = safe_resolve(root_id, rel_path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Folder not found")
    return target if target.is_dir() else target.parent


def open_terminal_at_folder(root_id: str, rel_path: str = "", shell: str = "powershell") -> dict[str, Any]:
    """Open an interactive native terminal window on the host PC in the current folder."""
    cwd = _resolve_local_dir(root_id, rel_path)
    sys_os = platform.system()

    if sys_os == "Windows":
        wt = shutil.which("wt")
        creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        si = _win_visible_startupinfo()
        if shell == "cmd":
            proc = subprocess.Popen(["cmd.exe", "/k", f"cd /d {str(cwd)}"], cwd=str(cwd), creationflags=creationflags, startupinfo=si)
            opened = "Command Prompt (cmd.exe)"
        elif wt and shell == "wt":
            proc = subprocess.Popen([wt, "-d", str(cwd)], cwd=str(cwd), startupinfo=si)
            opened = "Windows Terminal"
        else:
            pwsh = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
            proc = subprocess.Popen([pwsh, "-NoExit"], cwd=str(cwd), creationflags=creationflags, startupinfo=si)
            opened = Path(pwsh).name
    else:
        term = shutil.which("x-terminal-emulator") or shutil.which("gnome-terminal") or shutil.which("konsole") or shutil.which("xterm")
        if not term:
            raise HTTPException(status_code=400, detail="No desktop terminal emulator found; use the inline Web Command Prompt below.")
        if "gnome-terminal" in term:
            proc = subprocess.Popen([term, f"--working-directory={cwd}"], start_new_session=True)
        elif "konsole" in term:
            proc = subprocess.Popen([term, "--workdir", str(cwd)], start_new_session=True)
        else:
            proc = subprocess.Popen([term], cwd=str(cwd), start_new_session=True)
        opened = Path(term).name

    return {
        "status": "opened",
        "terminal": opened,
        "pid": proc.pid,
        "cwd": str(cwd),
        "message": f"Opened {opened} at {cwd}",
    }


def run_shell_command(root_id: str, rel_path: str, command: str, timeout: int = 60) -> dict[str, Any]:
    """Execute a shell command in the current folder and return stdout/stderr to the browser."""
    cmd_text = command.strip()
    if not cmd_text:
        raise HTTPException(status_code=400, detail="Command cannot be empty")
    cwd = _resolve_local_dir(root_id, rel_path)
    timeout = max(5, min(int(timeout or 60), 300))

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"

    t0 = time.monotonic()
    timed_out = False
    stdout = ""
    stderr = ""
    returncode = -1

    try:
        proc = subprocess.run(
            cmd_text,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        returncode = proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr = ((exc.stderr or "") if isinstance(exc.stderr, str) else "") + f"\n[HomeLAN] Command timed out after {timeout}s."

    max_chars = 200_000
    if len(stdout) > max_chars:
        stdout = stdout[:max_chars] + "\n... [stdout truncated]"
    if len(stderr) > max_chars:
        stderr = stderr[:max_chars] + "\n... [stderr truncated]"

    return {
        "returncode": returncode,
        "timed_out": timed_out,
        "duration_ms": int((time.monotonic() - t0) * 1000),
        "cwd": str(cwd),
        "stdout": stdout,
        "stderr": stderr,
    }
