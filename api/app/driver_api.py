"""The driver's phone view, and what the dispatch office sees of it.

A driver signs in with their driver code and a PIN the dispatcher issued, then sees only their own
work: the trip they are on, its stops and freight, their legal driving hours, pay and messages.
They can confirm a pickup, capture proof of delivery (a signature, photos and any damage or
shortage), report a problem and talk to dispatch.

Everything under /api/driver is for drivers; /api/fleet/drivers/... and /api/documents are for staff.
"""
from __future__ import annotations

import base64
import binascii
import random
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tms_optimizer.hos import BREAK_AFTER, CYCLE_LIMIT, DRIVE_LIMIT, WINDOW_LIMIT

from . import auth, planning, tenant
from . import models as M
from . import services as S
from .db import get_db
from .geo import graph
from .sim.engine import HOLD_MAX_MIN, LOCK
from .sim.signals import make_breakdown

router = APIRouter()
gate: list = []  # every route is checked in one place, by auth.gate on the app

MAX_IMAGE_BYTES = 1_500_000
MAX_PHOTOS = 4
LATE_PAPERWORK_H = 24.0
EXCEPTIONS = {"damage": "Damage", "shortage": "Shortage", "overage": "Overage"}
REPORTS = {"breakdown": "Breakdown", "delay": "Running late", "dock": "Held at the dock", "safety": "Safety concern", "other": "Other"}
INSPECTION_ITEMS = ["Brakes and air lines", "Tires and wheels", "Lights and reflectors", "Coupling and fifth wheel", "Mirrors and windshield",
                    "Fluid leaks", "Trailer doors and seal", "Emergency equipment"]
PHASE = {"driving": "Driving", "dwell": "At the dock", "waiting": "Waiting for the dock to open", "rest": "10-hour rest", "restart": "34-hour restart",
         "break": "30-minute break", "breakdown": "Broken down"}


def bad(msg: str, code: int = 400):
    raise HTTPException(code, msg)


def iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _real_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _text(v, limit: int, what: str, required: bool = False) -> str:
    if v is None:
        v = ""
    if not isinstance(v, str):
        bad(f"{what} must be text.")
    v = " ".join(v.split()) if limit <= 120 else v.strip()
    if required and not v:
        bad(f"{what} is needed.")
    if len(v) > limit:
        bad(f"{what} is too long: keep it under {limit} characters.")
    return v


# ----------------------------------------------------------------------------- who is calling
def me(db: Session, driver_id: int | None = None) -> M.Driver:
    """The driver this request is about: the signed-in driver, or the one a member of staff asked to preview."""
    p = auth.principal()
    if p.role == "driver":
        did = p.driver_id
    elif p.role in ("owner", "dispatcher"):
        if driver_id is None:
            bad("Say which driver to preview: add ?driver_id= to the address.")
        did = driver_id
    else:
        bad("This screen is for drivers.", 403)
    d = db.get(M.Driver, did or 0)
    if d is None:
        bad("This driver is no longer on the roster. Ask dispatch for a new sign-in.", 401 if p.role == "driver" else 404)
    return d


def _own_trip(db: Session, d: M.Driver, tid: int) -> M.Trip:
    t = db.get(M.Trip, tid)
    if t is None or t.driver_id != d.id:
        bad("That trip is not yours.", 404)
    return t


def _own_stop(db: Session, d: M.Driver, sid: int) -> M.Stop:
    s = db.get(M.Stop, sid)
    if s is None or s.trip is None or s.trip.driver_id != d.id:
        bad("That stop is not on one of your trips.", 404)
    return s


# ----------------------------------------------------------------------------- sign-in
@router.post("/api/driver/login")
def login(body: dict = Body(...), db: Session = Depends(get_db)):
    code = _text(body.get("code"), 12, "Driver code", True).upper()
    pin = _text(str(body.get("pin") or ""), 12, "PIN", True)
    with tenant.system():
        co = auth.company_by_public_id(db, str(body.get("c") or ""))
    if co is None:
        bad("This sign-in link is not valid. Ask dispatch for a new one.", 401)
    with tenant.use(co.id):
        auth.throttle(f"pin:{co.id}:{code}")
        d = db.scalars(select(M.Driver).where(M.Driver.code == code)).first()
        if d is None or not d.pin_hash or not auth.verify_secret(pin, d.pin_hash):
            bad("That driver code and PIN do not match. Check them, or ask dispatch for a new PIN.", 401)
        token = auth.issue_token(db, auth.ensure_driver_user(db, d))
        d.phone_seen = _real_now()
        S.log(db, "driver_signin", f"{d.name} signed in on a phone.", "driver", d.id, "driver")
        db.commit()
        return {"token": token, "driver": {"id": d.id, "code": d.code, "name": d.name}, "company": co.name}


