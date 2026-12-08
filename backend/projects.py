from __future__ import annotations

import collections
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil
from fastapi import HTTPException

from .config import BASE_DIR, DATA_DIR, get_all_active_ipv4_interfaces, state_manager

PROJECT_LOGS_DIR = DATA_DIR / "logs"

SKIP_SCAN_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".idea",
    ".vscode",
    "dist",
    "build",
    ".next",
    ".nuxt",
    "target",
    "$recycle.bin",
    "system volume information",
}

_URL_PORT_RE = re.compile(
    r"(?:https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]|\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5}))|"
    r"(?:listening\s+(?:on|at)\s+(?:port\s+)?(?:https?://[^:\s]+:)?(\d{2,5}))|"
    r"(?:running\s+on\s+https?://[^:\s]+:(\d{2,5}))|"
    r"(?:--port[=\s]+(\d{2,5}))|"
    r"(?:-p\s+(\d{2,5}))",
    re.IGNORECASE,
)

_ENV_PORT_RE = re.compile(r"^\s*(?:PORT|APP_PORT|SERVER_PORT|VITE_PORT)\s*=\s*[\"']?(\d{2,5})[\"']?", re.MULTILINE)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _project_id_for_path(path: Path) -> str:
    norm = os.path.normcase(str(path.resolve()))
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", path.name).strip("-").lower()[:28] or "project"
    digest = hashlib.sha1(norm.encode("utf-8", errors="replace")).hexdigest()[:8]
    return f"proj_{slug}_{digest}"


def _pick_system_python() -> str:
    venv_dir = os.path.normcase(str(Path(sys.executable).parent))
    for name in ("python3", "python", "py"):
        found = shutil.which(name)
        if found and os.path.normcase(str(Path(found).parent)) != venv_dir:
            return found
    return sys.executable


def _find_project_venv_python(folder: Path) -> Path | None:
    for vname in (".venv", "venv", "env"):
        if os.name == "nt":
            cand = folder / vname / "Scripts" / "python.exe"
        else:
            cand = folder / vname / "bin" / "python"
        if cand.is_file():
            return cand
    return None


def _read_git_info_fast(folder: Path) -> dict[str, Any]:
    """Read branch & remote origin from .git files without spawning a subprocess."""
    git_dir = folder / ".git"
    if not git_dir.exists():
        return {"is_git": False, "branch": "", "remote": ""}
    if git_dir.is_file():
        # Worktree / submodule pointer
        try:
            txt = git_dir.read_text(encoding="utf-8", errors="ignore").strip()
            if txt.lower().startswith("gitdir:"):
                rel = txt.split(":", 1)[1].strip()
                git_dir = (folder / rel).resolve()
        except OSError:
            return {"is_git": True, "branch": "", "remote": ""}

    branch = ""
    head_file = git_dir / "HEAD"
    if head_file.is_file():
        try:
            head = head_file.read_text(encoding="utf-8", errors="ignore").strip()
            if head.startswith("ref:"):
                branch = head.split("/")[-1].strip()
            elif head:
                branch = head[:7]
        except OSError:
            pass

    remote = ""
    cfg_file = git_dir / "config"
    if cfg_file.is_file():
        try:
            cfg = cfg_file.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'\[remote\s+"origin"\][^\[]*?url\s*=\s*(.+)', cfg, re.DOTALL)
            if m:
                remote = m.group(1).strip().splitlines()[0].strip()
        except OSError:
            pass

    return {"is_git": True, "branch": branch, "remote": remote}


def _detect_env_port(folder: Path) -> int:
    for fname in (".env", ".env.local", ".env.development"):
        f = folder / fname
        if f.is_file():
            try:
                txt = f.read_text(encoding="utf-8", errors="ignore")[:8192]
                m = _ENV_PORT_RE.search(txt)
                if m:
                    p = int(m.group(1))
                    if 80 <= p <= 65535:
                        return p
            except (OSError, ValueError):
                pass
    return 0


def _extract_port_from_text(text: str) -> int:
    if not text:
        return 0
    for m in _URL_PORT_RE.finditer(text):
        for g in m.groups():
            if g:
                try:
                    p = int(g)
                    if 80 <= p <= 65535:
                        return p
                except ValueError:
                    pass
    return 0


def _detect_tailscale_ip() -> str:
    for info in get_all_active_ipv4_interfaces():
        ip = info.get("ip", "")
        iface = (info.get("interface") or "").lower()
        if "tailscale" in iface or ip.startswith("100."):
            parts = ip.split(".")
            if len(parts) == 4:
                try:
                    second = int(parts[1])
                    if parts[0] == "100" and 64 <= second <= 127:
                        return ip
                except ValueError:
                    pass
    return ""


