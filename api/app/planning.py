"""Planning: turn the state of the carrier into optimizer inputs, and plans into trips."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from tms_optimizer import CostParams, Load, ObjectiveSpec, Settings, Truck, frontier, solve_baseline, solve_ftl
from tms_optimizer.hos import HosClock, drive, off_duty, on_duty
from tms_optimizer.ltl import Group, LinehaulParams, PndParams, PndStop, linehaul_all_direct, pnd_drive_minutes, solve_linehaul, solve_pnd

from . import models as M
from . import services as S
from .geo import graph

OPEN_TRIP = ("planned", "dispatched", "in_progress")


def dist(a, b) -> float:
    return graph().miles(a[0], a[1], b[0], b[1])


def cost_params(db: Session, speed_policy: str | None = None) -> CostParams:
    c = S.costs(db, speed_policy)
    keys = CostParams.__dataclass_fields__.keys()
    return CostParams(**{k: c[k] for k in keys if k in c})


def _min(t: datetime, t0: datetime) -> float:
    return (t - t0).total_seconds() / 60.0


def load_clock(d: M.Driver, at: datetime) -> HosClock:
    """The stored clock, with the 70-hour count rolled to the last eight days.

    The federal rule counts on-duty time in the current day and the seven before it.
    The optimizer's clock keeps one running total, so the day-by-day log lives here:
    hours worked more than a week ago fall out of the total as the days pass.
    """
    c = HosClock.from_dict(d.hos)
    log = (d.hos or {}).get("log")
    if log:
        first = (at - timedelta(days=7)).date().isoformat()
        recent = sum(v for k, v in log.items() if k >= first)
        if recent < c.cycle:
            c = HosClock(c.drive, c.window, c.since_break, recent)
    return c


def save_clock(d: M.Driver, clock: HosClock, at: datetime) -> None:
    """Store the clock and credit the on-duty minutes worked since it was loaded to today's log."""
    log = dict((d.hos or {}).get("log") or {})
    today = at.date().isoformat()
    first = (at - timedelta(days=7)).date().isoformat()
    before = d.__dict__.get("_cycle_loaded")
    if before is None:
        before = load_clock(d, at).cycle
    if clock.cycle + 1e-6 < before:  # a 34-hour restart cleared the count
        log = {today: clock.cycle}
    else:
        if not log and before > 0:
            log[(at - timedelta(days=1)).date().isoformat()] = before  # hours carried in from before the log began
        log[today] = log.get(today, 0.0) + (clock.cycle - before)
    d.hos = {**clock.as_dict(), "log": {k: round(v, 2) for k, v in log.items() if k >= first}}
    d.__dict__["_cycle_loaded"] = clock.cycle


def driver_clock(d: M.Driver, at: datetime) -> HosClock:
    """The driver's hours-of-service clock at a moment, crediting rest since they went off duty."""
    c = load_clock(d, at)
    if d.status in ("off", "resting") and d.off_since and at > d.off_since:
        c = off_duty(c, _min(at, d.off_since))
    return c


def project_trip(trip: M.Trip, clock: HosClock, now: datetime, mph: float) -> tuple[datetime, HosClock, tuple[float, float]]:
    """Where and when a committed trip will end, and the driver's clock then."""
    t = max(now, trip.planned_start) if trip.status != "in_progress" else now
    pos = None
    for st in trip.stops:
        if st.status == "done":
            continue
        miles = st.miles
        if trip.status == "in_progress" and st.seq == (trip.state or {}).get("leg", 0):
            miles = max(0.0, (trip.state or {}).get("leg_miles", st.miles) - (trip.state or {}).get("progress", 0.0))
        el, clock, _ = drive(clock, miles / mph * 60.0)
        t += timedelta(minutes=el)
        if st.window_open and t < st.window_open:
            clock = off_duty(clock, _min(st.window_open, t))
            t = st.window_open
        clock = on_duty(clock, st.dwell_min)
        t += timedelta(minutes=st.dwell_min)
        pos = (st.lon, st.lat)
    last = trip.stops[-1] if trip.stops else None
    return t, clock, pos or ((last.lon, last.lat) if last else (0.0, 0.0))


