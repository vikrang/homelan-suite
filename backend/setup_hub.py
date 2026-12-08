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

        # Stamp exact build/commit version inside the generated bundle
        git_info = get_git_status()
        ver_lines = [
            f"commit={git_info.get('commit') or 'local'}",
            f"branch={git_info.get('branch') or 'main'}",
            f"commit_ts={git_info.get('commit_ts') or 0}",
            f"subject={git_info.get('commit_subject') or ''}",
        ]
        zf.writestr("homelan-suite/VERSION.txt", "\n".join(ver_lines) + "\n")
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
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", "-c", "safe.directory=*", *args],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )


def get_git_status() -> dict[str, Any]:
    """Return current git branch, short commit hash, commit timestamp, and message for this PC."""
    if not (BASE_DIR / ".git").exists() or not shutil.which("git"):
        return {
            "is_git_repo": False,
            "branch": "",
            "commit": "",
            "commit_ts": 0,
            "commit_subject": "",
            "dirty": False,
        }
    try:
        br = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], timeout=6)
        rev = _run_git(["log", "-1", "--format=%h|%ct|%s"], timeout=6)
        st = _run_git(["status", "--porcelain"], timeout=6)
        commit_hash, commit_ts, subject = "", 0, ""
        if rev.returncode == 0 and "|" in rev.stdout:
            parts = rev.stdout.strip().split("|", 2)
            commit_hash = parts[0].strip()
            if len(parts) >= 2 and parts[1].strip().isdigit():
                commit_ts = int(parts[1].strip())
            if len(parts) >= 3:
                subject = parts[2].strip()
        return {
            "is_git_repo": True,
            "branch": br.stdout.strip() if br.returncode == 0 else "",
            "commit": commit_hash,
            "commit_ts": commit_ts,
            "commit_subject": subject,
            "dirty": bool(st.stdout.strip()) if st.returncode == 0 else False,
        }
    except Exception:
        return {
            "is_git_repo": True,
            "branch": "",
            "commit": "",
            "commit_ts": 0,
            "commit_subject": "",
            "dirty": False,
        }


GITHUB_MAIN_ZIP_URL = "https://github.com/vikrang/homelan-suite/archive/refs/heads/main.zip"
_PRESERVE_TOP_DIRS = {".venv", "venv", "data", ".git", "__pycache__"}


