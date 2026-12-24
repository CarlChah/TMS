"""The live operations engine.

A simulation clock runs the carrier's day. On every step the engine:

1. releases newly booked orders and polls the signal provider,
2. runs the scheduled planners (local routes at dawn, linehaul in the evening,
   the rolling FTL plan every few hours) when autopilot is on,
3. starts trips that are due and moves every truck along its highway route,
   stopping for docks, rest breaks and breakdowns,
4. re-estimates arrival times, flags loads at risk and proposes fixes.

The database is the single source of truth. The engine only caches route
geometry, which it can always rebuild.
"""
from __future__ import annotations

import random
import threading
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from tms_optimizer.hos import HosClock, drive, off_duty, on_duty, required_stop
from tms_optimizer.ltl import pnd_drive_minutes

from .. import billing, eta, planning, tenant
from .. import models as M
from .. import services as S
from ..geo import graph, haversine, point_at
from . import weather
from .signals import SimulatedProvider

STEP_MIN = 5.0
LOCK = threading.RLock()
RISK_RANK = {"ok": 0, "amber": 1, "red": 2}


REST_MARGIN = 0.05  # driving within this share of a legal limit may or may not need the rest
REST_JUMP = 120.0  # minutes: a forecast that moves this much when driving changes a little has a rest stop in the balance
HOLD_MAX_MIN = 240.0  # how long a truck waits on a dock for its driver to confirm the stop by phone


def _min(a: datetime, b: datetime) -> float:
    return (a - b).total_seconds() / 60.0


TURN_MILES = 250.0  # a linehaul run this short is an out-and-back inside one shift

