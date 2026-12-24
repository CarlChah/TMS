"""API for the what-if lab."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

from .. import db as dbm
from .. import services as S
from .catalog import catalog
from .jobs import lab

router = APIRouter(prefix="/api/lab", tags=["what-if lab"])
EXAMPLES = Path(__file__).resolve().parent / "examples"


def _ready() -> None:
    if not getattr(lab, "_examples", False):
        lab._examples = True
        lab.load_examples(EXAMPLES)


@router.get("/catalog")
def get_catalog():
    return {**catalog(), "workers": lab.workers}


@router.get("/runs")
def list_runs():
    _ready()
    return lab.list()


@router.post("/runs")
def create_run(body: dict = Body(...)):
    _ready()
    objective = None
    try:
        with dbm.session_scope() as db:
            objective = S.sim(db).settings.get("objective")
    except RuntimeError:
        pass
    try:
        return lab.create(body, objective)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


@router.get("/runs/{rid}")
def get_run(rid: str):
    _ready()
    run = lab.get(rid)
    if run is None:
        raise HTTPException(404, "That run is not here any more.")
    return run


@router.delete("/runs/{rid}")
def delete_run(rid: str):
    _ready()
    if not lab.cancel(rid):
        raise HTTPException(404, "That run is not here any more.")
    return {"ok": True}
