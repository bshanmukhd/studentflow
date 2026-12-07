"""DuckDB access. One process-wide connection; each request gets its own cursor."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import duckdb

from . import config

_lock = threading.Lock()
_con: duckdb.DuckDBPyConnection | None = None
_path: Path | None = None


def connect(path: Path | str | None = None) -> duckdb.DuckDBPyConnection:
    """(Re)open the database. Tests pass ':memory:' or a temp file."""
    global _con, _path
    with _lock:
        if _con is not None:
            _con.close()
        _path = Path(path) if path and path != ":memory:" else None
        _con = duckdb.connect(str(path or config.DB_PATH))
        _init_schema(_con)
        return _con


def _init_schema(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS datasets (
            id VARCHAR PRIMARY KEY,
            name VARCHAR,
            source VARCHAR,          -- 'eventlog' | 'pipeline' | 'sample'
            process VARCHAR,         -- free text, e.g. 'P2P', 'MTO'
            created_at TIMESTAMP DEFAULT current_timestamp,
            meta JSON,               -- mapping, attribute levels, quality report
            settings JSON            -- user-editable: student column, end activities, …
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS kpis (
            id VARCHAR PRIMARY KEY,
            dataset_id VARCHAR,
            def JSON,
            created_at TIMESTAMP DEFAULT current_timestamp
        )
        """
    )
    from .conformance import init_schema
    from .feedback import init_schema as feedback_schema
    from .rawsets import init_schema as raw_schema
    from .selfcheck import init_schema as selfcheck_schema

    init_schema(con)
    raw_schema(con)
    feedback_schema(con)
    selfcheck_schema(con)
    from .liveload import schema as live_schema

    live_schema(con)


@contextmanager
def cursor() -> Iterator[duckdb.DuckDBPyConnection]:
    if _con is None:
        connect()
    assert _con is not None
    cur = _con.cursor()
    try:
        yield cur
    finally:
        cur.close()


def quote(ident: str) -> str:
    """Quote an identifier for DuckDB."""
    return '"' + ident.replace('"', '""') + '"'


def ev(ds_id: str) -> str:
    """The event table of a dataset."""
    return quote(f"ev_{ds_id}")


def cs(ds_id: str) -> str:
    """The case table of a dataset."""
    return quote(f"case_{ds_id}")
