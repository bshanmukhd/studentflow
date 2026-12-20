"""Packaged-app endpoints: quit only in the packaged app; diagnostics without secrets."""

from fastapi.testclient import TestClient

from studentflow import __version__
from studentflow.app import app


def test_health_names_the_app_and_quit_is_off_outside_the_packaged_app(monkeypatch):
    monkeypatch.delenv("SF_DESKTOP", raising=False)
    c = TestClient(app)
    assert c.get("/api/health").json() == {"status": "ok", "app": "studentflow", "version": __version__, "desktop": False}
    assert c.post("/api/quit").status_code == 404


def test_diagnostics_list_versions_and_no_password(monkeypatch):
    monkeypatch.setenv("SF_SAP_TEST_PASSWD", "s3cret-pw")
    t = TestClient(app).get("/api/diagnostics").text
    assert t.startswith(f"StudentFlow {__version__}") and "Data folder:" in t and "s3cret-pw" not in t
