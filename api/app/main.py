"""GehirnTruckOp TMS API."""
from __future__ import annotations

import asyncio
import json
import random
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import Body, Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from tms_optimizer import GOALS
from tms_optimizer.model_docs import catalog

from . import analytics, auth, billing, carrier, config, importer, paperwork, planning, portal, seed, tenant
from . import db as dbm
from . import models as M
from . import services as S
from .geo import graph, haversine
from .glossary import GLOSSARY
from .rating import rate_order
from .data_api import router as data_router
from .runtime import hub, sim_dict, snapshot
from .sim import engine as engine_mod
from .sim.engine import LOCK, engine
from .sim import weather
from .sim.signals import SCENARIOS, STORMS, make_accident, make_breakdown


def _schema_is_current() -> bool:
    """False for a database made before accounts existed (it held only the sample carrier)."""
    from sqlalchemy import inspect
    insp = inspect(dbm.engine)
    if not insp.has_table("company"):
        return True
    return "public_id" in {c["name"] for c in insp.get_columns("company")} and insp.has_table("user")


def _rename_sample_carrier() -> None:
    """Companies still on the sample carrier's old name take the current one. A company's own name is left alone."""
    from sqlalchemy import update
    with dbm.engine.begin() as con:
        con.execute(update(M.Company).where(M.Company.name.in_(config.FORMER_DEMO_COMPANIES)).values(name=config.DEMO_COMPANY))


def init_db(reset: bool = False) -> None:
    """Create the tables. ``reset`` empties the database: every company and account (used by tests).

    Apart from ``reset``, the only database that is ever emptied is one from before accounts existed, which held
    nothing but the regenerable sample carrier. Any later database is updated in place and keeps its data.
    """
    if reset or not _schema_is_current():
        dbm.Base.metadata.drop_all(dbm.engine)
        engine_mod.forget()
        auth._cache.clear()
        hub.reset()
    dbm.check_owned()
    dbm.Base.metadata.create_all(dbm.engine)
    # Saved companies and accounts must survive an update: new columns are added to the tables already there.
    added = dbm.add_missing_columns()
    if added:
        print("Database updated in place, columns added: " + ", ".join(added), flush=True)
    _rename_sample_carrier()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if config.BACKGROUND_CLOCK:
        hub.start()
    yield


app = FastAPI(title="GehirnTruckOp TMS", version="1.1.0", lifespan=lifespan, dependencies=[Depends(auth.gate)],
              description="Transportation management for an asset-owned carrier: orders, planning, dispatch, live operations and billing.")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["Content-Disposition"])
app.include_router(auth.router)
get_db = dbm.get_db
app.include_router(data_router)
for _r in (portal.router, portal.public, portal.admin, paperwork.router, paperwork.customer):
    app.include_router(_r)

from . import driver_api  # noqa: E402

app.include_router(driver_api.router)

from .lab.routes import router as lab_router  # noqa: E402

app.include_router(lab_router)

from . import eta as eta_mod  # noqa: E402

app.include_router(eta_mod.router)

from . import home as home_mod  # noqa: E402

app.include_router(home_mod.router)


@app.exception_handler(ValueError)
@app.exception_handler(TypeError)
async def bad_value(_request, exc):
    """A value of the wrong kind in a request (text where a number belongs) is the caller's mistake, not a crash."""
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=400, content={"detail": f"A value in the request has the wrong type or format: {exc}"[:300]})


def bad(msg: str, code: int = 400):
    raise HTTPException(code, msg)


def iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


# ----------------------------------------------------------------------------- serializers
def order_dict(o: M.Order, terms: dict | None = None) -> dict:
    t = terms or {}
    return {
        "id": o.id, "number": o.number, "mode": o.mode, "status": o.status, "stage": o.stage, "customer": o.customer.name, "customer_id": o.customer_id,
        "priority": o.customer.priority, "origin": {"name": o.origin.name, "city": o.origin.city, "state": o.origin.state, "lon": o.origin.lon, "lat": o.origin.lat},
        "dest": {"name": o.dest.name, "city": o.dest.city, "state": o.dest.state, "lon": o.dest.lon, "lat": o.dest.lat},
        "pickup_open": iso(o.pickup_open), "pickup_close": iso(o.pickup_close), "delivery_open": iso(o.delivery_open), "delivery_close": iso(o.delivery_close),
        "weight": o.weight, "pallets": o.pallets, "freight_class": o.freight_class, "equipment": o.equipment, "commodity": o.commodity, "service": o.service,
        "accessorials": o.accessorials, "miles": round(o.miles, 1), "revenue": round(o.revenue, 2), "cost": round(o.cost, 2), "margin": round(o.revenue - o.cost, 2),
        "co2_kg": round(o.co2_kg, 1), "created_at": iso(o.created_at), "picked_up_at": iso(o.picked_up_at), "delivered_at": iso(o.delivered_at),
        "pickup_late_min": o.pickup_late_min, "delivery_late_min": o.delivery_late_min, "late_cause": o.late_cause, "detention_min": o.detention_min,
        "notes": o.notes, "locked": o.locked, "rate": o.rate, "source": o.source, "carrier": o.carrier,
        "origin_terminal": t[o.origin_terminal_id].code if o.origin_terminal_id in t else None,
        "dest_terminal": t[o.dest_terminal_id].code if o.dest_terminal_id in t else None,
        "at_terminal": t[o.at_terminal_id].code if o.at_terminal_id in t else None,
    }


def stop_dict(s: M.Stop) -> dict:
    return {"id": s.id, "seq": s.seq, "kind": s.kind, "name": s.name, "lon": s.lon, "lat": s.lat, "order_ids": s.order_ids, "drop_ids": s.drop_ids,
            "window_open": iso(s.window_open), "window_close": iso(s.window_close), "planned_arrive": iso(s.planned_arrive), "planned_depart": iso(s.planned_depart),
            "eta": iso(s.eta), "eta_lo": iso(s.eta_lo), "eta_hi": iso(s.eta_hi), "eta_base": iso(s.eta_base),
            "actual_arrive": iso(s.actual_arrive), "actual_depart": iso(s.actual_depart), "status": s.status, "late_min": s.late_min,
            "detention_min": s.detention_min, "miles": round(s.miles, 1), "loaded": s.loaded, "pod": s.pod, "rescheduled": s.rescheduled, "dwell_min": s.dwell_min}


def trip_dict(t: M.Trip, names: dict | None = None, stops: bool = True) -> dict:
    n = names or {}
    stt = t.state or {}
    d = {"id": t.id, "number": t.number, "kind": t.kind, "status": t.status, "driver_id": t.driver_id, "tractor_id": t.tractor_id,
         "driver": n.get(("d", t.driver_id)), "tractor": n.get(("t", t.tractor_id)), "planned_start": iso(t.planned_start), "planned_end": iso(t.planned_end),
         "actual_start": iso(t.actual_start), "actual_end": iso(t.actual_end), "planned_loaded_mi": round(t.planned_loaded_mi, 1),
         "planned_empty_mi": round(t.planned_empty_mi, 1), "loaded_mi": round(t.loaded_mi, 1), "empty_mi": round(t.empty_mi, 1), "gallons": round(t.gallons, 1),
         "co2_kg": round(t.co2_kg or t.gallons * 10.18, 1), "revenue": round(t.revenue, 2), "cost": t.cost, "risk": t.risk, "locked": t.locked, "note": t.note,
         "phase": stt.get("phase"), "leg": stt.get("leg"), "delay": stt.get("delay", {}), "plan_id": t.plan_id, "weight": round(t.weight)}
    if stops:
        d["stops"] = [stop_dict(s) for s in t.stops]
    return d


