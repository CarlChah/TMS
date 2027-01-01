"""Real weather: live National Weather Service alerts as signals.

The simulator invents storms. This module reads the real ones. It asks the
National Weather Service (api.weather.gov, free, no key) which alerts are in
effect right now, keeps the kinds that slow a truck, and writes them as
``Signal`` rows next to the simulated ones. Trucks inside an alert's real
outline drive slower, which moves their arrival times and raises the same
alerts a simulated storm would.

Two clocks meet here. Alerts are about the real world, today. The sample
carrier runs on a simulated clock that can run thousands of times faster. The
rule that joins them:

    A real alert starts on the simulated clock at the moment it is picked up
    and lasts as long as it has left in the real world.

So a warning with six real hours left slows trucks for six simulated hours,
however fast the clock runs. If the weather service extends, shortens or
cancels it, the signal follows. An alert that has run its course on the
simulated clock is not applied a second time unless the dispatcher asks.

Nothing here talks to the network while the simulation lock is held. A
background thread fetches; the engine only reads what it last fetched.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as M
from .. import tenant
from .. import services as S

SOURCE = "nws"
API = os.environ.get("TMS_NWS_URL", "https://api.weather.gov")
# The service asks every client to say what it is. This names the software only, never a person.
USER_AGENT = os.environ.get("TMS_NWS_USER_AGENT", "tms-weather-signals/1.0 (open-source transportation management demo)")
REFRESH_SECONDS = float(os.environ.get("TMS_NWS_REFRESH_S", "300"))
ZONE_BUDGET = int(os.environ.get("TMS_NWS_ZONE_BUDGET", "800"))  # zone outlines fetched per refresh, at most
# States the network can reach: the lower 48, since the national sample network runs coast to coast.
STATES = [s for s in os.environ.get(
    "TMS_NWS_STATES",
    "AL,AR,AZ,CA,CO,CT,DC,DE,FL,GA,IA,ID,IL,IN,KS,KY,LA,MA,MD,ME,MI,MN,MO,MS,MT,NC,ND,NE,NH,NJ,NM,NV,NY,OH,OK,OR,PA,RI,SC,SD,TN,TX,UT,VA,VT,WA,WI,WV,WY").split(",") if s]

# What each kind of alert does to a truck's speed inside it. These factors are this project's
# working assumptions, not weather service figures: 0.5 means half of normal speed.
EFFECTS: dict[str, float] = {
    "Blizzard Warning": 0.35,
    "Ice Storm Warning": 0.4,
    "Hurricane Warning": 0.4,
    "Extreme Wind Warning": 0.4,
    "Snow Squall Warning": 0.45,
    "Tornado Warning": 0.5,
    "Dust Storm Warning": 0.5,
    "Winter Storm Warning": 0.55,
    "Lake Effect Snow Warning": 0.6,
    "Flash Flood Warning": 0.6,
    "Tropical Storm Warning": 0.6,
    "Freezing Rain Advisory": 0.7,
    "Freezing Fog Advisory": 0.75,
    "High Wind Warning": 0.75,
    "Severe Thunderstorm Warning": 0.75,
    "Dense Fog Advisory": 0.8,
    "Dense Smoke Advisory": 0.8,
    "Winter Weather Advisory": 0.8,
    "Flood Warning": 0.85,
    "Blowing Dust Advisory": 0.85,
    "Wind Advisory": 0.92,
}
SIMPLIFY_DEG = 0.025  # about two miles: plenty for deciding whether a truck is inside, and light on the map


# ----------------------------------------------------------------------------- geometry
def _simplify(ring: list, tol: float = SIMPLIFY_DEG) -> list:
    """Douglas-Peucker: drop points that move the outline by less than ``tol`` degrees."""
    n = len(ring)
    if n <= 8:
        return ring
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ax, ay = ring[a][0], ring[a][1]
        dx, dy = ring[b][0] - ax, ring[b][1] - ay
        d2 = dx * dx + dy * dy
        worst, wi = -1.0, -1
        for i in range(a + 1, b):
            px, py = ring[i][0] - ax, ring[i][1] - ay
            if d2 == 0:
                d = math.hypot(px, py)
            else:
                t = max(0.0, min(1.0, (px * dx + py * dy) / d2))
                d = math.hypot(px - t * dx, py - t * dy)
            if d > worst:
                worst, wi = d, i
        if worst > tol:
            keep[wi] = True
            stack.append((a, wi))
            stack.append((wi, b))
    out = [ring[i] for i in range(n) if keep[i]]
    return out if len(out) >= 4 else ring


def outlines(geometry: dict | None) -> list[list[list[float]]]:
    """The outer rings of a GeoJSON geometry, simplified. Holes are ignored."""
    if not geometry:
        return []
    t, c = geometry.get("type"), geometry.get("coordinates")
    rings: list = []
    if t == "Polygon" and c:
        rings = [c[0]]
    elif t == "MultiPolygon" and c:
        rings = [p[0] for p in c if p]
    elif t == "GeometryCollection":
        out = []
        for g in geometry.get("geometries") or []:
            out.extend(outlines(g))
        return out
    out = []
    for r in rings:
        try:
            pts = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in r]
        except (TypeError, ValueError, IndexError):
            continue
        if len(pts) >= 4:
            out.append(_simplify(pts))
    return out


@dataclass
class Shape:
    """One alert's area: outlines with their bounding boxes, for a fast inside test."""

    polys: list[tuple[float, float, float, float, list]] = field(default_factory=list)
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    @classmethod
    def of(cls, rings: list[list[list[float]]]) -> "Shape":
        polys = []
        for r in rings:
            xs, ys = [p[0] for p in r], [p[1] for p in r]
            polys.append((min(xs), min(ys), max(xs), max(ys), r))
        if not polys:
            return cls()
        return cls(polys, (min(p[0] for p in polys), min(p[1] for p in polys), max(p[2] for p in polys), max(p[3] for p in polys)))

    def covers(self, lon: float, lat: float) -> bool:
        b = self.box
        if not self.polys or lon < b[0] or lon > b[2] or lat < b[1] or lat > b[3]:
            return False
        for x0, y0, x1, y1, r in self.polys:
            if lon < x0 or lon > x1 or lat < y0 or lat > y1:
                continue
            inside = False
            j = len(r) - 1
            for i in range(len(r)):
                xi, yi, xj, yj = r[i][0], r[i][1], r[j][0], r[j][1]
                if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                    inside = not inside
                j = i
            if inside:
                return True
        return False

    @property
    def center(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2


# ----------------------------------------------------------------------------- the feed
def _when(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)


@dataclass
class Alert:
    id: str
    refs: list[str]
    event: str
    factor: float
    severity: str
    headline: str
    area: str
    sender: str
    onset: datetime
    ends: datetime
    zones: list[str]
    rings: list  # the alert's own outline, when the service drew one
    url: str


def _http_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_alert(feature: dict, now: datetime, states: list[str] | None = None) -> Alert | None:
    """Turn one feature of the alerts feed into an Alert, or None if it does not slow trucks here."""
    p = feature.get("properties") or {}
    event = p.get("event") or ""
    if event not in EFFECTS or (p.get("status") or "Actual") != "Actual" or p.get("messageType") == "Cancel":
        return None
    ends = _when(p.get("ends")) or _when(p.get("expires"))
    if ends is None or ends <= now:
        return None
    ugc = [str(u) for u in ((p.get("geocode") or {}).get("UGC") or [])]
    if states and ugc and not any(u[:2] in states for u in ugc):
        return None
    rings = outlines(feature.get("geometry"))
    zones = [z for z in (p.get("affectedZones") or []) if isinstance(z, str) and z.startswith(("https://", API))]
    if not rings and not zones:
        return None
    aid = str(p.get("id") or feature.get("id") or "")
    if not aid:
        return None
    refs = [str(r.get("identifier")) for r in (p.get("references") or []) if isinstance(r, dict) and r.get("identifier")]
    onset = _when(p.get("onset")) or _when(p.get("effective")) or now
    return Alert(id=aid, refs=refs, event=event, factor=EFFECTS[event], severity=str(p.get("severity") or ""), headline=str(p.get("headline") or event),
                 area=str(p.get("areaDesc") or ""), sender=str(p.get("senderName") or "National Weather Service"), onset=onset, ends=ends,
                 zones=[] if rings else zones, rings=rings, url=str(p.get("@id") or feature.get("id") or ""))


class NwsFeed:
    """Fetches and remembers the alerts in effect. All network use is in ``refresh``."""

    def __init__(self, fetch: Callable[[str], dict] | None = None, clock: Callable[[], datetime] | None = None, cache_dir: str | None = None,
                 background: bool = True) -> None:
        self.fetch = fetch or _http_json
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.cache_dir = cache_dir if cache_dir is not None else os.environ.get("TMS_CACHE_DIR", os.path.join(tempfile.gettempdir(), "tms-cache"))
        self.background = background
        self.token = uuid.uuid4().hex[:8]
        self.version = 0
        self.alerts: dict[str, Alert] = {}
        self.zones: dict[str, list] = {}  # zone address -> outlines
        self._shapes: dict[str, tuple[int, Shape]] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()
        self._wanted_at = 0.0
        self._zones_loaded = False
        self.fetched_at: datetime | None = None
        self.error = ""
        self.seen = 0  # alerts in the last answer, before filtering
        self.zones_missing = 0

    # -- zone outlines are slow to fetch and almost never change, so they are kept on disk
    def _zone_file(self) -> str:
        return os.path.join(self.cache_dir, "nws-zones.json")

    def _load_zones(self) -> None:
        if self._zones_loaded:
            return
        self._zones_loaded = True
        try:
            with open(self._zone_file(), encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self.zones.update({k: v for k, v in data.items() if isinstance(v, list)})
        except (OSError, ValueError):
            pass

    def _save_zones(self) -> None:
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            tmp = self._zone_file() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.zones, f, separators=(",", ":"))
            os.replace(tmp, self._zone_file())
        except OSError:
            pass

    # -- fetching
    def refresh(self, zone_budget: int | None = None) -> None:
        """Ask the weather service what is in effect now. Blocking; never call with the simulation lock held."""
        now = self.clock()
        self._load_zones()
        base = f"{API}/alerts/active?status=actual"
        try:
            try:
                data = self.fetch(base + "&area=" + ",".join(STATES))
            except urllib.error.HTTPError as e:
                if e.code != 400:
                    raise
                data = self.fetch(base)  # ask for everything and filter here
            feats = data.get("features") if isinstance(data, dict) else None
            if not isinstance(feats, list):
                raise ValueError("the answer was not a list of alerts")
        except Exception as e:
            self.error = _plain_error(e)
            return
        alerts: dict[str, Alert] = {}
        for f in feats:
            try:
                a = parse_alert(f, now, STATES) if isinstance(f, dict) else None
            except Exception:
                a = None  # one odd alert must not cost us the rest
            if a is not None:
                alerts[a.id] = a
        need: list[str] = []
        for a in alerts.values():
            for z in a.zones:
                if z not in self.zones and z not in need:
                    need.append(z)
        with self._lock:
            self.alerts = alerts
            self.seen = len(feats)
            self.fetched_at = now
            self.error = ""
            self.zones_missing = len(need)
            self.version += 1
        budget = ZONE_BUDGET if zone_budget is None else zone_budget
        got = 0
        for z in need[:budget]:
            try:
                rings = outlines((self.fetch(z) or {}).get("geometry"))
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    continue
                rings = []  # a zone the service no longer knows
            except Exception:
                continue
            with self._lock:
                self.zones[z] = rings
                self.zones_missing -= 1
                got += 1
                if got % 20 == 0:
                    self.version += 1  # alerts appear as their outlines arrive
            if self.background:
                time.sleep(0.05)  # be a polite client
        if got:
            with self._lock:
                self.version += 1
            self._save_zones()

    def want(self) -> None:
        """Called by the engine while real weather is switched on: keeps the background fetch alive."""
        self._wanted_at = time.monotonic()
        if not self.background:
            return
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="nws-feed", daemon=True)
            self._thread.start()

    def refresh_soon(self) -> None:
        self._wanted_at = time.monotonic()
        if self.background:
            self.want()
            self._wake.set()
        else:
            self.refresh()

    def _loop(self) -> None:
        while True:
            if time.monotonic() - self._wanted_at < 900:  # nobody has asked for 15 minutes: stop calling the service
                try:
                    self.refresh()
                except Exception as e:  # never let the thread die
                    self.error = _plain_error(e)
            self._wake.wait(REFRESH_SECONDS)
            self._wake.clear()

    # -- reading
    def shape(self, alert_id: str) -> Shape | None:
        a = self.alerts.get(alert_id)
        if a is None:
            return None
        have = [z for z in a.zones if z in self.zones]
        cached = self._shapes.get(alert_id)
        if cached and cached[0] == len(have):
            return cached[1]
        rings = list(a.rings)
        for z in have:
            rings.extend(self.zones[z])
        sh = Shape.of(rings)
        if len(self._shapes) > 4000:
            self._shapes.clear()
        self._shapes[alert_id] = (len(have), sh)
        return sh

    def status(self) -> dict:
        return {"fetched_at": self.fetched_at.isoformat() if self.fetched_at else None, "error": self.error, "alerts_in_feed": self.seen,
                "alerts_relevant": len(self.alerts), "outlines_loading": max(0, self.zones_missing)}


