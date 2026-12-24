"""The customer portal: a shipper follows its own freight, asks for a price and books it.

Three groups of routes:

* ``/api/portal/*``        a signed-in customer. Every query here is narrowed to that customer.
* ``/api/public/track/*``  one shipment, opened with an unguessable code and no sign-in.
* ``/api/portal-admin/*``  the carrier's staff: hand out and take back links, see what customers asked for.

What a customer is shown is built here field by field (never the staff serializers), so the carrier's
cost, margin, other customers' stops and internal notes cannot leak by accident.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone

import zipcodes
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import auth, importer, tenant
from . import db as dbm
from . import models as M
from . import services as S
from .db import get_db
from .geo import graph, haversine
from .rating import rate_order
from .sim.engine import LOCK

router = APIRouter(prefix="/api/portal")
admin = APIRouter(prefix="/api/portal-admin")
public = APIRouter(prefix="/api/public")

QUOTE_VALID_HOURS = 48.0
OPEN_TRIP = ("planned", "dispatched", "in_progress")
ACTIVE = ("booked", "planned", "dispatched", "picked_up", "in_transit", "brokered")
DONE = ("delivered", "invoiced")
HIDDEN = ("forecast", "expired")  # not yet called in, or a load-board offer nobody took

PHASE_LABEL = {
    "booked": "Booked", "scheduled": "Truck assigned", "to_pickup": "Truck on its way to pick up", "partner": "With a partner carrier",
    "picked_up": "Picked up", "at_origin_terminal": "At the origin terminal", "linehaul": "Moving between terminals", "at_hub": "At the hub",
    "at_dest_terminal": "At the destination terminal", "out_for_delivery": "Out for delivery", "in_transit": "In transit",
    "delivered": "Delivered", "cancelled": "Cancelled", "declined": "Not accepted",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def bad(msg: str, code: int = 400):
    raise HTTPException(code, msg)


def iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


# ----------------------------------------------------------------------------- who is asking
def customer_id(customer_id: int | None = Query(None)) -> int:
    """The customer this request may see. A customer's own id always wins; staff previewing name one."""
    p = auth.principal()
    cid = p.customer_id if p.role == "customer" else customer_id
    if not cid:
        bad("Choose a customer to view the portal as.", 403)
    return int(cid)


def _customer(db: Session, cid: int) -> M.Customer:
    c = db.scalars(select(M.Customer).where(M.Customer.id == cid)).first()
    if c is None:
        bad("This customer account no longer exists.", 403)
    return c


def _visible(cid: int):
    """The orders a customer may see: its own, minus forecasts and load-board offers nobody took."""
    return (M.Order.customer_id == cid, M.Order.status.notin_(HIDDEN),
            or_(M.Order.source != "spot", M.Order.status.notin_(("booked", "declined"))))


def _order(db: Session, cid: int, oid: int) -> M.Order:
    o = db.scalars(select(M.Order).where(M.Order.id == oid, *_visible(cid))).first()
    if o is None:
        bad("Shipment not found.", 404)  # the same answer whether it does not exist or belongs to someone else
    return o


# ----------------------------------------------------------------------------- what a customer is shown
def _place(l: M.Location) -> dict:
    return {"id": l.id, "name": l.name, "city": l.city, "state": l.state, "lon": l.lon, "lat": l.lat}


def _phase(o: M.Order, live: dict | None = None) -> str:
    if o.status in ("cancelled", "declined"):
        return o.status
    if o.status in DONE:
        return "delivered"
    if o.status == "brokered":
        return "in_transit" if o.picked_up_at else "partner"
    if o.status == "booked":
        return "booked"
    if o.status in ("planned", "dispatched"):
        return "to_pickup" if live and live.get("heading_to") == "pickup" else "scheduled"
    if o.mode == "LTL":
        return {"on_pickup_route": "picked_up", "at_origin_terminal": "at_origin_terminal", "linehaul": "linehaul", "at_hub": "at_hub",
                "at_dest_terminal": "at_dest_terminal", "out_for_delivery": "out_for_delivery"}.get(o.stage, "in_transit")
    return "in_transit"


def _refs(db: Session, oids: list[int]) -> dict[int, str]:
    if not oids:
        return {}
    return {q.order_id: q.reference for q in db.scalars(select(M.Quote).where(M.Quote.order_id.in_(oids))) if q.reference}


def _ship(o: M.Order, ref: str = "", live: dict | None = None) -> dict:
    ph = _phase(o, live)
    return {
        "id": o.id, "number": o.number, "mode": o.mode, "phase": ph, "phase_label": PHASE_LABEL.get(ph, ph), "active": o.status in ACTIVE,
        "origin": _place(o.origin), "dest": _place(o.dest), "pickup_open": iso(o.pickup_open), "pickup_close": iso(o.pickup_close),
        "delivery_open": iso(o.delivery_open), "delivery_close": iso(o.delivery_close), "weight": o.weight, "pallets": o.pallets,
        "freight_class": o.freight_class, "equipment": o.equipment, "commodity": o.commodity, "service": o.service, "accessorials": o.accessorials or [],
        "miles": round(o.miles, 1), "price": round(o.revenue, 2), "created_at": iso(o.created_at), "picked_up_at": iso(o.picked_up_at),
        "delivered_at": iso(o.delivered_at), "late_min": round(o.delivery_late_min or 0.0), "on_time": (o.delivery_late_min or 0.0) <= 1,
        "reference": ref, "can_cancel": o.status in ("booked", "planned", "dispatched") and o.source != "spot",
    }