def names(db: Session) -> dict:
    n = {("d", d.id): d.name for d in db.scalars(select(M.Driver))}
    n.update({("t", t.id): t.unit for t in db.scalars(select(M.Tractor))})
    return n


def terms_by_id(db: Session) -> dict:
    return {t.id: t for t in db.scalars(select(M.Terminal))}


def plan_dict(p: M.Plan, full: bool = False) -> dict:
    d = {"id": p.id, "name": p.name, "kind": p.kind, "created": iso(p.created), "objective": p.objective, "settings": p.settings, "kpis": p.kpis,
         "baseline": p.baseline, "status": p.status, "actor": p.actor, "solver": (p.solution or {}).get("solver"), "solve_status": (p.solution or {}).get("status"),
         "message": (p.solution or {}).get("message")}
    if full:
        d["solution"] = p.solution
    return d


# ----------------------------------------------------------------------------- meta
@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/meta")
def meta(db: Session = Depends(get_db)):
    co = S.company(db)
    pts = [(t.lon, t.lat) for t in db.scalars(select(M.Terminal))] + [(l.lon, l.lat) for l in db.scalars(select(M.Location))]
    bounds = [[min(p[0] for p in pts), min(p[1] for p in pts)], [max(p[0] for p in pts), max(p[1] for p in pts)]] if pts else None
    return {"company": co.name, "source": carrier.source(db), "bounds": bounds, "terminals": [{"id": t.id, "code": t.code, "name": t.name, "city": t.city, "state": t.state, "lon": t.lon, "lat": t.lat,
                                               "kind": t.kind, "ltl": t.ltl, "doors": t.doors} for t in db.scalars(select(M.Terminal))],
            "goals": [g for k, g in GOALS.items() if k != "co2_kg"], "scenarios": [{"id": k, **v} for k, v in SCENARIOS.items()],
            "sim": sim_dict(S.sim(db)), "costs": S.costs(db), "rates": S.rates(db), "glossary": GLOSSARY,
            "customers": [{"id": c.id, "name": c.name, "priority": c.priority} for c in db.scalars(select(M.Customer).order_by(M.Customer.name))],
            "map": {"source": "Natural Earth (public domain)", "provider": "bundled highway graph"}}


@app.get("/api/glossary")
def glossary():
    return GLOSSARY


@app.get("/api/locations")
def locations(db: Session = Depends(get_db), customer_id: int | None = None, q: str | None = None):
    qy = select(M.Location).order_by(M.Location.name)
    if customer_id:
        qy = qy.where(M.Location.customer_id == customer_id)
    if q:
        qy = qy.where(or_(M.Location.name.ilike(f"%{q}%"), M.Location.city.ilike(f"%{q}%")))
    return [{"id": l.id, "name": l.name, "city": l.city, "state": l.state, "kind": l.kind, "customer_id": l.customer_id, "lon": l.lon, "lat": l.lat,
             "open_hour": l.open_hour, "close_hour": l.close_hour, "liftgate": l.liftgate, "residential": l.residential} for l in db.scalars(qy.limit(400))]


# ----------------------------------------------------------------------------- simulation
@app.get("/api/sim")
def get_sim(db: Session = Depends(get_db)):
    return sim_dict(S.sim(db))


@app.get("/api/live")
def live(db: Session = Depends(get_db)):
    hub.touch(tenant.current())  # keeps the clock moving for browsers that cannot hold a websocket
    return snapshot(db, include_events=False)


@app.post("/api/sim/control")
def sim_control(body: dict = Body(...)):
    with LOCK, dbm.session_scope() as db:
        st = S.sim(db)
        if "running" in body:
            st.running = bool(body["running"])
        if "speed" in body:
            sp = float(body["speed"])
            if not 1 <= sp <= 3600:
                bad("Speed must be between 1x and 3600x.")
            st.speed = sp
        return sim_dict(st)


@app.post("/api/sim/step")
def sim_step(body: dict = Body(default={})):
    minutes = float(body.get("minutes", 60))
    if not 0 < minutes <= 2880:
        bad("Step between 1 minute and 48 hours at a time.")
    with LOCK, dbm.session_scope() as db:
        engine.advance(db, minutes)
        return sim_dict(S.sim(db))


@app.patch("/api/sim/settings")
def sim_settings(body: dict = Body(...)):
    allowed = set(importer.DEFAULT_SETTINGS)
    with LOCK, dbm.session_scope() as db:
        st = S.sim(db)
        for k, v in body.items():
            if k not in allowed:
                bad(f"Unknown setting {k}.")
            if k == "real_weather" and not isinstance(v, bool):
                bad("real_weather is true or false.")
            if k == "learned_eta" and not isinstance(v, bool):
                bad("learned_eta is true or false.")
            if k == "speed_policy" and v not in S.SPEED_POLICY:
                bad("Speed policy is eco, standard or fast.")
            if k == "ftl_policy" and v not in ("optimizer", "out_and_back", "greedy"):
                bad("Truckload planning is optimizer, out_and_back or greedy.")
            if k == "broker_markup_pct":
                v = float(v)
                if not 0 <= v <= 300:
                    bad("Partner markup is between 0 and 300 percent.")
            if k == "objective":
                from tms_optimizer import ObjectiveSpec
                try:
                    v = ObjectiveSpec.from_dict(v).as_dict()
                except (ValueError, TypeError) as e:
                    bad(str(e))
            st.settings = {**st.settings, k: v}
        S.log(db, "settings", "Settings changed: " + ", ".join(f"{k}" for k in body), actor="dispatcher", data=body)
        return sim_dict(st)


@app.post("/api/sim/reset")
def sim_reset(body: dict = Body(default={})):
    """Put this company's loaded carrier, sample or uploaded, back to its first morning. Accounts and other companies are untouched.

    ``network`` (regional or national) switches the size of the sample carrier.
    """
    net = body.get("network")
    if net is not None and net not in seed.NETWORKS:
        bad("Network is regional or national.")
    with LOCK, dbm.session_scope() as db:
        carrier.restart(db, seed_value=body.get("seed"), want="sample" if net else None, network=net)
        st = S.sim(db)
        st.running = bool(body.get("running", False))
        S.log(db, "restart", "The carrier was restarted from its first morning.", actor=auth.actor())
        return sim_dict(st)


