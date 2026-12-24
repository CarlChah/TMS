"""The outside world of a lab run: background noise that is the same in every arm, plus the shock.

A fair comparison needs both arms to face the same weather, the same crashes and the same
unlucky trucks. The live simulator aims its random events at wherever trucks happen to be,
so two plans would drift into two different worlds. Here every event is drawn ahead of
time from the seed alone (common random numbers): its time, its place on the network and,
for breakdowns and dock delays, a fixed ranking of which truck or dock is unluckiest.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as M
from .. import services as S
from ..geo import graph, haversine, point_at
from ..sim.signals import METROS, STORMS, make_accident, make_breakdown
from .catalog import CLOSURES, DOCK_AREAS, STORM_REGIONS

# events per day at normal intensity, as in the live simulator
RATES = {"accident": 2.2, "storm": 0.45, "closure": 0.12, "breakdown": 0.5, "dock": 2.5}
# Breakdowns and dock delays are drawn separately for the truckload fleet and the LTL network, so a
# change in how truckloads are planned cannot move bad luck onto, or off, the LTL trucks.
SPLIT = {"breakdown": {"tl": (0.7, ("ftl",)), "ltl": (0.3, ("linehaul",))}, "dock": {"tl": (0.5, ("ftl",)), "ltl": (0.5, ("pnd", "linehaul"))}}


def window(shock: dict, start: datetime) -> tuple[datetime, datetime]:
    """When the shock begins and ends, in network time."""
    t0 = max(start, start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=int(shock["start_day"]) - 1))
    hours = float(shock["hours"]) if "hours" in shock else float(shock["days"]) * 24.0
    return t0, t0 + timedelta(hours=hours)


def apply_surge(ds: dict, shock: dict) -> int:
    """Add the surge's extra truckloads to a dataset: more of what customers already ship, booked late."""
    t0, t1 = window(shock, ds["start"])
    base = [o for o in ds["orders"] if o["mode"] == "FTL" and o.get("source") != "spot" and t0 <= o["pickup_open"] < t1]
    rng = random.Random(f"{ds['seed']}-surge")
    n = int(round(len(base) * float(shock["pct"]) / 100.0))
    for _ in range(n):
        o = dict(rng.choice(base))
        o["created_at"] = max(ds["start"] - timedelta(days=2), o["pickup_open"] - timedelta(hours=rng.uniform(10, 30)))
        o["weight"] = round(rng.uniform(18000, 44000), -2)
        ds["orders"].append(o)
    ds["orders"].sort(key=lambda o: (o["pickup_open"], o["mode"]))
    return n


