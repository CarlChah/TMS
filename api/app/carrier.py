"""Companies and the carrier data each one holds.

A company is created once, when someone signs up or tries the demo, and keeps
its row for good. Its carrier data (terminals, trucks, orders, the clock) can
be replaced: by restarting, by an upload, or by switching back to the sample.
``replace_carrier`` is the one place that swap happens. It keeps the company
row, its people and its stored upload, and replaces everything else it owns.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import config, importer, seed, tenant, workbook
from . import models as M
from . import services as S
from .db import Base, Owned
from .geo import graph

# Rows that belong to the account, not to the loaded carrier, and so survive a restart.
ACCOUNT_TABLES = {"user", "invite", "dataset"}  # portal links point at customers and orders: they are put back by hand when the same ones return


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def blank_company(db: Session, account_name: str = "", kind: str = "account") -> M.Company:
    now = utcnow()
    co = M.Company(name=account_name or config.DEMO_COMPANY, account_name=account_name, kind=kind, settings={},
                   public_id=secrets.token_urlsafe(9), created=now, last_seen=now)
    db.add(co)
    db.flush()
    return co


def stored(db: Session) -> M.StoredDataset | None:
    """The company's saved upload, if it has one."""
    return db.scalars(select(M.StoredDataset).order_by(M.StoredDataset.id.desc())).first()


def source(db: Session) -> str:
    """"sample" or "upload": what the loaded carrier came from."""
    co = S.company(db)
    return ((co.settings or {}).get("source") if co else None) or "sample"


def _owned_tables() -> list:
    names = {m.class_.__tablename__ for m in Base.registry.mappers if issubclass(m.class_, Owned)}
    return [t for t in reversed(Base.metadata.sorted_tables) if t.name in names]  # children before the rows they point to


def clear_carrier(db: Session, company_id: int, everything: bool = False) -> None:
    """Delete a company's loaded carrier. ``everything`` also removes its people and stored upload, for deleting the company."""
    from .sim import engine as eng

    db.flush()
    with tenant.system():
        for t in _owned_tables():
            if t.name in ACCOUNT_TABLES and not everything:
                continue
            db.execute(delete(t).where(t.c.company_id == company_id))
    db.expire_all()
    eng.forget(company_id)
    S.forget_company(company_id)
    graph().forget_company(company_id)


def replace_carrier(db: Session, ds: dict, source: str = "sample") -> M.Company:
    """Swap the current company's loaded carrier for ``ds``. The caller holds the engine lock and commits."""
    problems = importer.validate(ds)
    if problems:  # checked before anything is deleted
        raise ValueError("; ".join(problems))
    cid = tenant.current()
    links = _remember_links(db)
    clear_carrier(db, cid)
    co = importer.load_dataset(db, {**ds, "source": source}, company=db.get(M.Company, cid))
    _restore_links(db, links)
    st = S.sim(db)
    if source == "upload":
        S.log(db, "data_loaded", f"{co.name} loaded from an uploaded workbook: {len(ds['tractors'])} tractors and {len(ds['orders'])} orders "
                                 f"over {ds.get('days', 0)} days.", actor="dispatcher")
    else:
        S.log(db, "demo_loaded", f"Sample carrier {config.DEMO_COMPANY} loaded: seed {st.seed}.", actor="system")
    db.flush()
    return co


def _remember_links(db: Session) -> dict:
    """Driver and customer rows are recreated by a reload and get new ids. Note which driver or customer each
    sign-in belongs to by its code, and each driver's phone PIN, so they can be matched up again afterwards."""
    return {"drivers": {d.id: (d.code, getattr(d, "pin_hash", None), getattr(d, "pin_set", None)) for d in db.scalars(select(M.Driver))},
            "customers": {c.id: c.code for c in db.scalars(select(M.Customer))},
            "names": {c.id: (c.code, c.name) for c in db.scalars(select(M.Customer))},
            "orders": {o.id: (o.number, o.pickup_open) for o in db.scalars(select(M.Order).where(M.Order.id.in_(
                select(M.PortalAccess.order_id).where(M.PortalAccess.order_id.is_not(None), M.PortalAccess.revoked.is_(False)))))},
            "portal": [{"customer_id": a.customer_id, "order_id": a.order_id, "kind": a.kind, "token_hash": a.token_hash, "session_id": a.session_id,
                        "label": a.label, "created": a.created} for a in db.scalars(select(M.PortalAccess).where(M.PortalAccess.revoked.is_(False)))]}


