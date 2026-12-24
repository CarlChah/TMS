"""Companies and the carrier data each one holds.

A company is created once, when someone signs up or tries the demo, and keeps
its row for good. Its carrier data (terminals, trucks, orders, the clock) can
be replaced: by restarting the sample, or by an upload.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import config, importer, seed, tenant
from . import models as M
from . import services as S
from .db import Base, Owned
from .geo import graph

# Rows that belong to the account, not to the carrier dataset, and so survive a restart.
ACCOUNT_TABLES = {"user", "invite"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def blank_company(db: Session, account_name: str = "", kind: str = "account") -> M.Company:
    now = utcnow()
    co = M.Company(name=account_name or config.DEMO_COMPANY, account_name=account_name, kind=kind, settings={},
                   public_id=secrets.token_urlsafe(9), created=now, last_seen=now)
    db.add(co)
    db.flush()
    return co


def _owned_tables() -> list:
    names = {m.class_.__tablename__ for m in Base.registry.mappers if issubclass(m.class_, Owned)}
    return [t for t in reversed(Base.metadata.sorted_tables) if t.name in names]


def clear_carrier(db: Session, company_id: int, everything: bool = False) -> None:
    """Delete a company's carrier data. ``everything`` also removes its people, for deleting the company."""
    from .sim import engine as eng

    db.flush()
    for t in _owned_tables():
        if t.name in ACCOUNT_TABLES and not everything:
            continue
        db.execute(delete(t).where(t.c.company_id == company_id))
    db.expire_all()
    eng.forget(company_id)
    S.forget_company(company_id)
    graph().forget_company(company_id)


def replace_carrier(db: Session, ds: dict, source: str = "sample") -> M.Company:
    """Replace the current company's carrier data with a dataset. The company row and its people stay."""
    cid = tenant.current()
    with tenant.system():
        clear_carrier(db, cid)
    co = db.get(M.Company, cid)
    importer.load_dataset(db, ds, company=co)
    co.settings = {**co.settings, "source": source}
    return co


def load_sample(db: Session, seed_value: int | None = None, running: bool | None = None) -> M.Company:
    """Give the current company a fresh copy of the sample carrier."""
    co = replace_carrier(db, seed.generate(seed_value), "sample")
    st = S.sim(db)
    st.running = config.AUTOSTART if running is None else running
    S.log(db, "demo_loaded", f"Sample carrier {config.DEMO_COMPANY} loaded: seed {st.seed}.", actor="system")
    return co


def create_company(db: Session, account_name: str = "", kind: str = "account", seed_value: int | None = None,
                   running: bool | None = None) -> M.Company:
    """A new company with its own copy of the sample carrier."""
    with tenant.system():
        co = blank_company(db, account_name, kind)
    with tenant.use(co.id):
        load_sample(db, seed_value, running)
    return co


def delete_company(db: Session, company_id: int) -> None:
    with tenant.system():
        db.execute(delete(M.AuthSession).where(M.AuthSession.company_id == company_id))
        clear_carrier(db, company_id, everything=True)
        db.execute(delete(M.Company).where(M.Company.id == company_id))


def company_ids(db: Session) -> list[int]:
    with tenant.system():
        return list(db.scalars(select(M.Company.id).order_by(M.Company.id)))
