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

RUNNABLE_EXTS = {".py", ".js", ".mjs", ".cjs", ".bat", ".cmd", ".ps1", ".sh"}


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

    if ext in (".js", ".mjs", ".cjs"):
        node = shutil.which("node")
        if not node:
            raise HTTPException(status_code=400, detail="Node.js ('node') is not installed or not in PATH on this machine")
        return [node, str(script_path)] + extra_args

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


# =====================================================================
# Open With Installed Desktop Applications (Host PC)
# =====================================================================

def _win_app_path_from_registry(exe_name: str) -> str:
    if platform.system() != "Windows":
        return ""
    try:
        import winreg

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for sub in (
                rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}",
                rf"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}",
            ):
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        val, _ = winreg.QueryValueEx(k, "")
                        cleaned = str(val or "").strip().strip('"')
                        if cleaned and os.path.isfile(cleaned):
                            return cleaned
                except OSError:
                    continue
    except Exception:
        pass
    return ""


def _resolve_win_candidate(exe_names: list[str], extra_paths: list[str]) -> str:
    for p in extra_paths:
        exp = os.path.expandvars(p)
        if exp and os.path.isfile(exp):
            return exp
    for exe in exe_names:
        reg = _win_app_path_from_registry(exe)
        if reg:
            return reg
        found = shutil.which(exe)
        if found and os.path.isfile(found):
            return found
    return ""


