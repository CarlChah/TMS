"""Home screens by desk: what each office job opens on.

A desk is the job someone does in the office (running the carrier, dispatch, planning, customer service, billing
or fleet). It only decides the home screen: what is waiting on that person, the few numbers they are judged by
and the lists they work from. It grants and removes nothing; access still comes from the role (see ``auth``).

Every desk's home has the same four parts, so one screen draws all of them:

* ``queue``      work waiting: a count, a label and a link to the screen where it is handled
* ``tiles``      the numbers this desk watches. A figure with nothing behind it yet reads "n/a", never 100%
* ``lists``      short tables to work from. A row can open an order (``order_id``) or lead to a screen (``href``),
                 carry a coloured ``flag`` and offer one ``action`` (a POST the screen sends when the button is pressed)
* ``shortcuts``  the screens this desk uses most

A cell is text, a number, or one of ``{"t": time}``, ``{"money": dollars, "cents": bool}``, ``{"pct": percent}``
and ``{"status": ..., "stage": ...}``; the screen formats those the way it does everywhere else.

Two rules keep a home honest: a count in the queue is worked out by the same rule as the list or screen it
points to, and a list that is cut short says how many rows there are in all (``total``).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import analytics, auth
from . import db as dbm
from . import models as M
from . import services as S

router = APIRouter()

DESKS: list[dict] = [
    {"id": "manager", "label": "Manager", "hint": "The whole carrier at a glance: service, money and what is stuck"},
    {"id": "dispatch", "label": "Dispatch", "hint": "The live map, alerts and today's trucks"},
    {"id": "planning", "label": "Planning", "hint": "Loads that still need a truck, spot offers and the optimizer's plans"},
    {"id": "service", "label": "Customer service", "hint": "Shipments at risk, today's deliveries, quotes and claims"},
    {"id": "billing", "label": "Billing", "hint": "What to invoice, what is unpaid and charges waiting for approval"},
    {"id": "fleet", "label": "Fleet", "hint": "Trucks out of service, maintenance due and drivers' legal hours"},
]
assert tuple(d["id"] for d in DESKS) == auth.DESKS
LABEL = {d["id"]: d["label"] for d in DESKS}

TITLES = {
    "manager": ("Manager home", "How the carrier is doing, and the few things that need a decision."),
    "dispatch": ("Dispatch home", "The control tower: every truck live, and what needs a dispatcher."),
    "planning": ("Planning home", "Loads that still need a truck, and how well the plan uses the fleet."),
    "service": ("Customer service home", "Shipments a customer may call about, and requests waiting for an answer."),
    "billing": ("Billing home", "Delivered work to bill, money still owed and charges waiting for a yes."),
    "fleet": ("Fleet home", "Trucks and drivers that need attention before they can take a load."),
}

ROWS = 8  # rows shown per list; the rest are one click away
DONE = analytics.DONE
LIVE = ("booked", "planned", "dispatched", "picked_up", "in_transit", "brokered")  # an order we still owe a delivery on
PM_SOON_MI = 2500  # "service due soon", the same line the Fleet screen draws
TIGHT_MIN = 30  # an arrival with less than this to spare is at risk, as the engine judges it
CAUSE = {"traffic": "Traffic", "accident": "Accident", "weather": "Weather", "closure": "Road closure", "breakdown": "Breakdown", "dock_delay": "Dock delay",
         "planning": "Tight plan", "hos": "Driver hours", "shipper": "Late at the shipper", "capacity": "No truck free", "dock": "Slow dock",
         "partner carrier": "Partner carrier"}


# ----------------------------------------------------------------------------- pieces of a home
def _usd(v: float, cents: bool = False) -> str:
    """Dollars for a sentence: $1,234 or -$1,234."""
    return ("-$" if v < 0 else "$") + (f"{abs(v):,.2f}" if cents else f"{abs(v):,.0f}")


def _money(v: float, cents: bool = False) -> dict:
    return {"money": round(float(v or 0.0), 2), "cents": cents}


def _pct(v: float | None, digits: int = 0) -> dict | str:
    if v is None:
        return ""
    v = round(float(v), digits)
    return {"pct": v + 0.0, "digits": digits}  # + 0.0 turns -0.0 into 0.0


def _t(v) -> dict | str:
    """A time on the run's clock, drawn by the screen in its usual format."""
    if isinstance(v, datetime):
        return {"t": v.isoformat()}
    return {"t": v} if v else ""


def _status(o: M.Order) -> dict:
    return {"status": o.status, "stage": o.stage or ""}


def _cols(*names: str) -> list[dict]:
    """Column headings. A name ending in ``>`` is a column of figures, set to the right."""
    return [{"label": n.rstrip(">"), "num": n.endswith(">")} for n in names]


def _q(key: str, n, label: str, hint: str, href: str) -> dict:
    return {"key": key, "n": int(n or 0), "label": label, "hint": hint, "href": href}


def _tile(label: str, value, unit: str = "", sub: str = "", term: str = "") -> dict:
    return {"label": label, "value": value, "unit": unit, "sub": sub, "term": term}