def _sync_from_zip_url(zip_url: str, label: str, install_deps: bool = False) -> dict[str, Any]:
    """Download a HomeLAN Suite ZIP (from a peer PC or GitHub) and apply it over BASE_DIR safely."""
    import urllib.request

    tmp_zip = Path(tempfile.mktemp(prefix="homelan_upd_", suffix=".zip"))
    tmp_dir = Path(tempfile.mkdtemp(prefix="homelan_upd_dir_"))
    try:
        req = urllib.request.Request(zip_url, headers={"User-Agent": "HomeLAN-Suite-Updater/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            tmp_zip.write_bytes(resp.read())

        with zipfile.ZipFile(tmp_zip, "r") as zf:
            zf.extractall(tmp_dir)

        # Locate extracted root folder (e.g., homelan-suite/ or homelan-suite-main/)
        entries = [p for p in tmp_dir.iterdir() if p.is_dir()]
        src_root = entries[0] if len(entries) == 1 and (entries[0] / "backend").is_dir() else tmp_dir
        if not (src_root / "backend").is_dir():
            raise RuntimeError("Downloaded archive does not look like a HomeLAN Suite bundle.")

        copied = 0
        for root, dirs, files in os.walk(src_root):
            rel_root = Path(root).relative_to(src_root)
            if rel_root.parts and rel_root.parts[0] in _PRESERVE_TOP_DIRS:
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if d not in _PRESERVE_TOP_DIRS]
            dest_dir = BASE_DIR / rel_root
            dest_dir.mkdir(parents=True, exist_ok=True)
            for fname in files:
                src_file = Path(root) / fname
                dst_file = dest_dir / fname
                shutil.copy2(str(src_file), str(dst_file))
                copied += 1

        deps_output = ""
        if install_deps and (BASE_DIR / "requirements.txt").is_file():
            try:
                p_pip = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-q", "-r", str(BASE_DIR / "requirements.txt")],
                    cwd=str(BASE_DIR),
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                deps_output = "Dependencies verified." if p_pip.returncode == 0 else "Dependency check had warnings."
            except Exception as exc:
                deps_output = f"Dependency check skipped: {exc}"

        return {
            "status": "updated",
            "updated": True,
            "method": label,
            "before_commit": "zip",
            "after_commit": "latest",
            "commit_subject": f"Synced {copied} files via {label}",
            "branch": "main",
            "output": f"Synced {copied} files cleanly from {zip_url} (data/ and .venv/ preserved).",
            "deps_note": deps_output,
        }
    finally:
        tmp_zip.unlink(missing_ok=True)
        shutil.rmtree(tmp_dir, ignore_errors=True)


def run_git_pull(install_deps: bool = False, peer_url: str = "") -> dict[str, Any]:
    """
    Update HomeLAN Suite in BASE_DIR:
    1. If this folder is a Git repo and git is installed -> runs `git pull`.
    2. Otherwise (ZIP install or no Git installed) -> automatically downloads the latest
       suite bundle from `peer_url` (updated LAN peer) or GitHub `main.zip`.
    """
    has_git = (BASE_DIR / ".git").exists() and bool(shutil.which("git"))
    if not has_git:
        errors: list[str] = []
        clean_peer = (peer_url or "").strip().rstrip("/")
        if clean_peer.startswith(("http://", "https://")):
            try:
                return _sync_from_zip_url(
                    f"{clean_peer}/api/setup/download-suite",
                    label=f"LAN peer ({clean_peer})",
                    install_deps=install_deps,
                )
            except Exception as exc:
                errors.append(f"Peer sync failed: {exc}")
        try:
            return _sync_from_zip_url(GITHUB_MAIN_ZIP_URL, label="GitHub main.zip", install_deps=install_deps)
        except Exception as exc:
            errors.append(f"GitHub ZIP failed: {exc}")
            raise RuntimeError("Could not update automatically (" + "; ".join(errors) + ")") from exc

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

    if updated:
        _refresh_installed_assets(requirements_changed=False, force_deps=False)

    return {
        "status": "updated" if updated else "up_to_date",
        "updated": updated,
        "method": "git",
        "before_commit": before.get("commit", ""),
        "after_commit": after.get("commit", ""),
        "commit_subject": after.get("commit_subject", ""),
        "branch": after.get("branch", ""),
        "output": "\n".join(output_lines) or "Already up to date.",
        "deps_note": deps_output,
    }


def ensure_git_hooks_installed() -> bool:
    """Configure Git `core.hooksPath = scripts/githooks` so every commit/pull/merge refreshes install files."""
    if not (BASE_DIR / ".git").exists() or not (BASE_DIR / "scripts" / "githooks").is_dir() or not shutil.which("git"):
        return False
    try:
        cur = _run_git(["config", "--get", "core.hooksPath"], timeout=5)
        if cur.returncode == 0 and cur.stdout.strip() == "scripts/githooks":
            return True
        res = _run_git(["config", "core.hooksPath", "scripts/githooks"], timeout=5)
        return res.returncode == 0
    except Exception:
        return False


def _refresh_installed_assets(requirements_changed: bool = False, force_deps: bool = False) -> list[str]:
    """
    Keep all local install files and installed artifacts in sync after any update:
    - Ensure Git hooks (scripts/githooks) are active on this repo
    - Rebuild dist/homelan-suite-latest.zip stamped with the latest commit
    - Sync Python packages if requirements.txt changed (or requested)
    - Regenerate installed user Auto-Start launcher/service file if already installed
    """
    notes: list[str] = []
    ensure_git_hooks_installed()

    # Rebuild ready-to-deploy installer ZIP at dist/homelan-suite-latest.zip
    try:
        dist_dir = BASE_DIR / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        bundle_dst = dist_dir / "homelan-suite-latest.zip"
        tmp_zip = create_suite_bundle_zip()
        try:
            tmp_zip.replace(bundle_dst)
        except Exception:
            shutil.move(str(tmp_zip), str(bundle_dst))
        notes.append("Updated dist/homelan-suite-latest.zip.")
    except Exception:
        pass

    req_file = BASE_DIR / "requirements.txt"
    if (force_deps or requirements_changed) and req_file.is_file():
        try:
            p_pip = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q", "-r", str(req_file)],
                cwd=str(BASE_DIR),
                capture_output=True,
                text=True,
                timeout=180,
            )
            if p_pip.returncode == 0:
                notes.append("Updated Python dependencies from requirements.txt.")
            else:
                notes.append(f"Dependency sync warning: {(p_pip.stderr or p_pip.stdout).strip()[:160]}")
        except Exception as exc:
            notes.append(f"Dependency sync skipped: {exc}")

    # Refresh installed user auto-start launcher if present so it points to latest flags/port
    try:
        auto = get_autostart_status()
        if auto.get("user_startup_installed") or auto.get("user_service_installed"):
            install_autostart()
            notes.append("Refreshed installed Auto-Start launcher.")
    except Exception:
        pass

    return notes


