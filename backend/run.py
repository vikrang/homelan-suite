from __future__ import annotations

import os
import socket
import sys
import urllib.request
import webbrowser

import uvicorn

from .config import state_manager


def _is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def _is_homelan_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=1.5) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            return '"node_id"' in body and '"archives"' in body
    except Exception:
        return False


def pick_port(preferred: int) -> tuple[int, bool]:
    """Return (port, already_running_homelan)."""
    if _is_port_free(preferred):
        return preferred, False
    if _is_homelan_running(preferred):
        return preferred, True
    for candidate in range(preferred + 1, preferred + 50):
        if _is_port_free(candidate):
            return candidate, False
    raise RuntimeError(f"Could not find a free port near {preferred}")


def main() -> None:
    preferred = int(os.environ.get("HOMELAN_PORT") or state_manager.get("port", 8095) or 8095)
    no_open = "--no-open" in sys.argv or os.environ.get("HOMELAN_NO_OPEN") == "1"

    port, already_running = pick_port(preferred)
    if already_running:
        url = f"http://localhost:{port}"
        print(f"HomeLAN Suite is already running at {url}")
        if not no_open:
            webbrowser.open(url)
        return

    if port != preferred:
        print(f"Note: Port {preferred} is in use by another app; switching HomeLAN Suite to port {port}.")

    # Activate Git hooks (auto-refresh install files on commit/pull) + fast boot check
    try:
        from .setup_hub import check_and_update_from_git, ensure_git_hooks_installed

        ensure_git_hooks_installed()
        if os.environ.get("HOMELAN_SKIP_AUTO_PULL") != "1":
            upd = check_and_update_from_git(auto_restart=False, timeout=8)
            if upd.get("updated"):
                print(f"  [Auto-Update] {upd.get('message')}")
    except Exception:
        pass

    # Persist actual listening port so LAN discovery & UI sidebar match
    state_manager.state["port"] = port
    state_manager.save()

    ip = state_manager.get("ip", "127.0.0.1")
    print("")
    print("==================================================")
    print("  HomeLAN Suite is starting...")
    print(f"  Local URL : http://localhost:{port}")
    print(f"  LAN URL   : http://{ip}:{port}  (Phones / iPad / Laptops)")
    print("==================================================")
    print("")

    if not no_open:
        try:
            webbrowser.open(f"http://localhost:{port}")
        except Exception:
            pass

    uvicorn.run("backend.main:app", host="0.0.0.0", port=port, log_level="info")


if __name__ == "__main__":
    main()
