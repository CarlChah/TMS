"""The background clock: ticks the simulation and pushes live updates to browsers."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import timedelta

from sqlalchemy import func, select

from . import config, tenant
from . import db as dbm
from . import models as M
from . import services as S
from .sim import weather
from .sim.engine import LOCK, engine

TICK_SECONDS = 0.5
MAX_STEP_MIN = 20.0


class Hub:
    """Keeps every company's clock moving while someone from that company is looking, and sends them the updates."""

    def __init__(self) -> None:
        self.clients: dict[int, set] = {}  # company id -> open websockets
        self.seen: dict[int, float] = {}  # company id -> when a browser last asked for live data
        self.last_tick: dict[int, float] = {}
        self.idle: dict[int, int] = {}
        self.errors: dict[int, str] = {}
        self.task: asyncio.Task | None = None
        self.swept = 0.0

    def join(self, company_id: int, ws) -> None:
        self.clients.setdefault(company_id, set()).add(ws)
        self.touch(company_id)

    def leave(self, company_id: int, ws) -> None:
        group = self.clients.get(company_id)
        if group:
            group.discard(ws)
            if not group:
                self.clients.pop(company_id, None)
                self.touch(company_id)

    def touch(self, company_id: int) -> None:
        self.seen[company_id] = time.monotonic()

    def reset(self) -> None:
        for d in (self.clients, self.seen, self.last_tick, self.idle, self.errors):
            d.clear()

    def forget(self, company_id: int) -> None:
        for d in (self.seen, self.last_tick, self.idle, self.errors):
            d.pop(company_id, None)

    def active(self) -> list[int]:
        """Companies with a browser open now, or one that asked for live data in the last couple of minutes."""
        now = time.monotonic()
        for cid in [c for c, t in self.seen.items() if now - t > config.IDLE_PAUSE_SECONDS and c not in self.clients]:
            self.forget(cid)
        return sorted(set(self.clients) | set(self.seen))

    async def broadcast(self, company_id: int, payload: dict) -> None:
        group = self.clients.get(company_id)
        if not group:
            return
        msg = json.dumps(payload, default=str)
        for ws in list(group):
            try:
                await ws.send_text(msg)
            except Exception:
                self.leave(company_id, ws)

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.get_event_loop().create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            for cid in self.active():
                nowm = time.monotonic()
                elapsed = min(nowm - self.last_tick.get(cid, nowm - TICK_SECONDS), 2.0)
                try:
                    payload = await asyncio.to_thread(tick, cid, elapsed)
                    self.errors.pop(cid, None)
                except Exception as e:  # keep the clock alive; report on /api/sim
                    self.errors[cid] = f"{type(e).__name__}: {e}"
                    payload = None
                self.last_tick[cid] = time.monotonic()
                if payload is not None:
                    idle = self.idle[cid] = 0 if payload["sim"]["running"] else self.idle.get(cid, 0) + 1
                    if payload["sim"]["running"] or idle % 6 == 1 or payload["events"]:
                        await self.broadcast(cid, payload)
            if time.monotonic() - self.swept > 600:
                self.swept = time.monotonic()
                try:
                    await asyncio.to_thread(sweep)
                except Exception:
                    pass


hub = Hub()


def sweep() -> None:
    from . import auth

    with LOCK, tenant.writing(), dbm.session_scope() as db:
        auth.sweep(db)


def tick(company_id: int, elapsed: float) -> dict | None:
    with LOCK, tenant.use(company_id), tenant.writing():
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
                    S.log(db, "sim_finished", "The sample period has finished. Restart it to run it again.", actor="system")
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
            nxt = {"name": s.name, "eta": s.eta.isoformat() if s.eta else None, "eta_lo": s.eta_lo.isoformat() if s.eta_lo else None,
                   "eta_hi": s.eta_hi.isoformat() if s.eta_hi else None, "kind": s.kind, "lon": s.lon, "lat": s.lat}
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
            "settings": st.settings, "day": (st.now - st.start).days + 1, "days": int(st.counters.get("days", 14)), "network": st.counters.get("network", "regional"), "error": hub.errors.get(st.company_id, "")}
