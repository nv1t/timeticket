"""Desktop entry point: runs TimeTicket in-process and shows it in a native window.

Bundled into a single Windows .exe with PyInstaller (see desktop/build.md). Data
lives under the user's local app-data folder so it works without admin rights
and survives reinstalls.
"""
from __future__ import annotations

import os
import secrets
import socket
import sys
import threading


def _app_data_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    path = os.path.join(base, "TimeTicket")
    os.makedirs(path, exist_ok=True)
    return path


def _persisted_secret_key(data_dir: str) -> str:
    path = os.path.join(data_dir, "secret_key")
    if os.path.exists(path):
        return open(path, encoding="utf-8").read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    if not getattr(sys, "frozen", False):
        # Running as a plain script (not a PyInstaller build): make the repo
        # root importable so `from app import create_app` below works.
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sys.path.insert(0, repo_root)

    data_dir = _app_data_dir()
    os.environ.setdefault("DATA_DIR", data_dir)
    os.environ.setdefault("SECRET_KEY", _persisted_secret_key(data_dir))

    # Must be set before `app` is imported so Config picks them up.
    from app import create_app  # noqa: E402

    flask_app = create_app()

    port = _free_port()
    server = threading.Thread(
        target=lambda: _serve(flask_app, port),
        daemon=True,
    )
    server.start()

    import webview

    window = webview.create_window("TimeTicket", f"http://127.0.0.1:{port}", width=1280, height=860)
    webview.start()
    os._exit(0)  # skip waiting on the daemon server thread


def _serve(flask_app, port: int) -> None:
    from waitress import serve

    serve(flask_app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    sys.exit(main())