# ----------------------------------------------------------------------------- what the driver sees
def _hos(d: M.Driver, now: datetime) -> dict:
    c = planning.driver_clock(d, now)
    log = (d.hos or {}).get("log") or {}
    days = [(now - timedelta(days=i)).date() for i in range(7, -1, -1)]
    return {"drive_left_min": round(max(0.0, DRIVE_LIMIT - c.drive)), "window_left_min": round(max(0.0, WINDOW_LIMIT - c.window)),
            "break_in_min": round(max(0.0, BREAK_AFTER - c.since_break)), "cycle_left_min": round(max(0.0, CYCLE_LIMIT - c.cycle)),
            "can_drive_min": round(c.drive_left()),
            "limits": {"drive": DRIVE_LIMIT, "window": WINDOW_LIMIT, "break": BREAK_AFTER, "cycle": CYCLE_LIMIT},
            "log": [{"day": x.isoformat(), "hours": round(float(log.get(x.isoformat(), 0.0)) / 60.0, 1)} for x in days]}


def _order_brief(o: M.Order) -> dict:
    # what a driver needs on the dock: no prices, no margins
    return {"id": o.id, "number": o.number, "customer": o.customer.name, "commodity": o.commodity, "weight": round(o.weight), "pallets": int(o.pallets),
            "equipment": o.equipment, "service": o.service, "accessorials": o.accessorials or [], "notes": o.notes, "mode": o.mode,
            "from": f"{o.origin.city}, {o.origin.state}", "to": f"{o.dest.city}, {o.dest.state}"}


def _pod_brief(pod: dict | None) -> dict | None:
    if not pod:
        return None
    return {k: pod.get(k) for k in ("by", "confirmed", "signed_by", "time", "confirmed_at", "pieces", "expected", "seal", "exceptions", "exception", "docs", "note")
            if pod.get(k) is not None}


def _can_confirm(s: M.Stop, now: datetime) -> bool:
    if s.kind not in ("pickup", "delivery"):
        return False
    if s.status == "arrived":
        return s.window_open is None or now >= s.window_open  # parked outside a closed dock, there is nobody to sign yet
    return s.status == "done" and s.actual_depart is not None and now - s.actual_depart <= timedelta(hours=LATE_PAPERWORK_H) and (s.pod or {}).get("by") != "driver"


def _stop(db: Session, s: M.Stop, now: datetime, orders: dict[int, M.Order]) -> dict:
    loc = db.get(M.Location, s.location_id) if s.location_id else None
    ids = s.order_ids or []
    drops = s.drop_ids or []
    notes = []
    if loc is not None:
        notes.append(f"Dock hours {int(loc.open_hour):02d}:{int(loc.open_hour % 1 * 60):02d} to {int(loc.close_hour):02d}:{int(loc.close_hour % 1 * 60):02d}")
        if loc.residential:
            notes.append("Residential address")
        if loc.liftgate:
            notes.append("No dock: use the liftgate")
    return {"id": s.id, "seq": s.seq, "kind": s.kind, "name": s.name, "city": f"{loc.city}, {loc.state}" if loc else "", "lon": s.lon, "lat": s.lat,
            "window_open": iso(s.window_open), "window_close": iso(s.window_close), "planned_arrive": iso(s.planned_arrive), "eta": iso(s.eta),
            "eta_lo": iso(s.eta_lo), "eta_hi": iso(s.eta_hi),
            "actual_arrive": iso(s.actual_arrive), "actual_depart": iso(s.actual_depart), "status": s.status, "late_min": s.late_min,
            "detention_min": s.detention_min, "miles": round(s.miles, 1), "loaded": s.loaded, "rescheduled": s.rescheduled, "notes": notes,
            "orders": [_order_brief(orders[i]) for i in ids if i in orders], "drops": len(drops),
            "expected_pieces": sum(int(orders[i].pallets) for i in ids if i in orders), "expected_weight": round(sum(orders[i].weight for i in ids if i in orders)),
            "pod": _pod_brief(s.pod), "can_confirm": _can_confirm(s, now)}


