"""Outside signals: traffic, weather, closures, breakdowns, dock delays.

Everything the live system knows about the outside world arrives through a
*signal provider*. In version 1 the provider is this simulator. A Google Maps
provider that reports real traffic can replace it by writing the same
``Signal`` rows; nothing else in the system changes.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as M
from .. import services as S
from ..geo import graph

METROS = [
    # name, lon, lat, radius, weekday rush-hour slowdown
    ("Boston", -71.06, 42.36, 22, 0.62), ("New York and Newark", -74.05, 40.74, 26, 0.55), ("Hartford", -72.68, 41.76, 12, 0.75),
    ("Philadelphia", -75.16, 39.95, 18, 0.68), ("Chicago", -87.68, 41.85, 26, 0.6), ("Atlanta", -84.39, 33.75, 24, 0.6),
    ("Dallas", -96.8, 32.78, 24, 0.66), ("Charlotte", -80.84, 35.23, 14, 0.74), ("Columbus", -82.99, 39.96, 14, 0.78),
    ("Washington", -77.04, 38.9, 22, 0.6), ("Providence", -71.41, 41.82, 10, 0.8),
]

STORMS = [
    # label, lon, lat, radius, speed factor, hours
    ("Lake-effect snow along I-90 west of Albany", -76.2, 43.0, 150, 0.55, 14),
    ("Nor'easter over southern New England", -71.8, 42.0, 130, 0.5, 16),
    ("Freezing rain across central Pennsylvania", -77.5, 40.8, 120, 0.6, 10),
    ("Heavy rain along I-85 in the Carolinas", -80.5, 35.4, 130, 0.72, 8),
    ("High winds across northern Ohio and Indiana", -84.5, 41.3, 160, 0.75, 9),
    ("Ice storm in north Texas", -97.0, 33.2, 140, 0.5, 12),
    ("Dense fog in the Tennessee Valley", -85.3, 35.1, 110, 0.7, 6),
    ("Snow squalls over the Berkshires", -73.2, 42.4, 60, 0.6, 6),
]

SCENARIOS = {
    "winter_storm_i90": {"label": "Winter storm over I-90", "plain": "Snow from Albany to Buffalo slows every truck inside it for 12 hours."},
    "noreaster": {"label": "Nor'easter over New England", "plain": "A coastal storm halves speeds around Boston, Hartford and Providence for 16 hours."},
    "close_i84_hartford": {"label": "Close I-84 at Hartford", "plain": "I-84 is shut around Hartford for 3 hours. Trucks reroute."},
    "accident_i95": {"label": "Accident on I-95 in Connecticut", "plain": "A crash slows I-95 near New Haven to a crawl for 2 hours."},
    "breakdown": {"label": "Tractor breakdown", "plain": "A loaded truck on the road breaks down and needs a rescue or a repair."},
    "dock_delay": {"label": "Dock delay", "plain": "The next receiver holds a truck two extra hours, which starts detention charges."},
    "rush_order": {"label": "Rush order", "plain": "A key customer books an expedited truckload out of Boston for pickup in three hours."},
    "cancellation": {"label": "Cancellation", "plain": "A customer cancels a booked load, and its truck needs new work."},
}


class SignalProvider(Protocol):
    def poll(self, db: Session, t0: datetime, t1: datetime) -> list[M.Signal]:
        """Create signals for the interval and return the new ones."""


class SimulatedProvider:
    """Invents a plausible day: rush hours on schedule, the rest at random."""

    def __init__(self, seed: int = 7):
        self.seed = seed

    def _rng(self, t: datetime, salt: int = 0) -> random.Random:
        return random.Random(self.seed * 1_000_003 + int(t.timestamp() // 60) * 31 + salt)

    def poll(self, db: Session, t0: datetime, t1: datetime) -> list[M.Signal]:
        st = S.sim(db)
        if not st.settings.get("random_signals", True):
            return []
        out: list[M.Signal] = []
        intensity = float(st.settings.get("signal_intensity", 1.0))
        # rush hours are scheduled once a day
        day_key = t1.strftime("%Y-%m-%d")
        if st.counters.get("rush_day") != day_key:
            st.counters["rush_day"] = day_key
            S.touch(st, "counters")
            day = t1.replace(hour=0, minute=0, second=0, microsecond=0)
            rng = self._rng(day, 1)
            weekend = day.weekday() >= 5
            for name, lon, lat, rad, f in METROS:
                for label, h0, h1 in (("Morning", 6.5, 9.25), ("Evening", 15.5, 18.5)):
                    if weekend and rng.random() < 0.7:
                        continue
                    fac = min(0.95, f + (0.2 if weekend else 0.0) + rng.uniform(-0.05, 0.06))
                    a = day + timedelta(hours=h0 + rng.uniform(-0.3, 0.3))
                    b = day + timedelta(hours=h1 + rng.uniform(-0.3, 0.4))
                    if b > t0:
                        out.append(M.Signal(kind="traffic", label=f"{label} rush hour, {name}", start=a, end=b, lon=lon, lat=lat, radius_mi=rad, factor=round(fac, 2),
                                            data={"metro": name}))
        dt_h = (t1 - t0).total_seconds() / 3600.0
        rng = self._rng(t1, 2)

        def happens(per_day: float) -> bool:
            return rng.random() < per_day * intensity * dt_h / 24.0

        trips = db.scalars(select(M.Trip).where(M.Trip.status == "in_progress")).all()
        g = graph()
        if happens(2.2) and trips:
            tr = rng.choice(trips)
            t = db.get(M.Tractor, tr.tractor_id)
            if t is not None:
                out.append(make_accident(db, t.lon + rng.uniform(-0.4, 0.4), t.lat + rng.uniform(-0.3, 0.3), t1, rng.uniform(45, 150), rng.uniform(0.25, 0.5)))
        if happens(0.45):
            label, lon, lat, rad, f, hrs = rng.choice(STORMS)
            out.append(M.Signal(kind="weather", label=label, start=t1, end=t1 + timedelta(hours=hrs * rng.uniform(0.7, 1.2)), lon=lon, lat=lat,
                                radius_mi=rad, factor=round(min(0.9, f + rng.uniform(-0.05, 0.1)), 2), data={}))
        if happens(0.12) and trips:
            tr = rng.choice(trips)
            t = db.get(M.Tractor, tr.tractor_id)
            if t is not None:
                edges = sorted(e for e in g.edges_near(t.lon, t.lat, 14) if g.edges[e]["i"])[:6]
                if edges:
                    nm = g.edges[edges[0]]["name"] or "the highway"
                    edges = [e for e in edges if g.edges[e]["name"] == g.edges[edges[0]]["name"]]
                    out.append(M.Signal(kind="closure", label=f"{nm} closed after a crash", start=t1, end=t1 + timedelta(hours=rng.uniform(1.5, 4)),
                                        lon=t.lon, lat=t.lat, radius_mi=14, factor=0.0, edges=edges, data={"road": nm}))
        if happens(0.5) and trips:
            driving = [tr for tr in trips if (tr.state or {}).get("phase") == "driving" and tr.kind in ("ftl", "linehaul")]
            if driving:
                out.append(make_breakdown(db, rng.choice(driving), t1, rng.uniform(150, 360), rng))
        if happens(2.5) and trips:
            tr = rng.choice(trips)
            nxt = next((s for s in tr.stops if s.status == "pending" and s.location_id), None)
            if nxt is not None:
                out.append(M.Signal(kind="dock_delay", label=f"Dock backed up at {nxt.name}", start=t1, end=t1 + timedelta(hours=5), lon=nxt.lon, lat=nxt.lat,
                                    radius_mi=0, factor=1.0, data={"location_id": nxt.location_id, "extra_min": round(rng.uniform(50, 170))}))
        for s in out:
            if s is not None and s.id is None:
                db.add(s)
        return [s for s in out if s is not None]


def make_accident(db: Session, lon: float, lat: float, t: datetime, minutes: float, factor: float, source: str = "simulator") -> M.Signal | None:
    g = graph()
    near = sorted(g.edges_near(lon, lat, 12))
    inter = [e for e in near if g.edges[e]["i"]] or near
    if not inter:
        return None
    name = g.edges[inter[0]]["name"]
    edges = [e for e in inter if g.edges[e]["name"] == name][:5]
    mid = g.edges[edges[0]]["g"][len(g.edges[edges[0]]["g"]) // 2]
    s = M.Signal(kind="accident", label=f"Accident on {name or 'the highway'}", start=t, end=t + timedelta(minutes=minutes), lon=mid[0], lat=mid[1],
                 radius_mi=10, factor=round(factor, 2), edges=edges, data={"road": name}, source=source)
    db.add(s)
    return s


def make_breakdown(db: Session, trip: M.Trip, t: datetime, repair_min: float, rng: random.Random | None = None, source: str = "simulator") -> M.Signal:
    rng = rng or random.Random(trip.id)
    tr = db.get(M.Tractor, trip.tractor_id)
    cause = rng.choice(["a coolant leak", "an air-brake fault", "a blown tire", "an aftertreatment fault", "an alternator failure"])
    s = M.Signal(kind="breakdown", label=f"{tr.unit} broke down: {cause}", start=t, end=t + timedelta(minutes=repair_min), lon=tr.lon, lat=tr.lat,
                 radius_mi=0, factor=0.0, data={"tractor_id": tr.id, "trip_id": trip.id, "repair_min": round(repair_min), "cause": cause, "applied": False},
                 source=source)
    db.add(s)
    return s
