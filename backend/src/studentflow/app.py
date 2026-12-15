"""FastAPI application. Serves the API under /api and the built frontend under /."""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, db
from .api import conformance, course, datasets, kpis, mining, pipelines, rootcause, sap, selfcheck, students, uploads

app = FastAPI(title="StudentFlow", version="0.1.0")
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


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


if config.FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        f = config.FRONTEND_DIST / path
        if path and f.is_file() and config.FRONTEND_DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(config.FRONTEND_DIST / "index.html")