def _trip(db: Session, t: M.Trip, d: M.Driver, now: datetime, full: bool = True) -> dict:
    stt = t.state or {}
    out = {"id": t.id, "number": t.number, "kind": t.kind, "status": t.status, "planned_start": iso(t.planned_start), "planned_end": iso(t.planned_end),
           "actual_start": iso(t.actual_start), "actual_end": iso(t.actual_end), "miles": round(t.planned_loaded_mi + t.planned_empty_mi),
           "driven": round(t.loaded_mi + t.empty_mi), "stops_total": len(t.stops), "note": t.note, "risk": t.risk,
           "first": t.stops[0].name if t.stops else "", "last": t.stops[-1].name if t.stops else ""}
    if not full:
        return out
    ids = sorted({i for s in t.stops for i in (s.order_ids or [])})
    orders = {o.id: o for o in db.scalars(select(M.Order).where(M.Order.id.in_(ids)))} if ids else {}
    out["stops"] = [_stop(db, s, now, orders) for s in t.stops]
    leg = stt.get("leg")
    phase = stt.get("phase")
    out.update({"phase": phase, "phase_label": PHASE.get(phase or "", ""), "leg": leg, "remaining_min": round(stt.get("remaining", 0.0)) if phase not in (None, "driving", "waiting") else None,
                "leg_miles_left": round(max(0.0, stt.get("leg_miles", 0.0) - stt.get("progress", 0.0)), 1) if phase == "driving" else None})
    cur = t.stops[leg] if t.status == "in_progress" and leg is not None and leg < len(t.stops) else None
    waiting = bool(cur is not None and phase == "dwell" and stt.get("remaining", 1.0) <= 1e-6 and d.hands_on and cur.kind in ("pickup", "delivery")
                   and not (cur.pod or {}).get("confirmed"))
    out["awaiting_you"] = {"stop_id": cur.id, "held_min": round(stt.get("held", 0.0)), "max_min": HOLD_MAX_MIN} if waiting else None
    ev = {e.kind: e for e in db.scalars(select(M.Event).where(M.Event.entity == "trip", M.Event.entity_id == t.id, M.Event.kind.in_(("trip_ack", "inspection")))
                                     .order_by(M.Event.id))}
    out["acknowledged"] = iso(ev["trip_ack"].ts) if "trip_ack" in ev else None
    out["inspection"] = {"ts": iso(ev["inspection"].ts), "defects": (ev["inspection"].data or {}).get("defects", "")} if "inspection" in ev else None
    return out


@router.get("/api/driver/home", dependencies=gate)
def home(db: Session = Depends(get_db), driver_id: int | None = None):
    d = me(db, driver_id)
    st = S.sim(db)
    now = st.now
    if auth.principal().role == "driver" and (d.phone_seen is None or _real_now() - d.phone_seen > timedelta(seconds=30)):
        d.phone_seen = _real_now()
        db.commit()
    trips = db.scalars(select(M.Trip).where(M.Trip.driver_id == d.id, M.Trip.status.in_(planning.OPEN_TRIP)).order_by(M.Trip.planned_start)).all()
    current = next((t for t in trips if t.status == "in_progress"), None)
    upcoming = [t for t in trips if t.status != "in_progress"][:6]
    done = db.scalars(select(M.Trip).where(M.Trip.driver_id == d.id, M.Trip.status == "completed").order_by(M.Trip.actual_end.desc()).limit(4)).all()
    tractor = db.get(M.Tractor, d.tractor_id) if d.tractor_id else None
    if tractor is None and current is not None:
        tractor = db.get(M.Tractor, current.tractor_id or 0)
    trailer = db.get(M.Trailer, tractor.trailer_id) if tractor is not None and tractor.trailer_id else None
    term = db.get(M.Terminal, d.home_terminal_id)
    unread = db.scalar(select(func.count()).select_from(M.Message).where(M.Message.driver_id == d.id, M.Message.sender == "dispatch", M.Message.read.is_(False))) or 0
    return {
        "driver": {"id": d.id, "code": d.code, "name": d.name, "kind": d.kind, "status": d.status, "home": term.name if term else "", "license": d.license,
                   "endorsements": d.endorsements, "hands_on": bool(d.hands_on), "pay": f"${d.pay_rate:.2f} per {'mile' if d.pay_type == 'mile' else 'hour'}"},
        "company": S.company(db).name,
        "truck": {"unit": tractor.unit, "status": tractor.status, "lon": round(tractor.lon, 4), "lat": round(tractor.lat, 4), "heading": round(tractor.heading),
                  "odometer": round(tractor.odometer), "trailer": trailer.unit if trailer else None, "trailer_kind": trailer.kind if trailer else None} if tractor else None,
        "clock": {"now": iso(now), "running": st.running, "speed": st.speed},
        "hos": _hos(d, now),
        "current": _trip(db, current, d, now) if current else None,
        "upcoming": [_trip(db, t, d, now) for t in upcoming[:1]] + [_trip(db, t, d, now, full=False) for t in upcoming[1:]],
        "recent": [_trip(db, t, d, now) for t in done],
        "unread": unread,
        "inspection_items": INSPECTION_ITEMS,
    }


