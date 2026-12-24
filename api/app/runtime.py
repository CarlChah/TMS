"""The background clock: ticks the simulation and pushes live updates to browsers."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import timedelta

from sqlalchemy import func, select

from . import db as dbm
from . import models as M
from . import services as S
from .sim import weather
from .sim.engine import LOCK, engine

TICK_SECONDS = 0.5
MAX_STEP_MIN = 20.0


class Hub:
    def __init__(self) -> None:
        self.clients: set = set()
        self.task: asyncio.Task | None = None
        self.last_error: str = ""
        self.busy = False

    async def broadcast(self, payload: dict) -> None:
        if not self.clients:
            return
        msg = json.dumps(payload, default=str)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.get_event_loop().create_task(self._loop())

    async def _loop(self) -> None:
        last = time.monotonic()
        idle = 0
        while True:
            await asyncio.sleep(TICK_SECONDS)
            nowm = time.monotonic()
            elapsed, last = nowm - last, nowm
            try:
                payload = await asyncio.to_thread(tick, min(elapsed, 2.0))
                self.last_error = ""
            except Exception as e:  # keep the clock alive; report on /api/sim
                self.last_error = f"{type(e).__name__}: {e}"
                payload = None
                await asyncio.sleep(1.0)
            last = time.monotonic()
            if payload is not None:
                idle = 0 if payload["sim"]["running"] else idle + 1
                if payload["sim"]["running"] or idle % 6 == 1 or payload["events"]:
                    await self.broadcast(payload)


hub = Hub()


def tick(elapsed: float) -> dict | None:
    with LOCK:
        with dbm.session_scope() as db:
            try:
                st = S.sim(db)
            except RuntimeError:
                return None
            if st.running:
                minutes = min(MAX_STEP_MIN, st.speed * elapsed / 60.0)
                engine.advance(db, minutes)
                end = st.start + timedelta(days=int(st.counters.get("days", 14)) + 2)
                if st.now >= end:
                    st.running = False
                    S.log(db, "sim_finished", "The sample period has finished. Reset the demo to run it again.", actor="system")
            else:
                engine.idle(db)
            return snapshot(db)


def snapshot(db, include_events: bool = True) -> dict:
    st = S.sim(db)
    trips = {t.tractor_id: t for t in db.scalars(select(M.Trip).where(M.Trip.status == "in_progress"))}
    trucks = []
    for t in db.scalars(select(M.Tractor)):
        trip = trips.get(t.id)
        stt = (trip.state or {}) if trip else {}
        nxt = None
        if trip and stt.get("leg", 0) < len(trip.stops):
            s = trip.stops[stt.get("leg", 0)]
            nxt = {"name": s.name, "eta": s.eta.isoformat() if s.eta else None, "kind": s.kind, "lon": s.lon, "lat": s.lat}
        trucks.append({"id": t.id, "unit": t.unit, "lon": round(t.lon, 4), "lat": round(t.lat, 4), "heading": round(t.heading), "status": t.status,
                       "role": t.role, "phase": stt.get("phase") if trip else None, "trip_id": trip.id if trip else None,
                       "trip": trip.number if trip else None, "kind": trip.kind if trip else None, "risk": trip.risk if trip else "ok",
                       "loaded": bool(trip and stt.get("leg", 0) < len(trip.stops) and trip.stops[stt.get("leg", 0)].loaded), "next": nxt})
    signals = [{"id": s.id, "kind": s.kind, "label": s.label, "lon": s.lon, "lat": s.lat, "radius_mi": s.radius_mi, "factor": s.factor,
                "start": s.start.isoformat(), "end": s.end.isoformat(), "edges": s.edges or [], "source": s.source, "real": weather.real_part(s)}
               for s in db.scalars(select(M.Signal).where(M.Signal.active.is_(True), M.Signal.start <= st.now, M.Signal.end > st.now))]
    alerts = db.scalar(select(func.count()).select_from(M.Alert).where(M.Alert.status == "open")) or 0
    return {"type": "tick", "sim": sim_dict(st), "trucks": trucks, "signals": signals, "open_alerts": alerts,
            "events": S.drain_events() if include_events else []}


def sim_dict(st: M.SimState) -> dict:
    return {"now": st.now.isoformat(), "start": st.start.isoformat(), "speed": st.speed, "running": st.running, "seed": st.seed,
            "settings": st.settings, "day": (st.now - st.start).days + 1, "days": int(st.counters.get("days", 14)), "error": hub.last_error}