def get_runtime_capabilities() -> dict[str, Any]:
    """Inspect installed Python, Node.js, Git, and network addresses on this PC."""
    py = _pick_system_python()
    node = shutil.which("node") or ""
    npm = shutil.which("npm") or ""
    pnpm = shutil.which("pnpm") or ""
    yarn = shutil.which("yarn") or ""
    git = shutil.which("git") or ""
    gh = shutil.which("gh") or ""
    return {
        "os": platform.system(),
        "python": py,
        "has_python": bool(py),
        "node": node,
        "has_node": bool(node),
        "npm": npm,
        "has_npm": bool(npm),
        "has_pnpm": bool(pnpm),
        "has_yarn": bool(yarn),
        "git": git,
        "has_git": bool(git),
        "has_gh": bool(gh),
        "lan_ip": state_manager.get("ip", "127.0.0.1"),
        "tailscale_ip": _detect_tailscale_ip(),
        "homelan_port": int(state_manager.get("port", 8095)),
    }


def detect_project_metadata(folder: Path) -> dict[str, Any]:
    """Inspect a directory and infer Python / Node.js stack, commands, ports, and scripts."""
    folder = folder.resolve()
    git_info = _read_git_info_fast(folder)
    env_port = _detect_env_port(folder)

    pkg_json_path = folder / "package.json"
    req_txt_path = folder / "requirements.txt"
    pyproject_path = folder / "pyproject.toml"
    manage_py_path = folder / "manage.py"
    venv_py = _find_project_venv_python(folder)

    has_node = pkg_json_path.is_file()
    py_entries = [
        name for name in (
            "app.py",
            "main.py",
            "server.py",
            "run.py",
            "index.py",
            "bot.py",
            "dashboard.py",
            "scanner.py",
            "backend/run.py",
            "backend/main.py",
            "backend/app.py",
            "src/main.py",
            "src/app.py",
        )
        if (folder / name).is_file()
    ]
    has_python = bool(
        req_txt_path.is_file()
        or pyproject_path.is_file()
        or manage_py_path.is_file()
        or venv_py
        or py_entries
    )

    node_scripts: dict[str, str] = {}
    node_deps: set[str] = set()
    node_pm = "npm"
    if (folder / "pnpm-lock.yaml").is_file() and shutil.which("pnpm"):
        node_pm = "pnpm"
    elif (folder / "yarn.lock").is_file() and shutil.which("yarn"):
        node_pm = "yarn"

    node_cmd = ""
    node_port = 0
    node_framework = ""
    if has_node:
        try:
            pkg = json.loads(pkg_json_path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(pkg.get("scripts"), dict):
                node_scripts = {str(k): str(v) for k, v in pkg["scripts"].items()}
            for dep_key in ("dependencies", "devDependencies"):
                if isinstance(pkg.get(dep_key), dict):
                    node_deps.update(k.lower() for k in pkg[dep_key].keys())

            preferred_script = ""
            for cand in ("dev", "start", "serve", "preview"):
                if cand in node_scripts:
                    preferred_script = cand
                    break

            if preferred_script:
                raw_script = node_scripts[preferred_script]
                low_script = raw_script.lower()
                base_run = f"{node_pm} run {preferred_script}" if node_pm != "npm" or preferred_script != "start" else "npm start"
                if "vite" in low_script or "vite" in node_deps:
                    node_framework = "Vite"
                    node_port = _extract_port_from_text(raw_script) or env_port or 5173
                    node_cmd = f"{base_run} -- --host 0.0.0.0" if "--host" not in low_script else base_run
                elif "next" in low_script or "next" in node_deps:
                    node_framework = "Next.js"
                    node_port = _extract_port_from_text(raw_script) or env_port or 3000
                    node_cmd = f"{base_run} -- -H 0.0.0.0" if ("-H" not in raw_script and "--hostname" not in low_script) else base_run
                elif "astro" in low_script or "astro" in node_deps:
                    node_framework = "Astro"
                    node_port = _extract_port_from_text(raw_script) or env_port or 4321
                    node_cmd = f"{base_run} -- --host 0.0.0.0" if "--host" not in low_script else base_run
                else:
                    node_framework = "Express/Node" if "express" in node_deps else "Node.js"
                    node_port = _extract_port_from_text(raw_script) or env_port or 3000
                    node_cmd = base_run
            else:
                main_file = str(pkg.get("main") or "")
                if main_file and (folder / main_file).is_file():
                    node_cmd = f"node {main_file}"
                    node_port = env_port or 3000
                    node_framework = "Node.js"
                else:
                    for jf in ("index.js", "server.js", "app.js", "main.js"):
                        if (folder / jf).is_file():
                            node_cmd = f"node {jf}"
                            node_port = env_port or 3000
                            node_framework = "Node.js"
                            break
        except (OSError, json.JSONDecodeError):
            pass

    py_cmd = ""
    py_port = 0
    py_framework = ""
    py_bin = f'"{venv_py}"' if venv_py else ("python" if os.name == "nt" else "python3")

    if has_python:
        req_text = ""
        for rf in (req_txt_path, pyproject_path):
            if rf.is_file():
                try:
                    req_text += "\n" + rf.read_text(encoding="utf-8", errors="ignore").lower()
                except OSError:
                    pass

        first_entry_text = ""
        primary_py = py_entries[0] if py_entries else ""
        if primary_py:
            try:
                first_entry_text = (folder / primary_py).read_text(encoding="utf-8", errors="ignore")[:8192]
            except OSError:
                pass

        if (folder / "backend" / "run.py").is_file() and (folder / "backend" / "__init__.py").is_file():
            py_framework = "Python App"
            py_cmd = f"{py_bin} -m backend.run"
            py_port = env_port or _extract_port_from_text(first_entry_text) or 8000
        elif manage_py_path.is_file():
            py_framework = "Django"
            py_port = env_port or 8000
            py_cmd = f"{py_bin} manage.py runserver 0.0.0.0:{py_port}"
        elif "streamlit" in req_text or "import streamlit" in first_entry_text.lower():
            py_framework = "Streamlit"
            py_port = env_port or 8501
            target = primary_py or "app.py"
            py_cmd = f"{py_bin} -m streamlit run {target} --server.address 0.0.0.0 --server.port {py_port} --server.headless true"
        elif "fastapi" in req_text or "uvicorn" in req_text or "FastAPI(" in first_entry_text:
            py_framework = "FastAPI"
            py_port = env_port or _extract_port_from_text(first_entry_text) or 8000
            if primary_py and "uvicorn.run" in first_entry_text:
                py_cmd = f"{py_bin} {primary_py}"
            elif primary_py:
                mod = primary_py.replace("\\", "/").removesuffix(".py").replace("/", ".")
                py_cmd = f"{py_bin} -m uvicorn {mod}:app --host 0.0.0.0 --port {py_port}"
            else:
                py_cmd = f"{py_bin} -m uvicorn main:app --host 0.0.0.0 --port {py_port}"
        elif "flask" in req_text or "Flask(" in first_entry_text:
            py_framework = "Flask"
            py_port = env_port or _extract_port_from_text(first_entry_text) or 5000
            if primary_py:
                py_cmd = f"{py_bin} {primary_py}"
            else:
                py_cmd = f"{py_bin} -m flask run --host=0.0.0.0 --port={py_port}"
        elif primary_py:
            py_framework = "Python"
            py_port = env_port or _extract_port_from_text(first_entry_text) or 0
            py_cmd = f"{py_bin} {primary_py}"

    # Check explicit launcher scripts
    launcher_scripts: list[str] = []
    for sname in (
        "start-windows.bat",
        "start.bat",
        "run.bat",
        "start-linux.sh",
        "start.sh",
        "run.sh",
    ):
        if (folder / sname).is_file():
            launcher_scripts.append(sname)

    # Candidate commands list for easy UI selection
    suggested_commands: list[dict[str, str]] = []
    if py_cmd:
        suggested_commands.append({"label": f"{py_framework or 'Python'} (Default)", "command": py_cmd})
    if node_cmd:
        suggested_commands.append({"label": f"{node_framework or 'Node.js'} (Default)", "command": node_cmd})
    for sk, sv in list(node_scripts.items())[:8]:
        c = f"{node_pm} run {sk}"
        if not any(x["command"] == c for x in suggested_commands):
            suggested_commands.append({"label": f"{node_pm}: {sk} ({sv[:36]})", "command": c})
    for sc in launcher_scripts:
        if os.name == "nt" and sc.endswith(".bat"):
            suggested_commands.append({"label": f"Script: {sc}", "command": sc})
        elif os.name != "nt" and sc.endswith(".sh"):
            suggested_commands.append({"label": f"Script: {sc}", "command": f"bash {sc}"})

    # Determine overall kind, default command, install command, and default port
    if has_python and has_node:
        kind = "fullstack"
        frameworks = [f for f in (py_framework, node_framework) if f]
    elif has_python:
        kind = "python"
        frameworks = [py_framework] if py_framework else ["Python"]
    elif has_node:
        kind = "node"
        frameworks = [node_framework] if node_framework else ["Node.js"]
    elif launcher_scripts:
        kind = "script"
        frameworks = ["Script"]
    else:
        kind = "other"
        frameworks = []

    default_cmd = py_cmd or node_cmd
    if not default_cmd and launcher_scripts:
        for sc in launcher_scripts:
            if (os.name == "nt" and sc.endswith(".bat")) or (os.name != "nt" and sc.endswith(".sh")):
                default_cmd = sc if sc.endswith(".bat") else f"bash {sc}"
                break

    default_port = py_port or node_port or env_port

    install_parts: list[str] = []
    if req_txt_path.is_file():
        install_parts.append(f"{py_bin} -m pip install -r requirements.txt")
    if has_node:
        install_parts.append(f"{node_pm} install")
    default_install = " && ".join(install_parts)

    is_project = bool(has_python or has_node or git_info["is_git"] or launcher_scripts)

    return {
        "id": _project_id_for_path(folder),
        "name": folder.name,
        "path": str(folder),
        "is_project": is_project,
        "kind": kind,
        "frameworks": frameworks,
        "has_python": has_python,
        "has_node": has_node,
        "has_venv": bool(venv_py),
        "is_git": git_info["is_git"],
        "git_branch": git_info["branch"],
        "git_remote": git_info["remote"],
        "command": default_cmd,
        "install_command": default_install,
        "port": default_port,
        "url_path": "/",
        "auto_host_bind": True,
        "node_scripts": node_scripts,
        "suggested_commands": suggested_commands,
    }


def suggest_project_roots() -> list[str]:
    """Return existing common project directories on this PC that aren't already configured."""
    home = Path.home()
    candidates = [
        home / "projects",
        home / "Projects",
        home / "dev",
        home / "Dev",
        home / "code",
        home / "Code",
        home / "repos",
        home / "GitHub",
        home / "Documents" / "GitHub",
        BASE_DIR.parent,
    ]
    if os.name == "nt":
        for drv in ("C:", "D:", "E:"):
            for sub in ("Projects", "projects", "Dev", "GitHub", "Code"):
                candidates.append(Path(f"{drv}\\{sub}"))

    configured = {os.path.normcase(r) for r in state_manager.list_project_roots()}
    seen: set[str] = set()
    found: list[str] = []
    for c in candidates:
        try:
            if not c.is_dir():
                continue
            res = str(c.resolve())
            norm = os.path.normcase(res)
            if norm in configured or norm in seen:
                continue
            seen.add(norm)
            found.append(res)
        except OSError:
            continue
    return found[:8]


@dataclass
class ManagedProcess:
    project_id: str
    name: str
    path: str
    command: str
    proc: subprocess.Popen[str]
    configured_port: int = 0
    detected_port: int = 0
    started_at: float = field(default_factory=time.time)
    started_iso: str = field(default_factory=_utc_now)
    stopped_at: float | None = None
    returncode: int | None = None
    logs: collections.deque[str] = field(default_factory=lambda: collections.deque(maxlen=1500))
    log_file: Path | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def is_running(self) -> bool:
        rc = self.proc.poll()
        if rc is not None and self.returncode is None:
            self.returncode = rc
            self.stopped_at = time.time()
        return rc is None

    def append_line(self, line: str) -> None:
        cleaned = line.rstrip("\r\n")
        ts = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{ts}] {cleaned}"
        with self.lock:
            self.logs.append(formatted)
            if not self.detected_port:
                p = _extract_port_from_text(cleaned)
                if p:
                    self.detected_port = p
            elif "listening" in cleaned.lower() or "http://" in cleaned.lower():
                p = _extract_port_from_text(cleaned)
                if p:
                    self.detected_port = p
        if self.log_file:
            try:
                with open(self.log_file, "a", encoding="utf-8", errors="replace") as fp:
                    fp.write(formatted + "\n")
            except OSError:
                pass