@router.get("/api/driver/route", dependencies=gate)
def route(db: Session = Depends(get_db), driver_id: int | None = None):
    """The road ahead on the trip in progress (or the next one), for the map."""
    d = me(db, driver_id)
    t = db.scalars(select(M.Trip).where(M.Trip.driver_id == d.id, M.Trip.status.in_(planning.OPEN_TRIP))
                   .order_by((M.Trip.status != "in_progress"), M.Trip.planned_start)).first()
    trc = db.get(M.Tractor, (t.tractor_id if t else d.tractor_id) or 0)
    if t is None or trc is None:
        return {"trip_id": None, "points": [], "stops": []}
    pts, cur = [], (trc.lon, trc.lat)
    for s in t.stops:
        if s.status == "done":
            continue
        pts.extend(graph().route(cur[0], cur[1], s.lon, s.lat)["points"])
        cur = (s.lon, s.lat)
    return {"trip_id": t.id, "points": pts, "stops": [{"id": s.id, "name": s.name, "kind": s.kind, "lon": s.lon, "lat": s.lat, "status": s.status} for s in t.stops]}


@router.get("/api/driver/pay", dependencies=gate)
def pay(db: Session = Depends(get_db), driver_id: int | None = None):
    d = me(db, driver_id)
    rows = db.scalars(select(M.Settlement).where(M.Settlement.driver_id == d.id).order_by(M.Settlement.ts.desc()).limit(60)).all()
    trips = {t.id: t for t in db.scalars(select(M.Trip).where(M.Trip.id.in_([r.trip_id for r in rows])))} if rows else {}
    return {"total": round(d.earnings, 2), "miles": round(d.miles), "rate": f"${d.pay_rate:.2f} per {'mile' if d.pay_type == 'mile' else 'hour'}",
            "settlements": [{"id": r.id, "ts": iso(r.ts), "trip": trips[r.trip_id].number if r.trip_id in trips else "", "miles": r.miles, "hours": r.hours,
                             "lines": r.lines, "amount": r.amount} for r in rows]}


# ----------------------------------------------------------------------------- what the driver does
@router.post("/api/driver/hands-on", dependencies=gate)
def hands_on(body: dict = Body(...), db: Session = Depends(get_db), driver_id: int | None = None):
    with LOCK:
        d = me(db, driver_id)
        on = bool(body.get("on"))
        if on != bool(d.hands_on):
            d.hands_on = on
            S.log(db, "driver_mode", f"{d.name} {'now confirms each stop by phone' if on else 'stopped confirming stops by phone; stops close on their own again'}.",
                  "driver", d.id, "driver")
        db.commit()
        return {"hands_on": on}


