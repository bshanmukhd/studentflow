import os
import tempfile
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="sf-test-")
os.environ.setdefault("SF_DATA_DIR", _tmp)
os.environ.setdefault("SF_DB", str(Path(_tmp) / "test.duckdb"))
os.environ.setdefault("SF_NO_WARM", "1")  # no background diagnosis threads racing the per-test db reset

from studentflow import db  # noqa: E402

REAL_P2P = Path.home() / "Documents" / "CIDP" / "P2P_204_combined_log.csv"


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(":memory:")
    yield


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from studentflow.app import app

    with TestClient(app) as c:
        db.connect(":memory:")  # startup opened the file db; tests use memory
        yield c