@app.websocket("/ws")
async def ws(sock: WebSocket):
    """Live updates for one company. The browser's first message is ``{"token": ...}``."""
    await sock.accept()
    cid = None
    try:
        first = await asyncio.wait_for(sock.receive_text(), timeout=10)
        try:
            token = json.loads(first).get("token")
        except (ValueError, AttributeError):
            token = None
        p = await asyncio.to_thread(auth.from_token, token)
        if p is None or not p.staff:
            await sock.close(code=4401)
            return
        cid = p.company_id
        hub.join(cid, sock)
        while True:
            await sock.receive_text()
            hub.touch(cid)
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    except Exception:
        pass
    finally:
        if cid is not None:
            hub.leave(cid, sock)


# ----------------------------------------------------------------------------- orders
@app.get("/api/orders")
def list_orders(db: Session = Depends(get_db), status: str | None = None, mode: str | None = None, q: str | None = None, customer_id: int | None = None,
                limit: int = Query(100, le=1000), offset: int = 0, sort: str = "pickup", source: str | None = None, due: str | None = None):
    qy = select(M.Order).where(M.Order.status != "forecast")
    if due == "today":  # promised by the end of today and not delivered yet, the rule the customer service home counts by
        qy = qy.where(*home_mod.due_today(S.now(db)))
    if source:
        qy = qy.where(M.Order.source == source)
    if status:
        qy = qy.where(M.Order.status.in_(status.split(",")))
    if mode:
        qy = qy.where(M.Order.mode == mode.upper())
    if customer_id:
        qy = qy.where(M.Order.customer_id == customer_id)
    if q:
        qy = qy.join(M.Customer, M.Order.customer_id == M.Customer.id).where(or_(M.Order.number.ilike(f"%{q}%"), M.Customer.name.ilike(f"%{q}%")))
    total = db.scalar(select(func.count()).select_from(qy.subquery()))
    order_by = {"pickup": M.Order.pickup_open, "newest": M.Order.created_at.desc(), "revenue": M.Order.revenue.desc(), "delivery": M.Order.delivery_close}.get(sort, M.Order.pickup_open)
    t = terms_by_id(db)
    rows = db.scalars(qy.order_by(order_by, M.Order.id).limit(limit).offset(offset)).all()
    counts = dict(db.execute(select(M.Order.status, func.count()).where(M.Order.status != "forecast").group_by(M.Order.status)).all())
    return {"total": total, "counts": counts, "orders": [order_dict(o, t) for o in rows]}


@app.get("/api/orders/{oid}")
def get_order(oid: int, db: Session = Depends(get_db)):
    o = db.get(M.Order, oid)
    if o is None or o.status == "forecast":
        bad("Order not found.", 404)
    n = names(db)
    trips = [t for t in db.scalars(select(M.Trip).where(M.Trip.status != "cancelled").order_by(M.Trip.planned_start))
             if any(oid in (s.order_ids or []) or oid in (s.drop_ids or []) for s in t.stops)]
    inv = db.scalars(select(M.Invoice).where(M.Invoice.order_id == oid)).first()
    events = db.scalars(select(M.Event).where(M.Event.entity == "order", M.Event.entity_id == oid).order_by(M.Event.ts)).all()
    d = order_dict(o, terms_by_id(db))
    d["trips"] = [trip_dict(t, n) for t in trips]
    d["invoice"] = {"number": inv.number, "issued": iso(inv.issued), "due": iso(inv.due), "lines": inv.lines, "total": inv.total, "status": inv.status} if inv else None
    d["history"] = [{"ts": iso(e.ts), "kind": e.kind, "actor": e.actor, "message": e.message} for e in events]
    return d


def _order_inputs(db: Session, body: dict) -> dict:
    try:
        a, b = db.get(M.Location, int(body["origin_id"])), db.get(M.Location, int(body["dest_id"]))
        mode = str(body.get("mode", "FTL")).upper()
        weight, pallets = float(body["weight"]), float(body.get("pallets", 1))
    except (KeyError, TypeError, ValueError):
        bad("An order needs an origin, a destination, a mode and a weight.")
    if a is None or b is None:
        bad("Unknown origin or destination.")
    if a.id == b.id:
        bad("Origin and destination are the same place.")
    if mode not in ("FTL", "LTL"):
        bad("Mode must be FTL or LTL.")
    if not 0 < weight <= 45000:
        bad("Weight must be between 1 and 45,000 lb, the most one trailer can legally carry.")
    if not 0 < pallets <= 26:
        bad("Pallets must be between 1 and 26, a full 53-foot trailer.")
    if mode == "LTL" and (a.terminal_id is None or b.terminal_id is None):
        bad("LTL service runs only between places served by our LTL terminals. Book this as a full truckload.")
    if mode == "LTL" and (weight > 12000 or pallets > 10):
        bad("That is too big for LTL (over 12,000 lb or 10 pallets). Book it as a full truckload.")
    miles = graph().miles(a.lon, a.lat, b.lon, b.lat)
    return {"a": a, "b": b, "mode": mode, "weight": weight, "pallets": pallets, "miles": miles, "freight_class": float(body.get("freight_class", 70)),
            "equipment": body.get("equipment", "dryvan"), "service": body.get("service", "standard"), "accessorials": list(body.get("accessorials") or [])}


@app.post("/api/orders/quote")
def quote(body: dict = Body(...), db: Session = Depends(get_db)):
    x = _order_inputs(db, body)
    r = rate_order({**x, "origin_state": x["a"].state, "dest_state": x["b"].state}, S.rates(db))
    return {"miles": round(x["miles"], 1), **r}


@app.post("/api/orders")
def create_order(body: dict = Body(...)):
    with LOCK, dbm.session_scope() as db:
        x = _order_inputs(db, body)
        now = S.now(db)
        cust = db.get(M.Customer, int(body.get("customer_id") or x["a"].customer_id or 0))
        if cust is None:
            bad("Unknown customer.")
        try:
            pu_open = datetime.fromisoformat(body["pickup_open"]) if body.get("pickup_open") else now + timedelta(hours=4)
            pu_close = datetime.fromisoformat(body["pickup_close"]) if body.get("pickup_close") else pu_open + timedelta(hours=4)
        except ValueError:
            bad("Pickup times must be ISO dates, like 2027-01-12T09:00.")
        if pu_close <= pu_open:
            bad("The pickup window closes before it opens.")
        if pu_close < now:
            bad("The pickup window is already in the past.")
        d_open, d_close = importer.delivery_window(x["mode"], pu_open, pu_close, x["miles"], x["b"], x["service"], 1.35)
        r = rate_order({**x, "origin_state": x["a"].state, "dest_state": x["b"].state}, S.rates(db))
        ltl = x["mode"] == "LTL"
        o = M.Order(number=S.next_number(db, "order", "L" if ltl else "F"), customer_id=cust.id, mode=x["mode"], origin_id=x["a"].id, dest_id=x["b"].id,
                    pickup_open=pu_open, pickup_close=pu_close, delivery_open=d_open, delivery_close=d_close, weight=x["weight"], pallets=x["pallets"],
                    freight_class=x["freight_class"], equipment=x["equipment"], commodity=body.get("commodity", cust.industry), service=x["service"],
                    accessorials=x["accessorials"], miles=x["miles"], status="booked", origin_terminal_id=x["a"].terminal_id if ltl else None,
                    dest_terminal_id=x["b"].terminal_id if ltl else None, created_at=now, rate=r, revenue=r["total"], notes=body.get("notes", ""))
        db.add(o)
        db.flush()
        S.log(db, "order_booked", f"Order {o.number} entered for {cust.name}: {x['a'].city} to {x['b'].city}, ${r['total']:,.0f}.", "order", o.id, "dispatcher")
        st = S.sim(db)
        st.counters["ftl_dirty"] = True
        S.touch(st, "counters")
        return order_dict(o, terms_by_id(db))