# ---------------------------------------------------------------------------
# FTL
# ---------------------------------------------------------------------------
def build_ftl(db: Session, horizon_hours: float | None = None, include_planned: bool = True, speed_policy: str | None = None) -> dict:
    """Trucks and loads for the full-truckload planner, as of now."""
    now = S.now(db)
    horizon = float(horizon_hours or S.setting(db, "ftl_horizon_hours"))
    cp = cost_params(db, speed_policy)
    terms = {t.id: t for t in db.scalars(select(M.Terminal))}
    drivers = {d.id: d for d in db.scalars(select(M.Driver))}
    trailers = {t.id: t for t in db.scalars(select(M.Trailer))}
    open_trips = db.scalars(select(M.Trip).where(M.Trip.status.in_(OPEN_TRIP)).order_by(M.Trip.planned_start)).all()
    fixed: dict[int, list[M.Trip]] = {}
    replan: list[M.Trip] = []
    for tr in open_trips:
        if tr.kind == "ftl" and tr.status == "planned" and not tr.locked and include_planned:
            replan.append(tr)
        elif tr.kind == "reposition" and not tr.locked:
            continue  # an empty move home can be called off: the truck is free from where it is now
        elif tr.tractor_id:
            fixed.setdefault(tr.tractor_id, []).append(tr)
    trucks, meta = [], {}
    for t in db.scalars(select(M.Tractor).where(M.Tractor.role == "otr").order_by(M.Tractor.id)):
        d = drivers.get(t.driver_id or 0)
        if d is None or t.status in ("maintenance", "down"):
            continue
        home = terms[t.home_terminal_id]
        clock = driver_clock(d, now)
        avail, pos = now, (t.lon, t.lat)
        for tr in fixed.get(t.id, []):
            if tr.status != "in_progress":
                clock = driver_clock(d, max(now, tr.planned_start)) if tr is fixed[t.id][0] else clock
            end, clock, pos = project_trip(tr, clock, avail, cp.mph)
            avail = max(avail, end)
        trl = trailers.get(t.trailer_id or 0)
        tid = f"T{t.id}"
        trucks.append(Truck(id=tid, pos=(round(pos[0], 4), round(pos[1], 4)), home=(home.lon, home.lat), available=_min(avail, now),
                            clock=clock, equipment=trl.kind if trl else "dryvan", kind=t.kind, mpg_factor=t.mpg_factor,
                            driver_per_mile=d.pay_rate if d.pay_type == "mile" else None, label=t.unit))
        meta[tid] = {"tractor_id": t.id, "unit": t.unit, "driver_id": d.id, "driver": d.name, "home": home.code,
                     "lon": pos[0], "lat": pos[1], "available": avail.isoformat(), "equipment": trl.kind if trl else "dryvan",
                     "hos_drive_left_h": round(clock.shift_left() / 60.0, 1)}
    replan_orders = {oid for tr in replan for st in tr.stops for oid in st.order_ids}
    q = select(M.Order).where(M.Order.mode == "FTL", M.Order.pickup_open <= now + timedelta(hours=horizon))
    loads, lmeta = [], {}
    for o in db.scalars(q.order_by(M.Order.pickup_open)):
        if not (o.status == "booked" or (o.status == "planned" and o.id in replan_orders)):
            continue
        lid = f"O{o.id}"
        loads.append(Load(id=lid, pickup=(o.origin.lon, o.origin.lat), drop=(o.dest.lon, o.dest.lat),
                          pu_open=_min(o.pickup_open, now), pu_close=_min(o.pickup_close, now), dl_open=_min(o.delivery_open, now),
                          dl_close=_min(o.delivery_close, now), revenue=o.revenue, miles=o.miles, weight=o.weight, equipment=o.equipment,
                          priority=o.customer.priority, pu_dwell=o.origin.dwell_min, dl_dwell=o.dest.dwell_min,
                          must_serve=o.locked or o.status == "planned",  # once planned, a load is a commitment: the truck may change, the promise may not
                          optional=o.source == "spot" and not o.locked and o.status != "planned", label=o.number))
        lmeta[lid] = {"order_id": o.id, "number": o.number, "customer": o.customer.name, "origin": f"{o.origin.city}, {o.origin.state}",
                      "dest": f"{o.dest.city}, {o.dest.state}", "o": [o.origin.lon, o.origin.lat], "d": [o.dest.lon, o.dest.lat],
                      "miles": o.miles, "revenue": o.revenue, "pickup_open": o.pickup_open.isoformat(), "delivery_close": o.delivery_close.isoformat(),
                      "equipment": o.equipment, "priority": o.customer.priority, "spot": o.source == "spot"}
    return {"now": now, "trucks": trucks, "loads": loads, "truck_meta": meta, "load_meta": lmeta, "cost": cp, "replan_trips": replan}


def ftl_settings(db: Session, overrides: dict | None = None) -> Settings:
    o = overrides or {}
    s = Settings(max_chain=int(o.get("max_chain", S.setting(db, "ftl_max_chain"))), time_limit=float(o.get("time_limit", 20.0)))
    if o.get("max_deadhead"):
        s.max_deadhead = float(o["max_deadhead"])
    return s


def run_ftl(db: Session, objective: dict | None = None, overrides: dict | None = None, name: str | None = None,
            actor: str = "dispatcher", with_baseline: bool = True, save: bool = True) -> M.Plan:
    """Solve the FTL plan and keep it as a scenario."""
    policy = (overrides or {}).get("speed_policy")
    if policy is not None and policy not in S.SPEED_POLICY:
        raise ValueError("Speed policy is eco, standard or fast.")
    prob = build_ftl(db, (overrides or {}).get("horizon_hours"), speed_policy=policy)
    spec = ObjectiveSpec.from_dict(objective or S.setting(db, "objective"))
    settings = ftl_settings(db, overrides)
    rule = S.setting(db, "ftl_policy") if actor == "autopilot" else "optimizer"
    if rule == "out_and_back":
        sol = solve_baseline(prob["trucks"], prob["loads"], dist, prob["cost"], settings)
    elif rule == "greedy":
        sol = solve_baseline(prob["trucks"], prob["loads"], dist, prob["cost"], settings, return_home=False, spot="homeward")
    else:
        sol = solve_ftl(prob["trucks"], prob["loads"], dist, spec, prob["cost"], settings)
    base = solve_baseline(prob["trucks"], prob["loads"], dist, prob["cost"], settings)["kpis"] if with_baseline else {}
    sol["truck_meta"], sol["load_meta"] = prob["truck_meta"], prob["load_meta"]
    sol["t0"] = prob["now"].isoformat()
    label = name or f"{spec.primary.replace('_', ' ').title()} plan, {prob['now']:%a %H:%M}"
    plan = M.Plan(name=label, kind="ftl", created=prob["now"], objective=spec.as_dict(),
                  settings={"max_chain": settings.max_chain, "horizon_hours": (overrides or {}).get("horizon_hours") or S.setting(db, "ftl_horizon_hours"),
                            "speed_policy": policy or S.sim(db).settings.get("speed_policy", "standard")},
                  kpis=sol.get("kpis", {}), baseline=base, solution=sol, status="draft", actor=actor)
    if save:
        db.add(plan)
        db.flush()
    return plan