def _live(db: Session, o: M.Order) -> dict | None:
    """Where the freight is right now, if a truck is working on it or it sits at a terminal."""
    if o.status not in ACTIVE:
        return None
    for t in db.scalars(select(M.Trip).where(M.Trip.status.in_(OPEN_TRIP)).order_by(M.Trip.planned_start)):
        ahead = [s for s in t.stops if s.status != "done"]
        mine = next((s for s in ahead if o.id in (s.order_ids or []) or o.id in (s.drop_ids or [])), None)
        if mine is None:
            continue
        final = next((s for s in ahead if s.kind == "delivery" and o.id in (s.order_ids or [])), None)
        out = {"trip_status": t.status, "heading_to": mine.kind, "next_stop": {"name": mine.name if mine.kind != "relocate" else "", "lon": mine.lon, "lat": mine.lat,
               "eta": iso(mine.eta or mine.planned_arrive)}, "delivery_eta": iso((final.eta or final.planned_arrive) if final else None),
               "delivery_eta_lo": iso(final.eta_lo if final else None), "delivery_eta_hi": iso(final.eta_hi if final else None),
               "stops_before": 0, "truck": None, "route": [], "driver": "", "delay": None}
        if t.status != "in_progress":
            return out
        before = ahead[:ahead.index(mine)]
        out["stops_before"] = sum(1 for s in before if s.kind in ("pickup", "delivery"))
        trc = db.scalars(select(M.Tractor).where(M.Tractor.id == (t.tractor_id or 0))).first()
        drv = db.scalars(select(M.Driver).where(M.Driver.id == (t.driver_id or 0))).first()
        stt = t.state or {}
        if trc is not None:
            out["truck"] = {"unit": trc.unit, "lon": round(trc.lon, 4), "lat": round(trc.lat, 4), "heading": round(trc.heading),
                            "phase": stt.get("phase") or "driving", "on_board": o.picked_up_at is not None and o.at_terminal_id is None}
            cur, pts = (trc.lon, trc.lat), []
            for s in before + [mine]:  # the road ahead as far as this customer's stop, and no further
                pts.extend(graph().route(cur[0], cur[1], s.lon, s.lat)["points"])
                cur = (s.lon, s.lat)
            out["route"] = pts
        out["driver"] = drv.name.split()[0] if drv else ""
        delay = {k: v for k, v in (stt.get("delay") or {}).items() if v and v > 10}
        if delay:
            cause = max(delay, key=delay.get)
            out["delay"] = {"cause": cause, "minutes": round(delay[cause])}
        return out
    if o.at_terminal_id:
        term = db.scalars(select(M.Terminal).where(M.Terminal.id == o.at_terminal_id)).first()
        if term is not None:
            return {"trip_status": None, "heading_to": None, "next_stop": None, "delivery_eta": None, "stops_before": 0, "truck": None, "route": [],
                    "driver": "", "delay": None, "terminal": {"name": term.name, "city": term.city, "state": term.state, "lon": term.lon, "lat": term.lat}}
    return None


def _milestones(o: M.Order, phase: str) -> list[dict]:
    if phase in ("cancelled", "declined"):
        return [{"key": "booked", "label": "Booked", "state": "done", "at": iso(o.created_at)},
                {"key": phase, "label": PHASE_LABEL[phase], "state": "late", "at": None}]
    if o.mode == "LTL":
        keys = ["booked", "scheduled", "picked_up", "at_origin_terminal"]
        if o.origin_terminal_id != o.dest_terminal_id:
            keys += ["linehaul", "at_dest_terminal"]
        keys += ["out_for_delivery", "delivered"]
    else:
        keys = ["booked", "scheduled", "picked_up", "in_transit", "delivered"]
    cur = {"to_pickup": "scheduled", "partner": "scheduled", "at_hub": "linehaul"}.get(phase, phase)
    if o.mode == "FTL" and cur == "in_transit" and o.picked_up_at is None:
        cur = "scheduled"
    at = keys.index(cur) if cur in keys else 0
    times = {"booked": o.created_at, "picked_up": o.picked_up_at, "delivered": o.delivered_at}
    plans = {"picked_up": o.pickup_open, "delivered": o.delivery_close}
    out = []
    for i, k in enumerate(keys):
        done = i < at or (i == at and k in ("booked", "delivered", "picked_up") and times.get(k) is not None) or phase == "delivered"
        out.append({"key": k, "label": PHASE_LABEL[k], "state": "done" if done else "now" if i == at else "todo",
                    "at": iso(times.get(k)), "planned": iso(plans.get(k)) if not done else None})
    if o.mode == "FTL" and at == keys.index("in_transit"):
        out[at]["state"] = "now"
    return out