def list_installed_apps(rel_path: str = "") -> list[dict[str, Any]]:
    """Discover installed desktop applications on the host PC, ranked by relevance for `rel_path`."""
    ext = Path(rel_path).suffix.lower() if rel_path else ""
    sys_os = platform.system()
    apps: list[dict[str, Any]] = [
        {
            "id": "default",
            "name": "System Default App",
            "category": "any",
            "path": "",
            "recommended": True,
            "desc": "Open with the OS default handler",
        }
    ]

    if sys_os == "Windows":
        apps.append({
            "id": "windows_picker",
            "name": "Windows \"Open With…\" Dialog",
            "category": "any",
            "path": "",
            "recommended": False,
            "desc": "Choose from all Windows apps on this PC",
        })

        catalog = [
            ("vlc", "VLC Media Player", "media", ["vlc.exe"], [r"C:\Program Files\VideoLAN\VLC\vlc.exe", r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe"]),
            ("mpv", "MPV Player", "media", ["mpv.exe"], [r"C:\Program Files\mpv\mpv.exe", r"%LOCALAPPDATA%\Programs\mpv\mpv.exe"]),
            ("potplayer", "PotPlayer", "media", ["PotPlayerMini64.exe", "PotPlayerMini.exe"], [r"C:\Program Files\DAUM\PotPlayer\PotPlayerMini64.exe"]),
            ("winamp", "Winamp", "audio", ["winamp.exe"], [r"C:\Program Files (x86)\Winamp\winamp.exe", r"C:\Program Files\Winamp\winamp.exe"]),
            ("wmplayer", "Windows Media Player", "media", ["wmplayer.exe"], [r"C:\Program Files (x86)\Windows Media Player\wmplayer.exe", r"C:\Program Files\Windows Media Player\wmplayer.exe"]),
            ("vscode", "Visual Studio Code", "code", ["Code.exe", "code.cmd"], [r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe", r"C:\Program Files\Microsoft VS Code\Code.exe"]),
            ("antigravity", "Antigravity", "code", ["Antigravity.exe"], [r"%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe"]),
            ("notepadpp", "Notepad++", "code", ["notepad++.exe"], [r"C:\Program Files\Notepad++\notepad++.exe", r"C:\Program Files (x86)\Notepad++\notepad++.exe"]),
            ("notepad", "Notepad", "code", ["notepad.exe"], [r"C:\Windows\System32\notepad.exe"]),
            ("word", "Microsoft Word", "office", ["WINWORD.EXE"], [r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE", r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE"]),
            ("excel", "Microsoft Excel", "office", ["EXCEL.EXE"], [r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE", r"C:\Program Files (x86)\Microsoft Office\root\Office16\EXCEL.EXE"]),
            ("powerpoint", "Microsoft PowerPoint", "office", ["POWERPNT.EXE"], [r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE", r"C:\Program Files (x86)\Microsoft Office\root\Office16\POWERPNT.EXE"]),
            ("acrobat", "Adobe Acrobat / Reader", "pdf", ["Acrobat.exe", "AcroRd32.exe"], [r"C:\Program Files\Adobe\Acrobat DC\Acrobat\Acrobat.exe", r"C:\Program Files (x86)\Adobe\Acrobat Reader DC\Reader\AcroRd32.exe"]),
            ("sumatrapdf", "SumatraPDF", "pdf", ["SumatraPDF.exe"], [r"%LOCALAPPDATA%\SumatraPDF\SumatraPDF.exe", r"C:\Program Files\SumatraPDF\SumatraPDF.exe"]),
            ("mspaint", "Microsoft Paint", "image", ["mspaint.exe"], [r"C:\Windows\System32\mspaint.exe"]),
            ("gimp", "GIMP", "image", ["gimp-2.10.exe", "gimp-3.0.exe"], [r"C:\Program Files\GIMP 2\bin\gimp-2.10.exe"]),
            ("irfanview", "IrfanView", "image", ["i_view64.exe", "i_view32.exe"], [r"C:\Program Files\IrfanView\i_view64.exe"]),
            ("chrome", "Google Chrome", "web", ["chrome.exe"], [r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"]),
            ("edge", "Microsoft Edge", "web", ["msedge.exe"], [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]),
            ("brave", "Brave Browser", "web", ["brave.exe"], [r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe", r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"]),
            ("firefox", "Mozilla Firefox", "web", ["firefox.exe"], [r"C:\Program Files\Mozilla Firefox\firefox.exe"]),
            ("7zip", "7-Zip File Manager", "archive", ["7zFM.exe"], [r"C:\Program Files\7-Zip\7zFM.exe", r"C:\Program Files (x86)\7-Zip\7zFM.exe"]),
            ("winrar", "WinRAR", "archive", ["WinRAR.exe"], [r"C:\Program Files\WinRAR\WinRAR.exe"]),
        ]
        for app_id, name, cat, exes, extra in catalog:
            exe_path = _resolve_win_candidate(exes, extra)
            if exe_path:
                apps.append({
                    "id": app_id,
                    "name": name,
                    "category": cat,
                    "path": exe_path,
                    "recommended": False,
                    "desc": Path(exe_path).name,
                })
    else:
        linux_catalog = [
            ("vlc", "VLC Media Player", "media", "vlc"),
            ("mpv", "MPV Player", "media", "mpv"),
            ("vscode", "Visual Studio Code", "code", "code"),
            ("gedit", "GNOME Text Editor", "code", "gedit"),
            ("kate", "Kate Editor", "code", "kate"),
            ("mousepad", "Mousepad", "code", "mousepad"),
            ("libreoffice", "LibreOffice", "office", "libreoffice"),
            ("evince", "Evince Document Viewer", "pdf", "evince"),
            ("okular", "Okular", "pdf", "okular"),
            ("gimp", "GIMP", "image", "gimp"),
            ("firefox", "Firefox", "web", "firefox"),
            ("chromium", "Chromium / Chrome", "web", "google-chrome"),
            ("file_roller", "Archive Manager", "archive", "file-roller"),
        ]
        for app_id, name, cat, bin_name in linux_catalog:
            exe_path = shutil.which(bin_name)
            if exe_path:
                apps.append({
                    "id": app_id,
                    "name": name,
                    "category": cat,
                    "path": exe_path,
                    "recommended": False,
                    "desc": bin_name,
                })

    # Rank recommended apps first based on file extension
    ext_groups = {
        "media": {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".wmv", ".flv", ".ts", ".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".opus", ".wma"},
        "audio": {".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".opus", ".wma"},
        "image": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".ico", ".avif", ".jfif"},
        "pdf": {".pdf", ".epub", ".cbz", ".cbr"},
        "office": {".doc", ".docx", ".xls", ".xlsx", ".csv", ".ppt", ".pptx", ".odt", ".ods"},
        "archive": {".zip", ".7z", ".rar", ".tar", ".gz", ".xz", ".bz2", ".iso"},
        "code": {".txt", ".md", ".json", ".py", ".js", ".ts", ".html", ".css", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".log", ".ps1", ".bat", ".sh", ".sql", ".java", ".kt", ".c", ".cpp", ".rs", ".go"},
        "web": {".html", ".htm", ".svg", ".pdf", ".webp", ".png", ".jpg", ".jpeg", ".mp4"},
    }
    matched_cats = {cat for cat, exts in ext_groups.items() if ext in exts}
    if matched_cats:
        for a in apps:
            if a["id"] not in ("default", "windows_picker") and a["category"] in matched_cats:
                a["recommended"] = True

    # Sort: default first, then recommended apps, then windows_picker, then rest alphabetically
    def _rank(a: dict[str, Any]) -> tuple[int, str]:
        if a["id"] == "default":
            return (0, "")
        if a["recommended"]:
            return (1, a["name"].lower())
        if a["id"] == "windows_picker":
            return (2, "")
        return (3, a["name"].lower())

    apps.sort(key=_rank)
    return apps


def open_file_with_app(
    root_id: str,
    rel_path: str,
    app_id: str = "default",
    custom_path: str = "",
) -> dict[str, Any]:
    """Open a local storage file on the host PC using a chosen installed application."""
    if is_android_root(root_id) or (is_cloud_root(root_id) and not is_local_cloud_root(root_id)):
        raise HTTPException(
            status_code=400,
            detail="Open With local desktop apps requires a local or locally synced file. Download or copy the file to a local drive first.",
        )

    _, target = safe_resolve(root_id, rel_path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="File not found")

    sys_os = platform.system()
    chosen_label = "System Default App"

    if custom_path and custom_path.strip():
        exe = os.path.expandvars(custom_path.strip().strip('"'))
        resolved = exe if os.path.isfile(exe) else (shutil.which(exe) or "")
        if not resolved:
            raise HTTPException(status_code=400, detail=f"Application not found: {exe}")
        cmd = [resolved, str(target)]
        chosen_label = Path(resolved).name
        if sys_os == "Windows":
            proc = subprocess.Popen(cmd, cwd=str(target.parent), startupinfo=_win_visible_startupinfo())
        else:
            proc = subprocess.Popen(cmd, cwd=str(target.parent), start_new_session=True)
        return {"status": "opened", "app": chosen_label, "pid": proc.pid, "message": f"Opened '{target.name}' with {chosen_label}"}

    aid = (app_id or "default").strip().lower()
    if aid == "default":
        if sys_os == "Windows":
            os.startfile(str(target))  # type: ignore[attr-defined]
            return {"status": "opened", "app": chosen_label, "message": f"Opened '{target.name}' with system default app"}
        opener = shutil.which("xdg-open") or shutil.which("open")
        if not opener:
            raise HTTPException(status_code=500, detail="No OS opener (xdg-open/open) found")
        proc = subprocess.Popen([opener, str(target)], cwd=str(target.parent), start_new_session=True)
        return {"status": "opened", "app": chosen_label, "pid": proc.pid, "message": f"Opened '{target.name}' with system default app"}

    if aid == "windows_picker" and sys_os == "Windows":
        proc = subprocess.Popen(
            ["rundll32.exe", "shell32.dll,OpenAs_RunDLL", str(target)],
            cwd=str(target.parent),
            startupinfo=_win_visible_startupinfo(),
        )
        return {"status": "opened", "app": "Windows Open With", "pid": proc.pid, "message": f"Opened Windows 'Open With' dialog for '{target.name}'"}

    installed = {a["id"]: a for a in list_installed_apps(rel_path)}
    app_info = installed.get(aid)
    if not app_info or not app_info.get("path"):
        raise HTTPException(status_code=404, detail=f"Installed app '{app_id}' not found on this PC")

    cmd = [app_info["path"], str(target)]
    chosen_label = app_info["name"]
    if sys_os == "Windows":
        proc = subprocess.Popen(cmd, cwd=str(target.parent), startupinfo=_win_visible_startupinfo())
    else:
        proc = subprocess.Popen(cmd, cwd=str(target.parent), start_new_session=True)
    return {
        "status": "opened",
        "app": chosen_label,
        "pid": proc.pid,
        "message": f"Opened '{target.name}' with {chosen_label}",
    }
