"""FastAPI application. Serves the API under /api and the built frontend under /."""

from __future__ import annotations

import os
import platform
import threading
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, config, db
from .api import conformance, course, datasets, kpis, mining, pipelines, rootcause, sap, selfcheck, students, uploads

app = FastAPI(title="StudentFlow", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(uploads.router)
app.include_router(datasets.router)
app.include_router(mining.router)
app.include_router(kpis.router)
app.include_router(conformance.router)
app.include_router(students.router)
app.include_router(pipelines.router)
app.include_router(rootcause.router)
app.include_router(selfcheck.router)
app.include_router(sap.router)
app.include_router(course.router)


@app.on_event("startup")
def _startup() -> None:
    db.connect()
    from .selfcheck import startup_warnings

    startup_warnings()
    if not os.environ.get("SF_NO_WARM") and not os.environ.get("SF_NO_SCHEDULER"):
        from .liveload import start_scheduler

        start_scheduler()


def _desktop() -> bool:
    return bool(os.environ.get("SF_DESKTOP"))


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "app": "studentflow", "version": __version__, "desktop": _desktop()}


@app.post("/api/quit")
def quit_app() -> dict[str, bool]:
    """Packaged app only: stop the server (the header's Quit button)."""
    if not _desktop():
        raise HTTPException(404)
    from . import desktop

    threading.Timer(0.3, lambda: setattr(desktop.SERVER, "should_exit", True)).start()
    return {"stopping": True}


@app.get("/api/diagnostics", response_class=PlainTextResponse)
def diagnostics() -> str:
    """For "Copy diagnostics": versions, paths, connection states and the end of the log. No passwords, hosts or users."""
    from . import liveload
    from .api.sap import _view

    lines = [f"StudentFlow {__version__}", f"{platform.platform()} · Python {platform.python_version()} · packaged: {config.FROZEN}",
             f"Data folder: {config.DATA_DIR}"]
    for c in map(_view, liveload.connections()):
        ok, err = c["last_success"] or {}, c["last_error"] or {}
        lines.append(f"Connection {c['id']} ({c['kind']}, client {c['params'].get('client')}): password stored: {c['has_password']}, "
                     f"last success: {ok.get('ended')}, last error: {err.get('ended')} {err.get('error') or ''}".rstrip())
    log = config.DATA_DIR / "studentflow.log"
    if log.exists():
        lines += ["", "Log (last 100 lines):", *log.read_text(encoding="utf-8", errors="replace").splitlines()[-100:]]
    return "\n".join(lines)


if config.FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        f = config.FRONTEND_DIST / path
        if path and f.is_file() and config.FRONTEND_DIST.resolve() in f.resolve().parents:  # resolve both: the .app links dist
            return FileResponse(f)
        return FileResponse(config.FRONTEND_DIST / "index.html")