def _probe_process_tree_port(pid: int) -> int:
    """Inspect listening TCP ports owned by `pid` or any of its descendant processes."""
    try:
        root = psutil.Process(pid)
        procs = [root, *root.children(recursive=True)]
    except (psutil.Error, OSError):
        return 0

    found_ports: list[int] = []
    for p in procs:
        try:
            conns = p.net_connections(kind="tcp")
        except (psutil.Error, OSError):
            try:
                conns = p.connections(kind="tcp")
            except (psutil.Error, OSError):
                continue
        for c in conns:
            if c.status == psutil.CONN_LISTEN and c.laddr:
                port = int(c.laddr.port)
                if 80 <= port <= 65535 and port != int(state_manager.get("port", 8095)):
                    found_ports.append(port)
    if not found_ports:
        return 0
    # Prefer common dev/web server ports first
    preferred = {3000, 3001, 4173, 4200, 5000, 5173, 5174, 8000, 8001, 8080, 8081, 8501, 8888, 9000}
    for port in found_ports:
        if port in preferred:
            return port
    return found_ports[0]


def _terminate_process_tree(proc: subprocess.Popen[Any], timeout: float = 4.0) -> None:
    """Cleanly stop a process and all its spawned child processes on Windows and Linux."""
    pid = proc.pid
    children: list[psutil.Process] = []
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
    except (psutil.Error, OSError):
        parent = None

    # Gentle termination first
    for ch in reversed(children):
        try:
            ch.terminate()
        except (psutil.Error, OSError):
            pass

    if os.name != "nt":
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.terminate()
            except OSError:
                pass
    else:
        try:
            proc.terminate()
        except OSError:
            pass

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        time.sleep(0.15)

    # Force-kill stragglers
    if proc.poll() is None:
        if os.name != "nt":
            try:
                os.killpg(os.getpgid(pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            proc.kill()
        except OSError:
            pass

    for ch in children:
        try:
            if ch.is_running():
                ch.kill()
        except (psutil.Error, OSError):
            pass


class ProjectManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._processes: dict[str, ManagedProcess] = {}

    def _build_catalog(self) -> dict[str, dict[str, Any]]:
        """Discover projects from all configured roots and merge saved overrides/custom entries."""
        catalog: dict[str, dict[str, Any]] = {}
        path_to_id: dict[str, str] = {}

        # 1. Scan configured project roots
        roots = state_manager.list_project_roots()
        for root_str in roots:
            root_path = Path(root_str)
            if not root_path.is_dir():
                continue
            # Check if the root itself is a single project
            self_meta = detect_project_metadata(root_path)
            subfolders: list[Path] = []
            try:
                for entry in sorted(os.scandir(root_path), key=lambda e: e.name.lower()):
                    if entry.name.startswith(".") or entry.name.lower() in SKIP_SCAN_DIRS:
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=True):
                            subfolders.append(Path(entry.path))
                    except OSError:
                        continue
            except (PermissionError, OSError):
                continue

            added_children = 0
            for sub in subfolders:
                meta = detect_project_metadata(sub)
                if not meta["is_project"]:
                    continue
                norm = os.path.normcase(meta["path"])
                if norm in path_to_id:
                    continue
                meta["source"] = "discovered"
                meta["root"] = str(root_path)
                meta["env"] = {}
                meta["notes"] = ""
                catalog[meta["id"]] = meta
                path_to_id[norm] = meta["id"]
                added_children += 1

            # If no child projects were found and the root itself is a project, include it directly
            if added_children == 0 and self_meta["is_project"]:
                norm = os.path.normcase(self_meta["path"])
                if norm not in path_to_id:
                    self_meta["source"] = "discovered"
                    self_meta["root"] = str(root_path)
                    self_meta["env"] = {}
                    self_meta["notes"] = ""
                    catalog[self_meta["id"]] = self_meta
                    path_to_id[norm] = self_meta["id"]

        # 2. Merge saved / manually added projects
        for saved in state_manager.list_saved_projects():
            sp = Path(saved.get("path", "")) if saved.get("path") else None
            norm = os.path.normcase(str(sp.resolve())) if sp and sp.exists() else os.path.normcase(saved.get("path", ""))
            existing_id = path_to_id.get(norm) or (saved.get("id") if saved.get("id") in catalog else None)

            if existing_id and existing_id in catalog:
                entry = catalog[existing_id]
                entry["saved_id"] = saved.get("id", existing_id)
                entry["has_overrides"] = True
                if saved.get("name"):
                    entry["name"] = saved["name"]
                if saved.get("command"):
                    entry["command"] = saved["command"]
                if saved.get("install_command"):
                    entry["install_command"] = saved["install_command"]
                if saved.get("port"):
                    entry["port"] = int(saved["port"])
                if saved.get("url_path"):
                    entry["url_path"] = saved["url_path"]
                if "auto_host_bind" in saved:
                    entry["auto_host_bind"] = bool(saved["auto_host_bind"])
                if saved.get("env"):
                    entry["env"] = dict(saved["env"])
                if saved.get("notes"):
                    entry["notes"] = saved["notes"]
            elif sp and sp.is_dir():
                meta = detect_project_metadata(sp)
                pid = saved.get("id") or meta["id"]
                meta["id"] = pid
                meta["saved_id"] = pid
                meta["source"] = "manual"
                meta["has_overrides"] = True
                if saved.get("name"):
                    meta["name"] = saved["name"]
                if saved.get("kind"):
                    meta["kind"] = saved["kind"]
                if saved.get("command"):
                    meta["command"] = saved["command"]
                if saved.get("install_command"):
                    meta["install_command"] = saved["install_command"]
                if saved.get("port"):
                    meta["port"] = int(saved["port"])
                if saved.get("url_path"):
                    meta["url_path"] = saved["url_path"]
                meta["auto_host_bind"] = bool(saved.get("auto_host_bind", True))
                meta["env"] = dict(saved.get("env") or {})
                meta["notes"] = saved.get("notes", "")
                catalog[pid] = meta
                path_to_id[norm] = pid

        return catalog

    def _enrich_runtime(self, entry: dict[str, Any], host_ip: str) -> dict[str, Any]:
        pid = entry["id"]
        with self._lock:
            mp = self._processes.get(pid)

        out = dict(entry)
        active_port = int(entry.get("port") or 0)
        if mp is not None:
            running = mp.is_running()
            if running:
                if not mp.detected_port:
                    probed = _probe_process_tree_port(mp.proc.pid)
                    if probed:
                        mp.detected_port = probed
                active_port = mp.detected_port or mp.configured_port or active_port
                out["status"] = "running"
                out["pid"] = mp.proc.pid
                out["started_at"] = mp.started_iso
                out["uptime_sec"] = int(max(0, time.time() - mp.started_at))
                out["returncode"] = None
                out["active_command"] = mp.command
            else:
                out["status"] = "error" if (mp.returncode not in (0, None)) else "exited"
                out["pid"] = None
                out["started_at"] = mp.started_iso
                out["uptime_sec"] = 0
                out["returncode"] = mp.returncode
                out["active_command"] = mp.command
            with mp.lock:
                out["log_lines"] = len(mp.logs)
        else:
            out["status"] = "stopped"
            out["pid"] = None
            out["started_at"] = ""
            out["uptime_sec"] = 0
            out["returncode"] = None
            out["active_command"] = entry.get("command", "")
            out["log_lines"] = 0

        out["active_port"] = active_port
        url_path = entry.get("url_path") or "/"
        if not url_path.startswith("/"):
            url_path = "/" + url_path
        out["open_url"] = f"http://{host_ip}:{active_port}{url_path}" if active_port else ""
        out["proxy_url"] = f"/api/projects/{pid}/proxy{url_path}" if active_port else ""
        return out

    def list_projects(self, request_host: str = "") -> dict[str, Any]:
        caps = get_runtime_capabilities()
        host_ip = request_host or caps["lan_ip"] or "127.0.0.1"
        catalog = self._build_catalog()
        projects = [self._enrich_runtime(entry, host_ip) for entry in catalog.values()]
        # Sort: running first, then alphabetically
        projects.sort(key=lambda p: (0 if p["status"] == "running" else 1, p["name"].lower()))
        running_count = sum(1 for p in projects if p["status"] == "running")
        return {
            "projects": projects,
            "running_count": running_count,
            "total_count": len(projects),
            "roots": state_manager.list_project_roots(),
            "suggested_roots": suggest_project_roots(),
            "capabilities": caps,
        }

    def get_project_or_404(self, project_id: str) -> dict[str, Any]:
        catalog = self._build_catalog()
        entry = catalog.get(project_id)
        if not entry:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
        return entry

    def get_active_port(self, project_id: str) -> int:
        with self._lock:
            mp = self._processes.get(project_id)
        if mp and mp.is_running():
            if not mp.detected_port:
                probed = _probe_process_tree_port(mp.proc.pid)
                if probed:
                    mp.detected_port = probed
            if mp.detected_port:
                return mp.detected_port
            if mp.configured_port:
                return mp.configured_port
        entry = self.get_project_or_404(project_id)
        return int(entry.get("port") or 0)

    def _spawn(
        self,
        project_id: str,
        name: str,
        folder: Path,
        command: str,
        port: int = 0,
        auto_host_bind: bool = True,
        extra_env: dict[str, str] | None = None,
    ) -> ManagedProcess:
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["BROWSER"] = "none"  # Prevent React/Vite/CRA from opening desktop browser tabs on the PC
        env["HOMELAN_NO_OPEN"] = "1"

        # Prepend project's virtualenv to PATH so `python`, `uvicorn`, `streamlit`, `flask`, `pip` resolve cleanly
        venv_py = _find_project_venv_python(folder)
        if venv_py:
            venv_bin = str(venv_py.parent)
            env["VIRTUAL_ENV"] = str(venv_py.parent.parent)
            env["PATH"] = venv_bin + os.pathsep + env.get("PATH", "")

        if auto_host_bind:
            env.setdefault("HOST", "0.0.0.0")
            env.setdefault("FLASK_RUN_HOST", "0.0.0.0")
            env.setdefault("STREAMLIT_SERVER_ADDRESS", "0.0.0.0")
            env.setdefault("STREAMLIT_SERVER_HEADLESS", "true")

        if port:
            env.setdefault("PORT", str(port))

        for k, v in (extra_env or {}).items():
            if k:
                env[str(k)] = str(v)

        PROJECT_LOGS_DIR.mkdir(parents=True, exist_ok=True)
        safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", project_id)
        log_file = PROJECT_LOGS_DIR / f"{safe_id}.log"

        popen_kwargs: dict[str, Any] = {
            "cwd": str(folder),
            "env": env,
            "shell": True,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            )
        else:
            popen_kwargs["start_new_session"] = True

        try:
            proc = subprocess.Popen(command, **popen_kwargs)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Failed to start command: {exc}") from exc

        mp = ManagedProcess(
            project_id=project_id,
            name=name,
            path=str(folder),
            command=command,
            proc=proc,
            configured_port=port or _extract_port_from_text(command),
            log_file=log_file,
        )
        mp.append_line(f"=== Started '{name}' in {folder} ===")
        mp.append_line(f"$ {command}")

        def _reader() -> None:
            try:
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    mp.append_line(raw_line)
            except Exception as exc:
                mp.append_line(f"[HomeLAN] Log reader error: {exc}")
            finally:
                rc = proc.wait()
                mp.returncode = rc
                mp.stopped_at = time.time()
                mp.append_line(f"=== Process exited with code {rc} ===")

        t = threading.Thread(target=_reader, name=f"proj-log-{safe_id}", daemon=True)
        t.start()
        return mp

    def start_project(
        self,
        project_id: str,
        command_override: str = "",
        port_override: int = 0,
        request_host: str = "",
    ) -> dict[str, Any]:
        entry = self.get_project_or_404(project_id)
        folder = Path(entry["path"])
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail=f"Project folder no longer exists: {folder}")

        cmd = (command_override or entry.get("command") or "").strip()
        if not cmd:
            raise HTTPException(
                status_code=400,
                detail="No start command configured for this project. Click Configure to set a Python or Node.js start command.",
            )

        port = int(port_override or entry.get("port") or _extract_port_from_text(cmd) or 0)

        with self._lock:
            existing = self._processes.get(project_id)
            if existing and existing.is_running():
                raise HTTPException(status_code=409, detail=f"Project '{entry['name']}' is already running (PID {existing.proc.pid})")

            mp = self._spawn(
                project_id=project_id,
                name=entry["name"],
                folder=folder,
                command=cmd,
                port=port,
                auto_host_bind=bool(entry.get("auto_host_bind", True)),
                extra_env=entry.get("env") or {},
            )
            self._processes[project_id] = mp

        # Brief pause so fast failures or immediate listening ports show up right away
        time.sleep(0.45)
        host_ip = request_host or state_manager.get("ip", "127.0.0.1")
        return {
            "status": "started",
            "project": self._enrich_runtime(entry, host_ip),
        }

    def stop_project(self, project_id: str, request_host: str = "") -> dict[str, Any]:
        entry = self.get_project_or_404(project_id)
        with self._lock:
            mp = self._processes.get(project_id)

        if mp and mp.is_running():
            mp.append_line("=== Stopping process (requested from HomeLAN Projects Hub) ===")
            _terminate_process_tree(mp.proc)
            mp.returncode = mp.proc.poll()
            mp.stopped_at = time.time()

        host_ip = request_host or state_manager.get("ip", "127.0.0.1")
        return {
            "status": "stopped",
            "project": self._enrich_runtime(entry, host_ip),
        }

    def restart_project(self, project_id: str, request_host: str = "") -> dict[str, Any]:
        self.stop_project(project_id, request_host=request_host)
        time.sleep(0.25)
        return self.start_project(project_id, request_host=request_host)

    def get_logs(self, project_id: str, tail: int = 400, request_host: str = "") -> dict[str, Any]:
        entry = self.get_project_or_404(project_id)
        tail = max(20, min(int(tail or 400), 1500))
        with self._lock:
            mp = self._processes.get(project_id)

        lines: list[str] = []
        if mp is not None:
            with mp.lock:
                lines = list(mp.logs)[-tail:]
        else:
            safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", project_id)
            log_file = PROJECT_LOGS_DIR / f"{safe_id}.log"
            if log_file.is_file():
                try:
                    lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-tail:]
                except OSError:
                    pass

        host_ip = request_host or state_manager.get("ip", "127.0.0.1")
        return {
            "project": self._enrich_runtime(entry, host_ip),
            "lines": lines,
            "text": "\n".join(lines),
        }

    def clear_logs(self, project_id: str) -> dict[str, Any]:
        self.get_project_or_404(project_id)
        with self._lock:
            mp = self._processes.get(project_id)
            if mp is not None:
                with mp.lock:
                    mp.logs.clear()
        return {"cleared": True}

    def git_pull(self, project_id: str) -> dict[str, Any]:
        entry = self.get_project_or_404(project_id)
        folder = Path(entry["path"])
        if not (folder / ".git").exists():
            raise HTTPException(status_code=400, detail="This project folder is not a Git repository")
        git = shutil.which("git")
        if not git:
            raise HTTPException(status_code=400, detail="git is not installed on this PC")

        try:
            proc = subprocess.run(
                [git, "pull", "--ff-only"],
                cwd=str(folder),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="git pull timed out after 90s") from exc

        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        if proc.returncode != 0:
            raise HTTPException(status_code=400, detail=output or f"git pull failed (exit {proc.returncode})")
        return {"status": "ok", "output": output or "Already up to date."}

    def install_dependencies(self, project_id: str, command_override: str = "") -> dict[str, Any]:
        entry = self.get_project_or_404(project_id)
        folder = Path(entry["path"])
        cmd = (command_override or entry.get("install_command") or "").strip()
        if not cmd:
            raise HTTPException(status_code=400, detail="No install command detected (no requirements.txt or package.json)")

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        venv_py = _find_project_venv_python(folder)
        if venv_py:
            env["VIRTUAL_ENV"] = str(venv_py.parent.parent)
            env["PATH"] = str(venv_py.parent) + os.pathsep + env.get("PATH", "")

        try:
            proc = subprocess.run(
                cmd,
                shell=True,
                cwd=str(folder),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="Dependency install timed out after 5 minutes") from exc

        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        if len(output) > 120_000:
            output = output[-120_000:]
        if proc.returncode != 0:
            raise HTTPException(status_code=400, detail=output or f"Install failed (exit {proc.returncode})")
        return {"status": "ok", "command": cmd, "output": output or "Dependencies installed successfully."}

    def clone_repository(self, repo_url: str, target_root: str = "") -> dict[str, Any]:
        raw = repo_url.strip()
        if not raw:
            raise HTTPException(status_code=400, detail="Repository URL or owner/repo is required")
        # Support owner/repo shorthand (e.g. vikrang/NSE-Scanner-Hub)
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", raw):
            clone_url = f"https://github.com/{raw}.git"
        elif raw.startswith(("https://", "http://", "git@", "ssh://")):
            clone_url = raw
        else:
            raise HTTPException(status_code=400, detail="Provide a full Git URL (https://...) or GitHub shorthand (owner/repo)")

        git = shutil.which("git")
        if not git:
            raise HTTPException(status_code=400, detail="git is not installed on this PC")

        roots = state_manager.list_project_roots()
        dest_root = Path(target_root.strip()).expanduser().resolve() if target_root.strip() else (
            Path(roots[0]) if roots else (Path.home() / "projects")
        )
        dest_root.mkdir(parents=True, exist_ok=True)
        state_manager.add_project_root(str(dest_root))

        repo_name = clone_url.rstrip("/").split("/")[-1]
        if repo_name.endswith(".git"):
            repo_name = repo_name[:-4]
        dest_dir = dest_root / repo_name

        if dest_dir.exists():
            # Pull instead of failing if already cloned
            try:
                proc = subprocess.run(
                    [git, "pull", "--ff-only"],
                    cwd=str(dest_dir),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=120,
                )
            except subprocess.TimeoutExpired as exc:
                raise HTTPException(status_code=504, detail="git pull timed out") from exc
            output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            if proc.returncode != 0:
                raise HTTPException(status_code=400, detail=output or "Folder already exists and git pull failed")
            return {"status": "pulled", "path": str(dest_dir), "output": output or "Updated existing repo."}

        try:
            proc = subprocess.run(
                [git, "clone", clone_url, str(dest_dir)],
                cwd=str(dest_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="git clone timed out after 180s") from exc

        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        if proc.returncode != 0:
            raise HTTPException(status_code=400, detail=output or f"git clone failed (exit {proc.returncode})")
        return {"status": "cloned", "path": str(dest_dir), "output": output or f"Cloned into {dest_dir}"}

    def stop_all(self) -> None:
        with self._lock:
            procs = list(self._processes.values())
        for mp in procs:
            if mp.is_running():
                try:
                    _terminate_process_tree(mp.proc, timeout=2.0)
                except Exception:
                    pass


project_manager = ProjectManager()