def _plain_error(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"The weather service answered with an error ({e.code})."
    if isinstance(e, (urllib.error.URLError, TimeoutError, OSError)):
        return "The weather service could not be reached from this machine."
    return f"The weather service sent something unexpected ({type(e).__name__})."


# ----------------------------------------------------------------------------- the provider
def _area(text: str, limit: int = 3) -> str:
    parts = [p.strip() for p in text.split(";") if p.strip()]
    if len(parts) <= limit:
        return ", ".join(parts)
    return ", ".join(parts[:limit]) + f" and {len(parts) - limit} more areas"


def _iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).isoformat()


class NwsProvider:
    """Writes the feed's alerts as ``Signal`` rows, on the simulated clock."""

    def __init__(self, feed: NwsFeed) -> None:
        self.feed = feed
        self._reapply: dict[int | None, int] = {}  # per company: how often its dispatcher asked for today's weather afresh

    @property
    def reapply(self) -> int:
        return self._reapply.get(tenant.company_id(), 0)

    @reapply.setter
    def reapply(self, value: int) -> None:
        if value == 0 and tenant.company_id() is None:
            self._reapply.clear()
        else:
            self._reapply[tenant.company_id()] = value

    def poll(self, db: Session, t0: datetime, t1: datetime) -> list[M.Signal]:
        st = S.sim(db)
        mark_was = st.counters.get("nws_mark")
        if not st.settings.get("real_weather", False):
            if mark_was is not None:  # just switched off: real alerts leave the run
                for s in db.scalars(select(M.Signal).where(M.Signal.source == SOURCE, M.Signal.active.is_(True))):
                    if s.end > t1:
                        s.end = t1
                    s.data = {**(s.data or {}), "ids": []}  # switching back on applies today's weather afresh
                st.counters.pop("nws_mark", None)
                S.touch(st, "counters")
            return []
        feed = self.feed
        feed.want()
        mark = f"{feed.token}:{feed.version}:{self.reapply}"
        if mark == mark_was:
            return []
        again = mark_was is not None and str(mark_was).rsplit(":", 1)[-1] != str(self.reapply)
        st.counters["nws_mark"] = mark
        S.touch(st, "counters")
        if feed.fetched_at is None:
            return []  # nothing fetched yet; signals from an earlier session wait as they are
        now = feed.clock()
        rows = db.scalars(select(M.Signal).where(M.Signal.source == SOURCE)).all()
        known: dict[str, M.Signal] = {}
        for r in rows:
            live = r.active and r.end > t1
            if again and not live:
                continue  # the dispatcher asked to apply today's weather afresh
            for i in (r.data or {}).get("ids") or []:
                if i not in known or live:
                    known[i] = r
        new: list[M.Signal] = []
        matched: set[int] = set()
        for a in list(feed.alerts.values()):
            left = (a.ends - now).total_seconds()
            if left <= 60:
                continue
            row = next((known[i] for i in [a.id, *a.refs] if i in known), None)
            if row is not None:
                matched.add(row.id)
                if not (row.active and row.end > t1):
                    continue  # it has run its course on this run's clock
                d = dict(row.data or {})
                old_ends = _when(d.get("real_ends"))
                if old_ends is not None and old_ends != a.ends:  # extended or cut short by the weather service
                    row.end = max(t1, row.end + (a.ends - old_ends))
                d.update({"nws_id": a.id, "ids": sorted({*(d.get("ids") or []), a.id, *a.refs}), "real_ends": _iso(a.ends), "headline": a.headline})
                row.data = d
                continue
            sh = feed.shape(a.id)
            if sh is None or not sh.polys:
                continue  # its outline has not arrived yet; the next refresh picks it up
            lon, lat = sh.center
            wait = max(0.0, (a.onset - now).total_seconds())
            s = M.Signal(kind="weather", label=f"{a.event}: {_area(a.area)}"[:160], start=t1 + timedelta(seconds=wait), end=t1 + timedelta(seconds=left),
                         lon=round(lon, 4), lat=round(lat, 4), radius_mi=0.0, factor=a.factor, source=SOURCE,
                         data={"nws_id": a.id, "ids": sorted({a.id, *a.refs}), "event": a.event, "severity": a.severity, "headline": a.headline,
                               "area": a.area[:400], "sender": a.sender, "real_onset": _iso(a.onset), "real_ends": _iso(a.ends), "url": a.url})
            db.add(s)
            new.append(s)
            for i in [a.id, *a.refs]:
                known[i] = s
        for r in rows:
            if r.active and r.end > t1 and r.id not in matched:
                r.end = t1  # cancelled or expired in the real world
        return new


