"""Small shared helpers: the simulation clock, the audit trail, numbering, settings."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from . import models as M
from .importer import COST_DEFAULTS, DEFAULT_SETTINGS
from .rating import DEFAULT_RATES

_new_events: list[dict] = []  # drained by the websocket broadcaster


def sim(db: Session) -> M.SimState:
    st = db.scalars(select(M.SimState).limit(1)).first()
    if st is None:
        raise RuntimeError("The database has no carrier loaded. Run the seed first.")
    return st


def now(db: Session) -> datetime:
    return sim(db).now


def setting(db: Session, key: str):
    return sim(db).settings.get(key, DEFAULT_SETTINGS.get(key))


def company(db: Session) -> M.Company:
    return db.scalars(select(M.Company).limit(1)).first()


# Cruising speed policy: (change in average mph, fuel economy multiplier). Air drag grows with the
# square of speed, so a few mph cost or save roughly 7% of the fuel.
SPEED_POLICY = {"eco": (-3.0, 1.07), "standard": (0.0, 1.0), "fast": (3.0, 0.93)}


def costs(db: Session, speed_policy: str | None = None) -> dict:
    c = dict(COST_DEFAULTS)
    c.update((company(db).settings or {}).get("costs") or {})
    policy = speed_policy or (sim(db).settings or {}).get("speed_policy", "standard")
    dmph, mpg = SPEED_POLICY.get(policy, SPEED_POLICY["standard"])
    c["mph"] += dmph
    c["mpg_full"] = round(c["mpg_full"] * mpg, 3)
    c["mpg_empty"] = round(c["mpg_empty"] * mpg, 3)
    c["speed_policy"] = policy if policy in SPEED_POLICY else "standard"
    return c


def rates(db: Session) -> dict:
    return (company(db).settings or {}).get("rates") or DEFAULT_RATES


def next_number(db: Session, kind: str, prefix: str) -> str:
    st = sim(db)
    st.counters[kind] = int(st.counters.get(kind, 0)) + 1
    flag_modified(st, "counters")
    return f"{prefix}{100000 + st.counters[kind]}"


def log(db: Session, kind: str, message: str, entity: str = "", entity_id: int | None = None, actor: str = "system",
        data: dict | None = None, ts: datetime | None = None) -> M.Event:
    ev = M.Event(ts=ts or now(db), kind=kind, entity=entity, entity_id=entity_id, actor=actor, message=message, data=data or {})
    db.add(ev)
    _new_events.append({"ts": ev.ts.isoformat(), "kind": kind, "entity": entity, "entity_id": entity_id, "actor": actor, "message": message})
    if len(_new_events) > 400:
        del _new_events[:200]
    return ev


def drain_events() -> list[dict]:
    out = list(_new_events)
    _new_events.clear()
    return out


def touch(obj, field: str) -> None:
    flag_modified(obj, field)
