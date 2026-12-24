"""What one finished lab run is scored on."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import analytics
from .. import models as M

DONE = ("delivered", "invoiced")


def _pct(a: float, b: float) -> float:
    return round(100.0 * a / b, 1) if b else 100.0


def score(db: Session) -> dict:
    ov = analytics.overview(db)
    orders = db.scalars(select(M.Order).where(M.Order.status.not_in(("forecast", "cancelled")))).all()
    done = [o for o in orders if o.status in DONE]
    late = [o for o in done if o.delivery_late_min > 1]
    ftl = [o for o in orders if o.mode == "FTL" and o.source != "spot"]
    ltl = [o for o in orders if o.mode == "LTL"]
    ftl_done = [o for o in ftl if o.status in DONE]
    ltl_done = [o for o in ltl if o.status in DONE]
    own = [o for o in ftl_done if not o.carrier]
    trips = db.scalars(select(M.Trip).where(M.Trip.status == "completed")).all()
    cost = Counter()
    for t in trips:
        for k, v in (t.cost or {}).items():
            if k != "total":
                cost[k] += v
    partner = sum(o.cost for o in done if o.carrier)
    events = Counter(e for (e,) in db.execute(select(M.Event.kind)))
    tl_trips = [t for t in trips if t.kind in ("ftl", "reposition")]
    tl_loaded, tl_empty = sum(t.loaded_mi for t in tl_trips), sum(t.empty_mi for t in tl_trips)
    return {
        "margin": ov["margin"], "revenue": ov["revenue"], "cost": ov["cost"], "overhead": ov["overhead"],
        "cost_fuel": round(cost["fuel"], 2), "cost_driver": round(cost["driver"], 2), "cost_equipment": round(cost["equipment"] + cost["tolls"], 2),
        "cost_partner": round(partner, 2),
        "on_time_pct": ov["on_time_pct"], "delivered": len(done), "late": len(late),
        "late_hours": round(sum(o.delivery_late_min for o in late) / 60.0, 1),
        "late_by_cause": dict(Counter(o.late_cause or "other" for o in late)),
        "ftl_booked": len(ftl), "ftl_own": len(own), "ftl_partner": sum(1 for o in ftl if o.carrier), "ftl_declined": sum(1 for o in ftl if o.status == "declined"),
        "ftl_on_time_pct": _pct(sum(1 for o in ftl_done if o.delivery_late_min <= 1), len(ftl_done)),
        "ftl_late": sum(1 for o in ftl_done if o.delivery_late_min > 1),
        "ltl_booked": len(ltl), "ltl_on_time_pct": _pct(sum(1 for o in ltl_done if o.delivery_late_min <= 1), len(ltl_done)),
        "ltl_late": sum(1 for o in ltl_done if o.delivery_late_min > 1),
        "spot_hauled": ov["spot_hauled"],
        "open_at_end": sum(1 for o in orders if o.status in ("booked", "planned", "dispatched", "picked_up", "in_transit", "brokered") and o.source != "spot"),
        "loaded_mi": ov["loaded_mi"], "empty_mi": ov["empty_mi"], "empty_pct": ov["empty_pct"],
        "tl_empty_pct": round(100.0 * tl_empty / (tl_loaded + tl_empty), 1) if tl_loaded + tl_empty else 0.0,
        "co2_t": ov["co2_t"], "gallons": ov["gallons"],
        "co2_kg_per_loaded_mi": round(1000.0 * ov["co2_t"] / ov["loaded_mi"], 3) if ov["loaded_mi"] else 0.0,
        "breakdowns": events["breakdown"], "rescues": events["rescue"], "reroutes": events["reroute"], "hos_rests": events["hos_rest"],
        "daily": [{"label": d["label"], "margin": d["margin"], "on_time_pct": d["on_time_pct"], "delivered": d["delivered"], "late": d["late"],
                   "empty_pct": d["empty_pct"]} for d in analytics.daily(db)],
    }
