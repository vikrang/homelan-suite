#!/usr/bin/env python3
"""
HomeLAN Suite — Automatic Install Files Refresher.

Triggered automatically by Git hooks (post-commit, post-merge, post-checkout)
and by HomeLAN's 1-click updater whenever any Git modification happens on a machine:
  1. Rebuilds `dist/homelan-suite-latest.zip` stamped with the exact Git commit & timestamp.
  2. Writes `data/install-manifest.json` with the latest commit & refreshed install file metadata.
  3. Refreshes any installed local Auto-Start launcher (Windows Startup VBS / Linux systemd user unit).
  4. Syncs `.venv` Python dependencies if `requirements.txt` changed since the last sync.

Never modifies tracked Git files so `git status` stays completely clean.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _pick_venv_python() -> Path:
    candidates = [
        BASE_DIR / ".venv" / "Scripts" / "python.exe",
        BASE_DIR / ".venv" / "bin" / "python",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return Path(sys.executable)


def refresh_all(quiet: bool = False) -> dict:
    from backend.setup_hub import (
        create_suite_bundle_zip,
        get_autostart_status,
        get_git_status,
        install_autostart,
    )

    git_info = get_git_status()
    actions: list[str] = []

    # 1. Rebuild ready-to-deploy installer bundle at dist/homelan-suite-latest.zip
    dist_dir = BASE_DIR / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    bundle_dst = dist_dir / "homelan-suite-latest.zip"
    tmp_zip = create_suite_bundle_zip()
    try:
        tmp_zip.replace(bundle_dst)
        actions.append(f"Rebuilt {bundle_dst.relative_to(BASE_DIR)} ({bundle_dst.stat().st_size} bytes)")
    except Exception:
        import shutil

        shutil.move(str(tmp_zip), str(bundle_dst))
        actions.append(f"Rebuilt {bundle_dst.relative_to(BASE_DIR)}")

    # 2. Refresh installed user Auto-Start launcher if already installed on this PC
    try:
        auto = get_autostart_status()
        if auto.get("user_startup_installed") or auto.get("user_service_installed"):
            install_autostart()
            actions.append("Refreshed installed Auto-Start launcher")
    except Exception:
        pass

    # 3. Sync requirements.txt into .venv only when requirements.txt hash changed
    req_file = BASE_DIR / "requirements.txt"
    stamp_file = BASE_DIR / "data" / ".req_sha256"
    if req_file.is_file():
        req_hash = _file_sha256(req_file)
        prev_hash = stamp_file.read_text(encoding="utf-8").strip() if stamp_file.is_file() else ""
        if req_hash != prev_hash:
            py_exe = _pick_venv_python()
            try:
                p = subprocess.run(
                    [str(py_exe), "-m", "pip", "install", "-q", "-r", str(req_file)],
                    cwd=str(BASE_DIR),
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                if p.returncode == 0:
                    stamp_file.parent.mkdir(parents=True, exist_ok=True)
                    stamp_file.write_text(req_hash, encoding="utf-8")
                    actions.append("Synced Python dependencies from requirements.txt")
            except Exception:
                pass

    # 4. Record manifest under data/install-manifest.json
    manifest = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "git": git_info,
        "bundle_path": str(bundle_dst),
        "bundle_size": bundle_dst.stat().st_size if bundle_dst.is_file() else 0,
        "actions": actions,
    }
    manifest_file = BASE_DIR / "data" / "install-manifest.json"
    manifest_file.parent.mkdir(parents=True, exist_ok=True)
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if not quiet:
        commit_tag = git_info.get("commit") or "local"
        print(f"[HomeLAN] Install files refreshed for {commit_tag}: " + "; ".join(actions))
    return manifest


if __name__ == "__main__":
    refresh_all(quiet="--quiet" in sys.argv)