def run_frontier(db: Session, against: str = "emissions", overrides: dict | None = None) -> list[dict]:
    prob = build_ftl(db, (overrides or {}).get("horizon_hours"), speed_policy=(overrides or {}).get("speed_policy"))
    s = ftl_settings(db, overrides)
    s.time_limit = 8.0
    return frontier(prob["trucks"], prob["loads"], dist, against, prob["cost"], s)


def commit_ftl(db: Session, plan: M.Plan, actor: str = "dispatcher") -> dict:
    """Turn a plan into trips. Planned trips it replaces are withdrawn first."""
    now = S.now(db)
    sol = plan.solution or {}
    if not sol.get("routes") and not sol.get("unserved"):
        return {"trips": 0}
    orders = {o.id: o for o in db.scalars(select(M.Order).where(M.Order.mode == "FTL", M.Order.status.in_(("booked", "planned"))))}
    plan_orders = {m["order_id"] for m in sol.get("load_meta", {}).values()}
    # withdraw the planned trips this plan re-decides
    for tr in db.scalars(select(M.Trip).where(M.Trip.kind == "ftl", M.Trip.status == "planned", M.Trip.locked.is_(False))):
        ids = {oid for st in tr.stops for oid in st.order_ids}
        if ids & plan_orders or not ids:
            for oid in ids:
                if oid in orders and orders[oid].status == "planned":
                    orders[oid].status = "booked"
            db.delete(tr)  # it never left the yard; the new plan re-decides it
    db.flush()
    t0 = datetime.fromisoformat(sol["t0"])
    created = 0
    tractors = {t.id: t for t in db.scalars(select(M.Tractor))}
    empties = {tr.tractor_id: tr for tr in db.scalars(select(M.Trip).where(M.Trip.kind == "reposition", M.Trip.status.in_(("dispatched", "in_progress")),
                                                                            M.Trip.locked.is_(False)))}
    for route in sol.get("routes", []):
        tm = sol["truck_meta"][route["truck_id"]]
        tractor = tractors[tm["tractor_id"]]
        if tractor.id in empties and any(orders.get(sol["load_meta"][g["load_id"]]["order_id"]) is not None for g in route["legs"]):
            from .sim.engine import engine  # late import: the engine imports this module
            engine.cancel_trip(db, empties.pop(tractor.id), "called off for a load", actor)
        for leg in route["legs"]:
            lm = sol["load_meta"][leg["load_id"]]
            o = orders.get(lm["order_id"])
            if o is None or o.status != "booked":
                continue
            drive_min = leg["arrive_pu"] - leg["depart"]
            slack = max(0.0, leg["start_pu"] - leg["arrive_pu"] - 20.0)
            start = t0 + timedelta(minutes=leg["depart"] + slack)
            trip = M.Trip(number=S.next_number(db, "trip", "TR"), kind="ftl", driver_id=tm["driver_id"], tractor_id=tractor.id,
                          trailer_id=tractor.trailer_id, status="planned", planned_start=max(start, now),
                          planned_end=t0 + timedelta(minutes=leg["finish"]), planned_loaded_mi=leg["loaded_mi"],
                          planned_empty_mi=leg["deadhead_mi"], revenue=o.revenue, plan_id=plan.id)
            trip.stops = [
                M.Stop(seq=0, kind="pickup", name=o.origin.name, lon=o.origin.lon, lat=o.origin.lat, location_id=o.origin_id, order_ids=[o.id],
                       window_open=o.pickup_open, window_close=o.pickup_close, planned_arrive=t0 + timedelta(minutes=leg["arrive_pu"] + slack),
                       planned_depart=t0 + timedelta(minutes=leg["depart_pu"]), dwell_min=o.origin.dwell_min, miles=leg["deadhead_mi"], loaded=False),
                M.Stop(seq=1, kind="delivery", name=o.dest.name, lon=o.dest.lon, lat=o.dest.lat, location_id=o.dest_id, order_ids=[o.id],
                       window_open=o.delivery_open, window_close=o.delivery_close, planned_arrive=t0 + timedelta(minutes=leg["arrive_dl"]),
                       planned_depart=t0 + timedelta(minutes=leg["finish"]), dwell_min=o.dest.dwell_min, miles=leg["loaded_mi"], loaded=True),
            ]
            db.add(trip)
            o.status = "planned"
            created += 1
    for p in db.scalars(select(M.Plan).where(M.Plan.kind == "ftl", M.Plan.status == "committed")):
        p.status = "superseded"
    plan.status = "committed"
    k = plan.kpis or {}
    S.log(db, "plan_committed", f"Plan \"{plan.name}\" committed: {created} loads on {k.get('trucks_used', 0)} trucks, "
          f"{k.get('empty_pct', 0):.1f}% empty miles, projected profit ${k.get('profit', 0):,.0f}.", "plan", plan.id, actor,
          {"kpis": k, "objective": plan.objective})
    db.flush()
    return {"trips": created}