def _image(data_url, what: str) -> tuple[str, bytes]:
    if not isinstance(data_url, str):
        bad(f"{what} is not a picture.")
    m = re.match(r"^data:(image/(?:png|jpeg));base64,", data_url)
    if not m:
        bad(f"{what} must be a PNG or JPEG picture.")
    try:
        raw = base64.b64decode(data_url[m.end():], validate=True)
    except (binascii.Error, ValueError):
        bad(f"{what} did not arrive whole. Try again.")
    if len(raw) > MAX_IMAGE_BYTES:
        bad(f"{what} is too large. Keep each picture under 1.5 MB.")
    png, jpg = raw.startswith(b"\x89PNG\r\n\x1a\n"), raw.startswith(b"\xff\xd8\xff")
    if (m.group(1) == "image/png" and not png) or (m.group(1) == "image/jpeg" and not jpg):
        bad(f"{what} is not a valid picture.")
    return m.group(1), raw


@router.post("/api/driver/stops/{sid}/confirm", dependencies=gate)
def confirm_stop(sid: int, body: dict = Body(...), db: Session = Depends(get_db), driver_id: int | None = None):
    """Confirm a pickup, or capture proof of delivery: who signed, how many pieces, pictures, anything wrong."""
    with LOCK:
        d = me(db, driver_id)
        s = _own_stop(db, d, sid)
        now = S.now(db)
        trip = s.trip
        uid = _text(body.get("uid"), 40, "The request id")
        if uid and (s.pod or {}).get("uid") == uid:
            return {"ok": True, "pod": _pod_brief(s.pod), "repeat": True}
        if s.kind not in ("pickup", "delivery"):
            bad("There is nothing to sign for at this stop.")
        if s.status == "pending":
            bad("You have not arrived at this stop yet.")
        if s.status == "arrived" and s.window_open is not None and now < s.window_open:
            bad(f"The dock is not open yet. It opens at {s.window_open:%H:%M on %a %d %b}.")
        if not _can_confirm(s, now):
            bad("This stop is closed. Ask dispatch if the paperwork needs correcting.")
        orders = [o for o in (db.get(M.Order, i) for i in (s.order_ids or [])) if o is not None]
        expected = sum(int(o.pallets) for o in orders)
        pieces = body.get("pieces", expected)
        if isinstance(pieces, bool) or not isinstance(pieces, (int, float)) or pieces != int(pieces) or not 0 <= pieces <= 999:
            bad("Pieces must be a whole number, 0 to 999.")
        pieces = int(pieces)
        ex = body.get("exception") or {}
        if not isinstance(ex, dict):
            bad("The exception is not in the expected form.")
        ex_type = ex.get("type") or "none"
        if ex_type not in EXCEPTIONS and ex_type != "none":
            bad("An exception is damage, shortage or overage.")
        ex_note = _text(ex.get("note"), 400, "The exception note")
        if ex_type != "none" and not ex_note:
            bad("Describe what is wrong so the office can follow up.")
        if ex_type == "none" and pieces != expected:
            ex_type, ex_note = ("shortage" if pieces < expected else "overage"), f"Counted {pieces}, paperwork says {expected}."
        signed_by = _text(body.get("received_by"), 80, "The name of the person who signed", required=s.kind == "delivery")
        seal = _text(body.get("seal"), 24, "The seal number")
        note = _text(body.get("note"), 400, "The note")
        photos = body.get("photos") or []
        if not isinstance(photos, list) or len(photos) > MAX_PHOTOS:
            bad(f"Attach up to {MAX_PHOTOS} photos.")
        images = [("photo", *_image(p, "A photo")) for p in photos]
        if s.kind == "delivery":
            if not body.get("signature"):
                bad("The receiver's signature is needed.")
            images.insert(0, ("signature", *_image(body["signature"], "The signature")))
        elif body.get("signature"):
            images.insert(0, ("signature", *_image(body["signature"], "The signature")))
        for old in db.scalars(select(M.Document).where(M.Document.stop_id == s.id)):
            db.delete(old)
        docs = []
        for kind, mime, raw in images:
            doc = M.Document(driver_id=d.id, trip_id=trip.id, stop_id=s.id, order_ids=[o.id for o in orders], kind=kind, mime=mime, size=len(raw), ts=now, data=raw)
            db.add(doc)
            db.flush()
            docs.append({"id": doc.id, "kind": kind})
        ex_text = "none" if ex_type == "none" else f"{EXCEPTIONS[ex_type]}: {ex_note}"
        late = s.status == "done"
        s.pod = {"by": "driver", "confirmed": True, "uid": uid, "signed_by": signed_by, "time": iso(s.actual_arrive), "confirmed_at": iso(now), "pieces": pieces,
                 "expected": expected, "seal": seal, "note": note, "exceptions": ex_text, "exception": {"type": ex_type, "note": ex_note} if ex_type != "none" else None,
                 "docs": docs}
        S.touch(s, "pod")
        what = "delivery" if s.kind == "delivery" else "pickup"
        numbers = ", ".join(o.number for o in orders[:4]) + (f" and {len(orders) - 4} more" if len(orders) > 4 else "")
        S.log(db, "driver_confirm", f"{d.name} confirmed the {what} at {s.name}: {pieces} pieces" + (f", signed by {signed_by}" if signed_by else "")
              + (f", seal {seal}" if seal else "") + (f". {ex_text}" if ex_type != "none" else "") + (" (paperwork sent after leaving)." if late else "."),
              "trip", trip.id, "driver", data={"stop_id": s.id, "orders": [o.id for o in orders], "docs": docs})
        if late and s.kind == "delivery":
            for o in orders:
                S.log(db, "pod_updated", f"Proof of delivery for {o.number} now carries the driver's own capture, signed by {signed_by}.", "order", o.id, "driver")
        if ex_type != "none":
            db.add(M.Alert(ts=now, kind="freight_exception", severity="amber", trip_id=None, order_id=orders[0].id if orders else None, options=[],
                           message=f"{EXCEPTIONS[ex_type]} reported by {d.name} at {s.name} ({what}, {numbers or trip.number}): {ex_note}"))
        db.commit()
        return {"ok": True, "pod": _pod_brief(s.pod), "repeat": False}