feed = NwsFeed()
provider = NwsProvider(feed)


def use(other: NwsFeed) -> NwsFeed:
    """Swap the feed, for tests and for pointing at a recorded answer."""
    global feed
    feed = other
    provider.feed = other
    provider.reapply = 0
    return other


def covers(s: M.Signal, lon: float, lat: float) -> bool:
    """Is this point inside the real alert behind signal ``s``?"""
    sh = feed.shape((s.data or {}).get("nws_id") or "")
    return sh is not None and sh.covers(lon, lat)


def real_part(s: M.Signal) -> dict | None:
    """What the screens show about a real alert, beyond what every signal has."""
    if s.source != SOURCE:
        return None
    d = s.data or {}
    return {"event": d.get("event"), "severity": d.get("severity"), "area": d.get("area"), "headline": d.get("headline"), "sender": d.get("sender"),
            "ends": d.get("real_ends"), "url": d.get("url")}


def geojson(signals: list[M.Signal]) -> dict:
    feats = []
    for s in signals:
        sh = feed.shape((s.data or {}).get("nws_id") or "")
        if sh is None or not sh.polys:
            continue
        feats.append({"type": "Feature", "properties": {"id": s.id, "label": s.label, "factor": s.factor, "event": (s.data or {}).get("event"),
                                                        "ends": (s.data or {}).get("real_ends")},
                      "geometry": {"type": "MultiPolygon", "coordinates": [[p[4]] for p in sh.polys]}})
    return {"type": "FeatureCollection", "features": feats}