@app.post("/api/orders/{oid}/cancel")
def cancel_order(oid: int, body: dict = Body(default={})):
    with LOCK, dbm.session_scope() as db:
        o = db.get(M.Order, oid)
        if o is None:
            bad("Order not found.", 404)
        if o.status not in ("booked", "planned", "dispatched"):
            bad(f"{o.number} is {o.status}. Only orders not yet picked up can be cancelled.")
        _cancel_order(db, o, body.get("reason", "cancelled by the customer"), "dispatcher")
        return order_dict(o, terms_by_id(db))


@app.get("/api/orders/{oid}/broker-quote")
def broker_quote(oid: int):
    with LOCK, dbm.session_scope() as db:
        o = db.get(M.Order, oid)
        if o is None:
            bad("Order not found.", 404)
        if o.mode != "FTL":
            bad("Only truckloads are brokered out. LTL freight moves through our own terminals.")
        return planning.broker_quote(db, o)


@app.post("/api/orders/{oid}/broker")
def broker(oid: int):
    with LOCK, dbm.session_scope() as db:
        o = db.get(M.Order, oid)
        if o is None:
            bad("Order not found.", 404)
        try:
            if o.mode == "FTL" and o.status == "planned":
                planning.unassign_order(db, o)
            planning.broker_order(db, o)
        except ValueError as e:
            bad(str(e))
        st = S.sim(db)
        st.counters["ftl_dirty"] = True
        S.touch(st, "counters")
        return order_dict(o, terms_by_id(db))


def _cancel_order(db: Session, o: M.Order, reason: str, actor: str) -> None:
    for t in db.scalars(select(M.Trip).where(M.Trip.status.in_(planning.OPEN_TRIP))):
        if t.kind == "ftl" and any(o.id in (s.order_ids or []) for s in t.stops):
            engine.cancel_trip(db, t, f"order {o.number} cancelled", actor)
        elif t.kind == "pnd":
            for s in t.stops:
                if o.id in (s.order_ids or []) and s.status == "pending" and s.kind == "pickup":
                    s.status, s.order_ids, s.dwell_min = "pending", [], 0.0
                    s.kind = "relocate"
    o.status = "cancelled"
    o.notes = reason
    S.log(db, "order_cancelled", f"{o.number} cancelled: {reason}.", "order", o.id, actor)


@app.post("/api/orders/{oid}/assign")
def assign(oid: int, body: dict = Body(...)):
    with LOCK, dbm.session_scope() as db:
        o, t = db.get(M.Order, oid), db.get(M.Tractor, int(body.get("tractor_id") or 0))
        if o is None or t is None:
            bad("Order or tractor not found.", 404)
        try:
            trip = planning.assign_order(db, o, t)
        except ValueError as e:
            bad(str(e))
        return trip_dict(trip, names(db))


@app.post("/api/orders/{oid}/unassign")
def unassign(oid: int):
    with LOCK, dbm.session_scope() as db:
        o = db.get(M.Order, oid)
        if o is None:
            bad("Order not found.", 404)
        try:
            planning.unassign_order(db, o)
        except ValueError as e:
            bad(str(e))
        return order_dict(o, terms_by_id(db))


# ----------------------------------------------------------------------------- trips and dispatch
@app.get("/api/trips")
def list_trips(db: Session = Depends(get_db), status: str | None = None, kind: str | None = None, limit: int = Query(200, le=1000)):
    qy = select(M.Trip)
    qy = qy.where(M.Trip.status.in_(status.split(","))) if status else qy.where(M.Trip.status != "cancelled")
    if kind:
        qy = qy.where(M.Trip.kind.in_(kind.split(",")))
    n = names(db)
    return [trip_dict(t, n) for t in db.scalars(qy.order_by(M.Trip.planned_start.desc()).limit(limit))]


@app.get("/api/trips/{tid}")
def get_trip(tid: int, db: Session = Depends(get_db)):
    t = db.get(M.Trip, tid)
    if t is None:
        bad("Trip not found.", 404)
    d = trip_dict(t, names(db))
    t_by = terms_by_id(db)
    oids = sorted({i for s in t.stops for i in (s.order_ids or []) + (s.drop_ids or [])})
    d["orders"] = [order_dict(o, t_by) for o in (db.get(M.Order, i) for i in oids) if o is not None]
    drv, trc = db.get(M.Driver, t.driver_id or 0), db.get(M.Tractor, t.tractor_id or 0)
    if drv:
        c = planning.driver_clock(drv, S.now(db))
        d["hos"] = {"drive_left_h": round(max(0, 660 - c.drive) / 60, 1), "window_left_h": round(max(0, 840 - c.window) / 60, 1), "cycle_left_h": round(max(0, 4200 - c.cycle) / 60, 1)}
    # geometry: where it has been asked to go from here
    pts = []
    if trc is not None and t.status in ("in_progress", "planned", "dispatched"):
        cur = (trc.lon, trc.lat)
        for s in t.stops:
            if s.status == "done":
                continue
            r = graph().route(cur[0], cur[1], s.lon, s.lat)
            pts.extend(r["points"])
            cur = (s.lon, s.lat)
    d["route"] = pts
    d["events"] = [{"ts": iso(e.ts), "kind": e.kind, "actor": e.actor, "message": e.message}
                   for e in db.scalars(select(M.Event).where(M.Event.entity == "trip", M.Event.entity_id == tid).order_by(M.Event.ts))]
    d["alerts"] = [alert_dict(a) for a in db.scalars(select(M.Alert).where(M.Alert.trip_id == tid).order_by(M.Alert.id.desc()))]
    return d


@app.post("/api/trips/{tid}/dispatch")
def dispatch_trip(tid: int):
    with LOCK, dbm.session_scope() as db:
        t = db.get(M.Trip, tid)
        if t is None:
            bad("Trip not found.", 404)
        if t.status != "planned":
            bad(f"{t.number} is already {t.status}.")
        t.status, t.locked = "dispatched", True
        S.log(db, "dispatched", f"{t.number} sent to the driver.", "trip", t.id, "dispatcher")
        return trip_dict(t, names(db))


@app.post("/api/trips/{tid}/lock")
def lock_trip(tid: int, body: dict = Body(default={})):
    with LOCK, dbm.session_scope() as db:
        t = db.get(M.Trip, tid)
        if t is None:
            bad("Trip not found.", 404)
        t.locked = bool(body.get("locked", True))
        S.log(db, "trip_locked" if t.locked else "trip_unlocked", f"{t.number} {'locked: the optimizer will plan around it' if t.locked else 'unlocked'}.", "trip", t.id, "dispatcher")
        return trip_dict(t, names(db))