def _restore_links(db: Session, links: dict) -> None:
    from . import auth

    drivers = {d.code: d for d in db.scalars(select(M.Driver))}
    customers = {c.code: c for c in db.scalars(select(M.Customer))}
    for old_id, (code, pin_hash, pin_set) in links["drivers"].items():
        d = drivers.get(code)
        if d is not None and pin_hash and hasattr(d, "pin_hash"):
            d.pin_hash, d.pin_set = pin_hash, pin_set
    d_map = {old: drivers[code].id for old, (code, _h, _s) in links["drivers"].items() if code in drivers}
    c_map = {old: customers[code].id for old, code in links["customers"].items() if code in customers}
    # A link a customer was sent keeps working when the same customer (same code and name) comes back, as it does on a restart.
    # After an upload of different data it does not: a code alone could belong to somebody else.
    same = {old: customers[code].id for old, (code, name) in links.get("names", {}).items() if code in customers and customers[code].name == name}
    kept_sessions = set()
    for a in links.get("portal", []):
        cust = same.get(a["customer_id"])
        if cust is None:
            continue
        order_id = None
        if a["kind"] == "shipment":
            number, pickup = links["orders"].get(a["order_id"], (None, None))
            o = db.scalars(select(M.Order).where(M.Order.number == number, M.Order.customer_id == cust)).first() if number else None
            if o is None or o.pickup_open != pickup:
                continue
            order_id = o.id
        elif a["session_id"] is not None:
            kept_sessions.add(a["session_id"])
        db.add(M.PortalAccess(customer_id=cust, order_id=order_id, kind=a["kind"], token_hash=a["token_hash"], session_id=a["session_id"],
                              label=a["label"], created=a["created"]))
    with tenant.system():
        kept_users = set(db.scalars(select(M.AuthSession.user_id).where(M.AuthSession.id.in_(kept_sessions)))) if kept_sessions else set()
    for u in db.scalars(select(M.User).where(M.User.role.in_(("driver", "customer")))).all():
        new = d_map.get(u.driver_id) if u.role == "driver" else c_map.get(u.customer_id)
        link_only = u.email is None
        if new is None or (link_only and u.role == "customer" and u.id not in kept_users):
            # the driver or customer is gone, or this was a portal link whose customer did not come back
            auth.revoke_user(db, u.id)
            if link_only:
                db.delete(u)
            else:
                u.active, u.driver_id, u.customer_id = False, None, None
        elif u.role == "driver":
            u.driver_id = new
        else:
            u.customer_id = new
    for inv in db.scalars(select(M.Invite).where(M.Invite.used_by.is_(None), M.Invite.role.in_(("driver", "customer")))).all():
        new = d_map.get(inv.driver_id) if inv.role == "driver" else c_map.get(inv.customer_id)
        if new is None:
            db.delete(inv)
        elif inv.role == "driver":
            inv.driver_id = new
        else:
            inv.customer_id = new
    db.flush()
    auth._cache.clear()  # remembered sign-ins still name the old driver and customer rows


def _load_sample(db: Session, seed_value: int | None, network: str | None) -> M.Company:
    net = network or config.NETWORK
    data = seed.generate(seed_value, network=net)
    co = replace_carrier(db, data, "sample")
    st = S.sim(db)
    st.counters = {**(st.counters or {}), "network": net}
    return co


def restart(db: Session, seed_value: int | None = None, want: str | None = None, network: str | None = None) -> M.Company:
    """Put the loaded carrier back to its first morning, or switch to ``want`` ("sample" or "upload").

    ``network`` picks the size of the sample carrier (regional or national); left out, the sample keeps the size it has.
    """
    which = want or source(db)
    if which == "upload":
        row = stored(db)
        if row is None:
            raise LookupError("No uploaded data is saved. Upload a workbook first.")
        return replace_carrier(db, workbook.from_json(row.payload), "upload")
    if network is None:
        try:
            network = S.sim(db).counters.get("network")
        except RuntimeError:
            network = None
    return _load_sample(db, seed_value, network)


def save_upload(db: Session, ds: dict, filename: str, summary: dict) -> M.StoredDataset:
    """Keep the parsed workbook so the carrier can be restarted from it. One per company: a new upload replaces the last."""
    row = stored(db)
    if row is None:
        row = M.StoredDataset(created=utcnow(), name="")
        db.add(row)
    row.name, row.filename, row.payload, row.summary, row.created = ds["company"]["name"], filename[:200], workbook.to_json(ds), summary, utcnow()
    db.flush()
    return row


def create_company(db: Session, account_name: str = "", kind: str = "account", seed_value: int | None = None,
                   running: bool | None = None) -> M.Company:
    """A new company with its own copy of the sample carrier."""
    with tenant.system():
        co = blank_company(db, account_name, kind)
    with tenant.use(co.id):
        _load_sample(db, seed_value, None)
        S.sim(db).running = config.AUTOSTART if running is None else running
        db.flush()
    return co


def delete_company(db: Session, company_id: int) -> None:
    with tenant.system():
        db.execute(delete(M.AuthSession).where(M.AuthSession.company_id == company_id))
        clear_carrier(db, company_id, everything=True)
        db.execute(delete(M.Company).where(M.Company.id == company_id))
