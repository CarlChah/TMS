"""Numbers for the dashboards, computed from the records as they stand."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tms_optimizer.hos import CYCLE_LIMIT, DRIVE_LIMIT, WINDOW_LIMIT

from . import models as M
from . import planning
from . import services as S

DONE = ("delivered", "invoiced")


def _pct(a: float, b: float) -> float:
    return round(100.0 * a / b, 1) if b else 0.0


def _terms(db):
    return {t.id: t for t in db.scalars(select(M.Terminal))}


def lane_key(o: M.Order, terms: dict) -> str:
    """The lane an order ran on, as the money reports name it: terminal to terminal for LTL, state to state for truckload."""
    if o.mode == "LTL":
        a, b = terms.get(o.origin_terminal_id), terms.get(o.dest_terminal_id)
        return f"LTL {a.code if a else '?'} to {b.code if b else '?'}"
    return f"FTL {o.origin.state} to {o.dest.state}"


def overview(db: Session) -> dict:
    st = S.sim(db)
    now = st.now
    orders = db.scalars(select(M.Order).where(M.Order.status != "forecast")).all()
    by_status = defaultdict(int)
    for o in orders:
        by_status[o.status] += 1
    done = [o for o in orders if o.status in DONE]
    late = [o for o in done if o.delivery_late_min > 1]
    trips = db.scalars(select(M.Trip).where(M.Trip.status.in_(("in_progress", "completed")))).all()
    loaded = sum(t.loaded_mi for t in trips)
    empty = sum(t.empty_mi for t in trips)
    cost = sum((t.cost or {}).get("total", 0.0) for t in trips if t.status == "completed") + sum(o.cost for o in done if o.carrier)
    c = S.costs(db)
    days = max(1 / 24, (now - st.start).total_seconds() / 86400.0)
    tractors = db.scalars(select(M.Tractor)).all()
    overhead = c["overhead_per_truck_day"] * len(tractors) * days
    revenue = sum(o.revenue for o in done)
    gallons = sum(t.gallons for t in trips)
    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "now": now.isoformat(), "day": int(days) + 1,
        "orders": dict(by_status), "orders_total": sum(1 for o in orders if o.status != "expired"),
        "open_orders": sum(1 for o in orders if o.status in ("planned", "dispatched", "picked_up", "in_transit") or (o.status == "booked" and o.source != "spot")),
        "unassigned": sum(1 for o in orders if o.status == "booked" and o.mode == "FTL" and o.source != "spot"),
        "spot_offers": sum(1 for o in orders if o.status == "booked" and o.source == "spot"),
        "spot_hauled": sum(1 for o in orders if o.source == "spot" and o.status not in ("booked", "expired", "cancelled")),
        "delivered": len(done), "delivered_today": sum(1 for o in done if o.delivered_at and o.delivered_at >= today0),
        "on_time_pct": _pct(len(done) - len(late), len(done)) if done else 100.0,
        "revenue": round(revenue, 2), "cost": round(cost, 2), "overhead": round(overhead, 2), "margin": round(revenue - cost - overhead, 2),
        "margin_pct": _pct(revenue - cost - overhead, revenue),
        "loaded_mi": round(loaded), "empty_mi": round(empty), "empty_pct": _pct(empty, loaded + empty),
        "co2_t": round(gallons * c["co2_per_gallon"] / 1000.0, 2), "gallons": round(gallons),
        "trucks_total": len(tractors), "trucks_rolling": sum(1 for t in tractors if t.status == "on_trip"),
        "trucks_down": sum(1 for t in tractors if t.status in ("down", "maintenance")),
        "active_trips": sum(1 for t in trips if t.status == "in_progress"),
        "at_risk": sum(1 for t in trips if t.status == "in_progress" and t.risk != "ok"),
        "open_alerts": db.scalar(select(func.count()).select_from(M.Alert).where(M.Alert.status == "open")) or 0,
        "declined": by_status["declined"], "cancelled": by_status["cancelled"],
        "brokered": sum(1 for o in orders if o.carrier and o.status not in ("cancelled",)),
        "revenue_per_mile": round(revenue / (loaded + empty), 2) if loaded + empty else 0.0,
    }


def daily(db: Session) -> list[dict]:
    st = S.sim(db)
    c = S.costs(db)
    days: dict[str, dict] = {}
    d = st.start.replace(hour=0, minute=0, second=0, microsecond=0)
    while d <= st.now:
        days[d.strftime("%Y-%m-%d")] = {"day": d.strftime("%Y-%m-%d"), "label": d.strftime("%a %d"), "revenue": 0.0, "cost": 0.0, "delivered": 0, "late": 0,
                                        "loaded_mi": 0.0, "empty_mi": 0.0, "co2_kg": 0.0, "ftl": 0, "ltl": 0}
        d += timedelta(days=1)
    for o in db.scalars(select(M.Order).where(M.Order.status.in_(DONE))):
        k = o.delivered_at.strftime("%Y-%m-%d") if o.delivered_at else None
        if k in days:
            r = days[k]
            r["revenue"] += o.revenue
            r["delivered"] += 1
            r["late"] += int(o.delivery_late_min > 1)
            r["ftl" if o.mode == "FTL" else "ltl"] += 1
    for t in db.scalars(select(M.Trip).where(M.Trip.status == "completed")):
        k = t.actual_end.strftime("%Y-%m-%d") if t.actual_end else None
        if k in days:
            r = days[k]
            r["cost"] += (t.cost or {}).get("total", 0.0)
            r["loaded_mi"] += t.loaded_mi
            r["empty_mi"] += t.empty_mi
            r["co2_kg"] += t.gallons * c["co2_per_gallon"]
    out = []
    for r in days.values():
        tot = r["loaded_mi"] + r["empty_mi"]
        r.update({"on_time_pct": _pct(r["delivered"] - r["late"], r["delivered"]) if r["delivered"] else None, "empty_pct": _pct(r["empty_mi"], tot) if tot else None,
                  "margin": round(r["revenue"] - r["cost"], 2), "revenue": round(r["revenue"], 2), "cost": round(r["cost"], 2), "co2_kg": round(r["co2_kg"]),
                  "loaded_mi": round(r["loaded_mi"]), "empty_mi": round(r["empty_mi"])})
        out.append(r)
    return out


def service(db: Session) -> dict:
    terms = _terms(db)
    orders = db.scalars(select(M.Order).where(M.Order.picked_up_at.is_not(None))).all()
    done = [o for o in orders if o.status in DONE]

    def agg(rows, key):
        g = defaultdict(lambda: {"n": 0, "late": 0, "late_min": 0.0, "pu_late": 0})
        for o in rows:
            a = g[key(o)]
            a["n"] += 1
            a["late"] += int(o.delivery_late_min > 1)
            a["late_min"] += o.delivery_late_min
            a["pu_late"] += int(o.pickup_late_min > 1)
        return sorted(({"key": k, "orders": v["n"], "late": v["late"], "on_time_pct": _pct(v["n"] - v["late"], v["n"]),
                        "pickup_on_time_pct": _pct(v["n"] - v["pu_late"], v["n"]),
                        "avg_late_h": round(v["late_min"] / v["late"] / 60.0, 1) if v["late"] else 0.0} for k, v in g.items()), key=lambda r: (-r["orders"], r["key"]))

    def lane(o):
        if o.mode == "LTL":
            a, b = terms.get(o.origin_terminal_id), terms.get(o.dest_terminal_id)
            return f"{a.code if a else '?'} to {b.code if b else '?'}"
        return f"{o.origin.state} to {o.dest.state}"

    causes = defaultdict(int)
    for o in done:
        if o.delivery_late_min > 1:
            causes[o.late_cause or "planning"] += 1
    buckets = [("under 30 min", 0, 30), ("30 to 60 min", 30, 60), ("1 to 2 h", 60, 120), ("2 to 4 h", 120, 240), ("over 4 h", 240, 1e9)]
    dist = [{"label": lb, "orders": sum(1 for o in done if lo < o.delivery_late_min <= hi or (lo == 0 and 1 < o.delivery_late_min <= hi))} for lb, lo, hi in buckets]
    pu_late = sum(1 for o in orders if o.pickup_late_min > 1)
    late = sum(1 for o in done if o.delivery_late_min > 1)
    worst = sorted((o for o in done if o.delivery_late_min > 1), key=lambda o: -o.delivery_late_min)[:15]
    declined = db.scalar(select(func.count()).select_from(M.Order).where(M.Order.status == "declined")) or 0
    return {
        "brokered": sum(1 for o in done if o.carrier), "brokered_late": sum(1 for o in done if o.carrier and o.delivery_late_min > 1),
        "delivered": len(done), "picked_up": len(orders), "delivery_on_time_pct": _pct(len(done) - late, len(done)) if done else 100.0,
        "pickup_on_time_pct": _pct(len(orders) - pu_late, len(orders)) if orders else 100.0, "late": late, "declined": declined,
        "by_mode": agg(done, lambda o: o.mode), "by_customer": agg(done, lambda o: o.customer.name)[:20], "by_lane": agg(done, lane)[:20],
        "by_terminal": agg([o for o in done if o.mode == "LTL"], lambda o: terms[o.dest_terminal_id].name if o.dest_terminal_id in terms else "?"),
        "by_priority": agg(done, lambda o: {1: "Standard", 2: "Preferred", 3: "Key account"}[o.customer.priority]),
        "causes": sorted(({"cause": k, "orders": v} for k, v in causes.items()), key=lambda r: -r["orders"]), "late_distribution": dist,
        "worst": [{"id": o.id, "number": o.number, "customer": o.customer.name, "dest": f"{o.dest.city}, {o.dest.state}", "late_h": round(o.delivery_late_min / 60, 1),
                   "cause": o.late_cause or "planning", "mode": o.mode} for o in worst],
    }


def finance(db: Session) -> dict:
    st = S.sim(db)
    c = S.costs(db)
    terms = _terms(db)
    done = db.scalars(select(M.Order).where(M.Order.status.in_(DONE))).all()
    trips = db.scalars(select(M.Trip).where(M.Trip.status == "completed")).all()
    cost = defaultdict(float)
    for t in trips:
        for k, v in (t.cost or {}).items():
            cost[k] += v
    partner = [o for o in done if o.carrier]
    if partner:
        cost["purchased"] = sum(o.cost for o in partner)  # what partner carriers charged for brokered loads
        cost["total"] += cost["purchased"]
    days = max(1 / 24, (st.now - st.start).total_seconds() / 86400.0)
    n_tr = db.scalar(select(func.count()).select_from(M.Tractor)) or 0
    overhead = c["overhead_per_truck_day"] * n_tr * days
    revenue = sum(o.revenue for o in done)
    loaded = sum(t.loaded_mi for t in trips)
    empty = sum(t.empty_mi for t in trips)
    gallons = sum(t.gallons for t in trips)

    def agg(key):
        g = defaultdict(lambda: {"n": 0, "rev": 0.0, "cost": 0.0, "co2": 0.0, "mi": 0.0, "tonmi": 0.0})
        for o in done:
            a = g[key(o)]
            a["n"] += 1
            a["rev"] += o.revenue
            a["cost"] += o.cost
            a["co2"] += o.co2_kg
            a["mi"] += o.miles
            a["tonmi"] += o.miles * o.weight / 2000.0
        return sorted(({"key": k, "orders": v["n"], "revenue": round(v["rev"]), "cost": round(v["cost"]), "margin": round(v["rev"] - v["cost"]),
                        "margin_pct": _pct(v["rev"] - v["cost"], v["rev"]), "rev_per_mile": round(v["rev"] / v["mi"], 2) if v["mi"] else 0.0,
                        "co2_kg_per_load": round(v["co2"] / v["n"], 1) if v["n"] else 0.0,
                        "co2_g_per_ton_mile": round(1000.0 * v["co2"] / v["tonmi"], 1) if v["tonmi"] else 0.0} for k, v in g.items()), key=lambda r: -r["revenue"])

    def lane(o):
        return lane_key(o, terms)

    # what an out-and-back plan would have driven empty: every loaded mile matched by an empty one home
    ftl = [t for t in trips if t.kind in ("ftl", "reposition")]
    ftl_loaded = sum(t.loaded_mi for t in ftl)
    ftl_empty = sum(t.empty_mi for t in ftl)
    per_empty = c["driver_per_mile"] + c["equipment_per_mile"] + c["toll_per_mile"] + c["fuel_price"] / c["mpg_empty"]
    saved_mi = max(0.0, ftl_loaded - ftl_empty)
    invoices = db.scalars(select(M.Invoice).order_by(M.Invoice.id.desc())).all()
    tonmi = sum(o.miles * o.weight / 2000.0 for o in done)
    co2 = gallons * c["co2_per_gallon"]
    settle = db.execute(select(func.count(), func.sum(M.Settlement.amount), func.sum(M.Settlement.miles))).one()
    return {
        "revenue": round(revenue, 2), "cost": {k: round(v, 2) for k, v in cost.items()}, "overhead": round(overhead, 2),
        "margin": round(revenue - cost["total"] - overhead, 2), "margin_pct": _pct(revenue - cost["total"] - overhead, revenue),
        "operating_ratio": _pct(cost["total"] + overhead, revenue), "loaded_mi": round(loaded), "empty_mi": round(empty),
        # per-mile figures are for our own trucks: brokered loads add revenue and cost but none of our miles
        "revenue_per_mile": round((revenue - sum(o.revenue for o in partner)) / (loaded + empty), 2) if loaded + empty else 0.0,
        "cost_per_mile": round((cost["total"] - cost.get("purchased", 0.0) + overhead) / (loaded + empty), 2) if loaded + empty else 0.0,
        "gallons": round(gallons), "co2_t": round(co2 / 1000.0, 2), "co2_kg_per_load": round(co2 / len(done), 1) if done else 0.0,
        "co2_g_per_ton_mile": round(1000.0 * co2 / tonmi, 1) if tonmi else 0.0, "mpg": round((loaded + empty) / gallons, 2) if gallons else 0.0,
        "by_mode": agg(lambda o: o.mode), "by_customer": agg(lambda o: o.customer.name)[:20], "by_lane": agg(lane)[:20],
        "backhaul": {"ftl_loaded_mi": round(ftl_loaded), "ftl_empty_mi": round(ftl_empty), "empty_pct": _pct(ftl_empty, ftl_loaded + ftl_empty),
                     "out_and_back_empty_pct": 50.0, "miles_saved": round(saved_mi), "dollars_saved": round(saved_mi * per_empty),
                     "co2_t_saved": round(saved_mi / c["mpg_empty"] * c["co2_per_gallon"] / 1000.0, 1)},
        "invoices": {"count": len(invoices), "total": round(sum(i.total for i in invoices), 2),
                     "open": round(sum(i.total for i in invoices if i.status == "issued"), 2), "paid": round(sum(i.total for i in invoices if i.status == "paid"), 2)},
        "driver_pay": {"settlements": settle[0] or 0, "total": round(settle[1] or 0.0, 2), "miles": round(settle[2] or 0.0)},
        "lost": {"declined": db.scalar(select(func.count()).select_from(M.Order).where(M.Order.status == "declined")) or 0,
                 "declined_revenue": round(db.scalar(select(func.sum(M.Order.revenue)).where(M.Order.status == "declined")) or 0.0)},
        "brokered": {"loads": len(partner), "revenue": round(sum(o.revenue for o in partner), 2), "cost": round(sum(o.cost for o in partner), 2),
                     "margin": round(sum(o.revenue - o.cost for o in partner), 2),
                     "in_hand": db.scalar(select(func.count()).select_from(M.Order).where(M.Order.status == "brokered")) or 0},
    }


def fleet(db: Session) -> dict:
    st = S.sim(db)
    terms = _terms(db)
    hours = max(1.0, (st.now - st.start).total_seconds() / 3600.0)
    drivers = {d.id: d for d in db.scalars(select(M.Driver))}
    trailers = {t.id: t for t in db.scalars(select(M.Trailer))}
    active = {t.tractor_id: t for t in db.scalars(select(M.Trip).where(M.Trip.status == "in_progress"))}
    nxt: dict[int, M.Trip] = {}
    for t in db.scalars(select(M.Trip).where(M.Trip.status.in_(("planned", "dispatched"))).order_by(M.Trip.planned_start.desc())):
        nxt[t.tractor_id] = t
    rows = []
    for t in db.scalars(select(M.Tractor).order_by(M.Tractor.unit)):
        tot = t.loaded_miles + t.empty_miles
        d = drivers.get(t.driver_id or 0)
        trip = active.get(t.id)
        trl = trailers.get(t.trailer_id or 0)
        rows.append({"id": t.id, "unit": t.unit, "kind": t.kind, "role": t.role, "make": t.make, "year": t.year, "status": t.status,
                     "home": terms[t.home_terminal_id].code, "at": terms[t.terminal_id].code if t.terminal_id in terms else None, "lon": t.lon, "lat": t.lat,
                     "driver": d.name if d else None, "driver_id": d.id if d else None, "trailer": trl.unit if trl else None, "trailer_kind": trl.kind if trl else None,
                     "odometer": round(t.odometer), "pm_due_in": round(t.next_pm_miles - t.odometer), "loaded_mi": round(t.loaded_miles), "empty_mi": round(t.empty_miles),
                     "empty_pct": _pct(t.empty_miles, tot), "utilisation_pct": _pct(t.busy_minutes / 60.0, hours), "mpg": round(tot / t.gallons, 2) if t.gallons > 1 else None,
                     "trip": trip.number if trip else None, "trip_id": trip.id if trip else None, "next_trip": nxt[t.id].number if t.id in nxt else None,
                     "down_until": t.down_until.isoformat() if t.down_until else None})
    drows = []
    for d in drivers.values():
        clock = planning.driver_clock(d, st.now)
        drows.append({"id": d.id, "code": d.code, "name": d.name, "kind": d.kind, "home": terms[d.home_terminal_id].code, "status": d.status, "spare": d.spare,
                      "pay": f"${d.pay_rate:.2f}/{'mi' if d.pay_type == 'mile' else 'h'}", "miles": round(d.miles), "earnings": round(d.earnings, 2),
                      "drive_left_h": round(max(0.0, DRIVE_LIMIT - clock.drive) / 60.0, 1), "window_left_h": round(max(0.0, WINDOW_LIMIT - clock.window) / 60.0, 1),
                      "cycle_left_h": round(max(0.0, CYCLE_LIMIT - clock.cycle) / 60.0, 1), "drive_used_pct": _pct(clock.drive, DRIVE_LIMIT),
                      "window_used_pct": _pct(clock.window, WINDOW_LIMIT), "cycle_used_pct": _pct(clock.cycle, CYCLE_LIMIT),
                      "days_out": round((st.now - d.left_home).total_seconds() / 86400.0, 1) if d.left_home else 0.0,
                      "endorsements": d.endorsements, "license": d.license})
    trows = [{"id": t.id, "unit": t.unit, "kind": t.kind, "status": t.status, "at": terms[t.terminal_id].code if t.terminal_id in terms else None,
              "cap_weight": t.cap_weight, "cap_pallets": t.cap_pallets, "year": t.year} for t in trailers.values()]
    tot_l = sum(r["loaded_mi"] for r in rows)
    tot_e = sum(r["empty_mi"] for r in rows)

    def role(rk):
        rr = [r for r in rows if r["role"] == rk]
        return {"role": rk, "tractors": len(rr), "utilisation_pct": round(sum(r["utilisation_pct"] for r in rr) / len(rr), 1) if rr else 0.0,
                "loaded_mi": sum(r["loaded_mi"] for r in rr), "empty_mi": sum(r["empty_mi"] for r in rr),
                "empty_pct": _pct(sum(r["empty_mi"] for r in rr), sum(r["loaded_mi"] + r["empty_mi"] for r in rr))}

    return {"tractors": rows, "drivers": sorted(drows, key=lambda r: r["code"]), "trailers": trows,
            "summary": {"tractors": len(rows), "rolling": sum(1 for r in rows if r["status"] == "on_trip"), "available": sum(1 for r in rows if r["status"] == "available"),
                        "down": sum(1 for r in rows if r["status"] in ("down", "maintenance")), "empty_pct": _pct(tot_e, tot_l + tot_e),
                        "utilisation_pct": round(sum(r["utilisation_pct"] for r in rows) / len(rows), 1) if rows else 0.0,
                        "pm_due_soon": sum(1 for r in rows if r["pm_due_in"] < 2500), "drivers": len(drows),
                        "drivers_resting": sum(1 for r in drows if r["status"] == "resting"), "by_role": [role("otr"), role("city"), role("linehaul")]}}
