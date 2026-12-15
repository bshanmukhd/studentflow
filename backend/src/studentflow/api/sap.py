"""SAP connections (live loads over RFC, SOAP-RFC or HANA SQL, or a watched folder): settings, tests, runs and status. Passwords go in,
never out: responses only say whether one is stored."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from .. import connectors, liveload

router = APIRouter(prefix="/api/sap", tags=["sap"])


def _view(c: dict[str, Any]) -> dict[str, Any]:
    runs = liveload.runs(c["id"], 50)
    last_ok = next((r for r in runs if r["status"] == "ok"), None)
    last_err = next((r for r in runs if r["status"] == "failed"), None)
    return {**{k: v for k, v in c.items() if k != "state"}, "datasets": {k: v.get("dataset_id") for k, v in (c.get("state") or {}).items()},
            "has_password": bool(liveload.password(c["id"])) if c["kind"] != "folder" else None,
            "last_success": last_ok, "last_error": last_err if last_err and (not last_ok or last_err["started"] > last_ok["started"]) else None,
            "next_run": liveload.next_run(c), "hwm": liveload.hwms(c["id"])}


def _get(cid: str) -> dict[str, Any]:
    try:
        return liveload.get(cid)
    except KeyError:
        raise HTTPException(404, "No such connection") from None


@router.get("/connections")
def list_connections() -> dict[str, Any]:
    return {"sdk": connectors.sdk_available(), "connections": [_view(c) for c in liveload.connections()]}


@router.post("/connections")
def add_connection(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return _view(liveload.save(body))
    except liveload.LoadError as e:
        raise HTTPException(422, str(e)) from None


@router.put("/connections/{cid}")
def update_connection(cid: str, body: dict[str, Any]) -> dict[str, Any]:
    _get(cid)
    try:
        return _view(liveload.save(body, cid))
    except liveload.LoadError as e:
        raise HTTPException(422, str(e)) from None


@router.delete("/connections/{cid}")
def delete_connection(cid: str) -> dict[str, bool]:
    _get(cid)
    liveload.delete(cid)
    return {"ok": True}


@router.post("/connections/{cid}/test")
def test_connection(cid: str) -> dict[str, Any]:
    """Logon + system info, and a one-row read of the first table of the first template."""
    c = _get(cid)
    try:
        con = liveload.connector_for(c)
        info = con.test()
        checks = liveload.auth_check({**c, "templates": c["templates"][:1]})[:1] if c["templates"] else []
        return {**info, "read_test": checks[0] if checks else None}
    except connectors.ConnectorError as e:
        return {"ok": False, "kind": e.kind, "error": str(e)}


@router.post("/connections/{cid}/authcheck")
def auth_check(cid: str) -> dict[str, Any]:
    c = _get(cid)
    try:
        return {"ok": True, "tables": liveload.auth_check(c)}
    except (connectors.ConnectorError, liveload.LoadError) as e:
        return {"ok": False, "kind": getattr(e, "kind", "config"), "error": str(e), "tables": []}


@router.post("/connections/{cid}/run")
def start_run(cid: str, full: bool = False) -> dict[str, bool]:
    _get(cid)
    liveload.in_background(cid, full)
    return {"started": True}


@router.post("/connections/{cid}/pause")
def pause(cid: str, paused: bool = True) -> dict[str, Any]:
    c = _get(cid)
    return _view(liveload.save({**c, "schedule": {**c["schedule"], "enabled": not paused}}, cid))


@router.get("/connections/{cid}/runs")
def run_history(cid: str) -> list[dict[str, Any]]:
    _get(cid)
    return liveload.runs(cid, 50)