def check_and_update_from_git(auto_restart: bool = True, timeout: int = 25) -> dict[str, Any]:
    """
    One-click Git update check for any PC:
    1. Fetches origin/<branch> (non-interactive, bounded timeout).
    2. Compares remote commit hash & timestamp against local HEAD.
    3. If already up to date -> returns immediately (NO restart).
    4. If a newer commit is found -> fast-forwards with `git pull --ff-only`,
       refreshes dependencies & installed Auto-Start launchers, and optionally restarts.
    """
    if not (BASE_DIR / ".git").exists():
        raise RuntimeError("This folder is not a Git repository (installed from ZIP). Clone with git to enable direct Git updates.")
    if not shutil.which("git"):
        raise RuntimeError("Git is not installed on this PC.")

    before = get_git_status()
    branch = before.get("branch") or "main"
    try:
        fetch = _run_git(["fetch", "origin", branch], timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Timed out contacting GitHub (offline or slow network).") from exc

    if fetch.returncode != 0:
        err = (fetch.stderr or fetch.stdout or "").strip()
        raise RuntimeError(f"Could not reach GitHub: {err[:220] or 'git fetch failed'}")

    rev = _run_git(["log", "-1", "--format=%h|%ct|%s", f"origin/{branch}"], timeout=6)
    remote_hash, remote_ts, remote_subject = "", 0, ""
    if rev.returncode == 0 and "|" in rev.stdout:
        parts = rev.stdout.strip().split("|", 2)
        remote_hash = parts[0].strip()
        if len(parts) >= 2 and parts[1].strip().isdigit():
            remote_ts = int(parts[1].strip())
        if len(parts) >= 3:
            remote_subject = parts[2].strip()

    local_hash = before.get("commit", "")
    local_ts = int(before.get("commit_ts") or 0)

    # Check if remote is actually ahead of HEAD
    ahead_proc = _run_git(["rev-list", "--count", f"HEAD..origin/{branch}"], timeout=6)
    behind_count = int(ahead_proc.stdout.strip()) if ahead_proc.returncode == 0 and ahead_proc.stdout.strip().isdigit() else 0

    if behind_count == 0 or (local_hash and local_hash == remote_hash):
        return {
            "status": "up_to_date",
            "updated": False,
            "restarting": False,
            "branch": branch,
            "commit": local_hash,
            "commit_ts": local_ts,
            "commit_subject": before.get("commit_subject", ""),
            "message": f"Already up to date ({branch} @ {local_hash}).",
        }

    # Newer commit found -> pull cleanly (auto-stashing local CRLF/dirty diffs if needed)
    stashed = False
    pull_proc = _run_git(["pull", "--ff-only", "origin", branch], timeout=max(timeout, 60))
    if pull_proc.returncode != 0:
        stash_proc = _run_git(["stash", "push", "-u", "-m", "homelan-auto-update"], timeout=30)
        if stash_proc.returncode == 0 and "No local changes" not in (stash_proc.stdout or ""):
            stashed = True
        pull_proc = _run_git(["pull", "--ff-only", "origin", branch], timeout=max(timeout, 60))
    if pull_proc.returncode != 0:
        pull_proc = _run_git(["pull", "origin", branch], timeout=max(timeout, 60))
    if pull_proc.returncode != 0:
        err = (pull_proc.stderr or pull_proc.stdout or "").strip()
        raise RuntimeError(f"Found newer commit {remote_hash}, but git pull failed: {err[:240]}")

    after = get_git_status()
    refresh_notes = _refresh_installed_assets(
        requirements_changed=("requirements.txt" in (pull_proc.stdout or "")),
        force_deps=False,
    )
    if stashed:
        refresh_notes.append("Saved local edits in git stash.")

    restart_info = schedule_server_restart(delay_sec=0.8) if auto_restart else None
    extra_note = (" " + " ".join(refresh_notes)) if refresh_notes else ""
    return {
        "status": "updated",
        "updated": True,
        "restarting": bool(restart_info),
        "branch": branch,
        "before_commit": local_hash,
        "after_commit": after.get("commit") or remote_hash,
        "commit_ts": after.get("commit_ts") or remote_ts,
        "commit_subject": after.get("commit_subject") or remote_subject,
        "commits_pulled": behind_count,
        "refresh_notes": refresh_notes,
        "message": (
            f"Updated {local_hash} → {after.get('commit') or remote_hash} "
            f"({behind_count} new commit{'s' if behind_count != 1 else ''}).{extra_note}"
            + (" Restarting…" if restart_info else "")
        ),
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


def check_update_status(timeout: int = 15) -> dict[str, Any]:
    """
    Read-only update check against GitHub (`git fetch origin <branch>`).
    Never modifies working tree files or restarts — only reports whether a newer
    commit is available so the UI can prompt the user to install.
    """
    from datetime import datetime, timezone

    now_iso = datetime.now(timezone.utc).isoformat()
    local = get_git_status()
    node_name = state_manager.get("node_name", "This PC")
    base_res: dict[str, Any] = {
        "checked_at": now_iso,
        "node_name": node_name,
        "is_git_repo": bool(local.get("is_git_repo")),
        "branch": local.get("branch") or "main",
        "local_commit": local.get("commit") or "",
        "local_ts": int(local.get("commit_ts") or 0),
        "local_subject": local.get("commit_subject") or "",
        "remote_commit": "",
        "remote_ts": 0,
        "remote_subject": "",
        "behind_count": 0,
        "update_available": False,
        "error": "",
    }
    if not local.get("is_git_repo"):
        base_res["error"] = "Auto-update is not enabled on this installation yet."
        return base_res

    branch = base_res["branch"]
    try:
        fetch = _run_git(["fetch", "origin", branch], timeout=timeout)
    except subprocess.TimeoutExpired:
        base_res["error"] = "Update server timed out — check internet connection."
        return base_res
    except Exception as exc:
        base_res["error"] = str(exc)
        return base_res

    if fetch.returncode != 0:
        base_res["error"] = "Could not contact update server (offline or sign-in required)."
        return base_res

    rev = _run_git(["log", "-1", "--format=%h|%ct|%s", f"origin/{branch}"], timeout=6)
    if rev.returncode == 0 and "|" in rev.stdout:
        parts = rev.stdout.strip().split("|", 2)
        base_res["remote_commit"] = parts[0].strip()
        if len(parts) >= 2 and parts[1].strip().isdigit():
            base_res["remote_ts"] = int(parts[1].strip())
        if len(parts) >= 3:
            base_res["remote_subject"] = parts[2].strip()

    ahead = _run_git(["rev-list", "--count", f"HEAD..origin/{branch}"], timeout=6)
    behind = int(ahead.stdout.strip()) if ahead.returncode == 0 and ahead.stdout.strip().isdigit() else 0
    base_res["behind_count"] = behind
    base_res["update_available"] = behind > 0 and base_res["remote_commit"] != base_res["local_commit"]

    changelog: list[str] = []
    if base_res["update_available"]:
        log_proc = _run_git(["log", "--format=%s", f"HEAD..origin/{branch}", "-n", "15"], timeout=6)
        if log_proc.returncode == 0:
            changelog = [ln.strip() for ln in log_proc.stdout.splitlines() if ln.strip()]
    base_res["changelog"] = changelog
    return base_res


class UpdateNotifierService:
    """
    Antivirus-style background update checker (read-only).
    Checks GitHub shortly after boot and every 15 minutes; caches status so the UI
    can immediately show an "Update Available — Install Now" prompt banner.
    """

    CHECK_INTERVAL_SEC = 900.0  # 15 minutes

    def __init__(self) -> None:
        import threading

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Any = None
        self._cached: dict[str, Any] = {}
        self._last_check_ts = 0.0

    def start(self) -> None:
        import threading

        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            t = threading.Thread(target=self._loop, name="homelan-update-checker", daemon=True)
            t.start()
            self._thread = t

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        if self._stop.wait(8.0):
            return
        while not self._stop.is_set():
            try:
                self.refresh(force=True)
            except Exception:
                pass
            if self._stop.wait(self.CHECK_INTERVAL_SEC):
                break

    def refresh(self, force: bool = False) -> dict[str, Any]:
        import time

        now = time.monotonic()
        with self._lock:
            if not force and self._cached and (now - self._last_check_ts) < 300.0:
                return dict(self._cached)
        res = check_update_status(timeout=15)
        with self._lock:
            self._cached = res
            self._last_check_ts = time.monotonic()
            return dict(res)

    def get_status(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            has_cache = bool(self._cached)
        if force or not has_cache:
            return self.refresh(force=True)
        return self.refresh(force=False)


update_notifier = UpdateNotifierService()
