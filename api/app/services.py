"""Small shared helpers: the simulation clock, the audit trail, numbering, settings."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from . import models as M
from . import tenant
from .importer import COST_DEFAULTS, DEFAULT_SETTINGS
from .rating import DEFAULT_RATES

_new_events: dict[int, list[dict]] = {}  # per company; drained by the websocket broadcaster


def sim(db: Session) -> M.SimState:
    st = db.scalars(select(M.SimState).where(M.SimState.company_id == tenant.current())).first()
    if st is None:
        raise RuntimeError("This company has no carrier data loaded.")
    return st


def now(db: Session) -> datetime:
    return sim(db).now


def setting(db: Session, key: str):
    return sim(db).settings.get(key, DEFAULT_SETTINGS.get(key))


def company(db: Session) -> M.Company:
    return db.get(M.Company, tenant.current())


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
    q = _new_events.setdefault(tenant.current(), [])
    q.append({"ts": ev.ts.isoformat(), "kind": kind, "entity": entity, "entity_id": entity_id, "actor": actor, "message": message})
    if len(q) > 400:
        del q[:200]
    return ev


def drain_events() -> list[dict]:
    return _new_events.pop(tenant.current(), [])


def forget_company(company_id: int) -> None:
    _new_events.pop(company_id, None)


def touch(obj, field: str) -> None:
    flag_modified(obj, field)