@app.post("/api/trips/{tid}/cancel")
def cancel_trip(tid: int, body: dict = Body(default={})):
    with LOCK, dbm.session_scope() as db:
        t = db.get(M.Trip, tid)
        if t is None:
            bad("Trip not found.", 404)
        if t.status not in ("planned", "dispatched"):
            bad(f"{t.number} is {t.status}. Only trips that have not started can be withdrawn.")
        engine.cancel_trip(db, t, body.get("reason", "withdrawn by dispatcher"))
        return trip_dict(t, names(db))


@app.get("/api/dispatch/board")
def board(db: Session = Depends(get_db), hours: int = Query(72, ge=12, le=240), back: int = Query(12, ge=0, le=96), role: str = "otr"):
    now = S.now(db)
    t0, t1 = now - timedelta(hours=back), now + timedelta(hours=hours)
    n = names(db)
    tb = terms_by_id(db)
    drivers = {d.id: d for d in db.scalars(select(M.Driver))}
    qy = select(M.Tractor).order_by(M.Tractor.unit)
    if role != "all":
        qy = qy.where(M.Tractor.role == role)
    trips = db.scalars(select(M.Trip).where(M.Trip.status.in_(("planned", "dispatched", "in_progress", "completed")), M.Trip.planned_end >= t0 - timedelta(hours=48),
                                            M.Trip.planned_start <= t1)).all()
    by_tr: dict[int, list] = {}
    order_ids = set()
    for t in trips:
        end = t.actual_end or (t.stops[-1].eta if t.stops and t.stops[-1].eta and t.status == "in_progress" else t.planned_end)
        start = t.actual_start or t.planned_start
        if end < t0:
            continue
        ids = sorted({i for s in t.stops for i in (s.order_ids or [])})
        order_ids.update(ids)
        first, last = (t.stops[0], t.stops[-1]) if t.stops else (None, None)
        by_tr.setdefault(t.tractor_id, []).append({
            "id": t.id, "number": t.number, "kind": t.kind, "status": t.status, "start": iso(start), "end": iso(max(end, start + timedelta(minutes=20))),
            "risk": t.risk, "locked": t.locked, "order_ids": ids, "from": first.name if first else "", "to": last.name if last else "",
            "pickup_at": iso(first.actual_arrive or first.eta or first.planned_arrive) if first and t.kind == "ftl" else None,
            "loaded_mi": round(t.planned_loaded_mi), "empty_mi": round(t.planned_empty_mi), "phase": (t.state or {}).get("phase"), "stops": len(t.stops)})
    onum = {o.id: o for o in db.scalars(select(M.Order).where(M.Order.id.in_(order_ids)))} if order_ids else {}
    rows = []
    for t in db.scalars(qy):
        d = drivers.get(t.driver_id or 0)
        clock = planning.driver_clock(d, now) if d else None
        blocks = sorted(by_tr.get(t.id, []), key=lambda b: b["start"])
        for b in blocks:
            os_ = [onum[i] for i in b["order_ids"] if i in onum]
            b["label"] = (os_[0].number if len(os_) == 1 else (f"{len(os_)} shipments" if os_ else ("Empty move" if b["kind"] in ("reposition", "linehaul") else b["number"])))
            b["lane"] = f"{os_[0].origin.city} to {os_[0].dest.city}" if len(os_) == 1 else b["to"]
        rows.append({"tractor_id": t.id, "unit": t.unit, "kind": t.kind, "role": t.role, "status": t.status, "driver": d.name if d else None,
                     "home": tb[t.home_terminal_id].code, "at": tb[t.terminal_id].code if t.terminal_id in tb else None,
                     "drive_left_h": round(clock.shift_left() / 60.0, 1) if clock else None, "blocks": blocks})
    un = db.scalars(select(M.Order).where(M.Order.status == "booked", M.Order.mode == "FTL").order_by(M.Order.pickup_open)).all()
    return {"now": iso(now), "from": iso(t0), "to": iso(t1), "rows": rows, "unassigned": [order_dict(o, tb) for o in un]}


# ----------------------------------------------------------------------------- fleet
@app.get("/api/fleet")
def fleet(db: Session = Depends(get_db)):
    return analytics.fleet(db)


@app.post("/api/fleet/tractors/{tid}/send-home")
def send_home(tid: int):
    with LOCK, dbm.session_scope() as db:
        t = db.get(M.Tractor, tid)
        if t is None:
            bad("Tractor not found.", 404)
        if t.status != "available":
            bad(f"{t.unit} is {t.status.replace('_', ' ')} and cannot be sent home now.")
        if db.scalars(select(M.Trip).where(M.Trip.tractor_id == tid, M.Trip.status.in_(planning.OPEN_TRIP))).first():
            bad(f"{t.unit} already has work planned.")
        home = db.get(M.Terminal, t.home_terminal_id)
        if haversine(t.lon, t.lat, home.lon, home.lat) < 5:
            bad(f"{t.unit} is already at {home.name}.")
        return trip_dict(engine.send_home(db, t, "dispatcher", "sent home by dispatcher"), names(db))


@app.post("/api/fleet/tractors/{tid}/status")
def tractor_status(tid: int, body: dict = Body(...)):
    with LOCK, dbm.session_scope() as db:
        t = db.get(M.Tractor, tid)
        if t is None:
            bad("Tractor not found.", 404)
        want = body.get("status")
        if want not in ("available", "maintenance"):
            bad("Status must be available or maintenance.")
        if t.status == "on_trip":
            bad(f"{t.unit} is on a trip.")
        t.status = want
        t.down_until = S.now(db) + timedelta(hours=float(body.get("hours", 8))) if want == "maintenance" else None
        S.log(db, "tractor_status", f"{t.unit} set to {want}.", "tractor", t.id, "dispatcher")
        return {"id": t.id, "status": t.status}


# ----------------------------------------------------------------------------- planning
@app.get("/api/planning/models")
def models():
    return catalog()


@app.get("/api/planning/problem")
def problem(db: Session = Depends(get_db), horizon_hours: float | None = None):
    p = planning.build_ftl(db, horizon_hours)
    return {"now": iso(p["now"]), "trucks": list(p["truck_meta"].values()), "loads": list(p["load_meta"].values()),
            "horizon_hours": horizon_hours or S.setting(db, "ftl_horizon_hours")}


@app.get("/api/plans")
def plans(db: Session = Depends(get_db), kind: str = "ftl", limit: int = 30):
    return [plan_dict(p) for p in db.scalars(select(M.Plan).where(M.Plan.kind == kind).order_by(M.Plan.id.desc()).limit(limit))]


@app.get("/api/plans/{pid}")
def get_plan(pid: int, db: Session = Depends(get_db)):
    p = db.get(M.Plan, pid)
    if p is None:
        bad("Plan not found.", 404)
    return plan_dict(p, full=True)


@app.post("/api/planning/ftl/run")
def run_ftl(body: dict = Body(default={})):
    with LOCK, dbm.session_scope() as db:
        try:
            plan = planning.run_ftl(db, body.get("objective"), body.get("overrides"), body.get("name"))
        except (ValueError, TypeError) as e:
            bad(str(e))
        return plan_dict(plan, full=True)