@router.post("/api/driver/trips/{tid}/ack", dependencies=gate)
def acknowledge(tid: int, db: Session = Depends(get_db), driver_id: int | None = None):
    with LOCK:
        d = me(db, driver_id)
        t = _own_trip(db, d, tid)
        if t.status not in planning.OPEN_TRIP:
            bad("This trip is already closed.")
        if db.scalars(select(M.Event).where(M.Event.entity == "trip", M.Event.entity_id == t.id, M.Event.kind == "trip_ack")).first() is None:
            S.log(db, "trip_ack", f"{d.name} acknowledged trip {t.number}.", "trip", t.id, "driver")
        db.commit()
        return {"ok": True}


@router.post("/api/driver/trips/{tid}/inspection", dependencies=gate)
def inspection(tid: int, body: dict = Body(...), db: Session = Depends(get_db), driver_id: int | None = None):
    """The walk-round check a driver does before rolling. A defect goes straight to the office."""
    with LOCK:
        d = me(db, driver_id)
        t = _own_trip(db, d, tid)
        if t.status not in planning.OPEN_TRIP:
            bad("This trip is already closed.")
        failed = body.get("failed") or []
        if not isinstance(failed, list) or any(f not in INSPECTION_ITEMS for f in failed):
            bad("The inspection lists an item this checklist does not have.")
        defects = _text(body.get("defects"), 400, "The defect note")
        if failed and not defects:
            bad("Describe the defect so the shop knows what to fix.")
        trc = db.get(M.Tractor, t.tractor_id or 0)
        unit = trc.unit if trc else "the truck"
        summary = f"{', '.join(failed)}: {defects}" if failed else (defects or "")
        S.log(db, "inspection", f"{d.name} inspected {unit} before trip {t.number}: " + (f"defect reported. {summary}" if failed else "no defects."),
              "trip", t.id, "driver", data={"failed": failed, "defects": summary, "odometer": round(trc.odometer) if trc else None})
        if failed:
            db.add(M.Alert(ts=S.now(db), kind="defect", severity="amber", trip_id=None, order_id=None, options=[],
                           message=f"{d.name} found a defect on {unit} before trip {t.number}. {summary}"))
        db.commit()
        return {"ok": True, "defects": summary}


