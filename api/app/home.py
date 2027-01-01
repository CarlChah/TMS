"""Home screens by desk: what each office job opens on.

A desk is the job someone does in the office (dispatch, planning, customer service, billing, fleet, or running
the whole carrier). It only decides the home screen: what is waiting on that person, the few numbers they are
judged by, and the lists they work from. It grants and removes nothing; access still comes from the role.

Every desk's home has the same four parts, so one screen can draw all of them:

* ``queue``      work waiting, each a count with a link to the screen where it is handled
* ``tiles``      the numbers this desk watches
* ``lists``      short tables to work from; a row can open an order (``order_id``) or lead to a screen (``href``)
* ``shortcuts``  the screens this desk uses most
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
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

TITLES = {
    "manager": ("Manager home", "How the carrier is doing, and the few things that need a decision."),
    "dispatch": ("Dispatch home", "What is moving now and what needs a dispatcher."),
    "planning": ("Planning home", "Loads that still need a truck, and how well the plan uses the fleet."),
    "service": ("Customer service home", "Shipments a customer may call about, and requests waiting for an answer."),
    "billing": ("Billing home", "Delivered work to bill, money still owed and charges waiting for a yes."),
    "fleet": ("Fleet home", "Trucks and drivers that need attention before they can take a load."),
}


def _money(v: float, cents: bool = False) -> str:
    return f"${v:,.2f}" if cents else f"${v:,.0f}"


def _t(v) -> dict | None:
    """A network time, drawn by the screen in its usual format."""
    return {"t": v.isoformat()} if v else None


def _count(db: Session, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def _place(loc) -> str:
    return f"{loc.city}, {loc.state}" if loc else ""


def _q(n, label: str, hint: str, href: str) -> dict:
    return {"n": int(n or 0), "label": label, "hint": hint, "href": href}


def _tile(label: str, value, unit: str = "", sub: str = "", term: str = "") -> dict:
    return {"label": label, "value": value, "unit": unit, "sub": sub, "term": term}


def _order_rows(rows, when, what) -> list[dict]:
    return [{"order_id": o.id, "cells": [o.number, o.customer.name, f"{_place(o.origin)} to {_place(o.dest)}", _t(when(o)), what(o)]} for o in rows]


# ----------------------------------------------------------------------------- shared counts
def _paper(db: Session) -> dict:
    return {
        "charges": _count(db, M.OrderCharge, M.OrderCharge.status == "pending"),
        "charges_amount": db.scalar(select(func.coalesce(func.sum(M.OrderCharge.amount), 0)).where(M.OrderCharge.status == "pending")) or 0.0,
        "claims": _count(db, M.Claim, M.Claim.status == "open"),
    }


def _invoices(db: Session, now) -> dict:
    open_ = db.scalars(select(M.Invoice).where(M.Invoice.status == "issued").order_by(M.Invoice.due, M.Invoice.id)).all()
    paid = db.scalar(select(func.coalesce(func.sum(M.Invoice.total), 0)).where(M.Invoice.status == "paid")) or 0.0
    return {"open": open_, "open_total": sum(i.total for i in open_), "overdue": [i for i in open_ if i.due < now], "paid_total": paid}


def _unread(db: Session) -> int:
    return _count(db, M.Message, M.Message.sender == "driver", M.Message.read.is_(False))


# ----------------------------------------------------------------------------- desks
def _manager(db: Session, now) -> dict:
    k = analytics.overview(db)
    fin = analytics.finance(db)
    paper = _paper(db)
    inv = _invoices(db, now)
    cust = sorted(fin["by_customer"], key=lambda r: -r["revenue"])[:6]
    lanes = sorted((r for r in fin["by_lane"] if r["orders"] >= 2), key=lambda r: r["margin_pct"])[:6]
    return {
        "queue": [
            _q(k["open_alerts"], "Alerts to decide", "Late or at-risk loads and breakdowns, each with suggested fixes", "/tower#alerts"),
            _q(k["unassigned"], "Truckloads with no truck", "Booked contract loads that still need a truck and driver", "/dispatch"),
            _q(k["trucks_down"], "Trucks out of service", "Broken down or in the shop", "/fleet"),
            _q(paper["charges"], "Extra charges to approve", "Detention, fuel surcharge and other charges waiting for a yes before they are billed", "/paperwork"),
            _q(paper["claims"], "Claims open", "Customers asking to be paid for damaged, short or late freight", "/paperwork"),
            _q(len(inv["overdue"]), "Invoices past due", "Bills a customer has not paid by the due date", "/finance"),
        ],
        "tiles": [
            _tile("On time", f"{k['on_time_pct']:.1f}", "%", f"{k['delivered']} delivered, {k['delivered_today']} today", "On time"),
            _tile("Margin", f"{k['margin_pct']:.1f}", "%", f"{_money(k['margin'])} after trip costs and overhead"),
            _tile("Revenue delivered", _money(k["revenue"]), "", f"{_money(k['revenue_per_mile'], True)} per mile driven"),
            _tile("Empty miles", f"{k['empty_pct']:.1f}", "%", f"{k['empty_mi']:,} of {k['empty_mi'] + k['loaded_mi']:,} mi", "Empty miles"),
            _tile("Open orders", k["open_orders"], "", f"{k['unassigned']} truckloads unassigned"),
            _tile("CO2", f"{k['co2_t']:,.1f}", "t", f"{k['gallons']:,} gal of diesel", "CO2"),
        ],
        "lists": [
            {"title": "Biggest customers so far", "note": "By revenue delivered", "href": "/finance", "more": "Finance and emissions",
             "empty": "Nothing has been delivered yet. Press Run to start the clock.",
             "columns": ["Customer", "Orders", "Revenue", "Margin"],
             "rows": [{"cells": [r["key"], r["orders"], _money(r["revenue"]), f"{r['margin_pct']:.0f}%"]} for r in cust]},
            {"title": "Lanes earning the least", "note": "A lane is one origin-to-destination pair. Lowest margin first, two or more orders", "href": "/finance", "more": "Finance and emissions",
             "empty": "No lane has two delivered orders yet.",
             "columns": ["Lane", "Orders", "Revenue", "Margin"],
             "rows": [{"cells": [r["key"], r["orders"], _money(r["revenue"]), f"{r['margin_pct']:.0f}%"]} for r in lanes]},
        ],
        "shortcuts": [
            {"label": "Control tower", "href": "/tower", "hint": "The full live map and alerts"},
            {"label": "Finance and emissions", "href": "/finance", "hint": "Revenue, cost, margin and CO2"},
            {"label": "Service", "href": "/service", "hint": "On-time delivery and why late loads ran late"},
            {"label": "What-if lab", "href": "/whatif", "hint": "Test a storm or a surge before it happens"},
        ],
        "map": True,
    }


def _dispatch(db: Session, now) -> dict:
    k = analytics.overview(db)
    paper = _paper(db)
    return {
        "queue": [
            _q(k["open_alerts"], "Alerts to decide", "Late or at-risk loads, breakdowns and driver reports, each with suggested fixes", "/tower#alerts"),
            _q(k["unassigned"], "Truckloads with no truck", "Booked contract loads that still need a truck and driver", "/dispatch"),
            _q(k["spot_offers"], "Spot offers open", "One-off loads offered on the open market", "/orders?status=booked&mode=FTL"),
            _q(k["trucks_down"], "Trucks out of service", "Broken down or in the shop", "/fleet"),
            _q(_unread(db), "Driver messages unread", "Messages drivers sent from their phones", "/fleet?tab=drivers"),
            _q(paper["charges"], "Extra charges to approve", "Charges waiting for a yes before they are billed", "/paperwork"),
        ],
        "tiles": [
            _tile("Trucks rolling", k["trucks_rolling"], f"of {k['trucks_total']}", f"{k['trucks_down']} out of service"),
            _tile("On time", f"{k['on_time_pct']:.1f}", "%", f"{k['delivered']} delivered, {k['delivered_today']} today", "On time"),
            _tile("Open orders", k["open_orders"], "", f"{k['unassigned']} truckloads unassigned"),
        ],
        "lists": [],
        "shortcuts": [
            {"label": "Control tower", "href": "/tower", "hint": "The live map and alerts"},
            {"label": "Dispatch board", "href": "/dispatch", "hint": "Which truck hauls which load"},
            {"label": "Orders", "href": "/orders", "hint": "Every shipment booked"},
        ],
        "tower": True,  # the dispatch desk opens on the control tower itself
    }


def _planning(db: Session, now) -> dict:
    k = analytics.overview(db)
    fin = analytics.finance(db)
    waiting = db.scalars(select(M.Order).where(M.Order.status == "booked", M.Order.mode == "FTL", M.Order.source != "spot")
                         .order_by(M.Order.pickup_open, M.Order.id).limit(8)).all()
    spot = db.scalars(select(M.Order).where(M.Order.status == "booked", M.Order.source == "spot").order_by(M.Order.revenue.desc(), M.Order.id).limit(6)).all()
    drafts = _count(db, M.Plan, M.Plan.status == "draft")
    plans = db.scalars(select(M.Plan).where(M.Plan.kind == "ftl").order_by(M.Plan.id.desc()).limit(5)).all()
    avail = _count(db, M.Tractor, M.Tractor.status == "available")
    ltl_wait = _count(db, M.Order, M.Order.mode == "LTL", M.Order.status == "booked")
    bh = fin["backhaul"]
    status = {"draft": "Draft", "committed": "In use", "superseded": "Replaced"}
    return {
        "queue": [
            _q(k["unassigned"], "Truckloads with no truck", "Booked contract loads that still need a truck and driver. Run the planner to match them", "/planning"),
            _q(k["spot_offers"], "Spot offers open", "One-off loads offered on the open market. Take them if they pay, or let them lapse", "/orders?status=booked&mode=FTL"),
            _q(drafts, "Draft plans not in use", "Plans the optimizer made that nobody has put to work or thrown away", "/planning"),
            _q(ltl_wait, "LTL shipments to be picked up", "Small shipments booked and waiting for a city truck", "/ltl"),
            _q(k["declined"], "Loads turned down", "Contract loads no truck could reach in time", "/orders?status=declined"),
        ],
        "tiles": [
            _tile("Empty miles", f"{k['empty_pct']:.1f}", "%", f"{k['empty_mi']:,} of {k['empty_mi'] + k['loaded_mi']:,} mi", "Empty miles"),
            _tile("Trucks free", avail, f"of {k['trucks_total']}", f"{k['trucks_rolling']} rolling, {k['trucks_down']} out of service"),
            _tile("Miles saved by backhauls", f"{bh['miles_saved']:,}", "mi", f"{_money(bh['dollars_saved'])} against driving back empty", "Backhaul"),
            _tile("On time", f"{k['on_time_pct']:.1f}", "%", f"{k['delivered']} delivered", "On time"),
            _tile("Margin", f"{k['margin_pct']:.1f}", "%", f"{_money(k['revenue_per_mile'], True)} per mile driven"),
        ],
        "lists": [
            {"title": "Truckloads waiting for a truck", "note": "Earliest pickup first", "href": "/dispatch", "more": "Dispatch board",
             "empty": "Every booked truckload has a truck.",
             "columns": ["Order", "Customer", "From and to", "Pickup opens", "Revenue"],
             "rows": _order_rows(waiting, lambda o: o.pickup_open, lambda o: _money(o.revenue))},
            {"title": "Spot offers worth a look", "note": "Highest paying first", "href": "/orders?status=booked&mode=FTL", "more": "All offers",
             "empty": "No spot offers are open right now.",
             "columns": ["Order", "Customer", "From and to", "Pickup opens", "Revenue"],
             "rows": _order_rows(spot, lambda o: o.pickup_open, lambda o: _money(o.revenue))},
            {"title": "Latest plans", "note": "What the optimizer proposed for the truckload fleet", "href": "/planning", "more": "Planning",
             "empty": "No plan has been made yet.",
             "columns": ["Plan", "Made", "Status", "Loads", "Profit", "Empty"],
             "rows": [{"href": "/planning", "cells": [p.name, _t(p.created), status.get(p.status, p.status),
                                                      f"{int((p.kpis or {}).get('loads_served', 0))} of {int((p.kpis or {}).get('loads_total', 0))}",
                                                      _money((p.kpis or {}).get("profit", 0)), f"{(p.kpis or {}).get('empty_pct', 0):.1f}%"]} for p in plans]},
        ],
        "shortcuts": [
            {"label": "Run the planner", "href": "/planning", "hint": "Match loads to trucks for cost, emissions or service"},
            {"label": "What-if lab", "href": "/whatif", "hint": "Test a storm, a breakdown or a surge"},
            {"label": "Dispatch board", "href": "/dispatch", "hint": "The plan hour by hour"},
            {"label": "LTL network", "href": "/ltl", "hint": "Small shipments through terminals"},
        ],
    }


def _service(db: Session, now) -> dict:
    k = analytics.overview(db)
    sv = analytics.service(db)
    paper = _paper(db)
    live = ("planned", "dispatched", "picked_up", "in_transit", "booked")
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    due = db.scalars(select(M.Order).where(M.Order.status.in_(live), M.Order.source != "spot", M.Order.delivery_close >= day0,
                                           M.Order.delivery_close < day0 + timedelta(days=1)).order_by(M.Order.delivery_close, M.Order.id)).all()
    risk = db.scalars(select(M.Alert).where(M.Alert.status == "open", M.Alert.order_id.is_not(None)).order_by(M.Alert.severity.desc(), M.Alert.id.desc()).limit(8)).all()
    orders = {o.id: o for o in db.scalars(select(M.Order).where(M.Order.id.in_([a.order_id for a in risk])))} if risk else {}
    quotes = db.scalars(select(M.Quote).where(M.Quote.status == "open", M.Quote.expires > now).order_by(M.Quote.expires, M.Quote.id)).all()
    cust = {c.id: c.name for c in db.scalars(select(M.Customer))}
    late_today = _count(db, M.Order, M.Order.delivered_at >= day0, M.Order.delivery_late_min > 1)
    words = {"booked": "Booked", "planned": "Planned", "dispatched": "Truck on its way", "picked_up": "Picked up", "in_transit": "On the road"}

    def best(q: M.Quote) -> str:
        prices = [o.get("total") for o in (q.options or []) if isinstance(o, dict) and o.get("total")]
        return "from " + _money(min(prices), True) if prices else ""

    return {
        "queue": [
            _q(len(risk), "Shipments at risk", "Loads that are late or cutting it close. Warn the customer before they call", "/tower#alerts"),
            _q(len(due), "Due for delivery today", "Shipments promised by the end of today that are not delivered yet", "/orders?status=in_transit,picked_up,dispatched,planned"),
            _q(len(quotes), "Quotes waiting on the customer", "Prices a customer asked for and has not booked yet. Each one holds until it expires", "/customers"),
            _q(paper["claims"], "Claims open", "Customers asking to be paid for damaged, short or late freight", "/paperwork"),
            _q(late_today, "Delivered late today", "Worth a call to the customer", "/service"),
        ],
        "tiles": [
            _tile("Delivered on time", f"{sv['delivery_on_time_pct']:.1f}", "%", f"{sv['late']} late of {sv['delivered']} delivered", "On time"),
            _tile("Picked up on time", f"{sv['pickup_on_time_pct']:.1f}", "%", f"{sv['picked_up']} pickups"),
            _tile("Delivered today", k["delivered_today"], "", f"{len(due)} more promised today"),
            _tile("Open orders", k["open_orders"], "", f"{k['active_trips']} trips on the road"),
        ],
        "lists": [
            {"title": "Shipments at risk", "note": "Open the order to see where the truck is", "href": "/tower#alerts", "more": "Alerts",
             "empty": "No shipment is at risk. Every load is on schedule.",
             "columns": ["Order", "Customer", "Due by", "What is wrong"],
             "rows": [{"order_id": a.order_id, "cells": [orders[a.order_id].number, orders[a.order_id].customer.name, _t(orders[a.order_id].delivery_close), a.message]}
                      for a in risk if a.order_id in orders]},
            {"title": "Due for delivery today", "note": "Soonest first", "href": "/orders", "more": "Orders",
             "empty": "Nothing else is promised for today.",
             "columns": ["Order", "Customer", "Going to", "Due by", "Now"],
             "rows": [{"order_id": o.id, "cells": [o.number, o.customer.name, _place(o.dest), _t(o.delivery_close), words.get(o.status, o.status)]} for o in due[:8]]},
            {"title": "Quotes waiting on the customer", "note": "Soonest to expire first", "href": "/customers", "more": "Customers",
             "empty": "No quote is waiting. Customers price a job from their portal, or you can from Customers.",
             "columns": ["Quote", "Customer", "Price", "Holds until"],
             "rows": [{"href": "/customers", "cells": [q.number, cust.get(q.customer_id, ""), best(q), _t(q.expires)]} for q in quotes[:6]]},
        ],
        "shortcuts": [
            {"label": "Book an order", "href": "/orders", "hint": "Take a new shipment from a customer"},
            {"label": "Price a job", "href": "/customers", "hint": "Quote a customer, and make tracking links"},
            {"label": "Service report", "href": "/service", "hint": "On-time delivery by customer and lane"},
            {"label": "Paperwork and claims", "href": "/paperwork", "hint": "Files, extra charges and claims per order"},
        ],
    }


def _billing(db: Session, now) -> dict:
    paper = _paper(db)
    inv = _invoices(db, now)
    to_bill = db.scalars(select(M.Order).where(M.Order.status == "delivered").order_by(M.Order.delivered_at, M.Order.id)).all()
    cust = {c.id: c.name for c in db.scalars(select(M.Customer))}
    onum = dict(db.execute(select(M.Order.id, M.Order.number).where(M.Order.id.in_([i.order_id for i in inv["open"][:8]]))).all()) if inv["open"] else {}
    pay = db.execute(select(func.count(), func.coalesce(func.sum(M.Settlement.amount), 0))).one()
    charges = db.scalars(select(M.OrderCharge).where(M.OrderCharge.status == "pending").order_by(M.OrderCharge.ts, M.OrderCharge.id).limit(6)).all()
    cnum = dict(db.execute(select(M.Order.id, M.Order.number).where(M.Order.id.in_([c.order_id for c in charges]))).all()) if charges else {}
    return {
        "queue": [
            _q(len(to_bill), "Delivered, not invoiced", "Finished shipments that have no invoice yet", "/orders?status=delivered"),
            _q(paper["charges"], "Extra charges to approve", "Detention, fuel surcharge and other charges waiting for a yes before they are billed", "/paperwork"),
            _q(len(inv["open"]), "Invoices unpaid", "Bills sent that the customer has not paid", "/finance"),
            _q(len(inv["overdue"]), "Invoices past due", "Unpaid after the due date. Time to chase", "/finance"),
            _q(paper["claims"], "Claims open", "Customers asking to be paid for damaged, short or late freight", "/paperwork"),
        ],
        "tiles": [
            _tile("Unpaid", _money(inv["open_total"]), "", f"{len(inv['open'])} invoices, {len(inv['overdue'])} past due"),
            _tile("Paid", _money(inv["paid_total"]), "", "Money received so far"),
            _tile("Waiting to be billed", _money(sum(o.revenue for o in to_bill)), "", f"{len(to_bill)} delivered shipments"),
            _tile("Charges to approve", _money(paper["charges_amount"]), "", f"{paper['charges']} extra charges"),
            _tile("Driver pay", _money(pay[1]), "", f"{pay[0]} trips settled", "Settlement"),
        ],
        "lists": [
            {"title": "Unpaid invoices", "note": "Soonest due first", "href": "/finance", "more": "Finance",
             "empty": "No invoice is unpaid.",
             "columns": ["Invoice", "Order", "Customer", "Amount", "Due"],
             "rows": [{"order_id": i.order_id, "cells": [i.number, onum.get(i.order_id, ""), cust.get(i.customer_id, ""), _money(i.total, True), _t(i.due)],
                       "flag": "Past due" if i.due < now else ""} for i in inv["open"][:8]]},
            {"title": "Delivered, not invoiced", "note": "Oldest delivery first. Open the order to send the invoice", "href": "/orders?status=delivered", "more": "Delivered orders",
             "empty": "Every delivered shipment has been invoiced.",
             "columns": ["Order", "Customer", "From and to", "Delivered", "Revenue"],
             "rows": _order_rows(to_bill[:8], lambda o: o.delivered_at, lambda o: _money(o.revenue, True))},
            {"title": "Extra charges to approve", "note": "Oldest first", "href": "/paperwork", "more": "Paperwork",
             "empty": "No extra charge is waiting.",
             "columns": ["Order", "Charge", "Amount", "Added"],
             "rows": [{"order_id": c.order_id, "cells": [cnum.get(c.order_id, ""), c.label, _money(c.amount, True), _t(c.ts)]} for c in charges]},
        ],
        "shortcuts": [
            {"label": "Finance and emissions", "href": "/finance", "hint": "Invoices, driver pay, revenue and margin"},
            {"label": "Paperwork", "href": "/paperwork", "hint": "Files, extra charges and claims"},
            {"label": "Delivered orders", "href": "/orders?status=delivered", "hint": "Shipments ready to bill"},
            {"label": "Customers", "href": "/customers", "hint": "Who ships with you"},
        ],
    }


def _fleet(db: Session, now) -> dict:
    f = analytics.fleet(db)
    s = f["summary"]
    status = {"down": "Broken down", "maintenance": "In the shop", "available": "Free", "on_trip": "On a trip"}
    trucks = sorted((t for t in f["tractors"] if t["status"] in ("down", "maintenance") or t["pm_due_in"] < 1500),
                    key=lambda t: (t["status"] not in ("down", "maintenance"), t["pm_due_in"]))
    working = [d for d in f["drivers"] if d["status"] != "off" or d["cycle_left_h"] < 70]
    tight = sorted(working, key=lambda d: min(d["drive_left_h"], d["cycle_left_h"]))[:8]
    low = sum(1 for d in f["drivers"] if d["status"] in ("driving", "on_duty", "waiting") and d["drive_left_h"] < 2)
    cycle = sum(1 for d in f["drivers"] if d["cycle_left_h"] < 10)
    dstat = {"off": "Off duty", "driving": "Driving", "on_duty": "On duty", "resting": "Resting", "waiting": "Waiting"}
    return {
        "queue": [
            _q(s["down"], "Trucks out of service", "Broken down or in the shop", "/fleet"),
            _q(s["pm_due_soon"], "Service due soon", "Trucks close to their next scheduled maintenance", "/fleet"),
            _q(low, "Drivers under 2 hours of driving", "On duty now and nearly out of legal driving time for the day", "/fleet?tab=drivers"),
            _q(cycle, "Drivers near their weekly limit", "Fewer than 10 of the 70 hours allowed in 8 days are left", "/fleet?tab=drivers"),
            _q(_unread(db), "Driver messages unread", "Messages drivers sent from their phones", "/fleet?tab=drivers"),
        ],
        "tiles": [
            _tile("Trucks rolling", s["rolling"], f"of {s['tractors']}", f"{s['available']} free, {s['down']} out of service"),
            _tile("Truck time in use", f"{s['utilisation_pct']:.1f}", "%", "Share of hours the trucks spent on trips"),
            _tile("Empty miles", f"{s['empty_pct']:.1f}", "%", "Miles driven with no freight", "Empty miles"),
            _tile("Drivers", s["drivers"], "", f"{s['drivers_resting']} resting now"),
        ],
        "lists": [
            {"title": "Trucks needing attention", "note": "Out of service first, then closest to scheduled maintenance", "href": "/fleet", "more": "Fleet",
             "empty": "Every truck is fit to run and none is near its next service.",
             "columns": ["Truck", "Status", "Driver", "Back in service", "Miles to next service"],
             "rows": [{"href": "/fleet", "cells": [t["unit"], status.get(t["status"], t["status"]), t["driver"] or "", {"t": t["down_until"]} if t["down_until"] else "",
                                                   f"{t['pm_due_in']:,}"]} for t in trucks[:8]]},
            {"title": "Drivers closest to their legal hours", "note": "The law caps driving at 11 hours a day and 70 hours on duty in 8 days", "href": "/fleet?tab=drivers", "more": "Drivers",
             "empty": "No driver has started work yet.",
             "columns": ["Driver", "Now", "Driving left today", "Left this week"],
             "rows": [{"href": "/fleet?tab=drivers", "cells": [d["name"], dstat.get(d["status"], d["status"]), f"{d['drive_left_h']:.1f} h", f"{d['cycle_left_h']:.1f} h"]} for d in tight]},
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
    return {"desk": desk, "title": title, "lead": lead, "now": now.isoformat(), "map": False, "tower": False, **BUILD[desk](db, now)}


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