@app.post("/api/planning/ftl/frontier")
def run_frontier(body: dict = Body(default={})):
    against = body.get("against", "emissions")
    if against not in ("emissions", "service", "empty_miles", "home_time"):
        bad("Trade dollars against emissions, service, empty_miles or home_time.")
    with LOCK, dbm.session_scope() as db:
        return {"against": against, "points": planning.run_frontier(db, against, body.get("overrides"))}


def _release(db: Session, plan_ids: list[int]) -> int:
    """A dispatcher's own plan goes straight to the drivers: its trips start at their planned time."""
    db.flush()
    n = 0
    for t in db.scalars(select(M.Trip).where(M.Trip.plan_id.in_(plan_ids), M.Trip.status == "planned")):
        t.status = "dispatched"
        n += 1
    return n


@app.post("/api/plans/{pid}/commit")
def commit_plan(pid: int):
    with LOCK, dbm.session_scope() as db:
        p = db.get(M.Plan, pid)
        if p is None or p.kind != "ftl":
            bad("Plan not found.", 404)
        if p.created < S.now(db) - timedelta(hours=6):
            bad("This plan is more than six hours old and the fleet has moved on. Solve again, then commit.")
        if (p.solution or {}).get("status") not in ("optimal", "feasible"):
            bad("This plan has no feasible solution to commit.")
        res = planning.commit_ftl(db, p)
        if not S.sim(db).settings.get("autopilot", True):
            res["released"] = _release(db, [p.id])  # with no autopilot, committing a plan is what sends it to the drivers
        return {**plan_dict(p), **res}


@app.delete("/api/plans/{pid}")
def delete_plan(pid: int):
    with LOCK, dbm.session_scope() as db:
        p = db.get(M.Plan, pid)
        if p is None:
            bad("Plan not found.", 404)
        if p.status == "committed":
            bad("The committed plan cannot be deleted.")
        db.delete(p)
        return {"deleted": pid}


@app.get("/api/planning/ltl")
def ltl_state(db: Session = Depends(get_db)):
    tb = terms_by_id(db)
    orders = db.scalars(select(M.Order).where(M.Order.mode == "LTL", M.Order.status.in_(("booked", "planned", "picked_up", "in_transit")))).all()
    out = []
    for t in tb.values():
        if not t.ltl:
            continue
        here = [o for o in orders if o.at_terminal_id == t.id]
        out.append({"code": t.code, "name": t.name, "kind": t.kind, "lon": t.lon, "lat": t.lat, "doors": t.doors,
                    "to_pick_up": sum(1 for o in orders if o.origin_terminal_id == t.id and o.status in ("booked", "planned")),
                    "on_routes": sum(1 for o in orders if o.stage in ("on_pickup_route",) and o.origin_terminal_id == t.id)
                    + sum(1 for o in orders if o.stage == "out_for_delivery" and o.dest_terminal_id == t.id),
                    "outbound_on_dock": sum(1 for o in here if o.stage in ("at_origin_terminal", "at_hub") and o.dest_terminal_id != t.id),
                    "outbound_weight": round(sum(o.weight for o in here if o.stage in ("at_origin_terminal", "at_hub") and o.dest_terminal_id != t.id)),
                    "to_deliver": sum(1 for o in here if o.dest_terminal_id == t.id),
                    "city_trucks": db.scalar(select(func.count()).select_from(M.Tractor).where(M.Tractor.role == "city", M.Tractor.home_terminal_id == t.id)),
                    "linehaul_tractors_here": db.scalar(select(func.count()).select_from(M.Tractor).where(M.Tractor.role == "linehaul", M.Tractor.terminal_id == t.id))})
    in_lh = sum(1 for o in orders if o.stage == "linehaul")
    lh = db.scalars(select(M.Plan).where(M.Plan.kind == "linehaul").order_by(M.Plan.id.desc()).limit(8)).all()
    pnd = db.scalars(select(M.Plan).where(M.Plan.kind == "pnd").order_by(M.Plan.id.desc()).limit(12)).all()
    n = names(db)
    trips = db.scalars(select(M.Trip).where(M.Trip.kind.in_(("pnd", "linehaul")), M.Trip.status.in_(("planned", "dispatched", "in_progress"))).order_by(M.Trip.planned_start)).all()
    return {"terminals": sorted(out, key=lambda r: (r["kind"] != "hub", r["code"])), "in_linehaul": in_lh,
            "linehaul_plans": [plan_dict(p, full=True) for p in lh[:1]] + [plan_dict(p) for p in lh[1:]],
            "pnd_plans": [plan_dict(p, full=True) for p in pnd], "trips": [trip_dict(t, n) for t in trips]}


@app.post("/api/planning/ltl/linehaul/run")
def run_linehaul(body: dict = Body(default={})):
    goal = body.get("goal", "profit")
    if goal not in ("profit", "emissions", "service"):
        bad("LTL goals are profit, emissions or service.")
    with LOCK, dbm.session_scope() as db:
        p = planning.plan_linehaul(db, goal, "dispatcher", commit=bool(body.get("commit", False)))
        if p is None:
            bad("No freight is waiting on a terminal dock for linehaul right now. Linehaul is planned in the evening, once the day's pickups are in.")
        if body.get("commit"):
            _release(db, [p.id])
        return plan_dict(p, full=True)


@app.post("/api/planning/ltl/pnd/run")
def run_pnd(body: dict = Body(default={})):
    goal = body.get("goal", "profit")
    if goal not in ("profit", "emissions", "service"):
        bad("LTL goals are profit, emissions or service.")
    with LOCK, dbm.session_scope() as db:
        ps = planning.plan_pnd(db, goal, "dispatcher", body.get("terminal"))
        if not ps:
            bad("No terminal has both freight to move and a free city truck right now.")
        _release(db, [p.id for p in ps])
        return [plan_dict(p, full=True) for p in ps]


# ----------------------------------------------------------------------------- signals and alerts
def signal_dict(s: M.Signal) -> dict:
    return {"id": s.id, "kind": s.kind, "label": s.label, "start": iso(s.start), "end": iso(s.end), "lon": s.lon, "lat": s.lat, "radius_mi": s.radius_mi,
            "factor": s.factor, "edges": s.edges, "data": s.data, "source": s.source, "active": s.active}


def alert_dict(a: M.Alert) -> dict:
    return {"id": a.id, "ts": iso(a.ts), "kind": a.kind, "severity": a.severity, "trip_id": a.trip_id, "order_id": a.order_id, "message": a.message,
            "options": a.options, "status": a.status, "resolution": a.resolution, "resolved_at": iso(a.resolved_at)}


@app.get("/api/signals")
def signals(db: Session = Depends(get_db), active: bool = True, limit: int = 100):
    now = S.now(db)
    qy = select(M.Signal).order_by(M.Signal.start.desc())
    if active:
        qy = qy.where(M.Signal.active.is_(True), M.Signal.start <= now, M.Signal.end > now)
    return [signal_dict(s) for s in db.scalars(qy.limit(limit))]