def _pod(pod: dict | None, private: bool) -> dict | None:
    """The delivery receipt as a customer may see it. The pictures the driver took are for the customer only, never the public link."""
    if not pod:
        return None
    out = {k: pod.get(k) for k in ("signed_by", "time", "pieces", "expected", "exceptions", "seal") if pod.get(k) not in (None, "")}
    out["by"] = "driver" if pod.get("by") == "driver" else "system"
    if private:
        out["docs"] = [{"id": int(x["id"]), "kind": str(x.get("kind") or "photo")} for x in (pod.get("docs") or []) if isinstance(x, dict) and x.get("id")]
    return out


def _detail(db: Session, o: M.Order, private: bool) -> dict:
    """A shipment with its live position. ``private`` adds what only the customer itself may see: money and paperwork."""
    live = _live(db, o)
    d = _ship(o, _refs(db, [o.id]).get(o.id, "") if private else "", live)
    eta = (live or {}).get("delivery_eta")
    if o.status == "brokered":
        eta = ((o.rate or {}).get("broker") or {}).get("deliver")
    d["eta"] = None if o.status in DONE else eta
    ranged = d["eta"] and o.status != "brokered" and live and live.get("trip_status") == "in_progress"
    d["eta_lo"], d["eta_hi"] = (live.get("delivery_eta_lo"), live.get("delivery_eta_hi")) if ranged else (None, None)
    promised = o.delivery_close
    d["eta_late_min"] = round(max(0.0, (datetime.fromisoformat(d["eta"]) - promised).total_seconds() / 60)) if d["eta"] else 0
    d["live"] = live
    d["milestones"] = _milestones(o, d["phase"])
    d["now"] = iso(S.now(db))
    d["carrier"] = o.carrier if o.status == "brokered" or o.carrier else ""
    pod = None
    for e in db.scalars(select(M.Event).where(M.Event.entity == "order", M.Event.entity_id == o.id, M.Event.kind == "delivered")):
        pod = (e.data or {}).get("pod")
    d["pod"] = _pod(pod, private)
    if not private:
        for k in ("price", "reference", "can_cancel", "freight_class", "commodity", "accessorials"):
            d.pop(k, None)
        return d
    det = _details(db, [o.origin_id, o.dest_id])
    for key, lid in (("origin", o.origin_id), ("dest", o.dest_id)):
        d[key] = {**d[key], "street": det[lid].street if lid in det else "", "zip": det[lid].zip if lid in det else ""}
    d["lines"] = [{"label": l["label"], "amount": l["amount"]} for l in (o.rate or {}).get("lines", [])]
    # extra charges the carrier has approved but not yet invoiced: shown now, so the invoice is no surprise
    extras = db.scalars(select(M.OrderCharge).where(M.OrderCharge.order_id == o.id, M.OrderCharge.status == "approved").order_by(M.OrderCharge.id)).all()
    if extras:
        d["lines"] += [{"label": c.label, "amount": round(c.amount, 2)} for c in extras]
        d["price"] = round(d["price"] + sum(c.amount for c in extras), 2)
    inv = db.scalars(select(M.Invoice).where(M.Invoice.order_id == o.id)).first()
    d["invoice"] = _invoice(inv, o) if inv else None
    d["co2_kg"] = round(o.co2_kg, 1) if o.co2_kg else None
    return d


def _invoice(inv: M.Invoice, o: M.Order | None = None) -> dict:
    d = {"id": inv.id, "number": inv.number, "order_id": inv.order_id, "issued": iso(inv.issued), "due": iso(inv.due),
         "lines": [{"label": l["label"], "amount": l["amount"]} for l in inv.lines or []], "total": inv.total, "status": inv.status}
    if o is not None:
        d["order"] = o.number
        d["lane"] = f"{o.origin.city}, {o.origin.state} to {o.dest.city}, {o.dest.state}"
    return d


# ----------------------------------------------------------------------------- the customer's routes
@router.get("/me")
def me(cid: int = Depends(customer_id), db: Session = Depends(get_db)):
    c = _customer(db, cid)
    R = S.rates(db)
    return {"customer": {"id": c.id, "name": c.name, "code": c.code, "terms_days": c.terms_days}, "carrier": S.company(db).name, "now": iso(S.now(db)),
            "staff": auth.principal().role != "customer",  # carrier staff working on this customer's behalf
            "accessorials": [{"code": k, "label": v["label"], "amount": v["amount"]} for k, v in R["accessorials"].items()],
            "freight_classes": sorted((float(k) for k in R["ltl"]["class_factor"]), key=float), "quote_valid_hours": QUOTE_VALID_HOURS}


@router.get("/summary")
def summary(cid: int = Depends(customer_id), db: Session = Depends(get_db)):
    _customer(db, cid)
    now = S.now(db)
    rows = db.scalars(select(M.Order).where(*_visible(cid))).all()
    active = [o for o in rows if o.status in ACTIVE]
    done = [o for o in rows if o.status in DONE]
    late = [o for o in done if (o.delivery_late_min or 0) > 1]
    invs = db.scalars(select(M.Invoice).where(M.Invoice.customer_id == cid)).all()
    return {"now": iso(now), "active": len(active), "moving": sum(1 for o in active if o.status in ("picked_up", "in_transit") or (o.status == "brokered" and o.picked_up_at)),
            "due_today": sum(1 for o in active if o.delivery_close.date() == now.date()),
            "delivered": len(done), "on_time_pct": round(100.0 * (len(done) - len(late)) / len(done), 1) if done else None,
            "open_balance": round(sum(i.total for i in invs if i.status != "paid"), 2), "open_invoices": sum(1 for i in invs if i.status != "paid"),
            "spend": round(sum(i.total for i in invs), 2), "co2_kg": round(sum(o.co2_kg or 0.0 for o in done)),
            "open_quotes": db.scalar(select(func.count()).select_from(M.Quote).where(M.Quote.customer_id == cid, M.Quote.status == "open", M.Quote.expires > now)) or 0}


