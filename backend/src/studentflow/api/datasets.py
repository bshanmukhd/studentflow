"""Dataset endpoints: list, settings, cases, events, filter options, samples."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from .. import config, filters, queries, store
from ..ingest import eventlog
from ..ingest.readers import read_table
from .uploads import import_frame

router = APIRouter(prefix="/api", tags=["datasets"])


def ds_or_404(ds_id: str) -> dict[str, Any]:
    try:
        return store.get_dataset(ds_id)
    except store.NotFound:
        raise HTTPException(404, "Dataset not found") from None


@router.get("/datasets")
def datasets() -> list[dict[str, Any]]:
    return store.list_datasets()


@router.get("/datasets/{ds_id}")
def dataset(ds_id: str) -> dict[str, Any]:
    return ds_or_404(ds_id)


class DatasetPatch(BaseModel):
    name: str | None = None
    settings: dict[str, Any] | None = None


@router.patch("/datasets/{ds_id}")
def patch_dataset(ds_id: str, body: DatasetPatch) -> dict[str, Any]:
    ds_or_404(ds_id)
    return store.update_dataset(ds_id, body.name, body.settings)


@router.delete("/datasets/{ds_id}")
def delete(ds_id: str) -> dict[str, str]:
    ds_or_404(ds_id)
    store.delete_dataset(ds_id)
    return {"status": "deleted"}


@router.get("/datasets/{ds_id}/options")
def options(ds_id: str) -> dict[str, Any]:
    return queries.filter_options(ds_or_404(ds_id))


@router.get("/datasets/{ds_id}/summary")
def summary(ds_id: str, f: str | None = None) -> dict[str, Any]:
    return queries.summary(ds_or_404(ds_id), filters.parse(f))


@router.get("/datasets/{ds_id}/cases")
def cases(
    ds_id: str, f: str | None = None, sort: str = "start_ts", desc: bool = False,
    page: int = Query(0, ge=0), size: int = Query(50, ge=1, le=1000), q: str | None = None,
) -> dict[str, Any]:
    return queries.list_cases(ds_or_404(ds_id), filters.parse(f), sort, desc, page, size, q)


@router.get("/datasets/{ds_id}/cases/{case_id:path}")
def case(ds_id: str, case_id: str) -> dict[str, Any]:
    out = queries.case_detail(ds_or_404(ds_id), case_id)
    if out is None:
        raise HTTPException(404, "Case not found")
    return out


@router.get("/datasets/{ds_id}/events")
def events(
    ds_id: str, f: str | None = None, page: int = Query(0, ge=0),
    size: int = Query(100, ge=1, le=1000), q: str | None = None,
) -> dict[str, Any]:
    return queries.list_events(ds_or_404(ds_id), filters.parse(f), page, size, q)


SAMPLES = {
    "p2p": ("Sample: P2P Global Bike (client 204)", "P2P", "sample_p2p_eventlog.csv"),
    "mto": ("Sample: BPRO make-to-order (client 101)", "MTO", "sample_mto_eventlog.csv"),
    "o2c": ("Sample: O2C Global Bike (client 204)", "O2C", "sample_o2c_eventlog.csv"),
    "mts": ("Sample: make-to-stock production (client 204)", "MTS", "sample_mts_eventlog.csv"),
}


@router.get("/samples")
def samples() -> list[dict[str, Any]]:
    return [
        {"key": k, "name": v[0], "process": v[1], "available": (config.SAMPLES_DIR / v[2]).exists()}
        for k, v in SAMPLES.items()
    ]


@router.post("/samples/{key}")
def load_sample(key: str) -> dict[str, Any]:
    if key not in SAMPLES:
        raise HTTPException(404, "Unknown sample")
    name, process, fname = SAMPLES[key]
    path = config.SAMPLES_DIR / fname
    if not path.exists():
        from ..samples import generate

        generate.write_all(config.SAMPLES_DIR)
    df = read_table(path)
    mapping = eventlog.suggest_mapping(df)
    res = import_frame(df, mapping, name, process, source="sample", filename=fname)
    from .. import conformance
    from ..samples.targets import TARGETS, steps

    t = TARGETS[key]
    conformance.save_sequence(store.get_dataset(res["dataset_id"]), t["name"], steps(key), t["limits"])
    return res