@router.post("/api/driver/report", dependencies=gate)
def report(body: dict = Body(...), db: Session = Depends(get_db), driver_id: int | None = None):
    """Tell the office something is wrong. A breakdown stops the truck and opens the usual rescue choices for the dispatcher."""
    with LOCK:
        d = me(db, driver_id)
        kind = body.get("type")
        if kind not in REPORTS:
            bad("Pick what kind of problem this is.")
        note = _text(body.get("note"), 400, "The note", required=kind in ("other", "safety"))
        uid = _text(body.get("uid"), 40, "The request id")
        if uid and db.scalars(select(M.Message).where(M.Message.driver_id == d.id, M.Message.uid == uid)).first():
            return {"ok": True, "repeat": True}
        now = S.now(db)
        trip = db.scalars(select(M.Trip).where(M.Trip.driver_id == d.id, M.Trip.status == "in_progress")).first()
        result = "Dispatch has been told."
        if kind == "breakdown":
            if trip is None:
                bad("You are not on a trip, so there is no load to rescue. Report the defect in your inspection, or message dispatch.")
            if (trip.state or {}).get("phase") == "breakdown":
                bad("This breakdown is already reported. Dispatch is working on it.")
            trc = db.get(M.Tractor, trip.tractor_id)
            sig = make_breakdown(db, trip, now, 180.0, random.Random(trip.id * 13 + int(now.timestamp())), "driver")
            if note:
                sig.label = f"{trc.unit} broke down: {note[:110]}"
                sig.data = {**sig.data, "cause": note[:110]}
            result = "Dispatch has been told. Stay with the truck: they will send a repair or a rescue."
        body_text = REPORTS[kind] + (f": {note}" if note else "")
        db.add(M.Message(driver_id=d.id, ts=now, sender="driver", kind="report", body=body_text, trip_id=trip.id if trip else None, uid=uid))
        S.log(db, "driver_report", f"{d.name} reports: {body_text}", "trip" if trip else "driver", trip.id if trip else d.id, "driver", data={"type": kind})
        if kind != "breakdown":  # a breakdown raises its own alert, with rescue choices
            db.add(M.Alert(ts=now, kind="driver_report", severity="red" if kind == "safety" else "amber", trip_id=None, order_id=None, options=[],
                           message=f"{d.name}" + (f" on trip {trip.number}" if trip else "") + f" reports: {body_text}"))
        db.commit()
        return {"ok": True, "result": result, "repeat": False}


def _msg(m: M.Message) -> dict:
    return {"id": m.id, "ts": iso(m.ts), "sender": m.sender, "kind": m.kind, "body": m.body, "read": m.read}


@router.get("/api/driver/messages", dependencies=gate)
def messages(db: Session = Depends(get_db), driver_id: int | None = None, limit: int = Query(80, ge=1, le=300)):
    d = me(db, driver_id)
    rows = db.scalars(select(M.Message).where(M.Message.driver_id == d.id).order_by(M.Message.id.desc()).limit(limit)).all()[::-1]
    out = [_msg(m) for m in rows]
    if auth.principal().role == "driver":
        seen = False
        for m in rows:
            if m.sender == "dispatch" and not m.read:
                m.read, seen = True, True
        if seen:
            db.commit()
    return out


@router.post("/api/driver/messages", dependencies=gate)
def send_message(body: dict = Body(...), db: Session = Depends(get_db), driver_id: int | None = None):
    d = me(db, driver_id)
    text = _text(body.get("body"), 600, "The message", True)
    uid = _text(body.get("uid"), 40, "The request id")
    if uid:
        old = db.scalars(select(M.Message).where(M.Message.driver_id == d.id, M.Message.uid == uid)).first()
        if old is not None:
            return _msg(old)
    trip = db.scalars(select(M.Trip).where(M.Trip.driver_id == d.id, M.Trip.status == "in_progress")).first()
    m = M.Message(driver_id=d.id, ts=S.now(db), sender="driver", kind="chat", body=text, trip_id=trip.id if trip else None, uid=uid)
    db.add(m)
    db.commit()
    return _msg(m)


def _document(db: Session, doc_id: int) -> M.Document:
    doc = db.get(M.Document, doc_id)
    if doc is None:
        bad("Picture not found.", 404)
    return doc