@router.get("/shipments")
def shipments(cid: int = Depends(customer_id), db: Session = Depends(get_db), show: str = "active", q: str | None = None,
              limit: int = Query(60, ge=1, le=300), offset: int = Query(0, ge=0)):
    _customer(db, cid)
    qy = select(M.Order).where(*_visible(cid))
    if show == "active":
        qy = qy.where(M.Order.status.in_(ACTIVE))
    elif show == "delivered":
        qy = qy.where(M.Order.status.in_(DONE))
    elif show == "closed":
        qy = qy.where(M.Order.status.in_(("cancelled", "declined")))
    if q:
        refs = select(M.Quote.order_id).where(M.Quote.customer_id == cid, M.Quote.reference.ilike(f"%{q}%"), M.Quote.order_id.is_not(None))
        qy = qy.where(or_(M.Order.number.ilike(f"%{q}%"), M.Order.id.in_(refs)))
    total = db.scalar(select(func.count()).select_from(qy.subquery()))
    order = (M.Order.delivery_close, M.Order.id) if show == "active" else (M.Order.created_at.desc(), M.Order.id.desc())
    rows = db.scalars(qy.order_by(*order).limit(limit).offset(offset)).all()
    refs = _refs(db, [o.id for o in rows])
    return {"total": total, "shipments": [_ship(o, refs.get(o.id, "")) for o in rows]}


@router.get("/shipments/{oid}")
def shipment(oid: int, cid: int = Depends(customer_id), db: Session = Depends(get_db)):
    return _detail(db, _order(db, cid, oid), private=True)