class Engine:
    def __init__(self) -> None:
        self.routes: dict[tuple[int, int, int], dict] = {}
        self.provider = None
        self.signals: list[M.Signal] = []
        self.snapshot_extra: dict = {}
        self.model: eta.Model | None = None  # what has been learned about arrival times; rebuilt from the database
        self.model_mark = None
        self.checked: set[tuple[int, int]] | None = None  # (stop, how far ahead) forecasts already kept for marking
        self.learning = True

    # ------------------------------------------------------------------ public
    def advance(self, db: Session, minutes: float) -> None:
        """Move simulation time forward."""
        with LOCK:
            st = S.sim(db)
            if self.provider is None or getattr(self.provider, "seed", None) != st.seed:
                self.provider = SimulatedProvider(st.seed)
            left = float(minutes)
            while left > 1e-9:
                dt = min(left, STEP_MIN)
                self._step(db, st, dt)
                left -= dt
            db.flush()

    def reset_cache(self) -> None:
        self.routes.clear()
        self.model, self.model_mark, self.checked = None, None, None

    # ------------------------------------------------------------------ one step
    def _step(self, db: Session, st: M.SimState, dt: float) -> None:
        t0 = st.now
        t1 = t0 + timedelta(minutes=dt)
        c = S.costs(db)
        auto = bool(st.settings.get("autopilot", True))
        self.learning = bool(st.settings.get("learned_eta", True))
        # hold strong references so the session's identity map serves db.get without a query
        self._keep = (db.scalars(select(M.Tractor)).all(), db.scalars(select(M.Driver)).all(),
                      db.scalars(select(M.Trip).where(M.Trip.status == "in_progress")).all())
        self._release_orders(db, t1)
        self._signals(db, st, t0, t1)
        self._schedule(db, st, t0, t1, auto)
        st.now = t0  # planners may have read the clock; keep it honest during movement
        self._start_trips(db, t1, auto, c)
        trips = db.scalars(select(M.Trip).where(M.Trip.status == "in_progress")).all()
        for trip in trips:
            self._advance_trip(db, trip, t0, dt, c)
        st.now = t1
        mark = int(t1.timestamp() // 900)
        if st.counters.get("eta_mark") != mark:
            st.counters["eta_mark"] = mark
            S.touch(st, "counters")
            self._eta_and_risk(db, t1, c, auto, st)
            self._housekeeping(db, t1, auto, c)

    # ------------------------------------------------------------------ orders
    def _release_orders(self, db: Session, t1: datetime) -> None:
        for o in db.scalars(select(M.Order).where(M.Order.status == "forecast", M.Order.created_at <= t1)):
            o.status = "booked"
            if o.source == "spot":
                S.log(db, "spot_offer", f"Load board: {o.origin.city}, {o.origin.state} to {o.dest.city}, {o.dest.state} for ${o.revenue:,.0f}, "
                      f"pickup {o.pickup_open:%a %H:%M} ({o.number}).", "order", o.id, "load board", ts=t1)
                continue
            S.log(db, "order_booked", f"New {o.mode} order {o.number} from {o.customer.name}: {o.origin.city}, {o.origin.state} to "
                  f"{o.dest.city}, {o.dest.state}, pickup {o.pickup_open:%a %H:%M}.", "order", o.id, "customer", ts=t1)

    # ------------------------------------------------------------------ signals
    def _signals(self, db: Session, st: M.SimState, t0: datetime, t1: datetime) -> None:
        new = self.provider.poll(db, t0, t1)
        db.flush()
        for s in new:
            if s.kind != "traffic":
                S.log(db, "signal", f"{s.label}" + (f" until {s.end:%a %H:%M}" if s.kind != "dock_delay" else "") + ".", "signal", s.id, "signal", ts=t1,
                      data={"kind": s.kind})
        self._real_weather(db, t0, t1)
        active = db.scalars(select(M.Signal).where(M.Signal.active.is_(True), M.Signal.start <= t1)).all()
        live = []
        for s in active:
            if s.end <= t1:
                s.active = False
                if s.kind in ("closure", "weather", "accident") and s.source != weather.SOURCE:
                    S.log(db, "signal_cleared", f"Cleared: {s.label}.", "signal", s.id, "signal", ts=t1)
            else:
                live.append(s)
        self.signals = live
        closed = set()
        for s in live:
            if s.kind == "closure":
                closed.update(s.edges or [])
        g = graph()
        if closed != g.closed:
            g.set_closed(closed)
            self._reroute(db, t1)
        for s in live:
            if s.kind == "breakdown" and not (s.data or {}).get("applied"):
                self._apply_breakdown(db, s, t1)

    def _real_weather(self, db: Session, t0: datetime, t1: datetime) -> None:
        """Real alerts from the National Weather Service, alongside whatever the simulator invents."""
        new = weather.provider.poll(db, t0, t1)
        if not new:
            return
        db.flush()
        if len(new) > 3:  # a whole day's weather arriving at once is one line in the feed, not ninety
            kinds: dict[str, int] = {}
            for s in new:
                ev = (s.data or {}).get("event") or "alert"
                kinds[ev] = kinds.get(ev, 0) + 1
            top = sorted(kinds.items(), key=lambda kv: -kv[1])
            said = ", ".join(f"{n} x {ev}" for ev, n in top[:4]) + (f" and {len(top) - 4} other kinds" if len(top) > 4 else "")
            S.log(db, "signal", f"Real weather: {len(new)} alerts from the National Weather Service now apply to this run ({said}).", actor="National Weather Service",
                  ts=t1, data={"kind": "weather", "source": weather.SOURCE, "count": len(new)})
            return
        for s in new:
            when = f"from {s.start:%a %H:%M} " if s.start > t1 else ""
            S.log(db, "signal", f"Real weather alert: {s.label}. On this run's clock it applies {when}until {s.end:%a %H:%M}.", "signal", s.id,
                  "National Weather Service", ts=t1, data={"kind": s.kind, "source": s.source})

    def idle(self, db: Session) -> None:
        """While the clock is paused, still pick up real alerts so the map is current when it runs."""
        with LOCK:
            st = S.sim(db)
            self._real_weather(db, st.now, st.now)

    def _reroute(self, db: Session, t1: datetime) -> None:
        self.routes.clear()
        g = graph()
        for trip in db.scalars(select(M.Trip).where(M.Trip.status == "in_progress")):
            stt = dict(trip.state or {})
            if stt.get("phase") not in ("driving", "break", "rest", "restart", "breakdown") or stt.get("leg", 0) >= len(trip.stops):
                continue
            tr = db.get(M.Tractor, trip.tractor_id)
            stop = trip.stops[stt["leg"]]
            old_left = stt.get("leg_miles", 0.0) - stt.get("progress", 0.0)
            new_left = g.miles(tr.lon, tr.lat, stop.lon, stop.lat)
            stt.update({"from": [tr.lon, tr.lat], "progress": 0.0, "leg_miles": new_left, "ver": stt.get("ver", 0) + 1})
            trip.state = stt
            if abs(new_left - old_left) > 8:
                S.log(db, "reroute", f"{trip.number} rerouted: {new_left - old_left:+,.0f} miles to {stop.name}.", "trip", trip.id, "system", ts=t1)

    def _apply_breakdown(self, db: Session, s: M.Signal, t1: datetime) -> None:
        d = dict(s.data or {})
        trip = db.get(M.Trip, d.get("trip_id") or 0)
        d["applied"] = True
        s.data = d
        if trip is None or trip.status != "in_progress":
            s.active = False
            return
        stt = dict(trip.state or {})
        if stt.get("phase") == "breakdown":
            return
        stt.update({"resume": stt.get("phase", "driving") if stt.get("phase") in ("driving",) else stt.get("phase"),
                    "resume_remaining": stt.get("remaining", 0.0), "phase": "breakdown", "remaining": float(d.get("repair_min", 180)),
                    "signal_id": s.id})
        trip.state = stt
        tr = db.get(M.Tractor, trip.tractor_id)
        tr.status = "down"
        options = [{"action": "wait_repair", "label": f"Wait for roadside repair, about {d.get('repair_min', 180) / 60:.1f} h", "cost": 450.0,
                    "detail": "A mobile mechanic fixes the truck where it stands."}]
        rescue = self._rescue_option(db, trip, tr, t1)
        if rescue:
            options.insert(0, rescue)
        a = M.Alert(ts=t1, kind="breakdown", severity="red", trip_id=trip.id, message=f"{s.label} on trip {trip.number}.", options=options)
        db.add(a)
        S.log(db, "breakdown", f"{s.label} on trip {trip.number}.", "trip", trip.id, "signal", ts=t1)

    def _rescue_option(self, db: Session, trip: M.Trip, broken: M.Tractor, t1: datetime) -> dict | None:
        c = S.costs(db)
        best = None
        busy = {x.tractor_id for x in db.scalars(select(M.Trip).where(M.Trip.status.in_(("in_progress", "dispatched"))))}
        for t in db.scalars(select(M.Tractor).where(M.Tractor.status == "available", M.Tractor.kind == broken.kind)):
            if t.id in busy or not t.driver_id or t.id == broken.id:
                continue
            crow = haversine(t.lon, t.lat, broken.lon, broken.lat)
            if crow > 320:
                continue
            mi = graph().miles(t.lon, t.lat, broken.lon, broken.lat)
            if best is None or mi < best[0]:
                best = (mi, t)
        if not best:
            return None
        mi, t = best
        minutes = mi / c["mph"] * 60.0 + 40.0
        return {"action": "rescue", "tractor_id": t.id, "label": f"Send {t.unit} to take over the load: {mi:,.0f} mi, there in {minutes / 60:.1f} h",
                "cost": round(mi * (c["driver_per_mile"] + c["equipment_per_mile"] + c["fuel_price"] / c["mpg_empty"]), 2), "minutes": round(minutes),
                "miles": round(mi, 1), "detail": "The rescue tractor hooks the trailer and finishes the trip. The broken tractor waits for repair."}

    # ------------------------------------------------------------------ schedule
    def _schedule(self, db: Session, st: M.SimState, t0: datetime, t1: datetime, auto: bool) -> None:
        if not auto:
            return
        st.now = t1

        def crossed(hour: float) -> bool:
            mark = t1.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=hour)
            return t0 < mark <= t1

        cnt = st.counters
        first = not cnt.get("booted")
        if first:
            cnt["booted"] = True
            S.touch(st, "counters")
        weekday = t1.weekday() < 5  # LTL terminals work Monday to Friday; drivers get their weekend reset
        if weekday and (crossed(6.0) or (first and 6.0 <= t1.hour + t1.minute / 60 < 11)):
            planning.plan_pnd(db)
        if crossed(11.5) and weekday:
            planning.plan_pnd(db, wave="midday")  # trucks back early take what the morning left
        if crossed(19.5) and weekday:
            planning.plan_linehaul(db)
            db.flush()
            busy = {tr.tractor_id for tr in db.scalars(select(M.Trip).where(M.Trip.status.in_(planning.OPEN_TRIP)))}
            for t in db.scalars(select(M.Tractor).where(M.Tractor.role == "linehaul", M.Tractor.status == "available")):
                if t.id not in busy and t.driver_id and t.home_terminal_id and t.terminal_id != t.home_terminal_id:
                    self.send_home(db, t, "autopilot", "no freight for the run back tonight")
        every = float(st.settings.get("replan_hours", 4))
        slot = int((t1 - st.start).total_seconds() // (every * 3600))
        if first or cnt.get("ftl_slot") != slot or cnt.get("ftl_dirty"):
            cnt["ftl_slot"] = slot
            cnt["ftl_dirty"] = False
            S.touch(st, "counters")
            self.replan_ftl(db, "autopilot")

    def replan_ftl(self, db: Session, actor: str = "autopilot") -> M.Plan | None:
        planning.decline_stale(db)
        plan = planning.run_ftl(db, actor=actor, with_baseline=False, overrides={"time_limit": 10.0},
                                name=f"Rolling plan, {S.now(db):%a %H:%M}")
        if plan.solution.get("status") in ("optimal", "feasible"):
            planning.commit_ftl(db, plan, actor)
        # keep the scenario list short: drop old automatic plans
        old = db.scalars(select(M.Plan).where(M.Plan.kind == "ftl", M.Plan.actor == "autopilot", M.Plan.status != "committed").order_by(M.Plan.id.desc())).all()
        for p in old[6:]:
            db.delete(p)
        return plan

    # ------------------------------------------------------------------ starting trips
    def _start_trips(self, db: Session, t1: datetime, auto: bool, c: dict) -> None:
        due = db.scalars(select(M.Trip).where(M.Trip.status.in_(("planned", "dispatched")), M.Trip.planned_start <= t1).order_by(M.Trip.planned_start)).all()
        if not due:
            return
        busy = {t.tractor_id for t in db.scalars(select(M.Trip).where(M.Trip.status == "in_progress"))}
        for trip in due:
            if trip.tractor_id in busy or trip.tractor_id is None:
                continue
            if trip.status == "planned" and not auto:
                continue  # waits for a dispatcher to send it
            earlier = db.scalars(select(M.Trip).where(M.Trip.tractor_id == trip.tractor_id, M.Trip.status.in_(("planned", "dispatched")),
                                                      M.Trip.planned_start < trip.planned_start)).first()
            if earlier is not None and (auto or earlier.status == "dispatched"):
                continue
            tractor = db.get(M.Tractor, trip.tractor_id)
            driver = db.get(M.Driver, trip.driver_id or 0)
            if tractor is None or driver is None or tractor.status in ("down", "maintenance"):
                continue
            wait_for = (trip.state or {}).get("wait_for") or []
            if wait_for and _min(t1, trip.planned_start) < 300:
                pending = db.scalars(select(M.Trip).where(M.Trip.id.in_(wait_for), M.Trip.status.in_(("planned", "dispatched", "in_progress")))).first()
                if pending is not None:
                    continue
            self._start(db, trip, tractor, driver, t1)
            busy.add(trip.tractor_id)

    def _start(self, db: Session, trip: M.Trip, tractor: M.Tractor, driver: M.Driver, t1: datetime) -> None:
        clock = planning.driver_clock(driver, t1)
        need = required_stop(clock)
        driver.__dict__.pop("_cycle_loaded", None)
        planning.save_clock(driver, clock, t1)
        home = db.get(M.Terminal, driver.home_terminal_id)
        if driver.left_home is None and home is not None and haversine(tractor.lon, tractor.lat, home.lon, home.lat) < 60:
            driver.left_home = t1
        orders = self._orders(db, [oid for s in trip.stops for oid in s.order_ids])
        if trip.kind == "linehaul":
            origin = (trip.state or {}).get("origin_terminal")
            stop = trip.stops[0]
            on = [o for o in orders if o.at_terminal_id == origin and o.status in ("picked_up", "in_transit") and o.stage in ("at_origin_terminal", "at_hub")]
            stop.order_ids = [o.id for o in on]
            stop.drop_ids = [o.id for o in on]
            for o in on:
                o.stage, o.status, o.at_terminal_id = "linehaul", "in_transit", None
            trip.weight = sum(o.weight for o in on)
            trip.revenue = sum(o.revenue for o in on) * 0.4
            stop.loaded = bool(on)
        elif trip.kind == "ftl":
            for o in orders:
                o.status = "dispatched"
        first = trip.stops[0]
        miles = graph().miles(tractor.lon, tractor.lat, first.lon, first.lat)
        trip.status, trip.actual_start = "in_progress", t1
        trip.state = {**(trip.state or {}), "phase": "driving", "leg": 0, "progress": 0.0, "leg_miles": miles, "from": [tractor.lon, tractor.lat],
                      "ver": 0, "delay": {}}
        if need:
            trip.state = {**trip.state, "phase": need[0], "remaining": need[1], "length": need[1]}
        tractor.status, tractor.terminal_id = "on_trip", None
        driver.status = "driving"
        S.log(db, "trip_started", f"{trip.number} dispatched: {driver.name} in {tractor.unit}, heading to {first.name} ({miles:,.0f} mi).",
              "trip", trip.id, "system", ts=t1)

    def _orders(self, db: Session, ids: list[int]) -> list[M.Order]:
        return [o for o in (db.get(M.Order, i) for i in ids) if o is not None]

    # ------------------------------------------------------------------ movement
    def _route(self, trip: M.Trip, stt: dict, stop: M.Stop) -> dict:
        key = (trip.id, stt["leg"], stt.get("ver", 0))
        r = self.routes.get(key)
        if r is None:
            f = stt["from"]
            r = graph().route(f[0], f[1], stop.lon, stop.lat)
            if len(self.routes) > 600:
                self.routes.clear()
            self.routes[key] = r
        return r

    def speed(self, trip: M.Trip, eid: int, lon: float, lat: float, c: dict) -> tuple[float, float, str]:
        """Current speed (mph), the slowdown factor and its cause."""
        if trip.kind == "pnd":
            base = c["city_mph"] if eid < 0 else 50.0  # streets near the stop, highway in between
        elif eid < 0:
            base = 42.0
        else:
            base = 57.0 if graph().edges[eid]["i"] else 51.0
        f, cause = 1.0, ""
        for s in self.signals:
            if s.kind in ("traffic", "weather"):
                if s.source == weather.SOURCE:
                    inside = weather.covers(s, lon, lat)  # a real alert has a real outline, not a circle
                else:
                    inside = s.lon is not None and haversine(lon, lat, s.lon, s.lat) <= s.radius_mi
                if inside:
                    k = s.factor if trip.kind != "pnd" else (1 + s.factor) / 2
                    if k < f:
                        f, cause = k, s.kind
            elif s.kind == "accident":
                if eid in (s.edges or []) and s.factor < f:
                    f, cause = s.factor, "traffic"
        return base * f, f, cause

    def _advance_trip(self, db: Session, trip: M.Trip, t0: datetime, dt: float, c: dict) -> None:
        tractor = db.get(M.Tractor, trip.tractor_id)
        driver = db.get(M.Driver, trip.driver_id)
        stt = dict(trip.state or {})
        clock = planning.load_clock(driver, t0)
        driver.__dict__["_cycle_loaded"] = clock.cycle  # what save_clock measures this step's work against
        t = t0
        left = dt
        guard = 0
        while left > 1e-6 and trip.status == "in_progress":
            guard += 1
            if guard > 200:
                break
            ph = stt.get("phase", "driving")
            stop = trip.stops[stt["leg"]]
            if ph == "driving":
                need = required_stop(clock)
                if need:
                    stt.update({"phase": need[0], "remaining": need[1], "length": need[1]})
                    driver.status = "resting"
                    if need[0] != "break":
                        S.log(db, "hos_rest", f"{driver.name} ({trip.number}) starts a {need[1] / 60:.0f}-hour rest: out of legal driving hours.",
                              "trip", trip.id, "driver", ts=t)
                    continue
                route = self._route(trip, stt, stop)
                stt["leg_miles"] = route["miles"]
                if self.learning and (stt.get("obs") or {}).get("leg") != stt["leg"] and stt["progress"] < 0.5 and not stt.get("ver"):
                    self._leg_begins(trip, stt, stop, t, c)  # a leg already under way, or one rerouted part-way, is not a clean record
                lon, lat, eid, heading = point_at(route, stt["progress"])
                mph, f, cause = self.speed(trip, eid, lon, lat, c)
                can = min(left, clock.drive_left(), 5.0)
                remaining = route["miles"] - stt["progress"]
                if mph * can / 60.0 >= remaining - 1e-6:
                    used = max(0.0, remaining / mph * 60.0)
                    arrived = True
                else:
                    used, arrived = can, False
                miles = min(remaining, mph * used / 60.0)
                stt["progress"] += miles
                clock = HosClock(clock.drive + used, clock.window + used, clock.since_break + used, clock.cycle + used)
                weight = trip.weight if stop.loaded else 0.0
                mpg = (c["mpg_empty"] - (c["mpg_empty"] - c["mpg_full"]) * min(1.0, weight / 44000.0)) * tractor.mpg_factor * (0.72 + 0.28 * f)
                gal = miles / max(2.0, mpg)
                trip.gallons += gal
                tractor.gallons += gal
                trip.drive_min += used
                trip.duty_min += used
                tractor.busy_minutes += used
                tractor.odometer += miles
                driver.miles += miles
                if stop.loaded:
                    trip.loaded_mi += miles
                    tractor.loaded_miles += miles
                else:
                    trip.empty_mi += miles
                    tractor.empty_miles += miles
                if f < 0.999 and cause:
                    delay = stt.setdefault("delay", {})
                    delay[cause] = delay.get(cause, 0.0) + used * (1 - f)
                lon, lat, _, heading = point_at(route, stt["progress"])
                tractor.lon, tractor.lat, tractor.heading = lon, lat, heading
                driver.status = "driving"
                left -= used
                t += timedelta(minutes=used)
                if arrived:
                    self._arrive(db, trip, stop, stt, tractor, driver, t, c)
                elif used <= 1e-9:
                    left = 0.0
            elif ph in ("break", "rest", "restart"):
                use = min(left, stt.get("remaining", 0.0))
                stt["remaining"] = stt.get("remaining", 0.0) - use
                left -= use
                t += timedelta(minutes=use)
                driver.status = "resting"
                if ph != "break":
                    d = stt.setdefault("delay", {})
                    d["hos"] = d.get("hos", 0.0) + use * 0.0
                if stt["remaining"] <= 1e-6:
                    clock = off_duty(clock, stt.get("length", 30.0))
                    stt["phase"] = "driving"
                    driver.status = "driving"
            elif ph == "waiting":
                until = stop.window_open or t
                use = min(left, max(0.0, _min(until, t)))
                stt["waited"] = stt.get("waited", 0.0) + use
                left -= use
                t += timedelta(minutes=use)
                driver.status = "waiting"
                if t >= until:
                    clock = off_duty(clock, stt.get("waited", 0.0))
                    stt["waited"] = 0.0
                    self._begin_dwell(db, trip, stop, stt, t)
            elif ph == "dwell":
                use = min(left, stt.get("remaining", 0.0))
                stt["remaining"] -= use
                left -= use
                t += timedelta(minutes=use)
                trip.duty_min += use
                tractor.busy_minutes += use
                driver.status = "on_duty"
                if stt["remaining"] <= 1e-6:
                    if self._awaiting_driver(driver, stop):
                        # the driver confirms stops on their phone: the truck stays on the dock until they do
                        held = stt.get("held", 0.0)
                        if held < HOLD_MAX_MIN:
                            use = min(left, HOLD_MAX_MIN - held)
                            stt["held"] = held + use
                            left -= use
                            t += timedelta(minutes=use)
                            trip.duty_min += use
                            tractor.busy_minutes += use
                            if stt["held"] < HOLD_MAX_MIN:
                                continue
                        driver.hands_on = False
                        S.log(db, "driver_timeout", f"{driver.name} did not confirm {stop.name} within {HOLD_MAX_MIN / 60:.0f} hours, so the stop was closed "
                              "automatically and confirming by phone was switched off.", "trip", trip.id, "system", ts=t)
                    clock = on_duty(clock, stt.get("length", stop.dwell_min) + stt.pop("held", 0.0))
                    self._depart(db, trip, stop, stt, tractor, driver, t, c, clock)
            elif ph == "breakdown":
                use = min(left, stt.get("remaining", 0.0))
                stt["remaining"] -= use
                left -= use
                t += timedelta(minutes=use)
                d = stt.setdefault("delay", {})
                d["breakdown"] = d.get("breakdown", 0.0) + use
                clock = HosClock(clock.drive, clock.window + use, clock.since_break if use < 30 else 0.0, clock.cycle + use)
                trip.duty_min += use
                driver.status = "on_duty"
                if stt["remaining"] <= 1e-6:
                    tractor, driver, clock = self._end_breakdown(db, trip, stt, tractor, driver, clock, t)
            else:
                stt["phase"] = "driving"
            trip.state = dict(stt)
        if trip.status == "in_progress":
            trip.state = dict(stt)
            planning.save_clock(driver, clock, t)

    def _arrive(self, db, trip, stop, stt, tractor, driver, t, c) -> None:
        stop.actual_arrive = t
        stop.status = "arrived"
        stop.eta = t
        stop.eta_lo = stop.eta_hi = None
        obs = stt.get("obs")
        if obs and obs.get("leg") == stt.get("leg"):
            obs["drive"] = round(trip.drive_min - obs["drive0"], 2)
            obs["miles"] = round(stt.get("leg_miles", stop.miles), 1)
        if self.learning:
            for ck in db.scalars(select(M.EtaCheck).where(M.EtaCheck.stop_id == stop.id, M.EtaCheck.actual.is_(None))):
                ck.actual = t
        tractor.lon, tractor.lat = stop.lon, stop.lat
        if stop.window_close is not None:
            stop.late_min = round(max(0.0, _min(t, stop.window_close)), 1)
        if stop.window_open is not None and t < stop.window_open and stop.kind in ("pickup", "delivery"):
            # early: FTL docks hold to the appointment, local stops usually take the truck when it shows up
            if trip.kind == "ftl" or _min(stop.window_open, t) > 45:
                stt.update({"phase": "waiting", "waited": 0.0})
                return
        self._begin_dwell(db, trip, stop, stt, t)

    @staticmethod
    def _awaiting_driver(driver: M.Driver, stop: M.Stop) -> bool:
        return bool(driver.hands_on) and stop.kind in ("pickup", "delivery") and not (stop.pod or {}).get("confirmed")

    def _begin_dwell(self, db, trip, stop, stt, t) -> None:
        # keyed by what the stop is, not by its row id, so the same visit draws the same dock time whatever else was planned
        rng = random.Random(f"{S.sim(db).seed}-{stop.kind}-{stop.location_id or stop.terminal_id}-{sorted(stop.order_ids or [])}")
        base = max(3.0, stop.dwell_min)
        actual = base * min(2.4, max(0.55, rng.lognormvariate(0.0, 0.28)))
        extra = 0.0
        if stop.location_id:
            for s in self.signals:
                if s.kind == "dock_delay" and (s.data or {}).get("location_id") == stop.location_id:
                    extra = max(extra, float((s.data or {}).get("extra_min", 90)))
        if extra:
            d = stt.setdefault("delay", {})
            d["dock"] = d.get("dock", 0.0) + extra
            S.log(db, "dock_delay", f"{trip.number} is held at {stop.name}: the dock is running about {extra / 60:.1f} h behind.", "trip", trip.id, "signal", ts=t)
        elif actual > base * 1.5:
            d = stt.setdefault("delay", {})
            d["dock"] = d.get("dock", 0.0) + actual - base
        total = actual + extra
        stt.update({"phase": "dwell", "remaining": total, "length": total, "dwell_start": t.isoformat(), "dock_extra": extra})

    def _depart(self, db, trip, stop, stt, tractor, driver, t, c, clock) -> None:
        stop.actual_depart = t
        stop.status = "done"
        self._leg_ends(db, trip, stop, stt, t)
        free = S.rates(db)["detention"]["free_min"]
        on_site = _min(t, max(stop.actual_arrive, stop.window_open) if stop.window_open and stop.kind != "terminal" else stop.actual_arrive)
        if stop.kind in ("pickup", "delivery") and trip.kind == "ftl":
            stop.detention_min = round(max(0.0, on_site - free), 1)
        orders = self._orders(db, stop.order_ids)
        delay = stt.get("delay", {})
        cause = max(delay, key=delay.get) if delay and max(delay.values()) > 10 else ""
        if stop.kind == "pickup":
            for o in orders:
                o.picked_up_at = stop.actual_arrive
                o.pickup_late_min = stop.late_min
                o.detention_min += stop.detention_min
                trip.weight += o.weight
                if o.mode == "FTL":
                    o.status = "in_transit"
                else:
                    o.status, o.stage = "picked_up", "on_pickup_route"
                S.log(db, "picked_up", f"{o.number} picked up at {stop.name}" + (f", {stop.late_min:.0f} min late" if stop.late_min > 1 else "") + ".",
                      "order", o.id, "driver", ts=t, data={"trip": trip.number})
        elif stop.kind == "delivery":
            rng = random.Random(stop.id * 31 + 5)
            signer = rng.choice(["J. Alvarez", "R. Singh", "M. Carter", "T. Nowak", "L. Brooks", "D. Romano", "S. Park", "A. Greene", "P. Mbeki", "C. Doyle"])
            if (stop.pod or {}).get("by") == "driver":  # captured on the driver's phone while on the dock
                signer = stop.pod.get("signed_by") or signer
                stop.pod = {**stop.pod, "signed_by": signer, "time": stop.actual_arrive.isoformat()}
            else:
                stop.pod = {"signed_by": signer, "time": stop.actual_arrive.isoformat(), "pieces": sum(int(o.pallets) for o in orders), "exceptions": "none"}
            for o in orders:
                o.status, o.stage = "delivered", ""
                o.delivered_at = stop.actual_arrive
                o.delivery_late_min = round(max(0.0, _min(stop.actual_arrive, o.delivery_close)), 1)
                o.detention_min += stop.detention_min
                o.at_terminal_id = None
                if o.delivery_late_min > 1:
                    o.late_cause = cause or ("capacity" if o.mode == "LTL" else "planning")
                trip.weight = max(0.0, trip.weight - o.weight)
                S.log(db, "delivered", f"{o.number} delivered to {stop.name}, signed by {signer}"
                      + (f", {o.delivery_late_min / 60:.1f} h late ({o.late_cause})" if o.delivery_late_min > 1 else ", on time") + ".",
                      "order", o.id, "driver", ts=t, data={"trip": trip.number, "pod": stop.pod})
        elif stop.kind == "terminal":
            for o in self._orders(db, stop.drop_ids):
                o.at_terminal_id = stop.terminal_id
                if stop.terminal_id == o.dest_terminal_id:
                    o.stage, o.status = "at_dest_terminal", "in_transit"
                elif stop.terminal_id == o.origin_terminal_id:
                    o.stage = "at_origin_terminal"
                else:
                    o.stage, o.status = "at_hub", "in_transit"
            trip.weight = 0.0
        nxt = stt["leg"] + 1
        if nxt >= len(trip.stops):
            self._finish(db, trip, stt, tractor, driver, t, c, clock)
            return
        ns = trip.stops[nxt]
        stt.update({"phase": "driving", "leg": nxt, "progress": 0.0, "from": [stop.lon, stop.lat], "leg_miles": ns.miles, "ver": 0})
        driver.status = "driving"

    def _finish(self, db, trip, stt, tractor, driver, t, c, clock) -> None:
        trip.status, trip.actual_end = "completed", t
        trip.risk = "ok"
        last = trip.stops[-1]
        tractor.status = "available"
        tractor.lon, tractor.lat = last.lon, last.lat
        near = None
        for term in db.scalars(select(M.Terminal)):
            d = haversine(last.lon, last.lat, term.lon, term.lat)
            if d < 3.0 and (near is None or d < near[0]):
                near = (d, term)
        tractor.terminal_id = near[1].id if near else None
        driver.status, driver.off_since = "off", t
        planning.save_clock(driver, clock, t)
        home = db.get(M.Terminal, driver.home_terminal_id)
        if home is not None and haversine(last.lon, last.lat, home.lon, home.lat) < 60:
            driver.left_home = None
        cost = billing.settle_trip(db, trip, driver, c)
        orders = self._orders(db, sorted({oid for s in trip.stops for oid in (s.order_ids or []) + (s.drop_ids or [])}))
        wsum = sum(o.weight for o in orders) or 1.0
        for o in orders:
            share = o.weight / wsum
            o.cost += cost["total"] * share
            o.co2_kg += trip.co2_kg * share
        trip.state = {"delay": stt.get("delay", {})}
        for a in db.scalars(select(M.Alert).where(M.Alert.trip_id == trip.id, M.Alert.status == "open")):
            a.status, a.resolution, a.resolved_at = "cleared", "Trip completed.", t
        S.log(db, "trip_completed", f"{trip.number} complete: {trip.loaded_mi:,.0f} loaded and {trip.empty_mi:,.0f} empty miles, cost ${cost['total']:,.0f}.",
              "trip", trip.id, "system", ts=t, data={"cost": cost})
        st = S.sim(db)
        if trip.kind in ("ftl", "reposition"):
            st.counters["ftl_dirty"] = st.counters.get("ftl_dirty", False)
        if (trip.kind == "ftl" and st.settings.get("ftl_policy") == "out_and_back" and st.settings.get("autopilot", True) and home is not None
                and haversine(last.lon, last.lat, home.lon, home.lat) >= 40):
            # the out-and-back rule: deliver, then drive straight home empty
            self.send_home(db, tractor, "autopilot", "out-and-back rule").locked = True
        if trip.kind == "linehaul" and st.settings.get("autopilot", True) and tractor.home_terminal_id and tractor.terminal_id != tractor.home_terminal_id:
            # a short run turns straight round; a long one lays over and brings tomorrow night's freight back
            home = db.get(M.Terminal, tractor.home_terminal_id)
            if home is not None and graph().miles(tractor.lon, tractor.lat, home.lon, home.lat) <= TURN_MILES:
                self.send_home(db, tractor, "autopilot", "turning back after the linehaul run")

    def _end_breakdown(self, db, trip, stt, tractor, driver, clock, t):
        swap = stt.pop("swap_to", None)
        sig = db.get(M.Signal, stt.pop("signal_id", 0) or 0)
        stt["phase"] = stt.pop("resume", "driving") or "driving"
        if stt["phase"] != "driving":
            stt["remaining"] = stt.pop("resume_remaining", 0.0)
        if swap:
            new_t = db.get(M.Tractor, swap)
            new_d = db.get(M.Driver, new_t.driver_id) if new_t else None
            if new_t is not None and new_d is not None and new_t.status == "available":
                planning.save_clock(driver, clock, t)
                driver.status, driver.off_since = "off", t
                tractor.status = "down"
                tractor.down_until = sig.end if sig else t + timedelta(hours=4)
                new_t.trailer_id, tractor.trailer_id = tractor.trailer_id, new_t.trailer_id
                miles = float(stt.pop("rescue_miles", 0.0))
                new_t.lon, new_t.lat, new_t.status, new_t.terminal_id = tractor.lon, tractor.lat, "on_trip", None
                new_t.empty_miles += miles
                new_t.odometer += miles
                trip.empty_mi += miles
                trip.gallons += miles / 7.5
                trip.tractor_id, trip.driver_id = new_t.id, new_d.id
                clock2 = planning.driver_clock(new_d, t)
                el, clock2, _ = drive(clock2, miles / 55.0 * 60.0)
                new_d.status = "driving"
                # later planned work for the broken tractor returns to the pool
                for other in db.scalars(select(M.Trip).where(M.Trip.tractor_id == tractor.id, M.Trip.status.in_(("planned", "dispatched")))):
                    self.cancel_trip(db, other, "tractor down", "system")
                S.log(db, "rescue", f"{new_t.unit} ({new_d.name}) took over trip {trip.number} from {tractor.unit}.", "trip", trip.id, "system", ts=t)
                stt["from"] = [new_t.lon, new_t.lat]
                stt["progress"] = 0.0
                stt["ver"] = stt.get("ver", 0) + 1
                stop = trip.stops[stt["leg"]]
                stt["leg_miles"] = graph().miles(new_t.lon, new_t.lat, stop.lon, stop.lat)
                return new_t, new_d, clock2
        tractor.status = "on_trip"
        if sig is not None:
            sig.active = False
        S.log(db, "repaired", f"{tractor.unit} is repaired and trip {trip.number} is rolling again.", "trip", trip.id, "system", ts=t)
        return tractor, driver, clock

    # ------------------------------------------------------------------ ETA and risk
    def eta_factor(self, trip: M.Trip, stt: dict, stop: M.Stop, c: dict) -> float:
        """Average speed over the rest of the current leg, given active signals."""
        try:
            route = self._route(trip, stt, stop)
        except Exception:
            return c["mph"]
        left = route["miles"] - stt.get("progress", 0.0)
        if left <= 0.5:
            return c["mph"]
        n = 8
        tot = 0.0
        for i in range(n):
            lon, lat, eid, _ = point_at(route, stt.get("progress", 0.0) + left * (i + 0.5) / n)
            mph, _, _ = self.speed(trip, eid, lon, lat, c)
            tot += 1.0 / max(3.0, mph)
        return n / tot

    # ------------------------------------------------------------------ learning from finished legs
    def _leg_begins(self, trip: M.Trip, stt: dict, stop: M.Stop, t: datetime, c: dict) -> None:
        """Note what was known when the truck set off on a leg: the time, and what the plan said it would take."""
        miles = stt.get("leg_miles", stop.miles)
        stt["obs"] = {"leg": stt["leg"], "t0": t.isoformat(), "drive0": round(trip.drive_min, 2), "plan": round(self._plan_minutes(trip, miles, c), 2)}

    @staticmethod
    def _plan_minutes(trip: M.Trip, miles: float, c: dict) -> float:
        return pnd_drive_minutes(miles, c["city_mph"]) if trip.kind == "pnd" else miles / c["mph"] * 60.0

    def _leg_ends(self, db: Session, trip: M.Trip, stop: M.Stop, stt: dict, t: datetime) -> None:
        """The truck has left a stop: keep what the carrier saw of the leg into it and the time spent there."""
        obs = stt.pop("obs", None)
        if not self.learning or not obs or obs.get("leg") != stt.get("leg") or "drive" not in obs or stop.actual_arrive is None or stt.get("ver"):
            return
        early = _min(stop.window_open, stop.actual_arrive) if stop.window_open and stop.kind in ("pickup", "delivery") else 0.0
        db.add(M.EtaLeg(trip_kind=trip.kind, stop_kind=stop.kind, place=stop.location_id or -(stop.terminal_id or 0), lon=stop.lon, lat=stop.lat,
                        miles=obs.get("miles", stop.miles), depart=datetime.fromisoformat(obs["t0"]), arrive=stop.actual_arrive, leave=t,
                        drive_min=obs["drive"], plan_min=obs["plan"], dwell_plan=stop.dwell_min, early_min=round(max(0.0, early), 1),
                        stay_min=round(_min(t, stop.actual_arrive), 1)))

    def _model(self, db: Session, t1: datetime) -> eta.Model:
        """What has been learned so far, refitted once an hour of the carrier's clock."""
        mark = int(t1.timestamp() // 3600)
        if self.model is None or self.model_mark != mark:
            db.flush()
            self.model, self.model_mark = eta.load(db, t1), mark
        return self.model

    # ------------------------------------------------------------------ ETA and risk
    def _dock(self, trip: M.Trip, stop: M.Stop, t: datetime, clock: HosClock, m: eta.Model | None) -> tuple[datetime, HosClock]:
        """Leave time and driver clock after a stop the truck has not reached yet."""
        if m is None:
            if stop.window_open and t < stop.window_open and trip.kind == "ftl":
                clock = off_duty(clock, _min(stop.window_open, t))
                t = stop.window_open
            return t + timedelta(minutes=stop.dwell_min), on_duty(clock, stop.dwell_min)
        if stop.window_open and t < stop.window_open and stop.kind in ("pickup", "delivery"):
            early = _min(stop.window_open, t)
            wait = early * m.wait_share(trip.kind, early, 1.0 if trip.kind == "ftl" else 0.0)
            if wait > 1:
                clock = off_duty(clock, wait)
                t += timedelta(minutes=wait)
        dwell = m.dock_minutes(trip.kind, stop.kind, stop.location_id or -(stop.terminal_id or 0), stop.dwell_min)
        return t + timedelta(minutes=dwell), on_duty(clock, dwell)

    def _forecast(self, trip: M.Trip, stt: dict, clock: HosClock, t1: datetime, c: dict, mph_live: float | None, m: eta.Model | None,
                  honest: bool, stretch: float = 1.0) -> dict[int, datetime]:
        """When the truck will reach each stop still ahead of it.

        ``m`` is what has been learned from past trips, or None for the plain estimate. ``honest`` keeps the
        estimate to what a dispatcher could know: at a dock it counts the planned time, not how long this
        particular visit will turn out to take. ``stretch`` scales the driving still to do, to ask "what if it
        runs a little faster or slower": near a legal limit that can add or remove a ten-hour rest.
        """
        t = t1
        out: dict[int, datetime] = {}
        ph = stt.get("phase")
        for stop in trip.stops:
            if stop.status == "done":
                continue
            place = stop.location_id or -(stop.terminal_id or 0)
            if stop.seq == stt.get("leg"):
                if ph in ("break", "rest", "restart", "breakdown"):
                    t += timedelta(minutes=stt.get("remaining", 0.0))
                    if ph != "breakdown":
                        clock = off_duty(clock, stt.get("length", 30.0))
                if stop.status == "arrived":
                    arr = stop.actual_arrive
                    dwell = m.dock_minutes(trip.kind, stop.kind, place, stop.dwell_min) if m is not None else stop.dwell_min
                    if ph == "waiting" and stop.window_open:
                        t = max(t, stop.window_open) + timedelta(minutes=dwell)
                    elif ph == "dwell" and honest and stt.get("dwell_start"):
                        spent = _min(t1, datetime.fromisoformat(stt["dwell_start"]))
                        t += timedelta(minutes=max(0.0, dwell + float(stt.get("dock_extra") or 0.0) - spent))
                    else:
                        t += timedelta(minutes=stt.get("remaining", 0.0) if ph == "dwell" else 0.0)
                else:
                    left = max(0.0, stt.get("leg_miles", stop.miles) - stt.get("progress", 0.0))
                    wheel = left / (mph_live or c["mph"]) * 60.0 * stretch
                    el, clock, _ = drive(clock, wheel)
                    t += timedelta(minutes=el)
                    arr = t
                    t, clock = self._dock(trip, stop, t, clock, m)
            else:
                wheel = self._plan_minutes(trip, stop.miles, c)
                if m is not None:
                    wheel = m.leg_minutes(trip.kind, wheel, stop.miles)
                el, clock, _ = drive(clock, wheel * stretch)
                t += timedelta(minutes=el)
                arr = t
                t, clock = self._dock(trip, stop, t, clock, m)
            out[stop.id] = arr
        return out

    def _eta_and_risk(self, db: Session, t1: datetime, c: dict, auto: bool, st: M.SimState) -> None:
        learn = self.learning
        m = self._model(db, t1) if learn else None
        if learn and self.checked is None:
            self.checked = {(sid, b) for sid, b in db.execute(select(M.EtaCheck.stop_id, M.EtaCheck.bucket).where(M.EtaCheck.actual.is_(None)))}
        for trip in db.scalars(select(M.Trip).where(M.Trip.status == "in_progress")):
            stt = trip.state or {}
            driver = db.get(M.Driver, trip.driver_id)
            clock = planning.load_clock(driver, t1)
            worst = "ok"
            worst_stop = None
            mph_live = None
            leg = stt.get("leg")
            if leg is not None and leg < len(trip.stops) and trip.stops[leg].status == "pending":
                mph_live = self.eta_factor(trip, stt, trip.stops[leg], c)
            base = self._forecast(trip, stt, clock, t1, c, mph_live, None, learn)
            best = self._forecast(trip, stt, clock, t1, c, mph_live, m, True) if m is not None and m.n_legs else base
            quick = slow = None
            if learn and trip.kind != "pnd":
                quick = self._forecast(trip, stt, clock, t1, c, mph_live, m, True, 1 - REST_MARGIN)
                slow = self._forecast(trip, stt, clock, t1, c, mph_live, m, True, 1 + REST_MARGIN)
            for stop in trip.stops:
                if stop.id not in base:
                    continue
                arr = best[stop.id]
                stop.eta, stop.eta_base = arr, base[stop.id]
                if stop.status != "pending":
                    stop.eta_lo = stop.eta_hi = None
                    continue
                if learn:
                    ahead = _min(arr, t1)
                    stop.eta_lo, stop.eta_hi = eta.clamp_range(arr, m.spread(trip.kind, ahead), t1)
                    if quick is not None and stop.eta_lo is not None:
                        # a rest stop the driver may or may not need before this stop: the range has to hold both outcomes
                        if _min(arr, quick[stop.id]) > REST_JUMP:
                            stop.eta_lo = min(stop.eta_lo, max(t1, quick[stop.id]))
                        if _min(slow[stop.id], arr) > REST_JUMP:
                            stop.eta_hi = max(stop.eta_hi, slow[stop.id])
                    key = (stop.id, eta.bucket(ahead))
                    if key not in self.checked:
                        self.checked.add(key)
                        db.add(M.EtaCheck(stop_id=stop.id, trip_kind=trip.kind, made=t1, bucket=key[1], base=base[stop.id], learned=arr,
                                          lo=stop.eta_lo, hi=stop.eta_hi, history=m.n_legs))
                else:
                    stop.eta_lo = stop.eta_hi = None
                if stop.window_close is not None and stop.kind in ("pickup", "delivery") and not stop.rescheduled:
                    slack = _min(stop.window_close, arr)
                    risk = "red" if slack < -5 else ("amber" if slack < 30 else "ok")
                    if RISK_RANK[risk] > RISK_RANK[worst]:
                        worst, worst_stop = risk, stop
            prev = trip.risk
            trip.risk = worst
            if RISK_RANK[worst] > RISK_RANK[prev] and worst_stop is not None:
                self._raise_late_alert(db, trip, worst_stop, worst, t1, c, auto, st)
            elif worst == "ok" and prev != "ok":
                for a in db.scalars(select(M.Alert).where(M.Alert.trip_id == trip.id, M.Alert.status == "open", M.Alert.kind == "late_risk")):
                    a.status, a.resolution, a.resolved_at = "cleared", "Back on schedule.", t1
        if learn and len(self.checked) > 50000:
            self.checked = None

    def _raise_late_alert(self, db, trip, stop, risk, t1, c, auto, st) -> None:
        late = max(0.0, _min(stop.eta, stop.window_close))
        delay = (trip.state or {}).get("delay", {})
        cause = max(delay, key=delay.get) if delay and max(delay.values()) > 10 else ""
        why = {"traffic": "traffic", "weather": "weather", "dock": "a dock delay", "breakdown": "the breakdown", "": "a tight schedule"}.get(cause, cause)
        msg = (f"{trip.number} will reach {stop.name} about {late / 60:.1f} h after its window closes ({why})." if risk == "red"
               else f"{trip.number} is cutting it close at {stop.name}: ETA {stop.eta:%H:%M}, window closes {stop.window_close:%H:%M} ({why}).")
        if stop.eta_lo is not None and stop.eta_hi is not None and _min(stop.eta_hi, stop.eta_lo) >= 10:
            msg += f" Likely arrival between {stop.eta_lo:%H:%M} and {stop.eta_hi:%a %H:%M}." if stop.eta_hi.date() != stop.eta_lo.date() \
                else f" Likely arrival between {stop.eta_lo:%H:%M} and {stop.eta_hi:%H:%M}."
        new_close = stop.eta + timedelta(minutes=45)
        options = [{"action": "reschedule", "label": f"Move the appointment to {new_close:%a %H:%M} and tell the customer", "cost": 0.0,
                    "detail": "The customer is told now, not at the dock. The load still counts as late in the service figures."}]
        if trip.kind == "ftl" and stop.kind == "pickup":
            opt = self._reassign_option(db, trip, stop, t1, c)
            if opt:
                options.insert(0, opt)
        existing = db.scalars(select(M.Alert).where(M.Alert.trip_id == trip.id, M.Alert.status == "open", M.Alert.kind == "late_risk")).first()
        if existing is not None:
            existing.severity, existing.message, existing.options, existing.ts = risk, msg, options, t1
            alert = existing
        else:
            alert = M.Alert(ts=t1, kind="late_risk", severity=risk, trip_id=trip.id, order_id=(stop.order_ids or [None])[0], message=msg, options=options)
            db.add(alert)
            db.flush()
            S.log(db, "alert", msg, "trip", trip.id, "system", ts=t1, data={"severity": risk})
        if auto and risk == "red":
            limit = float(st.settings.get("autopilot_cost_limit", 600.0))
            pick = next((o for o in options if o["cost"] <= limit), None)
            if pick:
                self.apply_option(db, alert, pick, "autopilot")

    def _reassign_option(self, db, trip, stop, t1, c) -> dict | None:
        busy = {x.tractor_id for x in db.scalars(select(M.Trip).where(M.Trip.status.in_(("in_progress", "dispatched", "planned"))))}
        cur = db.get(M.Tractor, trip.tractor_id)
        orders = self._orders(db, [oid for s in trip.stops for oid in s.order_ids])
        best = None
        reefer = any(o.equipment == "reefer" for o in self._orders(db, [oid for s in trip.stops for oid in (s.order_ids or [])]))
        for t in db.scalars(select(M.Tractor).where(M.Tractor.status == "available", M.Tractor.role == "otr")):
            if t.id in busy or not t.driver_id:
                continue
            if reefer and not self._pulls_reefer(db, t):
                continue  # chilled freight cannot move to a dry van
            if haversine(t.lon, t.lat, stop.lon, stop.lat) > 250:
                continue
            trl = db.get(M.Trailer, t.trailer_id or 0)
            if any(o.equipment == "reefer" for o in orders) and (trl is None or trl.kind != "reefer"):
                continue  # a dry van cannot take a refrigerated load
            d = db.get(M.Driver, t.driver_id)
            mi = graph().miles(t.lon, t.lat, stop.lon, stop.lat)
            el, _, _ = drive(planning.driver_clock(d, t1), mi / c["mph"] * 60.0)
            arr = t1 + timedelta(minutes=el)
            if arr <= stop.window_close and (best is None or mi < best[0]):
                best = (mi, t, arr)
        if not best:
            return None
        mi, t, arr = best
        return {"action": "reassign", "tractor_id": t.id, "label": f"Give the load to {t.unit}: {mi:,.0f} empty miles, at the pickup by {arr:%H:%M}",
                "cost": round(mi * (c["driver_per_mile"] + c["equipment_per_mile"] + c["fuel_price"] / c["mpg_empty"]), 2),
                "detail": f"{cur.unit if cur else 'The current truck'} is released for other work."}

    @staticmethod
    def _pulls_reefer(db, t: M.Tractor) -> bool:
        trl = db.get(M.Trailer, t.trailer_id or 0)
        return trl is not None and trl.kind == "reefer"

    # ------------------------------------------------------------------ actions
    def apply_option(self, db: Session, alert: M.Alert, option: dict, actor: str = "dispatcher") -> str:
        with LOCK:
            t1 = S.now(db)
            trip = db.get(M.Trip, alert.trip_id or 0)
            act = option.get("action")
            note = option.get("label", act)
            if trip is None or trip.status not in ("in_progress", "planned", "dispatched"):
                alert.status, alert.resolution, alert.resolved_at = "cleared", "The trip is no longer active.", t1
                return alert.resolution
            if act == "reschedule":
                for stop in trip.stops:
                    if stop.status == "pending" and stop.window_close is not None and stop.eta and stop.eta > stop.window_close - timedelta(minutes=30):
                        stop.rescheduled = True
                        for o in self._orders(db, stop.order_ids):
                            o.notes = (o.notes + " " if o.notes else "") + f"Appointment moved to {stop.eta + timedelta(minutes=45):%a %H:%M}; customer notified."
                trip.risk = "ok"
            elif act == "reassign":
                new_t = db.get(M.Tractor, option.get("tractor_id") or 0)
                orders = self._orders(db, [oid for s in trip.stops for oid in s.order_ids])
                if new_t is None or new_t.status != "available" or (trip.state or {}).get("leg", 0) != 0 or trip.stops[0].status != "pending":
                    return "That option is no longer possible."
                if any(o.equipment == "reefer" for o in orders) and not self._pulls_reefer(db, new_t):
                    return "That truck pulls a dry van and this load needs a refrigerated trailer."
                self.cancel_trip(db, trip, "reassigned to a closer truck", actor, release=True)
                for o in orders:
                    o.status = "booked"
                    planning.assign_order(db, o, new_t, actor, lock=True)
            elif act == "rescue":
                stt = dict(trip.state or {})
                if stt.get("phase") != "breakdown":
                    return "The truck is already rolling again."
                new_t = db.get(M.Tractor, option.get("tractor_id") or 0)
                if new_t is None or new_t.status != "available":
                    return "That rescue truck is no longer free."
                new_t.status = "on_trip"  # committed to the rescue
                new_t.status = "available"
                stt["remaining"] = min(stt.get("remaining", 0.0), float(option.get("minutes", 120)))
                stt["swap_to"] = new_t.id
                stt["rescue_miles"] = float(option.get("miles", 0.0))
                trip.state = stt
            elif act == "wait_repair":
                pass
            else:
                return "Unknown option."
            alert.status, alert.resolution, alert.resolved_at = "applied", note, t1
            S.log(db, "alert_resolved", f"{'Autopilot' if actor == 'autopilot' else 'Dispatcher'} chose: {note}", "trip", trip.id, actor, ts=t1,
                  data={"alert": alert.id, "option": option})
            return note

    def cancel_trip(self, db: Session, trip: M.Trip, reason: str, actor: str = "dispatcher", release: bool = False) -> None:
        """Withdraw a trip. Orders not yet picked up go back to the unassigned list."""
        was_running = trip.status == "in_progress"
        trip.status, trip.note = "cancelled", reason
        t1 = S.now(db)
        for o in self._orders(db, [oid for s in trip.stops for oid in s.order_ids]):
            if o.status in ("planned", "dispatched"):
                o.status, o.locked = "booked", False
            elif o.mode == "LTL" and o.stage == "out_for_delivery":
                o.stage = "at_dest_terminal"
        if was_running:
            tractor = db.get(M.Tractor, trip.tractor_id)
            driver = db.get(M.Driver, trip.driver_id)
            if tractor is not None and tractor.status == "on_trip":
                tractor.status = "available"
            if driver is not None:
                driver.status, driver.off_since = "off", t1
            trip.actual_end = t1
            if driver is not None and (trip.loaded_mi + trip.empty_mi) > 0:
                billing.settle_trip(db, trip, driver, S.costs(db))
        for a in db.scalars(select(M.Alert).where(M.Alert.trip_id == trip.id, M.Alert.status == "open")):
            a.status, a.resolution, a.resolved_at = "cleared", "Trip withdrawn.", t1
        ids = [s.id for s in trip.stops if s.id]
        if ids:  # forecasts for stops that will now never happen cannot be marked
            for ck in db.scalars(select(M.EtaCheck).where(M.EtaCheck.stop_id.in_(ids), M.EtaCheck.actual.is_(None))):
                db.delete(ck)
        S.log(db, "trip_cancelled", f"{trip.number} withdrawn: {reason}.", "trip", trip.id, actor, ts=t1)
        st = S.sim(db)
        st.counters["ftl_dirty"] = True
        S.touch(st, "counters")

    # ------------------------------------------------------------------ housekeeping
    def _housekeeping(self, db: Session, t1: datetime, auto: bool, c: dict) -> None:
        planning.deliver_brokered(db)
        billing.invoice_due(db)
        # repaired or serviced tractors come back
        for t in db.scalars(select(M.Tractor).where(M.Tractor.status.in_(("down", "maintenance")), M.Tractor.down_until.is_not(None))):
            if t.down_until <= t1:
                t.status, t.down_until = "available", None
                S.log(db, "tractor_ready", f"{t.unit} is back in service.", "tractor", t.id, "system", ts=t1)
        for t in db.scalars(select(M.Tractor).where(M.Tractor.status == "down", M.Tractor.down_until.is_(None))):
            active = db.scalars(select(M.Trip).where(M.Trip.tractor_id == t.id, M.Trip.status == "in_progress")).first()
            if active is None:
                t.down_until = t1 + timedelta(hours=3)
        if not auto:
            return
        open_by_tractor = {x.tractor_id for x in db.scalars(select(M.Trip).where(M.Trip.status.in_(planning.OPEN_TRIP)))}
        terms = {x.id: x for x in db.scalars(select(M.Terminal))}
        for t in db.scalars(select(M.Tractor).where(M.Tractor.status == "available")):
            if t.id in open_by_tractor:
                continue
            home = terms[t.home_terminal_id]
            d = db.get(M.Driver, t.driver_id or 0)
            away = haversine(t.lon, t.lat, home.lon, home.lat)
            if away < 3 and t.odometer >= t.next_pm_miles:
                t.status, t.down_until = "maintenance", t1 + timedelta(hours=8)
                t.next_pm_miles = t.odometer + 25000
                S.log(db, "maintenance", f"{t.unit} is in the shop at {home.name} for scheduled maintenance (8 h).", "tractor", t.id, "system", ts=t1)
                continue
            if t.role != "otr" or d is None or away < 40:
                continue
            idle_h = _min(t1, max(d.off_since, S.sim(db).start)) / 60.0 if d.off_since else 0.0
            out_days = _min(t1, d.left_home) / 1440.0 if d.left_home else 0.0
            if out_days < 6 and idle_h < 36 and self._freight_near(db, t, t1):
                continue  # freight is booked nearby: wait for the planner to match it
            if idle_h >= 20 or (out_days >= 6 and idle_h >= 10):
                self.send_home(db, t, "autopilot", "no load found nearby" if out_days < 6 else "driver due home")

    def _freight_near(self, db: Session, t: M.Tractor, t1: datetime, miles: float = 250.0, hours: float = 36.0) -> bool:
        """Is an unassigned truckload waiting within reach of this truck?"""
        trl = db.get(M.Trailer, t.trailer_id or 0)
        for o in db.scalars(select(M.Order).where(M.Order.mode == "FTL", M.Order.status == "booked", M.Order.pickup_close >= t1,
                                                  M.Order.pickup_open <= t1 + timedelta(hours=hours))):
            if o.equipment == "reefer" and (trl is None or trl.kind != "reefer"):
                continue
            if haversine(t.lon, t.lat, o.origin.lon, o.origin.lat) <= miles:
                return True
        return False

    def send_home(self, db: Session, t: M.Tractor, actor: str = "dispatcher", why: str = "") -> M.Trip:
        t1 = S.now(db)
        home = db.get(M.Terminal, t.home_terminal_id)
        mi = graph().miles(t.lon, t.lat, home.lon, home.lat)
        lh = t.role == "linehaul"  # an empty linehaul leg stays on the linehaul books, not the truckload ones
        trip = M.Trip(number=S.next_number(db, "trip", "TR"), kind="linehaul" if lh else "reposition", driver_id=t.driver_id, tractor_id=t.id, trailer_id=t.trailer_id,
                      status="dispatched", planned_start=t1, planned_end=t1 + timedelta(minutes=mi / 55.0 * 60.0 * 1.4), planned_empty_mi=mi,
                      note=why)
        trip.stops = [M.Stop(seq=0, kind="terminal" if lh else "relocate", name=home.name, lon=home.lon, lat=home.lat, terminal_id=home.id, dwell_min=5.0, miles=mi, loaded=False,
                             planned_arrive=trip.planned_end, planned_depart=trip.planned_end)]
        ride = []
        if lh and t.terminal_id:
            # freight already on this dock for the home terminal rides back instead of waiting for tonight
            wt = pal = 0.0
            for o in db.scalars(select(M.Order).where(M.Order.mode == "LTL", M.Order.at_terminal_id == t.terminal_id, M.Order.dest_terminal_id == home.id,
                                                      M.Order.stage.in_(("at_origin_terminal", "at_hub"))).order_by(M.Order.delivery_close)):
                if wt + o.weight <= 40000 and pal + o.pallets <= 25:
                    ride.append(o.id)
                    wt, pal = wt + o.weight, pal + o.pallets
            if ride:
                st0 = trip.stops[0]
                st0.order_ids, st0.drop_ids, st0.loaded, st0.dwell_min = ride, ride, True, 30.0
                trip.planned_loaded_mi, trip.planned_empty_mi = mi, 0.0
                trip.state = {"origin_terminal": t.terminal_id, "load_ids": ride}
        db.add(trip)
        db.flush()
        if ride:
            S.log(db, "linehaul_return", f"{t.unit} runs back to {home.name} with {len(ride)} shipments that were waiting ({mi:,.0f} mi).", "trip", trip.id, actor, ts=t1)
        else:
            S.log(db, "reposition", f"{t.unit} heads home empty to {home.name} ({mi:,.0f} mi): {why or 'sent by dispatcher'}.", "trip", trip.id, actor, ts=t1)
        return trip


_engines: dict[int, Engine] = {}


def engine_for(company_id: int) -> Engine:
    """Each company has its own engine: its own cached routes, signal generator and live signals."""
    e = _engines.get(company_id)
    if e is None:
        e = _engines[company_id] = Engine()
    return e


def forget(company_id: int | None = None) -> None:
    """Drop cached engine state for one company, or for all of them."""
    if company_id is None:
        _engines.clear()
    else:
        _engines.pop(company_id, None)


class _CurrentEngine:
    """``engine.advance(db, ...)`` acts on the engine of the company the code is working for."""

    def __getattr__(self, name):
        return getattr(engine_for(tenant.current()), name)

    def __setattr__(self, name, value):
        setattr(engine_for(tenant.current()), name, value)


engine = _CurrentEngine()