def _na(label: str, sub: str, term: str = "") -> dict:
    """A figure with nothing behind it yet. 0 deliveries is not 100% on time."""
    return _tile(label, "n/a", "", sub, term)


def _list(key: str, title: str, note: str, href: str, more: str, empty: str, columns: list[dict], rows: list[dict], total: int | None = None) -> dict:
    return {"key": key, "title": title, "note": note, "href": href, "more": more, "empty": empty, "columns": columns, "rows": rows[:ROWS],
            "total": len(rows) if total is None else total}


def _flag(label: str, tone: str = "warn") -> dict:
    return {"label": label, "tone": tone}


def _act(label: str, post: str, done: str) -> dict:
    return {"label": label, "post": post, "done": done}


def _count(db: Session, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def _place(loc) -> str:
    return f"{loc.city}, {loc.state}" if loc else ""


def _lane(o: M.Order) -> str:
    return f"{_place(o.origin)} to {_place(o.dest)}"


def _span(minutes: float) -> str:
    minutes = abs(minutes)
    return f"{minutes / 60:.1f} h" if minutes >= 60 else f"{max(1, round(minutes))} min"


def _day(now: datetime) -> tuple[datetime, datetime]:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


# ----------------------------------------------------------------------------- rules shared by counts, lists and other screens
UNASSIGNED = (M.Order.status == "booked", M.Order.mode == "FTL", M.Order.source != "spot")  # a contract truckload nobody has planned
SPOT_OPEN = (M.Order.status == "booked", M.Order.source == "spot")  # an offer from the load board, still free to take


def due_today(now: datetime) -> tuple:
    """Orders promised by the end of today (or earlier) that are not delivered yet. A spot offer nobody took is not a promise.

    Used for the customer service home and for ``/api/orders?due=today``, so the count and the screen it opens agree.
    """
    return (M.Order.status.in_(LIVE), or_(M.Order.status != "booked", M.Order.source != "spot"), M.Order.delivery_close < _day(now)[1])


def _paper(db: Session) -> dict:
    return {
        "charges": _count(db, M.OrderCharge, M.OrderCharge.status == "pending"),
        "charges_amount": db.scalar(select(func.coalesce(func.sum(M.OrderCharge.amount), 0)).where(M.OrderCharge.status == "pending")) or 0.0,
        "claims": _count(db, M.Claim, M.Claim.status == "open"),
    }


def _invoices(db: Session, now: datetime) -> dict:
    open_ = db.scalars(select(M.Invoice).where(M.Invoice.status == "issued").order_by(M.Invoice.due, M.Invoice.id)).all()
    overdue = [i for i in open_ if i.due < now]
    paid = db.scalar(select(func.coalesce(func.sum(M.Invoice.total), 0)).where(M.Invoice.status == "paid")) or 0.0
    return {"open": open_, "open_total": sum(i.total for i in open_), "overdue": overdue, "overdue_total": sum(i.total for i in overdue), "paid_total": paid}


def _unread(db: Session) -> list[M.Message]:
    """Messages drivers sent that nobody in the office has opened, newest first."""
    return db.scalars(select(M.Message).where(M.Message.sender == "driver", M.Message.read.is_(False)).order_by(M.Message.ts.desc(), M.Message.id.desc())).all()


def _down(db: Session) -> int:
    return _count(db, M.Tractor, M.Tractor.status.in_(("down", "maintenance")))


def at_risk(db: Session) -> list[dict]:
    """Shipments on the road that will miss a window or are cutting it close, the latest first.

    Judged stop by stop from the arrival times the engine keeps, by the engine's own rule, so a shipment stays on
    this list after its alert has been dealt with for as long as the truck is still running late. An appointment
    that was moved (and the customer told) no longer counts.
    """
    worst: dict[int, tuple[float, M.Stop, M.Trip]] = {}
    for trip in db.scalars(select(M.Trip).where(M.Trip.status == "in_progress", M.Trip.risk != "ok")):
        for stop in trip.stops:
            if stop.status != "pending" or stop.kind not in ("pickup", "delivery") or stop.rescheduled or stop.window_close is None or stop.eta is None:
                continue
            spare = (stop.window_close - stop.eta).total_seconds() / 60.0
            if spare >= TIGHT_MIN:
                continue
            for oid in stop.order_ids or []:
                if oid not in worst or spare < worst[oid][0]:
                    worst[oid] = (spare, stop, trip)
    if not worst:
        return []
    orders = {o.id: o for o in db.scalars(select(M.Order).where(M.Order.id.in_(list(worst))))}
    rows = []
    for oid, (spare, stop, trip) in sorted(worst.items(), key=lambda kv: (kv[1][0], kv[0])):
        o = orders.get(oid)
        if o is None:
            continue
        late = spare < 0
        rows.append({"order_id": o.id, "cells": [o.number, o.customer.name, f"{'Pickup' if stop.kind == 'pickup' else 'Delivery'} at {stop.name}", _t(stop.window_close), _t(stop.eta)],
                     "flag": _flag(f"Late by {_span(spare)}", "bad") if late else _flag(f"{_span(spare)} to spare", "warn")})
    return rows


def _order_rows(rows, when, last, flag=None, action=None) -> list[dict]:
    out = []
    for o in rows:
        r = {"order_id": o.id, "cells": [o.number, o.customer.name, _lane(o), _t(when(o)), *last(o)]}
        if flag and flag(o):
            r["flag"] = flag(o)
        if action:
            r["action"] = action(o)
        out.append(r)
    return out


def _on_time_tile(label: str, pct: float, done: int, sub: str, nothing: str = "Nothing delivered yet") -> dict:
    return _tile(label, f"{pct:.1f}", "%", sub, "On time") if done else _na(label, nothing, "On time")


def _empty_tile(k: dict) -> dict:
    miles = k["empty_mi"] + k["loaded_mi"]
    return _tile("Empty miles", f"{k['empty_pct']:.1f}", "%", f"{k['empty_mi']:,} of {miles:,} mi", "Empty miles") if miles else _na("Empty miles", "No miles driven yet", "Empty miles")


def _margin_tile(k: dict) -> dict:
    if not k["revenue"]:
        return _na("Margin", "Nothing delivered yet", "Margin")
    return _tile("Margin", f"{k['margin_pct']:.1f}", "%", f"{_usd(k['margin'])} after trip costs and overhead", "Margin")


# ----------------------------------------------------------------------------- desks
def _manager(db: Session, now: datetime) -> dict:
    k = analytics.overview(db)
    paper = _paper(db)
    inv = _invoices(db, now)
    terms = {t.id: t for t in db.scalars(select(M.Terminal))}
    done = db.scalars(select(M.Order).where(M.Order.status.in_(DONE))).all()

    def by(key) -> list[dict]:
        g: dict[str, list] = {}
        for o in done:
            a = g.setdefault(key(o), [0, 0.0, 0.0, 0])
            a[0] += 1
            a[1] += o.revenue
            a[2] += o.cost
            a[3] += int(o.delivery_late_min > 1)
        return [{"key": name, "orders": n, "revenue": rev, "margin_pct": 100.0 * (rev - cost) / rev if rev else None, "on_time_pct": 100.0 * (n - late) / n}
                for name, (n, rev, cost, late) in g.items()]

    customers = sorted(by(lambda o: o.customer.name), key=lambda r: (-r["revenue"], r["key"]))
    lanes = sorted((r for r in by(lambda o: analytics.lane_key(o, terms)) if r["orders"] >= 2 and r["margin_pct"] is not None), key=lambda r: (r["margin_pct"], r["key"]))
    late = sorted((o for o in done if o.delivery_late_min > 1), key=lambda o: (o.delivered_at or now, o.id), reverse=True)
    return {
        "queue": [
            _q("alerts", k["open_alerts"], "Alerts to decide", "Late or at-risk loads and breakdowns, each with suggested fixes", "/tower#alerts"),
            _q("unassigned", k["unassigned"], "Truckloads with no truck", "Booked contract loads that still need a truck and driver", "/dispatch"),
            _q("down", k["trucks_down"], "Trucks out of service", "Broken down or in the shop", "/fleet"),
            _q("charges", paper["charges"], "Extra charges to approve", "Detention, fuel surcharge and other charges waiting for a yes before they are billed", "/paperwork"),
            _q("claims", paper["claims"], "Claims open", "Customers asking to be paid for damaged, short or late freight", "/paperwork"),
            _q("overdue", len(inv["overdue"]), "Invoices past due", "Bills a customer has not paid by the due date", "/finance?tab=invoices"),
            _q("declined", k["declined"], "Loads turned down", "Contract loads no truck could reach in time. Each one is revenue lost", "/orders?status=declined"),
        ],
        "tiles": [
            _on_time_tile("On time", k["on_time_pct"], k["delivered"], f"{k['delivered']} delivered, {k['delivered_today']} today"),
            _margin_tile(k),
            _tile("Revenue delivered", _usd(k["revenue"]), "", f"{_usd(k['revenue_per_mile'], True)} per mile driven" if k["revenue"] else "Counts when a load is delivered"),
            _empty_tile(k),
            _tile("Open orders", k["open_orders"], "", f"{k['unassigned']} truckloads unassigned"),
            _tile("CO2", f"{k['co2_t']:,.1f}", "t", f"{k['gallons']:,} gal of diesel", "CO2"),
        ],
        "lists": [
            _list("customers", "Biggest customers so far", "By revenue delivered. Margin is revenue less the direct cost of hauling", "/finance", "Finance",
                  "Nothing has been delivered yet.", _cols("Customer", "Revenue>", "Margin>", "On time>"),
                  [{"cells": [r["key"], _money(r["revenue"]), _pct(r["margin_pct"]), _pct(r["on_time_pct"])]} for r in customers[:6]]),
            _list("late", "Latest late deliveries", "Newest first, with the cause the system traced", "/service", "Service",
                  "No delivery has been late.", _cols("Order", "Customer", "Delivered", "Cause"),
                  [{"order_id": o.id, "cells": [o.number, o.customer.name, _t(o.delivered_at), CAUSE.get(o.late_cause or "planning", o.late_cause)],
                    "flag": _flag(f"Late by {_span(o.delivery_late_min)}", "bad")} for o in late[:6]], total=len(late)),
            _list("lanes", "Lanes earning the least", "A lane is one origin and destination pair. Lowest margin first, two or more orders", "/finance?tab=margin", "Margin by lane",
                  "No lane has two delivered orders yet.", _cols("Lane", "Orders>", "Revenue>", "Margin>"),
                  [{"cells": [r["key"], r["orders"], _money(r["revenue"]), _pct(r["margin_pct"])]} for r in lanes[:6]]),
        ],
        "shortcuts": [
            {"label": "Control tower", "href": "/tower", "hint": "The full live map, alerts and signals"},
            {"label": "Finance and emissions", "href": "/finance", "hint": "Revenue, cost, margin and CO2"},
            {"label": "Service", "href": "/service", "hint": "On-time delivery and why late loads ran late"},
            {"label": "What-if lab", "href": "/whatif", "hint": "Test a storm or a surge before it happens"},
        ],
        "map": True,
    }


def _dispatch(db: Session, now: datetime) -> dict:
    """The dispatch desk opens on the control tower, which draws its own map and numbers. This is its attention list."""
    paper = _paper(db)
    return {
        "queue": [
            _q("alerts", _count(db, M.Alert, M.Alert.status == "open"), "Alerts to decide", "Late or at-risk loads, breakdowns and driver reports, each with suggested fixes", "/tower#alerts"),
            _q("unassigned", _count(db, M.Order, *UNASSIGNED), "Truckloads with no truck", "Booked contract loads that still need a truck and driver", "/dispatch"),
            _q("spot", _count(db, M.Order, *SPOT_OPEN), "Spot offers open", "One-off loads offered on the open market. Take them if they pay, or let them lapse", "/orders?status=booked&source=spot"),
            _q("down", _down(db), "Trucks out of service", "Broken down or in the shop", "/fleet"),
            _q("messages", len(_unread(db)), "Driver messages unread", "Messages drivers sent from their phones", "/fleet?tab=drivers"),
            _q("charges", paper["charges"], "Extra charges to approve", "Detention, fuel surcharge and other charges waiting for a yes before they are billed", "/paperwork"),
            _q("claims", paper["claims"], "Claims open", "Customers asking to be paid for damaged, short or late freight", "/paperwork"),
        ],
        "tiles": [],
        "lists": [],
        "shortcuts": [
            {"label": "Dispatch board", "href": "/dispatch", "hint": "Which truck hauls which load, hour by hour"},
            {"label": "Orders", "href": "/orders", "hint": "Every shipment booked"},
            {"label": "Fleet and drivers", "href": "/fleet", "hint": "Trucks, drivers and their legal hours"},
        ],
        "tower": True,
    }


def _planning(db: Session, now: datetime) -> dict:
    k = analytics.overview(db)
    day1 = _day(now)[1]
    soon = now + timedelta(hours=24)
    waiting = db.scalars(select(M.Order).where(*UNASSIGNED).order_by(M.Order.pickup_open, M.Order.id)).all()
    urgent = [o for o in waiting if o.pickup_open < soon]
    spot = db.scalars(select(M.Order).where(*SPOT_OPEN).order_by(M.Order.revenue.desc(), M.Order.id)).all()
    drafts = _count(db, M.Plan, M.Plan.status == "draft")
    plans = db.scalars(select(M.Plan).where(M.Plan.kind == "ftl").order_by(M.Plan.id.desc()).limit(5)).all()
    in_use = db.scalars(select(M.Plan).where(M.Plan.kind == "ftl", M.Plan.status == "committed").order_by(M.Plan.id.desc()).limit(1)).first()
    free = _count(db, M.Tractor, M.Tractor.status == "available")
    ltl_pick = _count(db, M.Order, M.Order.mode == "LTL", M.Order.status == "booked", M.Order.pickup_open < day1)
    ltl_dock = _count(db, M.Order, M.Order.mode == "LTL", M.Order.status.in_(("picked_up", "in_transit")), M.Order.stage.in_(("at_origin_terminal", "at_hub")),
                      M.Order.at_terminal_id != M.Order.dest_terminal_id)
    # what chaining loads saved against driving every truck home empty, as the Finance screen works it out
    ftl = db.execute(select(func.coalesce(func.sum(M.Trip.loaded_mi), 0), func.coalesce(func.sum(M.Trip.empty_mi), 0))
                     .where(M.Trip.status == "completed", M.Trip.kind.in_(("ftl", "reposition")))).one()
    saved = max(0.0, ftl[0] - ftl[1])
    status = {"draft": "Draft", "committed": "In use", "superseded": "Replaced"}

    def pickup_flag(o: M.Order):
        if o.pickup_close < now:
            return _flag("Pickup window missed", "bad")
        if o.pickup_open <= now:
            return _flag("Pickup window open", "bad")
        return _flag("Picks up within 24 h", "warn") if o.pickup_open < soon else None

    def kp(p: M.Plan, key: str) -> float:
        return float((p.kpis or {}).get(key) or 0.0)

    plan_tile = (_tile("Plan in use", f"{int(kp(in_use, 'loads_served'))}", f"of {int(kp(in_use, 'loads_total'))} loads",
                       f"{_usd(kp(in_use, 'profit'))} planned profit, {kp(in_use, 'empty_pct'):.1f}% empty miles")
                 if in_use else _na("Plan in use", "No plan has been put to work yet"))
    return {
        "queue": [
            _q("urgent", len(urgent), "No truck, pickup within 24 hours", "Booked contract truckloads that pick up soon and still have no truck. Plan these first", "/dispatch"),
            _q("unassigned", len(waiting), "Truckloads with no truck", "Every booked contract truckload that still needs a truck and driver. Run the planner to match them", "/planning"),
            _q("spot", len(spot), "Spot offers open", "One-off loads offered on the open market. Take them if they pay, or let them lapse", "/orders?status=booked&source=spot"),
            _q("drafts", drafts, "Draft plans not in use", "Plans the optimizer made that nobody has put to work or thrown away", "/planning"),
            _q("ltl_pickups", ltl_pick, "LTL pickups due today, not on a route", "Small shipments to collect today that no city truck has been given yet", "/ltl"),
            _q("ltl_dock", ltl_dock, "LTL shipments waiting for linehaul", "On a terminal dock, waiting for tonight's trailer to the next terminal", "/ltl"),
            _q("declined", k["declined"], "Loads turned down", "Contract loads no truck could reach in time", "/orders?status=declined"),
        ],
        "tiles": [
            _empty_tile(k),
            _tile("Trucks free", free, f"of {k['trucks_total']}", f"{k['trucks_rolling']} rolling, {k['trucks_down']} out of service"),
            plan_tile,
            _tile("Miles saved by backhauls", f"{round(saved):,}", "mi", "Against driving every truck home empty", "Backhaul") if ftl[0] else _na("Miles saved by backhauls", "No truckload trip has finished yet", "Backhaul"),
            _on_time_tile("On time", k["on_time_pct"], k["delivered"], f"{k['delivered']} delivered"),
        ],
        "lists": [
            _list("waiting", "Truckloads waiting for a truck", "Earliest pickup first", "/dispatch", "Dispatch board", "Every booked truckload has a truck.",
                  _cols("Order", "Customer", "From and to", "Pickup opens", "Revenue>"),
                  _order_rows(waiting[:ROWS], lambda o: o.pickup_open, lambda o: [_money(o.revenue)], flag=pickup_flag), total=len(waiting)),
            _list("spot", "Spot offers worth a look", "Highest paying first. An offer nobody takes lapses", "/orders?status=booked&source=spot", "All offers", "No spot offer is open right now.",
                  _cols("Order", "Customer", "From and to", "Pickup opens", "Revenue>", "Per mile>"),
                  _order_rows(spot[:ROWS], lambda o: o.pickup_open, lambda o: [_money(o.revenue), _money(o.revenue / o.miles, True) if o.miles else ""]), total=len(spot)),
            _list("plans", "Latest plans", "What the optimizer proposed for the truckload fleet", "/planning", "Planning", "No plan has been made yet.",
                  _cols("Plan", "Made", "Status", "Loads>", "Profit>", "Empty>"),
                  [{"href": "/planning", "cells": [p.name, _t(p.created), status.get(p.status, p.status), f"{int(kp(p, 'loads_served'))} of {int(kp(p, 'loads_total'))}",
                                                   _money(kp(p, "profit")), _pct(kp(p, "empty_pct"), 1)]} for p in plans]),
        ],
        "shortcuts": [
            {"label": "Run the planner", "href": "/planning", "hint": "Match loads to trucks for cost, emissions or service"},
            {"label": "What-if lab", "href": "/whatif", "hint": "Test a storm, a breakdown or a surge"},
            {"label": "Dispatch board", "href": "/dispatch", "hint": "The plan hour by hour"},
            {"label": "LTL network", "href": "/ltl", "hint": "Small shipments through terminals"},
        ],
    }


def _service(db: Session, now: datetime) -> dict:
    k = analytics.overview(db)
    paper = _paper(db)
    day0, _ = _day(now)
    risk = at_risk(db)
    due = db.scalars(select(M.Order).where(*due_today(now)).order_by(M.Order.delivery_close, M.Order.id)).all()
    quotes = db.scalars(select(M.Quote).where(M.Quote.status == "open", M.Quote.expires > now).order_by(M.Quote.expires, M.Quote.id)).all()
    cust = {c.id: c.name for c in db.scalars(select(M.Customer))}
    # the same sums as the Service screen: every order picked up so far, and every one delivered
    picked = (_count(db, M.Order, M.Order.picked_up_at.is_not(None)), _count(db, M.Order, M.Order.picked_up_at.is_not(None), M.Order.pickup_late_min > 1))
    done = (_count(db, M.Order, M.Order.status.in_(DONE)), _count(db, M.Order, M.Order.status.in_(DONE), M.Order.delivery_late_min > 1))
    late_today = _count(db, M.Order, M.Order.status.in_(DONE), M.Order.delivered_at >= day0, M.Order.delivery_late_min > 1)

    def price(q: M.Quote):
        prices = [o.get("total") for o in (q.options or []) if isinstance(o, dict) and o.get("total")]
        return _money(min(prices), True) if prices else ""

    ends = {i for q in quotes[:ROWS] for i in ((q.inputs or {}).get("origin_id"), (q.inputs or {}).get("dest_id")) if i}
    places = {loc.id: _place(loc) for loc in db.scalars(select(M.Location).where(M.Location.id.in_(list(ends))))} if ends else {}

    def route(q: M.Quote) -> str:
        a, b = places.get((q.inputs or {}).get("origin_id")), places.get((q.inputs or {}).get("dest_id"))
        return f"{a} to {b}" if a and b else ""

    return {
        "queue": [
            _q("risk", len(risk), "Shipments at risk", "On the road and late, or cutting it close. Warn the customer before they call", "/tower#alerts"),
            _q("due", len(due), "Promised by tonight, not delivered", "Shipments due by the end of today, or overdue, that have not been delivered yet", "/orders?due=today"),
            _q("quotes", len(quotes), "Quotes waiting on the customer", "Prices a customer asked for and has not booked yet. Each one holds until it expires", "/customers"),
            _q("claims", paper["claims"], "Claims open", "Customers asking to be paid for damaged, short or late freight", "/paperwork"),
            _q("late_today", late_today, "Delivered late today", "Worth a call to the customer", "/service"),
        ],
        "tiles": [
            _on_time_tile("Delivered on time", 100.0 * (done[0] - done[1]) / done[0] if done[0] else 0.0, done[0], f"{done[1]} late of {done[0]} delivered"),
            _on_time_tile("Picked up on time", 100.0 * (picked[0] - picked[1]) / picked[0] if picked[0] else 0.0, picked[0], f"{picked[1]} late of {picked[0]} pickups", "Nothing picked up yet"),
            _tile("Delivered today", k["delivered_today"], "", f"{len(due)} more promised by tonight"),
            _tile("Open orders", k["open_orders"], "", f"{k['active_trips']} trips on the road"),
        ],
        "lists": [
            _list("risk", "Shipments at risk", "Latest first. Open the order to see where the truck is", "/tower#alerts", "Alerts", "No shipment is at risk. Every load on the road is on schedule.",
                  _cols("Order", "Customer", "Stop", "Due by", "Expected"), risk),
            _list("due", "Promised by tonight, not delivered", "Soonest first", "/orders?due=today", "See all", "Nothing else is promised for today.",
                  _cols("Order", "Customer", "Going to", "Due by", "Now"),
                  [{"order_id": o.id, "cells": [o.number, o.customer.name, _place(o.dest), _t(o.delivery_close), _status(o)],
                    **({"flag": _flag("Overdue", "bad")} if o.delivery_close < now else {})} for o in due[:ROWS]], total=len(due)),
            _list("quotes", "Quotes waiting on the customer", "Soonest to expire first", "/customers", "Customers", "No quote is waiting. Customers price a job from their portal, or you can from Customers.",
                  _cols("Quote", "Customer", "From and to", "Price from>", "Holds until"),
                  [{"href": "/customers", "cells": [q.number, cust.get(q.customer_id, ""), route(q), price(q), _t(q.expires)]} for q in quotes[:ROWS]], total=len(quotes)),
        ],
        "shortcuts": [
            {"label": "Book an order", "href": "/orders", "hint": "Take a new shipment from a customer"},
            {"label": "Price a job", "href": "/customers", "hint": "Quote a customer, and make tracking links"},
            {"label": "Service report", "href": "/service", "hint": "On-time delivery by customer and lane"},
            {"label": "Paperwork and claims", "href": "/paperwork", "hint": "Files, extra charges and claims per order"},
        ],
    }


def _billing(db: Session, now: datetime) -> dict:
    paper = _paper(db)
    inv = _invoices(db, now)
    to_bill = db.scalars(select(M.Order).where(M.Order.status == "delivered").order_by(M.Order.delivered_at, M.Order.id)).all()
    cust = {c.id: c.name for c in db.scalars(select(M.Customer))}
    charges = db.scalars(select(M.OrderCharge).where(M.OrderCharge.status == "pending").order_by(M.OrderCharge.ts, M.OrderCharge.id)).all()
    ids = {i.order_id for i in inv["open"][:ROWS]} | {c.order_id for c in charges[:ROWS]}
    onum = dict(db.execute(select(M.Order.id, M.Order.number).where(M.Order.id.in_(list(ids)))).all()) if ids else {}
    pay = db.execute(select(func.count(), func.coalesce(func.sum(M.Settlement.amount), 0))).one()
    return {
        "queue": [
            _q("to_bill", len(to_bill), "Delivered, not invoiced", "Finished shipments that have no invoice yet", "/orders?status=delivered"),
            _q("charges", paper["charges"], "Extra charges to approve", "Detention, fuel surcharge and other charges waiting for a yes before they are billed", "/paperwork"),
            _q("unpaid", len(inv["open"]), "Invoices unpaid", "Bills sent that the customer has not paid yet", "/finance?tab=invoices"),
            _q("overdue", len(inv["overdue"]), "Invoices past due", "Unpaid after the due date. Time to chase", "/finance?tab=invoices"),
            _q("claims", paper["claims"], "Claims open", "Customers asking to be paid for damaged, short or late freight", "/paperwork"),
        ],
        "tiles": [
            _tile("Unpaid", _usd(inv["open_total"]), "", f"{len(inv['open'])} invoices sent and not yet paid"),
            _tile("Past due", _usd(inv["overdue_total"]), "", f"{len(inv['overdue'])} invoices past their due date"),
            _tile("Paid", _usd(inv["paid_total"]), "", "Money received so far"),
            _tile("Waiting to be billed", _usd(sum(o.revenue for o in to_bill)), "", f"{len(to_bill)} delivered shipments"),
            _tile("Charges to approve", _usd(paper["charges_amount"]), "", f"{paper['charges']} extra charges"),
            _tile("Driver pay", _usd(pay[1]), "", f"{pay[0]} trips settled"),
        ],
        "lists": [
            _list("unpaid", "Unpaid invoices", "Soonest due first", "/finance?tab=invoices", "All invoices", "No invoice is unpaid.",
                  _cols("Invoice", "Order", "Customer", "Amount>", "Due"),
                  [{"order_id": i.order_id, "cells": [i.number, onum.get(i.order_id, ""), cust.get(i.customer_id, ""), _money(i.total, True), _t(i.due)],
                    "action": _act("Mark paid", f"/api/invoices/{i.id}/pay", f"{i.number} marked paid."),
                    **({"flag": _flag("Past due", "bad")} if i.due < now else {})} for i in inv["open"][:ROWS]], total=len(inv["open"])),
            _list("to_bill", "Delivered, not invoiced", "Oldest delivery first. An invoice also goes out by itself a few hours after delivery", "/orders?status=delivered", "See all",
                  "Every delivered shipment has been invoiced.", _cols("Order", "Customer", "From and to", "Delivered", "Revenue>"),
                  _order_rows(to_bill[:ROWS], lambda o: o.delivered_at, lambda o: [_money(o.revenue, True)],
                              action=lambda o: _act("Send invoice", f"/api/orders/{o.id}/invoice", f"{o.number} invoiced.")), total=len(to_bill)),
            _list("charges", "Extra charges to approve", "Oldest first. An approved charge goes on the order's invoice", "/paperwork", "Paperwork", "No extra charge is waiting.",
                  _cols("Order", "Charge", "Amount>", "Added"),
                  [{"order_id": c.order_id, "cells": [onum.get(c.order_id, ""), c.label, _money(c.amount, True), _t(c.ts)],
                    "action": _act("Approve", f"/api/charges/{c.id}/approve", f"Approved: {c.label}.")} for c in charges[:ROWS]], total=len(charges)),
        ],
        "shortcuts": [
            {"label": "Invoices", "href": "/finance?tab=invoices", "hint": "Every invoice, with its lines"},
            {"label": "Driver pay", "href": "/finance?tab=pay", "hint": "What each finished trip paid its driver"},
            {"label": "Paperwork", "href": "/paperwork", "hint": "Files, extra charges and claims"},
            {"label": "Delivered orders", "href": "/orders?status=delivered", "hint": "Shipments ready to bill"},
        ],
    }


def _fleet(db: Session, now: datetime) -> dict:
    f = analytics.fleet(db)
    s = f["summary"]
    status = {"down": "Broken down", "maintenance": "In the shop", "available": "Free", "on_trip": "On a trip"}
    dstat = {"off": "Off duty", "driving": "Driving", "on_duty": "At a dock", "resting": "Resting", "waiting": "Waiting"}
    out = ("down", "maintenance")
    trucks = sorted((t for t in f["tractors"] if t["status"] in out or t["pm_due_in"] < PM_SOON_MI), key=lambda t: (t["status"] not in out, t["pm_due_in"], t["unit"]))
    working = ("driving", "on_duty", "waiting")
    low = [d for d in f["drivers"] if d["status"] in working and d["drive_left_h"] < 2]
    cycle = [d for d in f["drivers"] if d["cycle_left_h"] < 10]
    # drivers at work now come first: a resting driver's short day is already being dealt with by the rest
    started = sorted((d for d in f["drivers"] if d["status"] != "off" or d["cycle_left_h"] < 70),
                     key=lambda d: (d["status"] not in working and d["cycle_left_h"] >= 10, min(d["drive_left_h"], d["cycle_left_h"]), d["cycle_left_h"], d["name"]))
    unread = _unread(db)
    names = {d["id"]: d["name"] for d in f["drivers"]}

    def truck_flag(t: dict):
        if t["status"] in out:
            return _flag(status[t["status"]], "bad")
        return _flag("Service overdue", "bad") if t["pm_due_in"] <= 0 else _flag("Service due soon", "warn")

    def driver_flag(d: dict):
        if d["cycle_left_h"] < 10:
            return _flag("Weekly limit near", "bad")
        return _flag("Low on hours", "warn") if d["status"] in working and d["drive_left_h"] < 2 else None

    return {
        "queue": [
            _q("down", s["down"], "Trucks out of service", "Broken down or in the shop", "/fleet"),
            _q("service", s["pm_due_soon"], "Service due soon", f"Trucks within {PM_SOON_MI:,} miles of their next scheduled maintenance", "/fleet"),
            _q("drive", len(low), "Drivers under 2 hours of driving", "On duty now and nearly out of legal driving time for the day", "/fleet?tab=drivers"),
            _q("cycle", len(cycle), "Drivers near their weekly limit", "Fewer than 10 of the 70 hours allowed in 8 days are left", "/fleet?tab=drivers"),
            _q("messages", len(unread), "Driver messages unread", "Messages drivers sent from their phones", "/fleet?tab=drivers"),
        ],
        "tiles": [
            _tile("Trucks rolling", s["rolling"], f"of {s['tractors']}", f"{s['available']} free, {s['down']} out of service"),
            _tile("Truck time in use", f"{s['utilisation_pct']:.1f}", "%", "Share of the hours so far that trucks spent on trips"),
            _tile("Empty miles", f"{s['empty_pct']:.1f}", "%", "Miles driven with no freight", "Empty miles") if any(t["loaded_mi"] + t["empty_mi"] for t in f["tractors"])
            else _na("Empty miles", "No miles driven yet", "Empty miles"),
            _tile("Drivers", s["drivers"], "", f"{s['drivers_resting']} resting now"),
        ],
        "lists": [
            _list("trucks", "Trucks needing attention", "Out of service first, then closest to scheduled maintenance", "/fleet", "Fleet",
                  "Every truck is fit to run and none is near its next service.", _cols("Truck", "Now", "Driver", "Back in service", "Miles to next service>"),
                  [{"href": "/fleet", "cells": [t["unit"], status.get(t["status"], t["status"]), t["driver"] or "", _t(t["down_until"]), t["pm_due_in"]], "flag": truck_flag(t)} for t in trucks]),
            _list("drivers", "Drivers closest to their legal hours", "The law caps driving at 11 hours a day and duty at 70 hours in 8 days", "/fleet?tab=drivers", "Drivers",
                  "No driver has started work yet.", _cols("Driver", "Now", "Driving left today>", "Left this week>"),
                  [{"href": "/fleet?tab=drivers", "cells": [d["name"], dstat.get(d["status"], d["status"]), f"{d['drive_left_h']:.1f} h", f"{d['cycle_left_h']:.1f} h"],
                    **({"flag": driver_flag(d)} if driver_flag(d) else {})} for d in started[:ROWS]]),
            _list("messages", "Unread driver messages", "Newest first. Open Drivers to read and answer", "/fleet?tab=drivers", "Drivers", "No message is waiting.",
                  _cols("Driver", "Sent", "Message"),
                  [{"href": "/fleet?tab=drivers", "cells": [names.get(m.driver_id, ""), _t(m.ts), (m.body or "")[:140]]} for m in unread]),
        ],
        "shortcuts": [
            {"label": "Fleet and drivers", "href": "/fleet", "hint": "Every truck, trailer and driver"},
            {"label": "Driver phones", "href": "/fleet?tab=drivers", "hint": "Messages and phone access"},
            {"label": "Dispatch board", "href": "/dispatch", "hint": "Which truck hauls which load"},
            {"label": "Control tower", "href": "/tower", "hint": "Where every truck is now"},
        ],
    }


BUILD = {"manager": _manager, "dispatch": _dispatch, "planning": _planning, "service": _service, "billing": _billing, "fleet": _fleet}


def home(db: Session, desk: str) -> dict:
    now = S.now(db)
    title, lead = TITLES[desk]
    return {"desk": desk, "label": LABEL[desk], "title": title, "lead": lead, "now": now.isoformat(), "map": False, "tower": False, **BUILD[desk](db, now)}


@router.get("/api/home/desks")
def desks():
    """The desks a staff member can be given, in plain words."""
    return DESKS


@router.get("/api/home")
def get_home(desk: str | None = None, db: Session = Depends(dbm.get_db)):
    """The home screen of one desk. With no desk named, the caller's own."""
    p = auth.principal()
    d = desk or auth.desk_of(p.role, p.desk)
    if d not in BUILD:
        raise HTTPException(400, "No such desk.")
    return {**home(db, d), "yours": auth.desk_of(p.role, p.desk)}