@app.get("/api/weather")
def real_weather(db: Session = Depends(get_db), outlines: bool = True):
    """Real weather: whether it is on, what the weather service last said, and the outlines for the map."""
    st = S.sim(db)
    rows = db.scalars(select(M.Signal).where(M.Signal.source == weather.SOURCE, M.Signal.active.is_(True), M.Signal.start <= st.now, M.Signal.end > st.now)).all()
    return {"enabled": bool(st.settings.get("real_weather", False)), "applied": len(rows), **weather.feed.status(),
            "source": "National Weather Service, api.weather.gov", "refresh_seconds": weather.REFRESH_SECONDS,
            "clock": "A real alert starts on this run's clock when it is picked up and lasts as long as it has left in the real world.",
            "effects": [{"event": k, "factor": v} for k, v in weather.EFFECTS.items()], "outlines": weather.geojson(rows) if outlines else None}


@app.post("/api/weather/refresh")
def real_weather_refresh(db: Session = Depends(get_db)):
    """Ask the weather service again now, and apply every alert in effect, including ones this run already used up."""
    if not S.sim(db).settings.get("real_weather", False):
        bad("Real weather is switched off. Switch it on first.")
    weather.provider.reapply += 1
    weather.feed.refresh_soon()
    return weather.feed.status()


@app.delete("/api/signals/{sid}")
def end_signal(sid: int):
    with LOCK, dbm.session_scope() as db:
        s = db.get(M.Signal, sid)
        if s is None:
            bad("Signal not found.", 404)
        s.end = S.now(db)
        S.log(db, "signal_cleared", f"Ended by dispatcher: {s.label}.", "signal", s.id, "dispatcher")
        return signal_dict(s)


@app.post("/api/signals/scenario")
def scenario(body: dict = Body(...)):
    name = body.get("name")
    if name not in SCENARIOS:
        bad("Unknown scenario.")
    with LOCK, dbm.session_scope() as db:
        now = S.now(db)
        g = graph()
        rng = random.Random(int(now.timestamp()))
        made = None
        if name == "winter_storm_i90":
            lb, lon, lat, rad, f, hrs = STORMS[0]
            made = M.Signal(kind="weather", label=lb, start=now, end=now + timedelta(hours=12), lon=lon, lat=lat, radius_mi=170, factor=0.5, source="manual")
        elif name == "noreaster":
            lb, lon, lat, rad, f, hrs = STORMS[1]
            made = M.Signal(kind="weather", label=lb, start=now, end=now + timedelta(hours=16), lon=lon, lat=lat, radius_mi=rad, factor=0.5, source="manual")
        elif name == "close_i84_hartford":
            edges = sorted(g.edges_named("I-84", -72.68, 41.76, 22))
            made = M.Signal(kind="closure", label="I-84 closed at Hartford", start=now, end=now + timedelta(hours=3), lon=-72.68, lat=41.76, radius_mi=22,
                            factor=0.0, edges=edges, data={"road": "I-84"}, source="manual")
        elif name == "accident_i95":
            made = make_accident(db, -72.93, 41.31, now, 120, 0.25, "manual")
            if made is None:
                bad("No highway found there.")
        elif name == "breakdown":
            cands = [t for t in db.scalars(select(M.Trip).where(M.Trip.status == "in_progress", M.Trip.kind.in_(("ftl", "linehaul"))))
                     if (t.state or {}).get("phase") == "driving"]
            loaded = [t for t in cands if t.stops[(t.state or {}).get("leg", 0)].loaded]
            if not cands:
                bad("No truck is driving right now, so nothing can break down. Start the clock first.")
            made = make_breakdown(db, rng.choice(loaded or cands), now, 240, rng, "manual")
        elif name == "dock_delay":
            trips = db.scalars(select(M.Trip).where(M.Trip.status == "in_progress", M.Trip.kind == "ftl")).all()
            stop = next((s for t in trips for s in t.stops if s.status == "pending" and s.location_id), None)
            if stop is None:
                bad("No truck is heading to a dock right now. Start the clock first.")
            made = M.Signal(kind="dock_delay", label=f"Dock backed up at {stop.name}", start=now, end=now + timedelta(hours=30), lon=stop.lon, lat=stop.lat,
                            factor=1.0, data={"location_id": stop.location_id, "extra_min": 150}, source="manual")
        elif name == "rush_order":
            cust = db.scalars(select(M.Customer).where(M.Customer.priority == 3)).first() or db.scalars(select(M.Customer)).first()
            hub_t = db.scalars(select(M.Terminal).where(M.Terminal.kind == "hub")).first() or db.scalars(select(M.Terminal)).first()
            ships = db.scalars(select(M.Location).where(M.Location.kind == "shipper")).all() or db.scalars(select(M.Location)).all()
            a = min(ships, key=lambda l: haversine(l.lon, l.lat, hub_t.lon, hub_t.lat))
            dests = db.scalars(select(M.Location).where(M.Location.kind == "receiver", M.Location.state.in_(("IL", "OH", "NC", "GA")))).all()
            if S.rates(db).get("home_states") or not dests:  # an uploaded carrier: any dock a real drive away
                far = [l for l in db.scalars(select(M.Location)) if l.id != a.id and haversine(l.lon, l.lat, a.lon, a.lat) > 150]
                dests = far or [l for l in db.scalars(select(M.Location)) if l.id != a.id]
            b = rng.choice(dests)
            miles = g.miles(a.lon, a.lat, b.lon, b.lat)
            pu = now + timedelta(hours=3)
            d_open, d_close = importer.delivery_window("FTL", pu, pu + timedelta(hours=2), miles, b, "expedited", 1.15)
            x = {"mode": "FTL", "miles": miles, "weight": 38000, "freight_class": 70, "equipment": "dryvan", "service": "expedited", "accessorials": [],
                 "origin_state": a.state, "dest_state": b.state}
            r = rate_order(x, S.rates(db))
            o = M.Order(number=S.next_number(db, "order", "F"), customer_id=cust.id, mode="FTL", origin_id=a.id, dest_id=b.id, pickup_open=pu,
                        pickup_close=pu + timedelta(hours=2), delivery_open=d_open, delivery_close=d_close, weight=38000, pallets=24, freight_class=70,
                        commodity=cust.industry, service="expedited", miles=miles, status="booked", created_at=now, rate=r, revenue=r["total"])
            db.add(o)
            db.flush()
            S.log(db, "order_booked", f"Rush order {o.number} from {cust.name}: {a.city} to {b.city}, pickup in 3 hours, ${r['total']:,.0f}.", "order", o.id, "customer")
            st = S.sim(db)
            st.counters["ftl_dirty"] = True
            S.touch(st, "counters")
            return {"scenario": name, "order": order_dict(o, terms_by_id(db))}
        elif name == "cancellation":
            o = db.scalars(select(M.Order).where(M.Order.mode == "FTL", M.Order.status.in_(("planned", "booked"))).order_by(M.Order.pickup_open)).first()
            if o is None:
                bad("There is no booked truckload to cancel right now.")
            _cancel_order(db, o, "cancelled by the customer", "customer")
            return {"scenario": name, "order": order_dict(o, terms_by_id(db))}
        if made is not None and made.id is None:
            db.add(made)
        db.flush()
        S.log(db, "signal", f"Injected by dispatcher: {made.label}.", "signal", made.id, "dispatcher", data={"kind": made.kind})
        return {"scenario": name, "signal": signal_dict(made)}


