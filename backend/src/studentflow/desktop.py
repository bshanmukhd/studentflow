"""Start the packaged app: one local server on 127.0.0.1 (port 8000, else the next free one) and the browser.

Double-clicking again while it runs only opens the browser: two servers on one database would fail.
Quit is the header button (POST /api/quit), so there is no window or tray icon to keep alive.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import socket
import threading
import time
import urllib.request
import webbrowser

HOST = "127.0.0.1"
PORTS = range(int(os.environ.get("SF_PORT", 8000)), int(os.environ.get("SF_PORT", 8000)) + 20)  # SF_PORT: tests and a busy 8000
SERVER = None  # the running uvicorn.Server, for /api/quit


def _running(port: int) -> bool:
    """Is StudentFlow already answering on this port?"""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=1) as r:
            return json.load(r).get("app") == "studentflow"
    except Exception:  # noqa: BLE001 - nothing there, or something else
        return False


def _free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


def _log_to_file() -> None:
    from . import config

    h = logging.handlers.RotatingFileHandler(config.DATA_DIR / "studentflow.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(h)
    root.setLevel(logging.INFO)


def _open_when_ready(url: str) -> None:
    for _ in range(120):
        if _running(int(url.rsplit(":", 1)[1])):
            webbrowser.open(url + "/course")
            return
        time.sleep(0.5)


def main() -> None:
    global SERVER
    for port in PORTS:
        if _running(port):
            webbrowser.open(f"http://{HOST}:{port}/course")
            return
    port = next((p for p in PORTS if _free(p)), None)
    _log_to_file()
    log = logging.getLogger("studentflow.desktop")
    if port is None:
        log.error("No free port between %s and %s", PORTS[0], PORTS[-1])
        raise SystemExit(f"StudentFlow: ports {PORTS[0]}-{PORTS[-1]} are all in use. Close other programs and try again.")
    os.environ["SF_DESKTOP"] = "1"
    import uvicorn

    from . import __version__
    from .app import app

    log.info("StudentFlow %s on http://%s:%s", __version__, HOST, port)
    # no access log: request paths carry student IDs
    SERVER = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, access_log=False, log_config=None))
    threading.Thread(target=_open_when_ready, args=(f"http://{HOST}:{port}",), daemon=True).start()
    SERVER.run()
    log.info("StudentFlow stopped")


if __name__ == "__main__":
    main()
