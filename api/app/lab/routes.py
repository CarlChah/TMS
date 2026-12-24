"""API for the what-if lab."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

from .. import db as dbm
from .. import tenant
from .. import services as S
from .catalog import catalog
from .jobs import lab

router = APIRouter(prefix="/api/lab", tags=["what-if lab"])
EXAMPLES = Path(__file__).resolve().parent / "examples"
MAX_WAITING = 2  # runs one company may have going at once; each is several whole fortnights of simulation


def _ready() -> None:
    if not getattr(lab, "_examples", False):
        lab._examples = True
        lab.load_examples(EXAMPLES)


@router.get("/catalog")
def get_catalog():
    return {**catalog(), "workers": lab.workers}


def _mine(rid: str) -> dict | None:
    """A run this company may see: its own, or one of the examples shipped with the code."""
    lab._load()
    run = lab.runs.get(rid)
    if run is None or not (run.get("example") or run.get("company_id") == tenant.current()):
        return None
    return run


@router.get("/runs")
def list_runs():
    _ready()
    cid = tenant.current()
    mine = {rid for rid, r in list(lab.runs.items()) if r.get("example") or r.get("company_id") == cid}
    return [r for r in lab.list() if r["id"] in mine]


@router.post("/runs")
def create_run(body: dict = Body(...)):
    _ready()
    cid = tenant.current()
    busy = sum(1 for r in list(lab.runs.values()) if r.get("company_id") == cid and r.get("status") in ("queued", "running"))
    if busy >= MAX_WAITING:
        raise HTTPException(429, "Two of your runs are still going. Wait for one to finish, or stop it, before starting another.")
    objective = None
    try:
        with dbm.session_scope() as db:
            objective = S.sim(db).settings.get("objective")
    except RuntimeError:
        pass
    try:
        out = lab.create(body, objective)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    with lab.lock:  # runs are kept per company
        run = lab.runs[out["id"]]
        run["company_id"] = cid
        lab._save(run)
    return out


@router.get("/runs/{rid}")
def get_run(rid: str):
    _ready()
    if _mine(rid) is None:
        raise HTTPException(404, "That run is not here any more.")
    return lab.get(rid)


@router.delete("/runs/{rid}")
def delete_run(rid: str):
    _ready()
    run = _mine(rid)
    if run is None:
        raise HTTPException(404, "That run is not here any more.")
    if run.get("example"):
        raise HTTPException(400, "The examples that come with the app stay. Your own runs can be deleted.")
    lab.cancel(rid)
    return {"ok": True}