@app.post("/api/signals")
def custom_signal(body: dict = Body(...)):
    kind = body.get("kind")
    if kind not in ("weather", "traffic", "closure", "accident"):
        bad("Kind must be weather, traffic, closure or accident.")
    try:
        lon, lat = float(body["lon"]), float(body["lat"])
        hours = float(body.get("hours", 3))
        radius = float(body.get("radius_mi", 40))
        factor = float(body.get("factor", 0.5))
    except (KeyError, TypeError, ValueError):
        bad("A signal needs lon, lat, hours, radius_mi and factor.")
    if not (0 < hours <= 72 and 1 <= radius <= 400 and 0 <= factor <= 1):
        bad("Hours 0 to 72, radius 1 to 400 miles, speed factor 0 to 1.")
    with LOCK, dbm.session_scope() as db:
        now = S.now(db)
        g = graph()
        edges = sorted(g.edges_near(lon, lat, radius)) if kind in ("closure", "accident") else []
        if kind == "closure":
            factor = 0.0
            edges = edges[:60]
        label = body.get("label") or {"weather": "Storm", "traffic": "Heavy traffic", "closure": "Road closure", "accident": "Accident"}[kind]
        s = M.Signal(kind=kind, label=label, start=now, end=now + timedelta(hours=hours), lon=lon, lat=lat, radius_mi=radius, factor=factor, edges=edges, source="manual")
        db.add(s)
        db.flush()
        S.log(db, "signal", f"Injected by dispatcher: {label}.", "signal", s.id, "dispatcher", data={"kind": kind})
        return signal_dict(s)


@app.get("/api/alerts")
def alerts(db: Session = Depends(get_db), status: str = "open", limit: int = 100):
    qy = select(M.Alert).order_by(M.Alert.id.desc())
    if status != "all":
        qy = qy.where(M.Alert.status == status)
    return [alert_dict(a) for a in db.scalars(qy.limit(limit))]


@app.post("/api/alerts/{aid}/apply")
def apply_alert(aid: int, body: dict = Body(default={})):
    with LOCK, dbm.session_scope() as db:
        a = db.get(M.Alert, aid)
        if a is None:
            bad("Alert not found.", 404)
        if a.status != "open":
            bad("This alert is already closed.")
        idx = int(body.get("option", 0))
        if not 0 <= idx < len(a.options or []):
            bad("Unknown option.")
        msg = engine.apply_option(db, a, a.options[idx], "dispatcher")
        return {**alert_dict(a), "result": msg}


@app.post("/api/alerts/{aid}/dismiss")
def dismiss_alert(aid: int):
    with LOCK, dbm.session_scope() as db:
        a = db.get(M.Alert, aid)
        if a is None:
            bad("Alert not found.", 404)
        a.status, a.resolution, a.resolved_at = "dismissed", "Dismissed by dispatcher.", S.now(db)
        S.log(db, "alert_dismissed", f"Alert dismissed: {a.message}", "trip", a.trip_id, "dispatcher")
        return alert_dict(a)


@app.get("/api/events")
def events(db: Session = Depends(get_db), limit: int = Query(80, le=500), kind: str | None = None, entity: str | None = None, entity_id: int | None = None,
           actor: str | None = None, before_id: int | None = None):
    qy = select(M.Event).order_by(M.Event.id.desc())
    if kind:
        qy = qy.where(M.Event.kind.in_(kind.split(",")))
    if entity:
        qy = qy.where(M.Event.entity == entity)
    if entity_id:
        qy = qy.where(M.Event.entity_id == entity_id)
    if actor:
        qy = qy.where(M.Event.actor == actor)
    if before_id:
        qy = qy.where(M.Event.id < before_id)
    return [{"id": e.id, "ts": iso(e.ts), "kind": e.kind, "entity": e.entity, "entity_id": e.entity_id, "actor": e.actor, "message": e.message}
            for e in db.scalars(qy.limit(limit))]


# ----------------------------------------------------------------------------- dashboards and billing
@app.get("/api/analytics/overview")
def a_overview(db: Session = Depends(get_db)):
    return analytics.overview(db)


@app.get("/api/analytics/daily")
def a_daily(db: Session = Depends(get_db)):
    return analytics.daily(db)


@app.get("/api/analytics/service")
def a_service(db: Session = Depends(get_db)):
    return analytics.service(db)


@app.get("/api/analytics/finance")
def a_finance(db: Session = Depends(get_db)):
    return analytics.finance(db)


@app.get("/api/invoices")
def invoices(db: Session = Depends(get_db), limit: int = Query(100, le=1000), status: str | None = None):
    qy = select(M.Invoice).order_by(M.Invoice.id.desc())
    if status:
        qy = qy.where(M.Invoice.status == status)
    cust = {c.id: c.name for c in db.scalars(select(M.Customer))}
    onum = dict(db.execute(select(M.Order.id, M.Order.number)).all())
    return [{"id": i.id, "number": i.number, "order_id": i.order_id, "order": onum.get(i.order_id), "customer": cust.get(i.customer_id), "issued": iso(i.issued),
             "due": iso(i.due), "total": i.total, "status": i.status, "lines": i.lines} for i in db.scalars(qy.limit(limit))]


@app.post("/api/invoices/{iid}/pay")
def pay_invoice(iid: int):
    with LOCK, dbm.session_scope() as db:
        i = db.get(M.Invoice, iid)
        if i is None:
            bad("Invoice not found.", 404)
        if i.status == "paid":
            bad("This invoice is already paid.")
        i.status = "paid"
        S.log(db, "invoice_paid", f"{i.number} marked paid: ${i.total:,.2f}.", "order", i.order_id, "dispatcher")
        return {"id": i.id, "status": i.status}


@app.post("/api/orders/{oid}/invoice")
def invoice_now(oid: int):
    with LOCK, dbm.session_scope() as db:
        o = db.get(M.Order, oid)
        if o is None:
            bad("Order not found.", 404)
        inv = billing.invoice_order(db, o, "dispatcher")
        if inv is None:
            bad(f"{o.number} is {o.status}. An order is invoiced once it has been delivered.")
        return {"number": inv.number, "total": inv.total}


@app.get("/api/settlements")
def settlements(db: Session = Depends(get_db), limit: int = Query(100, le=1000)):
    n = names(db)
    tnum = dict(db.execute(select(M.Trip.id, M.Trip.number)).all())
    return [{"id": s.id, "driver": n.get(("d", s.driver_id)), "trip": tnum.get(s.trip_id), "ts": iso(s.ts), "miles": s.miles, "hours": s.hours,
             "lines": s.lines, "amount": s.amount} for s in db.scalars(select(M.Settlement).order_by(M.Settlement.id.desc()).limit(limit))]