class LabProvider:
    """A signal provider whose whole fortnight is decided before the first truck moves."""

    def __init__(self, seed: int, noise_seed: int = 0, shock: dict | None = None, background: float = 1.0):
        self.seed = seed  # the engine keeps a provider whose seed matches the run
        self.noise = f"{seed}-{noise_seed}"
        self.shock = shock
        self.background = background
        self.events: list[tuple[datetime, int, str, dict]] | None = None
        self.i = 0
        self.grounding: set[int] = set()
        self.applied: set[str] = set()
        self.log: list[str] = []

    # ------------------------------------------------------------------ the schedule
    def _arrivals(self, kind: str, rate: float, t0: datetime, t1: datetime, stream: str = "") -> list[tuple[datetime, random.Random]]:
        rng = random.Random(f"{self.noise}-{kind}{stream}")
        out, t = [], t0
        while rate > 0:
            t += timedelta(days=rng.expovariate(rate))
            if t >= t1:
                break
            out.append((t, random.Random(f"{self.noise}-{kind}{stream}-{len(out)}")))
        return out

    def _build(self, db: Session, st: M.SimState) -> None:
        g = graph()
        start, end = st.start, st.start + timedelta(days=int(st.counters.get("days", 14)) + 2)
        ev: list[tuple[datetime, int, str, dict]] = []

        def add(t, what, **data):
            ev.append((t, len(ev), what, data))

        # rush hours, every day
        day = start.replace(hour=0, minute=0, second=0, microsecond=0)
        while day < end:
            rng = random.Random(f"{self.noise}-rush-{day:%Y%m%d}")
            weekend = day.weekday() >= 5
            for name, lon, lat, rad, f in METROS:
                for label, h0, h1 in (("Morning", 6.5, 9.25), ("Evening", 15.5, 18.5)):
                    skip = weekend and rng.random() < 0.7
                    fac = min(0.95, f + (0.2 if weekend else 0.0) + rng.uniform(-0.05, 0.06))
                    a, b = day + timedelta(hours=h0 + rng.uniform(-0.3, 0.3)), day + timedelta(hours=h1 + rng.uniform(-0.3, 0.4))
                    if not skip and b > start:
                        add(max(a, start), "signal", kind="traffic", label=f"{label} rush hour, {name}", end=b, lon=lon, lat=lat, radius_mi=rad, factor=round(fac, 2))
            day += timedelta(days=1)
        # places on the lanes the carrier actually runs
        terms = db.scalars(select(M.Terminal).order_by(M.Terminal.id)).all()
        hub = next((t for t in terms if t.kind == "hub"), terms[0])
        lanes = [g.route(hub.lon, hub.lat, t.lon, t.lat) for t in terms if t.id != hub.id]
        lanes = [r for r in lanes if r["miles"] > 20]

        def place(rng: random.Random) -> tuple[float, float]:
            r = rng.choice(lanes)
            lon, lat, _, _ = point_at(r, rng.uniform(0.05, 0.95) * r["miles"])
            return lon, lat

        k = self.background
        for t, rng in self._arrivals("accident", RATES["accident"] * k, start, end):
            lon, lat = place(rng)
            add(t, "accident", lon=lon, lat=lat, minutes=rng.uniform(45, 150), factor=rng.uniform(0.25, 0.5))
        for t, rng in self._arrivals("storm", RATES["storm"] * k, start, end):
            label, lon, lat, rad, f, hrs = rng.choice(STORMS)
            add(t, "signal", kind="weather", label=label, end=t + timedelta(hours=hrs * rng.uniform(0.7, 1.2)), lon=lon, lat=lat, radius_mi=rad,
                factor=round(min(0.9, f + rng.uniform(-0.05, 0.1)), 2))
        for t, rng in self._arrivals("closure", RATES["closure"] * k, start, end):
            lon, lat = place(rng)
            add(t, "closure", lon=lon, lat=lat, hours=rng.uniform(1.5, 4))
        for part, (share, kinds) in SPLIT["breakdown"].items():
            for t, rng in self._arrivals("breakdown", RATES["breakdown"] * share * k, start, end, part):
                add(t, "breakdown", n=f"{part}{len(ev)}", minutes=rng.uniform(150, 360), kinds=kinds)
        for part, (share, kinds) in SPLIT["dock"].items():
            for t, rng in self._arrivals("dock", RATES["dock"] * share * k, start, end, part):
                add(t, "dock", n=f"{part}{len(ev)}", extra=round(rng.uniform(50, 170)), kinds=kinds)

        sh = self.shock
        if sh:
            s0, s1 = window(sh, start)
            kind = sh["type"]
            place = sh.get("place")
            if kind == "storm":
                label, lon, lat, rad = (place["label"], place["lon"], place["lat"], 150) if place else STORM_REGIONS[sh["region"]]
                add(s0, "signal", kind="weather", label=label, end=s1, lon=lon, lat=lat, radius_mi=rad, factor=round(float(sh["speed_pct"]) / 100.0, 2), source="manual")
            elif kind == "closure":
                label, road, lon, lat, rad = (place["label"], place["road"], place["lon"], place["lat"], 30) if place else CLOSURES[sh["road"]]
                edges = sorted(g.edges_named(road, lon, lat, rad))
                add(s0, "signal", kind="closure", label=label, end=s1, lon=lon, lat=lat, radius_mi=rad, factor=0.0, edges=edges, data={"road": road}, source="manual")
            elif kind == "breakdowns":
                for part, (share, kinds) in SPLIT["breakdown"].items():
                    for t, rng in self._arrivals("breakdown", RATES["breakdown"] * share * (float(sh["times"]) - 1.0), s0, s1, f"{part}-wave"):
                        add(t, "breakdown", n=f"wave{part}{len(ev)}", minutes=rng.uniform(150, 360), kinds=kinds)
            elif kind == "docks":
                area = next(((t.lon, t.lat) for t in terms if t.code == sh["area"]), None) if not place else (place["lon"], place["lat"])
                if area is not None:
                    for loc in db.scalars(select(M.Location).order_by(M.Location.id)):
                        if haversine(loc.lon, loc.lat, area[0], area[1]) <= 60:
                            add(s0, "signal", kind="dock_delay", label=f"Dock backed up at {loc.name}", end=s1, lon=loc.lon, lat=loc.lat, radius_mi=0, factor=1.0,
                                data={"location_id": loc.id, "extra_min": float(sh["extra_min"])}, source="manual", quiet=True)
            add(s0, "begin")
            add(s1, "end")
        ev.sort(key=lambda e: (e[0], e[1]))
        self.events = ev

    # ------------------------------------------------------------------ the engine's hook
    def poll(self, db: Session, t0: datetime, t1: datetime) -> list[M.Signal]:
        st = S.sim(db)
        if self.events is None:
            self._build(db, st)
        out: list[M.Signal] = []
        while self.i < len(self.events) and self.events[self.i][0] <= t1:
            t, _, kind, d = self.events[self.i]
            self.i += 1
            s = self._fire(db, st, kind, dict(d), max(t, t0), t1)
            if s is not None:
                out.append(s)
        if self.grounding:
            self._ground(db, st, t1)
        return out

    def _fire(self, db: Session, st: M.SimState, kind: str, d: dict, t: datetime, t1: datetime) -> M.Signal | None:
        g = graph()
        if kind == "signal":
            quiet = d.pop("quiet", False)
            s = M.Signal(start=t, **d)
            db.add(s)
            return None if quiet else s
        if kind == "accident":
            return make_accident(db, d["lon"], d["lat"], t, d["minutes"], d["factor"])
        if kind == "closure":
            edges = sorted(e for e in g.edges_near(d["lon"], d["lat"], 14) if g.edges[e]["i"])[:6]
            if not edges:
                return None
            nm = g.edges[edges[0]]["name"]
            edges = [e for e in edges if g.edges[e]["name"] == nm]
            s = M.Signal(kind="closure", label=f"{nm or 'The highway'} closed after a crash", start=t, end=t + timedelta(hours=d["hours"]), lon=d["lon"], lat=d["lat"],
                         radius_mi=14, factor=0.0, edges=edges, data={"road": nm})
            db.add(s)
            return s
        trips = db.scalars(select(M.Trip).where(M.Trip.status == "in_progress")).all()
        if kind == "breakdown":
            driving = [tr for tr in trips if (tr.state or {}).get("phase") == "driving" and tr.kind in d["kinds"]]
            if not driving:
                return None
            tr = min(driving, key=lambda x: random.Random(f"{self.noise}-unlucky-{d['n']}-{x.tractor_id}").random())
            return make_breakdown(db, tr, t, d["minutes"], random.Random(f"{self.noise}-cause-{d['n']}"))
        if kind == "dock":
            stops = [s for tr in trips if tr.kind in d["kinds"] for s in tr.stops if s.status == "pending" and s.location_id]
            if not stops:
                return None
            nxt = min(stops, key=lambda s: random.Random(f"{self.noise}-dock-{d['n']}-{s.location_id}").random())
            s = M.Signal(kind="dock_delay", label=f"Dock backed up at {nxt.name}", start=t, end=t + timedelta(hours=5), lon=nxt.lon, lat=nxt.lat, radius_mi=0, factor=1.0,
                         data={"location_id": nxt.location_id, "extra_min": d["extra"]})
            db.add(s)
            return s
        sh = self.shock or {}
        s0, s1 = window(sh, st.start)
        if kind == "begin":
            if sh.get("partner_markup_pct"):
                st.settings = {**st.settings, "broker_markup_pct": float(sh["partner_markup_pct"])}
            if sh["type"] == "fuel":
                co = S.company(db)
                costs = dict((co.settings or {}).get("costs") or {})
                costs["fuel_price"] = round(costs.get("fuel_price", 3.85) + float(sh["dollars"]), 3)
                co.settings = {**(co.settings or {}), "costs": costs}
                S.log(db, "shock", f"Diesel is now ${costs['fuel_price']:.2f} a gallon.", actor="signal", ts=t1)
            if sh["type"] == "fleet_out":
                ids = [x.id for x in db.scalars(select(M.Tractor).where(M.Tractor.role == "otr").order_by(M.Tractor.id))]
                self.grounding = set(random.Random(f"{self.seed}-fleet").sample(ids, min(len(ids), int(sh["trucks"]))))
                self.until = s1
                S.log(db, "shock", f"{len(self.grounding)} long-haul trucks are ordered off the road until {s1:%a %H:%M}.", actor="signal", ts=t1)
        elif kind == "end":
            self.grounding = set()
            if sh.get("partner_markup_pct"):
                st.settings = {**st.settings, "broker_markup_pct": 0.0}
            if sh["type"] == "fuel":
                co = S.company(db)
                costs = dict((co.settings or {}).get("costs") or {})
                costs["fuel_price"] = round(costs.get("fuel_price", 3.85) - float(sh["dollars"]), 3)
                co.settings = {**(co.settings or {}), "costs": costs}
        return None

    def _ground(self, db: Session, st: M.SimState, t1: datetime) -> None:
        """Park each named truck as soon as it finishes what it is hauling."""
        from ..sim.engine import engine

        for tid in sorted(self.grounding):
            t = db.get(M.Tractor, tid)
            if t is None or t.status == "on_trip" or db.scalars(select(M.Trip).where(M.Trip.tractor_id == tid, M.Trip.status == "in_progress")).first():
                continue
            self.grounding.discard(tid)
            if t.status == "down":
                continue
            prev, st.now = st.now, t1
            for trip in db.scalars(select(M.Trip).where(M.Trip.tractor_id == tid, M.Trip.status.in_(("planned", "dispatched")))).all():
                engine.cancel_trip(db, trip, "truck ordered off the road", "system")
            st.now = prev
            t.status, t.down_until = "maintenance", self.until
            S.log(db, "shock", f"{t.unit} is parked until {self.until:%a %H:%M}.", "tractor", t.id, "signal", ts=t1)