@router.get("/shipments/{oid}/pictures/{doc_id}")
def shipment_picture(oid: int, doc_id: int, cid: int = Depends(customer_id), db: Session = Depends(get_db)):
    """A picture the driver took at the delivery of this shipment: the receiver's signature or the freight on the dock."""
    o = _order(db, cid, oid)
    shown = {x["id"] for x in ((_detail(db, o, private=True).get("pod") or {}).get("docs") or [])}
    doc = db.get(M.Document, doc_id) if doc_id in shown else None
    if doc is None:
        bad("Picture not found.", 404)
    return Response(content=doc.data, media_type=doc.mime, headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


@router.post("/shipments/{oid}/cancel")
def cancel_shipment(oid: int, cid: int = Depends(customer_id)):
    from . import main

    with LOCK, dbm.session_scope() as db:
        o = _order(db, cid, oid)
        if o.status not in ("booked", "planned", "dispatched") or o.source == "spot":
            bad(f"{o.number} is already on its way, so it cannot be cancelled here. Call the carrier.")
        main._cancel_order(db, o, "cancelled by the customer in the portal", "customer")
        return _detail(db, o, private=True)


@router.post("/shipments/{oid}/share")
def share_shipment(oid: int, cid: int = Depends(customer_id)):
    """A link the customer can pass to whoever is waiting for the freight. It shows that one shipment and no prices."""
    with dbm.session_scope() as db:
        o = _order(db, cid, oid)
        return _share(db, o, "shared by the customer")


def _share(db: Session, o: M.Order, label: str) -> dict:
    code = secrets.token_urlsafe(18)
    db.add(M.PortalAccess(customer_id=o.customer_id, order_id=o.id, kind="shipment", token_hash=auth.digest(code), label=label[:80], created=_utcnow()))
    return {"code": code, "path": f"/track/{code}", "order": o.number}


# -- addresses
def _addresses(db: Session, cid: int) -> list[M.Location]:
    """The customer's own places, plus anywhere it has shipped from or to before."""
    used = set()
    for a, b in db.execute(select(M.Order.origin_id, M.Order.dest_id).where(M.Order.customer_id == cid, M.Order.status != "forecast")):
        used.update((a, b))
    own = db.scalars(select(M.Location).where(M.Location.customer_id == cid)).all()
    ids = used - {l.id for l in own}
    more = db.scalars(select(M.Location).where(M.Location.id.in_(ids))).all() if ids else []
    return sorted(list(own) + list(more), key=lambda l: (l.customer_id != cid, l.name))


def _cities(db: Session) -> dict[str, dict]:
    """Towns the carrier already serves: the middle of the places it knows in each."""
    acc: dict[str, list] = {}
    for l in db.scalars(select(M.Location)):
        a = acc.setdefault(f"{l.city}, {l.state}", [0.0, 0.0, 0, l.city, l.state])
        a[0], a[1], a[2] = a[0] + l.lon, a[1] + l.lat, a[2] + 1
    for t in db.scalars(select(M.Terminal)):
        acc.setdefault(f"{t.city}, {t.state}", [t.lon, t.lat, 1, t.city, t.state])
    return {k: {"city": v[3], "state": v[4], "lon": round(v[0] / v[2], 4), "lat": round(v[1] / v[2], 4)} for k, v in sorted(acc.items())}


LOWER_48 = {"AL", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO",
            "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY"}


def zip_place(code) -> dict:
    """Where a US ZIP code is. The freight is routed to the middle of the ZIP area, which is within a few miles of any street in it."""
    z = re.sub(r"\s", "", str(code or ""))[:10]
    if not re.fullmatch(r"\d{5}(-\d{4})?", z):
        bad("A ZIP code is five digits, like 02134.")
    z = z[:5]
    hit = next((m for m in zipcodes.matching(z) if m.get("lat") and m.get("long")), None)
    if hit is None:
        bad(f"{z} is not a ZIP code we can find. Check the digits.")
    if hit["state"] not in LOWER_48:
        bad(f"{z} is in {hit['state']}. We haul by road within the lower 48 states only.")
    return {"zip": z, "city": hit["city"], "state": hit["state"], "lon": round(float(hit["long"]), 4), "lat": round(float(hit["lat"]), 4)}


def _details(db: Session, ids) -> dict[int, M.LocationAddress]:
    ids = [i for i in ids if i]
    return {d.location_id: d for d in db.scalars(select(M.LocationAddress).where(M.LocationAddress.location_id.in_(ids)))} if ids else {}


def _loc(l: M.Location, cid: int, d: M.LocationAddress | None = None) -> dict:
    return {**_place(l), "kind": l.kind, "own": l.customer_id == cid, "open_hour": l.open_hour, "close_hour": l.close_hour, "liftgate": l.liftgate,
            "residential": l.residential, "ltl": l.terminal_id is not None, "street": d.street if d else "", "zip": d.zip if d else ""}


@router.get("/locations")
def locations(cid: int = Depends(customer_id), db: Session = Depends(get_db)):
    _customer(db, cid)
    rows = _addresses(db, cid)
    det = _details(db, [l.id for l in rows])
    return {"locations": [_loc(l, cid, det.get(l.id)) for l in rows], "cities": list(_cities(db))}


@router.get("/zip/{code}")
def zip_lookup(code: str, cid: int = Depends(customer_id), db: Session = Depends(get_db)):
    """Tell the form which town a ZIP code is, and whether shared-truck service reaches it."""
    z = zip_place(code)
    return {**z, "ltl": _near_terminal(db, z["lon"], z["lat"]) is not None}


def _near_terminal(db: Session, lon: float, lat: float) -> int | None:
    ltl = [t for t in db.scalars(select(M.Terminal)) if t.ltl]
    near = min(ltl, key=lambda t: haversine(lon, lat, t.lon, t.lat)) if ltl else None
    return near.id if near and haversine(lon, lat, near.lon, near.lat) < 120 else None


def _new_location(db: Session, cid: int, body: dict, what: str = "address") -> M.Location:
    """Add a place for this customer from a ZIP code (or, as before, a town the carrier already serves)."""
    if body.get("zip"):
        spot = zip_place(body["zip"])
    else:
        spot = _cities(db).get(str(body.get("city") or ""))
        if spot is None:
            bad(f"Enter the ZIP code of the {what}.")
        spot = {**spot, "zip": ""}
    street = str(body.get("street") or "").strip()[:120]
    name = str(body.get("name") or "").strip() or (street or f"{spot['city']} {spot['zip']}".strip())
    if not 2 <= len(name) <= 80:
        bad("The name of the place must be between 2 and 80 characters.")
    mine = _addresses(db, cid)
    det = _details(db, [l.id for l in mine])
    for l in mine:  # the same place asked for twice is the same place
        if l.name.lower() == name.lower() and l.city == spot["city"] and l.state == spot["state"] and (not spot["zip"] or (det.get(l.id) and det[l.id].zip == spot["zip"])):
            return l
    try:
        open_h, close_h = float(body.get("open_hour", 8)), float(body.get("close_hour", 17))
    except (TypeError, ValueError):
        bad("The receiving hours must be numbers, like 8 and 17.")
    if not 0 <= open_h < close_h <= 24 or close_h - open_h < 2:
        bad("The receiving hours must span at least two hours within one day.")
    loc = M.Location(customer_id=cid, name=name, city=spot["city"], state=spot["state"], lon=spot["lon"], lat=spot["lat"], kind="both",
                     open_hour=open_h, close_hour=close_h, dwell_min=45.0, residential=bool(body.get("residential")), liftgate=bool(body.get("liftgate")),
                     terminal_id=_near_terminal(db, spot["lon"], spot["lat"]))
    db.add(loc)
    db.flush()
    if spot["zip"] or street:
        db.add(M.LocationAddress(location_id=loc.id, street=street, zip=spot["zip"]))
        db.flush()
    return loc


@router.post("/locations")
def add_location(body: dict = Body(...), cid: int = Depends(customer_id)):
    with dbm.session_scope() as db:
        _customer(db, cid)
        loc = _new_location(db, cid, body)
        return _loc(loc, cid, _details(db, [loc.id]).get(loc.id))


# -- quotes
def _quote_dict(q: M.Quote, now: datetime, places: dict | None = None) -> dict:
    status = "expired" if q.status == "open" and q.expires <= now else q.status
    d = {"id": q.id, "number": q.number, "created": iso(q.created), "expires": iso(q.expires), "status": status, "inputs": q.inputs, "options": q.options,
         "chosen": q.chosen, "order_id": q.order_id, "reference": q.reference}
    if places:
        d["origin"], d["dest"] = places.get(q.inputs.get("origin_id")), places.get(q.inputs.get("dest_id"))
    return d


def _pickup(body: dict, now: datetime) -> tuple[datetime, datetime]:
    try:
        pu_open = datetime.fromisoformat(str(body["pickup_open"])) if body.get("pickup_open") else None
    except ValueError:
        bad("The pickup time must be a date and time, like 2027-01-12T09:00.")
    if pu_open is None:
        pu_open = (now + timedelta(hours=6)).replace(minute=0, second=0, microsecond=0)
    if pu_open.tzinfo is not None:
        pu_open = pu_open.replace(tzinfo=None)
    if pu_open < now + timedelta(hours=1):
        bad("Pickup must be at least an hour from now, so a truck can get there.")
    if pu_open > now + timedelta(days=30):
        bad("Pickup can be at most 30 days ahead.")
    return pu_open, pu_open + timedelta(hours=4)


@router.post("/quotes")
def make_quote(body: dict = Body(...), cid: int = Depends(customer_id)):
    """Price a shipment every way the carrier can move it, and hold those prices."""
    from . import main

    with LOCK, dbm.session_scope() as db:
        _customer(db, cid)
        now = S.now(db)
        try:
            weight, pallets = float(body.get("weight") or 0), float(body.get("pallets") or 0)
        except (TypeError, ValueError):
            bad("Weight and pallets must be numbers.")
        if weight <= 0:
            bad("Enter the total weight in pounds.")
        if pallets <= 0:
            bad("Enter how many pallets there are.")
        pu_open, pu_close = _pickup(body, now)
        mine = {l.id for l in _addresses(db, cid)}
        ends = []
        for key, what in (("origin", "pickup"), ("dest", "delivery")):
            new = body.get(f"{key}_new")
            if isinstance(new, dict) and (new.get("zip") or new.get("city")):
                ends.append(_new_location(db, cid, new, f"{what} address").id)
                continue
            try:
                lid = int(body.get(f"{key}_id") or 0)
            except (TypeError, ValueError):
                lid = 0
            if not lid:
                bad(f"Choose the {what} address, or enter its ZIP code.")
            if lid not in mine:
                bad(f"The {what} address is not on your list. Choose one from the list, or enter its ZIP code.")
            ends.append(lid)
        a_id, b_id = ends
        if a_id == b_id:
            bad("The pickup and the delivery are the same place.")
        body = {**body, "origin_id": a_id, "dest_id": b_id}
        acc = [a for a in (body.get("accessorials") or []) if a in S.rates(db)["accessorials"]]
        costs = S.costs(db)
        options, why, miles = [], {}, 0.0
        for mode in ("LTL", "FTL"):
            try:
                x = main._order_inputs(db, {**body, "mode": mode, "accessorials": acc, "equipment": "dryvan" if mode == "LTL" else body.get("equipment", "dryvan")})
            except HTTPException as e:
                if mode == "FTL":
                    raise
                why[mode] = e.detail
                continue
            if x["equipment"] not in ("dryvan", "reefer"):
                bad("The trailer must be a dry van or a refrigerated one.")
            miles = x["miles"]
            for service in ("standard", "expedited"):
                r = rate_order({**x, "service": service, "origin_state": x["a"].state, "dest_state": x["b"].state}, S.rates(db))
                d_open, d_close = importer.delivery_window(mode, pu_open, pu_close, x["miles"], x["b"], service, 1.35)
                gallons = x["miles"] / costs["mpg_full"]
                share = 1.0 if mode == "FTL" else min(1.0, max(x["weight"] / 24000.0, x["pallets"] / 20.0))  # the part of a typical LTL trailer it fills
                options.append({"key": f"{mode}-{service}", "mode": mode, "service": service, "total": r["total"], "lines": r["lines"],
                                "delivery_open": iso(d_open), "delivery_close": iso(d_close),
                                "transit_days": max(0, (d_close.date() - pu_open.date()).days), "co2_kg": round(gallons * costs["co2_per_gallon"] * share)})
        # paying for expedited is only an option where it actually gets the freight there sooner
        std = {o["mode"]: o["delivery_close"] for o in options if o["service"] == "standard"}
        options = [o for o in options if o["service"] == "standard" or o["delivery_close"] < std[o["mode"]]]
        options.sort(key=lambda o: o["total"])
        x_in = {"origin_id": a_id, "dest_id": b_id, "weight": float(body["weight"]), "pallets": float(body.get("pallets", 1)),
                "freight_class": float(body.get("freight_class", 70)), "equipment": body.get("equipment", "dryvan"), "accessorials": acc,
                "commodity": str(body.get("commodity") or "")[:60], "pickup_open": iso(pu_open), "pickup_close": iso(pu_close),
                "miles": round(miles, 1), "not_offered": why}
        q = M.Quote(customer_id=cid, number=S.next_number(db, "quote", "Q"), created=now, expires=now + timedelta(hours=QUOTE_VALID_HOURS),
                    inputs=x_in, options=options)
        db.add(q)
        db.flush()
        return _quote_dict(q, now, _places(db, [a_id, b_id]))


def _places(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    det = _details(db, ids)
    return {l.id: {**_place(l), "street": det[l.id].street if l.id in det else "", "zip": det[l.id].zip if l.id in det else ""}
            for l in db.scalars(select(M.Location).where(M.Location.id.in_(ids)))} if ids else {}


@router.get("/quotes")
def quotes(cid: int = Depends(customer_id), db: Session = Depends(get_db), limit: int = Query(40, ge=1, le=200)):
    _customer(db, cid)
    now = S.now(db)
    rows = db.scalars(select(M.Quote).where(M.Quote.customer_id == cid).order_by(M.Quote.id.desc()).limit(limit)).all()
    places = _places(db, [i for q in rows for i in (q.inputs.get("origin_id"), q.inputs.get("dest_id"))])
    return [_quote_dict(q, now, places) for q in rows]


@router.post("/quotes/{qid}/book")
def book_quote(qid: int, body: dict = Body(default={}), cid: int = Depends(customer_id)):
    """Turn a held price into an order, at exactly that price."""
    with LOCK, dbm.session_scope() as db:
        cust = _customer(db, cid)
        now = S.now(db)
        q = db.scalars(select(M.Quote).where(M.Quote.id == qid, M.Quote.customer_id == cid)).first()
        if q is None:
            bad("Quote not found.", 404)
        if q.status == "booked":
            bad(f"{q.number} has already been booked.")
        if q.expires <= now:
            bad(f"{q.number} has expired. Ask for a new price.")
        opt = next((o for o in q.options if o["key"] == body.get("option")), None)
        if opt is None:
            bad("Choose one of the options on the quote.")
        x = q.inputs
        pu_open, pu_close = datetime.fromisoformat(x["pickup_open"]), datetime.fromisoformat(x["pickup_close"])
        if pu_open < now + timedelta(minutes=30):
            bad("The pickup time on this quote has passed. Ask for a new price with a later pickup.")
        a = db.scalars(select(M.Location).where(M.Location.id == x["origin_id"])).first()
        b = db.scalars(select(M.Location).where(M.Location.id == x["dest_id"])).first()
        if a is None or b is None:
            bad("An address on this quote no longer exists. Ask for a new price.")
        ltl = opt["mode"] == "LTL"
        rate = {"lines": opt["lines"], "total": opt["total"], "quote": q.number}
        o = M.Order(number=S.next_number(db, "order", "L" if ltl else "F"), customer_id=cust.id, mode=opt["mode"], origin_id=a.id, dest_id=b.id,
                    pickup_open=pu_open, pickup_close=pu_close, delivery_open=datetime.fromisoformat(opt["delivery_open"]),
                    delivery_close=datetime.fromisoformat(opt["delivery_close"]), weight=x["weight"], pallets=x["pallets"], freight_class=x["freight_class"],
                    equipment="dryvan" if ltl else x["equipment"], commodity=x.get("commodity") or cust.industry, service=opt["service"],
                    accessorials=x["accessorials"], miles=graph().miles(a.lon, a.lat, b.lon, b.lat), status="booked",
                    origin_terminal_id=a.terminal_id if ltl else None, dest_terminal_id=b.terminal_id if ltl else None, created_at=now, rate=rate,
                    revenue=opt["total"])
        db.add(o)
        db.flush()
        q.status, q.chosen, q.order_id, q.reference = "booked", opt["key"], o.id, str(body.get("reference") or "").strip()[:40]
        who = auth.principal()
        if who.role == "customer":
            S.log(db, "order_booked", f"Order {o.number} booked by {cust.name} in the customer portal from quote {q.number}: {a.city} to {b.city}, ${opt['total']:,.0f}.",
                  "order", o.id, "customer")
        else:
            S.log(db, "order_booked", f"Order {o.number} booked for {cust.name} by {who.name or 'staff'} from quote {q.number}: {a.city} to {b.city}, ${opt['total']:,.0f}.",
                  "order", o.id, "dispatcher")
        st = S.sim(db)
        st.counters["ftl_dirty"] = True
        S.touch(st, "counters")
        return {"quote": _quote_dict(q, now), "shipment": _ship(o, q.reference)}


@router.get("/invoices")
def invoices(cid: int = Depends(customer_id), db: Session = Depends(get_db), limit: int = Query(200, ge=1, le=1000)):
    _customer(db, cid)
    rows = db.scalars(select(M.Invoice).where(M.Invoice.customer_id == cid).order_by(M.Invoice.id.desc()).limit(limit)).all()
    orders = {o.id: o for o in db.scalars(select(M.Order).where(M.Order.id.in_([i.order_id for i in rows]), M.Order.customer_id == cid))} if rows else {}
    return [_invoice(i, orders.get(i.order_id)) for i in rows]


# ----------------------------------------------------------------------------- public tracking by link
@public.get("/track/{code}")
def track(code: str):
    """One shipment for whoever holds its link: where it is and when it arrives. No prices, no paperwork."""
    with tenant.system():
        with dbm.session_scope() as db:
            row = db.scalars(select(M.PortalAccess).where(M.PortalAccess.token_hash == auth.digest(code), M.PortalAccess.kind == "shipment")).first()
            found = None if row is None or row.revoked or row.order_id is None else (row.company_id, row.customer_id, row.order_id)
    if found is None:
        bad("This tracking link is not valid. Ask whoever sent it for a new one.", 404)
    with tenant.use(found[0]):
        with dbm.session_scope() as db:
            o = db.scalars(select(M.Order).where(M.Order.id == found[2], M.Order.customer_id == found[1], M.Order.status.notin_(HIDDEN))).first()
            if o is None:
                bad("This tracking link is not valid. Ask whoever sent it for a new one.", 404)
            d = _detail(db, o, private=False)
            d["carrier_name"] = S.company(db).name
            return d


# ----------------------------------------------------------------------------- carrier staff
@admin.get("/customers")
def admin_customers(db: Session = Depends(get_db)):
    counts: dict[int, dict] = {}
    for cid, status, n in db.execute(select(M.Order.customer_id, M.Order.status, func.count()).where(M.Order.status.notin_(HIDDEN)).group_by(M.Order.customer_id, M.Order.status)):
        c = counts.setdefault(cid, {"active": 0, "delivered": 0})
        c["active"] += n if status in ACTIVE else 0
        c["delivered"] += n if status in DONE else 0
    links = dict(db.execute(select(M.PortalAccess.customer_id, func.count()).where(M.PortalAccess.kind == "customer", M.PortalAccess.revoked.is_(False)).group_by(M.PortalAccess.customer_id)).all())
    nq = dict(db.execute(select(M.Quote.customer_id, func.count()).group_by(M.Quote.customer_id)).all())
    return [{"id": c.id, "code": c.code, "name": c.name, "industry": c.industry, "priority": c.priority, **counts.get(c.id, {"active": 0, "delivered": 0}),
             "links": links.get(c.id, 0), "quotes": nq.get(c.id, 0)} for c in db.scalars(select(M.Customer).order_by(M.Customer.name))]


@admin.get("/links")
def admin_links(db: Session = Depends(get_db), customer_id: int | None = None):
    qy = select(M.PortalAccess).where(M.PortalAccess.revoked.is_(False)).order_by(M.PortalAccess.id.desc())
    if customer_id:
        qy = qy.where(M.PortalAccess.customer_id == customer_id)
    rows = db.scalars(qy.limit(200)).all()
    orders = {o.id: o.number for o in db.scalars(select(M.Order).where(M.Order.id.in_([r.order_id for r in rows if r.order_id])))} if rows else {}
    return [{"id": r.id, "customer_id": r.customer_id, "kind": r.kind, "label": r.label, "created": iso(r.created), "order": orders.get(r.order_id)} for r in rows]


@admin.post("/links")
def admin_new_link(body: dict = Body(...)):
    """A way in for one customer. The key is shown once, here, and only its hash is kept."""
    with dbm.session_scope() as db:
        cust = db.scalars(select(M.Customer).where(M.Customer.id == int(body.get("customer_id") or 0))).first()
        if cust is None:
            bad("Unknown customer.", 404)
        key = auth.issue_token(db, auth.ensure_customer_user(db, cust), days=90)
        row = M.PortalAccess(customer_id=cust.id, kind="customer", session_id=auth.token_id(db, key), label=str(body.get("label") or "Portal link")[:80],
                             created=_utcnow())
        db.add(row)
        db.flush()
        S.log(db, "portal_link", f"A customer portal link was made for {cust.name}.", "customer", cust.id, "dispatcher")
        return {"id": row.id, "key": key, "path": f"/portal?key={key}", "customer": cust.name, "days": 90}


@admin.delete("/links/{lid}")
def admin_revoke(lid: int):
    with dbm.session_scope() as db:
        row = db.scalars(select(M.PortalAccess).where(M.PortalAccess.id == lid)).first()
        if row is None:
            bad("Link not found.", 404)
        row.revoked = True
        if row.session_id:
            auth.revoke_token_id(db, row.session_id)
        return {"ok": True}


@admin.post("/track-links")
def admin_track_link(body: dict = Body(...)):
    with dbm.session_scope() as db:
        o = db.scalars(select(M.Order).where(M.Order.id == int(body.get("order_id") or 0), M.Order.status.notin_(HIDDEN))).first()
        if o is None:
            bad("Order not found.", 404)
        return _share(db, o, "shared by the carrier")


@admin.get("/quotes")
def admin_quotes(db: Session = Depends(get_db), limit: int = Query(60, ge=1, le=300)):
    now = S.now(db)
    rows = db.scalars(select(M.Quote).order_by(M.Quote.id.desc()).limit(limit)).all()
    names = {c.id: c.name for c in db.scalars(select(M.Customer))}
    places = _places(db, [i for q in rows for i in (q.inputs.get("origin_id"), q.inputs.get("dest_id"))])
    return [{**_quote_dict(q, now, places), "customer": names.get(q.customer_id, "")} for q in rows]