PARTNERS = ["Blue Ridge Transport", "Keystone Carriers", "Great Lakes Motor Freight", "Palmetto Logistics", "Lone Star Haulers", "Mohawk Valley Express"]


def broker_quote(db: Session, o: M.Order) -> dict:
    """What a partner carrier would charge to haul this load, and when it would deliver.

    The price follows the market: usually a little under what the customer pays, sometimes over it.
    """
    rng = random.Random(S.sim(db).seed * 104729 + o.id)
    now = S.now(db)
    buy = round(o.revenue * rng.uniform(0.85, 1.08) * (1.0 + float(S.setting(db, "broker_markup_pct") or 0.0) / 100.0), 2)
    pickup = max(now + timedelta(hours=3), o.pickup_open)
    drive_h = o.miles / 50.0
    transit_h = drive_h + 10.0 * int(drive_h // 11.0) + 3.0  # ten hours of rest after each eleven of driving, plus dock time
    if rng.random() < 0.18:
        transit_h += rng.uniform(3.0, 10.0)  # partners run late now and then
    deliver = max(pickup + timedelta(hours=transit_h), o.delivery_open)
    return {"carrier": rng.choice(PARTNERS), "buy": buy, "margin": round(o.revenue - buy, 2), "pickup": pickup.isoformat(), "deliver": deliver.isoformat(),
            "late_min": round(max(0.0, _min(deliver, o.delivery_close)), 1)}


def broker_order(db: Session, o: M.Order, actor: str = "dispatcher", quote: dict | None = None) -> dict:
    """Hand a truckload to a partner carrier: we keep the customer and the invoice, they supply the truck."""
    if o.mode != "FTL" or o.status != "booked":
        raise ValueError("Only a booked truckload with no truck on it can be brokered out.")
    q = quote or broker_quote(db, o)
    o.status, o.carrier = "brokered", q["carrier"]
    o.rate = {**(o.rate or {}), "broker": q}
    o.notes = f"Hauled by {q['carrier']} for ${q['buy']:,.0f}."
    S.log(db, "order_brokered", f"{o.number} handed to {q['carrier']} for ${q['buy']:,.0f} against ${o.revenue:,.0f} from the customer "
          f"({'keeps' if q['margin'] >= 0 else 'costs'} ${abs(q['margin']):,.0f}).", "order", o.id, actor, {"quote": q})
    return q


def deliver_brokered(db: Session) -> int:
    """Partner carriers report in: mark their loads picked up and delivered as the clock passes."""
    now = S.now(db)
    c = S.costs(db)
    n = 0
    for o in db.scalars(select(M.Order).where(M.Order.status == "brokered")):
        q = (o.rate or {}).get("broker") or {}
        if not q:
            continue
        pickup, deliver = datetime.fromisoformat(q["pickup"]), datetime.fromisoformat(q["deliver"])
        if o.picked_up_at is None and pickup <= now:
            o.picked_up_at = pickup
            o.pickup_late_min = round(max(0.0, _min(pickup, o.pickup_close)), 1)
        if deliver <= now:
            o.status, o.delivered_at = "delivered", deliver
            o.delivery_late_min = q.get("late_min", 0.0)
            o.late_cause = "partner carrier" if o.delivery_late_min > 1 else ""
            o.cost = q["buy"]
            o.co2_kg = round(o.miles * 1.12 / c["mpg_full"] * c["co2_per_gallon"], 1)  # their truck, our shipment: counted with a typical empty share
            S.log(db, "delivered", f"{o.number} delivered by {o.carrier}" + (f", {o.delivery_late_min / 60:.1f} h late" if o.delivery_late_min > 1 else ", on time") + ".",
                  "order", o.id, "partner", ts=deliver)
            n += 1
    return n


def decline_stale(db: Session, lead_hours: float = 2.0) -> int:
    """Truckloads still without a truck as the pickup window runs out: lapse, broker out, or turn down."""
    now = S.now(db)
    st = S.sim(db).settings
    n = 0
    for o in db.scalars(select(M.Order).where(M.Order.status == "booked", M.Order.mode == "FTL",
                                              M.Order.pickup_close < now + timedelta(hours=lead_hours))):
        if o.source == "spot":
            if o.pickup_close < now:
                o.status, o.notes = "expired", "Load-board offer not taken."
            continue
        if o.locked:
            continue  # a dispatcher is holding it
        q = broker_quote(db, o)
        if st.get("broker_overflow", True) and q["buy"] <= o.revenue * (1.0 + float(st.get("broker_max_loss_pct", 6.0)) / 100.0):
            broker_order(db, o, "autopilot", q)
            n += 1
            continue
        if o.pickup_close >= now - timedelta(hours=3):
            continue  # still inside the window: a truck may yet come free
        o.status = "declined"
        o.notes = "No truck of ours could cover the pickup, and no partner carrier at a workable price."
        S.log(db, "order_declined", f"{o.number} was turned down: no truck in reach and partner carriers priced above the load.", "order", o.id, "autopilot")
        n += 1
    return n


# ---------------------------------------------------------------------------
# Manual dispatch
# ---------------------------------------------------------------------------
def assign_order(db: Session, order: M.Order, tractor: M.Tractor, actor: str = "dispatcher", lock: bool = True) -> M.Trip:
    """Put an FTL order on a truck by hand, after whatever that truck is already committed to."""
    if order.mode != "FTL":
        raise ValueError("Only full-truckload orders are assigned by hand. LTL shipments ride the terminal routes.")
    if order.status not in ("booked", "planned"):
        raise ValueError(f"{order.number} is {order.status} and can no longer be reassigned.")
    drv = db.get(M.Driver, tractor.driver_id or 0)
    if drv is None:
        raise ValueError(f"{tractor.unit} has no driver.")
    if tractor.status in ("maintenance", "down"):
        raise ValueError(f"{tractor.unit} is out of service.")
    trl = db.get(M.Trailer, tractor.trailer_id or 0)
    if order.equipment == "reefer" and (trl is None or trl.kind != "reefer"):
        raise ValueError(f"{order.number} needs a refrigerated trailer and {tractor.unit} pulls a dry van.")
    now = S.now(db)
    cp = cost_params(db)
    for tr in db.scalars(select(M.Trip).where(M.Trip.status == "planned", M.Trip.kind == "ftl")):
        if any(order.id in st.order_ids for st in tr.stops):
            tr.status, tr.note = "cancelled", "reassigned by dispatcher"
    clock = driver_clock(drv, now)
    avail, pos = now, (tractor.lon, tractor.lat)
    later = db.scalars(select(M.Trip).where(M.Trip.tractor_id == tractor.id, M.Trip.status.in_(OPEN_TRIP)).order_by(M.Trip.planned_start)).all()
    for tr in later:
        end, clock, pos = project_trip(tr, clock, avail, cp.mph)
        avail = max(avail, end)
    dh = dist(pos, (order.origin.lon, order.origin.lat))
    el, clock, _ = drive(clock, dh / cp.mph * 60.0)
    arrive = avail + timedelta(minutes=el)
    start_pu = max(arrive, order.pickup_open)
    slack = max(0.0, _min(start_pu, arrive) - 20.0)
    dep_pu = start_pu + timedelta(minutes=order.origin.dwell_min)
    el2, clock, _ = drive(on_duty(clock, order.origin.dwell_min), order.miles / cp.mph * 60.0)
    arr_dl = dep_pu + timedelta(minutes=el2)
    fin = max(arr_dl, order.delivery_open) + timedelta(minutes=order.dest.dwell_min)
    trip = M.Trip(number=S.next_number(db, "trip", "TR"), kind="ftl", driver_id=drv.id, tractor_id=tractor.id, trailer_id=tractor.trailer_id,
                  status="planned", planned_start=avail + timedelta(minutes=slack), planned_end=fin, planned_loaded_mi=order.miles,
                  planned_empty_mi=dh, revenue=order.revenue, locked=lock)
    trip.stops = [
        M.Stop(seq=0, kind="pickup", name=order.origin.name, lon=order.origin.lon, lat=order.origin.lat, location_id=order.origin_id,
               order_ids=[order.id], window_open=order.pickup_open, window_close=order.pickup_close, planned_arrive=arrive + timedelta(minutes=slack),
               planned_depart=dep_pu, dwell_min=order.origin.dwell_min, miles=dh, loaded=False),
        M.Stop(seq=1, kind="delivery", name=order.dest.name, lon=order.dest.lon, lat=order.dest.lat, location_id=order.dest_id,
               order_ids=[order.id], window_open=order.delivery_open, window_close=order.delivery_close, planned_arrive=arr_dl,
               planned_depart=fin, dwell_min=order.dest.dwell_min, miles=order.miles, loaded=True),
    ]
    db.add(trip)
    order.status, order.locked = "planned", lock
    late = max(0.0, _min(arrive, order.pickup_close))
    S.log(db, "manual_assign", f"{order.number} assigned to {tractor.unit} ({drv.name}) by hand: {dh:,.0f} empty miles to the pickup"
          + (f", about {late / 60:.1f} h late" if late > 1 else "") + ".", "order", order.id, actor, {"trip": trip.number, "tractor": tractor.unit})
    db.flush()
    return trip


def unassign_order(db: Session, order: M.Order, actor: str = "dispatcher") -> None:
    if order.status != "planned":
        raise ValueError(f"{order.number} is {order.status}; only planned orders can be taken off a truck.")
    for tr in db.scalars(select(M.Trip).where(M.Trip.status == "planned")):
        if any(order.id in st.order_ids for st in tr.stops) and tr.kind == "ftl":
            tr.status, tr.note = "cancelled", "unassigned by dispatcher"
    order.status, order.locked = "booked", False
    S.log(db, "manual_unassign", f"{order.number} taken off its truck and returned to the unassigned list.", "order", order.id, actor)


# ---------------------------------------------------------------------------
# LTL: pickup-and-delivery routes
# ---------------------------------------------------------------------------
def plan_pnd(db: Session, goal: str | None = None, actor: str = "autopilot", terminal_code: str | None = None, wave: str = "") -> list[M.Plan]:
    """Build today's local routes at every LTL terminal."""
    now = S.now(db)
    goal = goal or S.setting(db, "ltl_goal")
    c = S.costs(db)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    plans = []
    g = graph()
    terms = db.scalars(select(M.Terminal).where(M.Terminal.ltl.is_(True))).all()
    for term in terms:
        if terminal_code and term.code != terminal_code:
            continue
        tractors = [t for t in db.scalars(select(M.Tractor).where(M.Tractor.role == "city", M.Tractor.terminal_id == term.id,
                                                                  M.Tractor.status == "available")) if t.driver_id]
        busy = {tr.tractor_id for tr in db.scalars(select(M.Trip).where(M.Trip.status.in_(OPEN_TRIP), M.Trip.kind == "pnd"))}
        tractors = [t for t in tractors if t.id not in busy]
        deliveries = db.scalars(select(M.Order).where(M.Order.mode == "LTL", M.Order.status == "in_transit", M.Order.stage == "at_dest_terminal",
                                                      M.Order.at_terminal_id == term.id)).all()
        pickups = db.scalars(select(M.Order).where(M.Order.mode == "LTL", M.Order.status == "booked", M.Order.origin_terminal_id == term.id,
                                                   M.Order.pickup_open < day + timedelta(days=1))).all()
        if not deliveries and not pickups:
            continue
        if not tractors:
            if not wave:
                S.log(db, "ltl_no_trucks", f"{term.name} has freight to move and no city truck free. It waits for the next wave.", "terminal", term.id, actor)
            continue
        stops, ref = [], {}
        start_min = max(7 * 60.0, _min(now, day) + 20.0)
        for o in deliveries:
            sid = f"D{o.id}"
            op = max(_min(o.delivery_open, day), 0.0) if o.delivery_open.date() == day.date() else o.dest.open_hour * 60.0
            cl = _min(o.delivery_close, day) if o.delivery_close.date() == day.date() else (o.dest.close_hour * 60.0 if o.delivery_close > day else 12 * 60.0)
            late_already = o.delivery_close < day
            stops.append(PndStop(sid, "delivery", o.weight, o.pallets, op, max(cl, op + 60), min(o.dest.dwell_min, 25.0),
                                 priority=o.customer.priority * (2.0 if late_already or o.service == "expedited" else 1.0)))
            ref[sid] = (o, o.dest)
        for o in pickups:
            sid = f"P{o.id}"
            op = max(_min(o.pickup_open, day), 0.0)
            cl = _min(o.pickup_close, day) if o.pickup_close.date() == day.date() else o.origin.close_hour * 60.0
            if o.pickup_open < day:
                op, cl = o.origin.open_hour * 60.0, o.origin.close_hour * 60.0
            stops.append(PndStop(sid, "pickup", o.weight, o.pallets, op, max(cl, op + 60), min(o.origin.dwell_min, 25.0), priority=o.customer.priority))
            ref[sid] = (o, o.origin)
        pts = [(term.lon, term.lat)] + [(ref[s.id][1].lon, ref[s.id][1].lat) for s in stops]
        D = [[g.miles(a[0], a[1], b[0], b[1]) for b in pts] for a in pts]
        params = PndParams(vehicles=len(tractors), start=start_min, mph=c["city_mph"], goal=goal if goal in ("profit", "emissions", "service") else "profit",
                           co2_per_gallon=c["co2_per_gallon"], time_limit=2.0 if len(stops) > 8 else 1.0)
        sol = solve_pnd(stops, D, params)
        plan = M.Plan(name=f"{term.code} local routes, {now:%a %d %b}" + (f" ({wave})" if wave else ""), kind="pnd", created=now, objective={"goal": goal},
                      kpis=sol.get("kpis", {}), solution={**sol, "terminal": term.code}, status="committed", actor=actor)
        db.add(plan)
        db.flush()
        plans.append(plan)
        idx = {s.id: i + 1 for i, s in enumerate(stops)}
        for r, tractor in zip(sol.get("routes", []), tractors):
            trip = M.Trip(number=S.next_number(db, "trip", "TR"), kind="pnd", driver_id=tractor.driver_id, tractor_id=tractor.id,
                          trailer_id=tractor.trailer_id, terminal_id=term.id, status="planned", planned_start=day + timedelta(minutes=r["start"]),
                          planned_end=day + timedelta(minutes=r["end"]), plan_id=plan.id,
                          weight=sum(x["weight"] for x in r["stops"] if x["kind"] == "delivery"))
            prev, seq, picked, loaded_mi, rev = 0, 0, [], 0.0, 0.0
            onboard = len([x for x in r["stops"] if x["kind"] == "delivery"])
            for x in r["stops"]:
                o, loc = ref[x["stop_id"]]
                i = idx[x["stop_id"]]
                is_del = x["kind"] == "delivery"
                trip.stops.append(M.Stop(seq=seq, kind=x["kind"], name=loc.name, lon=loc.lon, lat=loc.lat, location_id=loc.id, order_ids=[o.id],
                                         window_open=o.delivery_open if is_del and o.delivery_open.date() == day.date() else (o.pickup_open if not is_del and o.pickup_open >= day else day + timedelta(hours=loc.open_hour)),
                                         window_close=o.delivery_close if is_del else (o.pickup_close if o.pickup_close >= day else day + timedelta(hours=loc.close_hour)),
                                         planned_arrive=day + timedelta(minutes=x["arrive"]), planned_depart=day + timedelta(minutes=x["depart"]),
                                         dwell_min=x["depart"] - x["arrive"], miles=D[prev][i], loaded=onboard > 0 or bool(picked)))
                loaded_mi += D[prev][i]
                if is_del:
                    onboard -= 1
                    o.stage = "out_for_delivery"
                else:
                    picked.append(o.id)
                    o.status = "planned"
                rev += o.revenue * 0.5
                prev, seq = i, seq + 1
            trip.stops.append(M.Stop(seq=seq, kind="terminal", name=term.name, lon=term.lon, lat=term.lat, terminal_id=term.id, order_ids=[],
                                     drop_ids=picked, planned_arrive=day + timedelta(minutes=r["end"]), planned_depart=day + timedelta(minutes=r["end"] + 20),
                                     dwell_min=20.0, miles=D[prev][0], loaded=bool(picked)))
            trip.planned_loaded_mi, trip.planned_empty_mi = (loaded_mi + (D[prev][0] if picked else 0.0)), (0.0 if picked else D[prev][0])
            trip.revenue = rev
            db.add(trip)
        k = sol.get("kpis", {})
        S.log(db, "ltl_routes", f"{term.name}: {k.get('routes', 0)} local routes, {k.get('stops', 0)} stops, {k.get('miles', 0):,.0f} miles"
              + (f", {k.get('dropped')} stops left for tomorrow" if k.get("dropped") else "") + ".", "plan", plan.id, actor, {"kpis": k})
    db.flush()
    return plans


# ---------------------------------------------------------------------------
# LTL: linehaul
# ---------------------------------------------------------------------------
def linehaul_problem(db: Session) -> dict:
    terms = {t.id: t for t in db.scalars(select(M.Terminal).where(M.Terminal.ltl.is_(True)))}
    codes = {t.id: t.code for t in terms.values()}
    orders = db.scalars(select(M.Order).where(M.Order.mode == "LTL", M.Order.status.in_(("picked_up", "in_transit")),
                                              M.Order.stage.in_(("at_origin_terminal", "at_hub")))).all()
    groups: dict[tuple[int, int], Group] = {}
    for o in orders:
        if o.at_terminal_id is None or o.dest_terminal_id is None or o.at_terminal_id == o.dest_terminal_id:
            continue
        if o.at_terminal_id not in terms or o.dest_terminal_id not in terms:
            continue
        k = (o.at_terminal_id, o.dest_terminal_id)
        gp = groups.setdefault(k, Group(codes[k[0]], codes[k[1]], 0.0, 0.0, 0, 0.0, 0.0, []))
        gp.weight += o.weight
        gp.pallets += o.pallets
        gp.shipments += 1
        gp.revenue += o.revenue
        gp.priority = max(gp.priority, float(o.customer.priority))
        gp.ids.append(o.id)
    # split groups too big for one trailer so every piece fits
    out = []
    for gp in groups.values():
        n = max(1, int(max(gp.weight / 40000.0, gp.pallets / 25.0)) + 1) if (gp.weight > 40000 or gp.pallets > 25) else 1
        if n == 1:
            out.append(gp)
            continue
        ids = sorted(gp.ids)
        omap = {o.id: o for o in orders}
        chunks = [ids[i::n] for i in range(n)]
        for ch in chunks:
            if ch:
                out.append(Group(gp.origin, gp.dest, sum(omap[i].weight for i in ch), sum(omap[i].pallets for i in ch), len(ch),
                                 sum(omap[i].revenue for i in ch), gp.priority, ch))
    tl = list(terms.values())
    miles = {(a.code, b.code): graph().miles(a.lon, a.lat, b.lon, b.lat) for a in tl for b in tl if a.id != b.id}
    avail: dict[str, list[M.Tractor]] = {t.code: [] for t in tl}
    busy = {tr.tractor_id for tr in db.scalars(select(M.Trip).where(M.Trip.status.in_(OPEN_TRIP)))}
    for t in db.scalars(select(M.Tractor).where(M.Tractor.role == "linehaul", M.Tractor.status == "available").order_by(M.Tractor.id)):
        if t.terminal_id in terms and t.driver_id and t.id not in busy:
            avail[codes[t.terminal_id]].append(t)
    hub = next((t.code for t in tl if t.kind == "hub"), tl[0].code if tl else "BOS")
    return {"groups": out, "miles": miles, "avail": avail, "hub": hub, "terms": {t.code: t for t in tl}}


def plan_linehaul(db: Session, goal: str | None = None, actor: str = "autopilot", commit: bool = True) -> M.Plan | None:
    """Tonight's linehaul: which freight goes direct, which through the hub, and how many trailers run."""
    now = S.now(db)
    goal = goal or S.setting(db, "ltl_goal")
    c = S.costs(db)
    prob = linehaul_problem(db)
    if not prob["groups"]:
        return None
    depart = now.hour + now.minute / 60.0
    params = LinehaulParams(hub=prob["hub"], goal=goal if goal in ("profit", "emissions", "service") else "profit", co2_per_gallon=c["co2_per_gallon"],
                            depart_hour=max(20.0, depart) if depart >= 12 else depart + 24.0, handling_per_cwt=c["terminal_handling_per_cwt"])
    counts = {k: len(v) for k, v in prob["avail"].items()}
    sol = solve_linehaul(prob["groups"], prob["miles"], params, tractors=counts)
    sol["baseline"] = linehaul_all_direct(prob["groups"], prob["miles"], params)
    plan = M.Plan(name=f"Linehaul, night of {now:%a %d %b}", kind="linehaul", created=now, objective={"goal": goal}, kpis=sol.get("kpis", {}),
                  baseline=sol["baseline"], solution=sol, status="committed" if commit else "draft", actor=actor)
    db.add(plan)
    db.flush()
    if not commit or not sol.get("lanes"):
        return plan
    terms = prob["terms"]
    base = now.replace(hour=0, minute=0, second=0, microsecond=0)
    dep0 = max(now + timedelta(minutes=20), base + timedelta(hours=20)) if now.hour >= 12 else now + timedelta(minutes=20)
    groups = prob["groups"]
    by_first: dict[tuple[str, str], list[int]] = {}
    for a in sol["assignments"]:
        if a["path"] == "hold":
            continue
        gp = groups[a["group"]]
        legs = [(gp.origin, gp.dest)] if a["path"] == "direct" else [(gp.origin, params.hub), (params.hub, gp.dest)]
        for l in legs:
            by_first.setdefault(l, []).extend(gp.ids)
    feeders: dict[str, list[M.Trip]] = {}
    made: list[tuple[M.Trip, str, str]] = []
    # inbound-to-hub and direct lanes first, then the hub's outbound lanes that wait for them
    order = sorted(sol["lanes"], key=lambda l: (l["origin"] == params.hub, l["origin"], l["dest"]))
    transfer_lanes = {(params.hub, groups[a["group"]].dest) for a in sol["assignments"] if a["path"] == "hub"}
    for lane in order:
        a, b = lane["origin"], lane["dest"]
        ids = sorted(by_first.get((a, b), []))
        n = lane["trailers"]
        per = [ids[i::n] for i in range(n)]
        for k in range(n):
            if not prob["avail"][a]:
                S.log(db, "linehaul_short", f"No linehaul tractor left at {a} for the {a}-{b} run. Its freight waits a night.", "plan", plan.id, actor)
                continue
            tractor = prob["avail"][a].pop(0)
            mi = prob["miles"][(a, b)]
            start = dep0
            wait_for = []
            if (a, b) in transfer_lanes and a == params.hub:
                mine = set(per[k])  # wait only for the feeders that carry this trailer's freight
                ins = [t for t in feeders.get(params.hub, []) if mine & set((t.state or {}).get("load_ids", []))]
                if ins:
                    start = max(dep0, max(t.planned_end for t in ins) + timedelta(minutes=45))
                    wait_for = [t.id for t in ins]
            end = start + timedelta(minutes=mi / params.mph * 60.0)
            trip = M.Trip(number=S.next_number(db, "trip", "TR"), kind="linehaul", driver_id=tractor.driver_id, tractor_id=tractor.id,
                          trailer_id=tractor.trailer_id, terminal_id=terms[a].id, status="planned", planned_start=start,
                          planned_end=end + timedelta(minutes=30), planned_loaded_mi=mi, plan_id=plan.id,
                          state={"wait_for": wait_for, "origin_terminal": terms[a].id, "load_ids": per[k]})
            trip.stops = [M.Stop(seq=0, kind="terminal", name=terms[b].name, lon=terms[b].lon, lat=terms[b].lat, terminal_id=terms[b].id,
                                 order_ids=per[k], drop_ids=per[k], planned_arrive=end, planned_depart=end + timedelta(minutes=30),
                                 dwell_min=30.0, miles=mi, loaded=True)]
            db.add(trip)
            db.flush()
            made.append((trip, a, b))
            if b == params.hub:
                feeders.setdefault(params.hub, []).append(trip)
    k = sol["kpis"]
    b0 = sol["baseline"]
    S.log(db, "linehaul_plan", f"Linehaul planned: {k.get('trailers', 0)} trailers, {k.get('via_hub', 0)} shipments through the hub and "
          f"{k.get('direct', 0)} direct, {k.get('avg_fill_pct', 0):.0f}% average fill. Running every lane direct would take {b0['trailers']} trailers.",
          "plan", plan.id, actor, {"kpis": k, "baseline": b0})
    db.flush()
    return plan