def _serve(doc: M.Document) -> Response:
    return Response(content=doc.data, media_type=doc.mime, headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


@router.get("/api/driver/documents/{doc_id}", dependencies=gate)
def driver_document(doc_id: int, db: Session = Depends(get_db), driver_id: int | None = None):
    d = me(db, driver_id)
    doc = _document(db, doc_id)
    if doc.driver_id != d.id:
        bad("Picture not found.", 404)
    return _serve(doc)


# ----------------------------------------------------------------------------- the dispatch office's side
def _driver(db: Session, did: int) -> M.Driver:
    d = db.get(M.Driver, did)
    if d is None:
        bad("Driver not found.", 404)
    return d


@router.get("/api/fleet/drivers/{did}/phone")
def phone(did: int, db: Session = Depends(get_db)):
    d = _driver(db, did)
    rows = db.scalars(select(M.Message).where(M.Message.driver_id == d.id).order_by(M.Message.id.desc()).limit(80)).all()[::-1]
    out = [_msg(m) for m in rows]
    seen = False
    for m in rows:
        if m.sender == "driver" and not m.read:
            m.read, seen = True, True
    docs = db.scalars(select(M.Document).where(M.Document.driver_id == d.id).order_by(M.Document.id.desc()).limit(12)).all()
    stops = {s.id: s for s in db.scalars(select(M.Stop).where(M.Stop.id.in_([x.stop_id for x in docs if x.stop_id])))} if docs else {}
    co = S.company(db)
    res = {"driver": {"id": d.id, "code": d.code, "name": d.name, "hands_on": bool(d.hands_on)},
           "access": {"active": bool(d.pin_hash), "set": iso(d.pin_set), "last_seen": iso(d.phone_seen), "company": getattr(co, "public_id", None) or str(co.id)},
           "messages": out,
           "documents": [{"id": x.id, "kind": x.kind, "ts": iso(x.ts), "stop": stops[x.stop_id].name if x.stop_id in stops else ""} for x in docs]}
    if seen:
        db.commit()
    return res


@router.post("/api/fleet/drivers/{did}/phone-access")
def issue_phone_access(did: int, db: Session = Depends(get_db)):
    """Give a driver a new six-digit PIN. The PIN is shown once here and only its hash is kept. Any earlier PIN and sign-in stops working."""
    d = _driver(db, did)
    pin = f"{secrets.randbelow(1_000_000):06d}"
    d.pin_hash, d.pin_set = auth.hash_secret(pin), _real_now()
    getattr(auth, "revoke_driver", lambda *_: None)(db, d)
    S.log(db, "driver_access", f"Phone access issued for {d.name}.", "driver", d.id, "dispatcher")
    co = S.company(db)
    getattr(auth, "unthrottle", lambda *_: None)(f"pin:{co.id}:{d.code}")  # a fresh PIN gets a fresh set of tries
    db.commit()
    return {"code": d.code, "pin": pin, "company": getattr(co, "public_id", None) or str(co.id), "set": iso(d.pin_set)}


@router.delete("/api/fleet/drivers/{did}/phone-access")
def revoke_phone_access(did: int, db: Session = Depends(get_db)):
    d = _driver(db, did)
    d.pin_hash, d.pin_set, d.hands_on = None, None, False
    getattr(auth, "revoke_driver", lambda *_: None)(db, d)
    S.log(db, "driver_access", f"Phone access removed for {d.name}.", "driver", d.id, "dispatcher")
    db.commit()
    return {"ok": True}


@router.post("/api/fleet/drivers/{did}/messages")
def dispatch_message(did: int, body: dict = Body(...), db: Session = Depends(get_db)):
    d = _driver(db, did)
    m = M.Message(driver_id=d.id, ts=S.now(db), sender="dispatch", kind="chat", body=_text(body.get("body"), 600, "The message", True))
    db.add(m)
    db.commit()
    return _msg(m)


@router.get("/api/fleet/phones")
def phones(db: Session = Depends(get_db)):
    """For the Fleet screen: which drivers have phone access, and who has written in."""
    unread: dict[int, int] = {}
    for m in db.scalars(select(M.Message).where(M.Message.sender == "driver", M.Message.read.is_(False))):
        unread[m.driver_id] = unread.get(m.driver_id, 0) + 1
    return {str(d.id): {"active": bool(d.pin_hash), "hands_on": bool(d.hands_on), "unread": int(unread.get(d.id, 0)), "last_seen": iso(d.phone_seen)}
            for d in db.scalars(select(M.Driver)) if d.pin_hash or d.hands_on or unread.get(d.id)}


@router.get("/api/documents/{doc_id}")
def staff_document(doc_id: int, db: Session = Depends(get_db)):
    return _serve(_document(db, doc_id))
