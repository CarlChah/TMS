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


def _carrier(db, with_dataset: bool = False) -> dict:
    """The signed-in company's carrier, as the lab needs it: its size, its main terminals, and (to start a run) the data it was loaded from."""
    from collections import Counter

    from sqlalchemy import func, select

    from .. import carrier, seed, workbook
    from .. import models as M
    from ..geo import graph

    st = S.sim(db)
    src = carrier.source(db)
    network = (st.counters or {}).get("network") or "regional"
    tractors = db.scalars(select(M.Tractor)).all()
    homes = Counter(t.home_terminal_id for t in tractors)
    terms = sorted(db.scalars(select(M.Terminal)).all(), key=lambda t: (-homes.get(t.id, 0), t.id))[:12]
    g = graph()
    places = []
    for t in terms:
        names = Counter(g.edges[e]["name"] for e in g.edges_near(t.lon, t.lat, 30) if g.edges[e]["i"] and g.edges[e]["name"])
        places.append({"code": t.code, "city": t.city or t.name, "lon": t.lon, "lat": t.lat, "road": names.most_common(1)[0][0] if names else ""})
    info = {"name": S.company(db).name, "source": src, "tractors": len(tractors), "days": int((st.counters or {}).get("days") or 14),
            "orders": db.scalar(select(func.count()).select_from(M.Order)) or 0}
    presets = src == "sample" and network == "regional"
    out = {"carrier": info, "seed": int(st.seed), "ctx": {"presets": presets, "places": [] if presets else places, "otr": sum(1 for t in tractors if t.role == "otr"),
                                                         "days": min(info["days"], 14)}}
    if with_dataset:
        row = carrier.stored(db) if src == "upload" else None
        out["dataset"] = row.payload if row is not None else workbook.to_json(seed.generate(int(st.seed), network=network))
        info["orders"], info["days"] = len(out["dataset"]["orders"]), int(out["dataset"].get("days") or info["days"])
    return out


@router.get("/catalog")
def get_catalog(days: int | None = None):
    with dbm.session_scope() as db:
        c = _carrier(db)
    longest = c["carrier"]["days"]
    run_days = max(min(2, longest), min(longest, days or 14))
    return {**catalog({**c["ctx"], "days": run_days}), "workers": lab.workers, "carrier": c["carrier"], "days": run_days,
            "day_choices": sorted({d for d in (2, 7, 14, 28, longest) if min(2, longest) <= d <= longest}), "off": lab.off(), "max_minutes": lab.max_minutes}


@router.post("/estimate")
def estimate(body: dict = Body(default={})):
    """How long a comparison would take on this server, before starting it."""
    with dbm.session_scope() as db:
        c = _carrier(db)
    try:
        days = int(body.get("days") or min(c["carrier"]["days"], 14))
        arms = (1 + max(1, int(body.get("rules") or 1))) * 2 * max(1, int(body.get("worlds") or 1))
    except (TypeError, ValueError):
        raise HTTPException(400, "Days, rules and worlds are whole numbers.")
    return lab.plan(c["carrier"], max(1, min(days, c["carrier"]["days"])), min(arms, 30))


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
    with dbm.session_scope() as db:
        objective = S.sim(db).settings.get("objective")
        source = _carrier(db, with_dataset=True)
    try:
        out = lab.create(body, objective, source)
    except PermissionError as e:
        raise HTTPException(409, str(e))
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
