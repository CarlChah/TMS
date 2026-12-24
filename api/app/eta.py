"""Arrival times that improve from the carrier's own past trips, with a likely range.

The plain estimate ("how far is left, at what speed, plus the planned dock time and the
legal rest stops") is always computed first. This module adds what history teaches:

1. **Driving time.** For every finished leg the carrier knows the planned minutes and
   the minutes the driver actually drove. The ratio of the two is learned by trip kind
   and leg length. It is a ratio of sums pulled toward 1 when there are few legs behind
   it, so a handful of unusual trips cannot swing the estimate, and a kind of leg never
   seen before is left at the plain estimate.
2. **Dock time.** The same for time spent at a stop against the planned time, by kind
   of stop and by place, plus how much of an early arrival is really spent waiting for
   the appointment.
3. **The range.** Every arrival time shown is kept and later marked against what
   happened. The spread of those misses, by how far ahead the forecast looked, gives the
   band that 8 arrivals in 10 fell inside (a split-conformal interval).

Nothing here reads the simulator's settings. It sees only what a carrier's own records
hold: times, places, miles and planned figures.
A company with no finished trips gets the plain estimate and no range.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import db as dbm
from . import models as M
from . import services as S

BUCKETS = [30, 60, 120, 240, 480, 960]  # minutes ahead; the last bucket is "more than 16 hours"
BUCKET_LABELS = ["Under 30 min", "30 to 60 min", "1 to 2 h", "2 to 4 h", "4 to 8 h", "8 to 16 h", "Over 16 h"]
BANDS = [5, 15, 50, 150, 400]  # leg length in miles
BAND_LABELS = ["under 5 mi", "5 to 15 mi", "15 to 50 mi", "50 to 150 mi", "150 to 400 mi", "over 400 mi"]
EARLY = [10, 20, 30, 45, 60, 90, 120, 180]  # minutes early at a stop
KIND_LABELS = {"ftl": "Truckload", "pnd": "Local pickup and delivery", "linehaul": "Linehaul", "reposition": "Empty repositioning"}
COVER = 0.8  # share of arrivals the range is built to hold
MIN_SPREAD = 30  # marked forecasts needed in a group before a range is shown
MAX_LEGS = 20000  # most recent legs learned from
KEEP_RESID = 600  # most recent marked forecasts per group behind the range
CLIP = 3.0  # one leg counts for at most this many times its plan


def bucket(minutes: float) -> int:
    return bisect_right(BUCKETS, max(0.0, minutes))


def band(miles: float) -> int:
    return bisect_right(BANDS, miles)


def early_bucket(minutes: float) -> int:
    return bisect_right(EARLY, minutes)


class Ratio:
    """Actual over expected as a ratio of sums, pulled toward ``prior`` by ``k`` imaginary average observations."""

    __slots__ = ("n", "act", "exp")

    def __init__(self) -> None:
        self.n, self.act, self.exp = 0, 0.0, 0.0

    def add(self, actual: float, expected: float) -> None:
        if expected <= 0:
            return
        self.n += 1
        self.act += min(actual, CLIP * expected)
        self.exp += expected

    def value(self, prior: float = 1.0, k: float = 10.0) -> float:
        if self.n == 0:
            return prior
        mean = self.exp / self.n
        return (self.act + k * prior * mean) / (self.exp + k * mean)


def _get(d: dict, key) -> Ratio:
    r = d.get(key)
    if r is None:
        r = d[key] = Ratio()
    return r


class Model:
    """Everything learned for one company. Empty until ``fit`` is given history."""

    def __init__(self) -> None:
        self.n_legs = 0
        self.n_marked = 0
        self.fitted_at: datetime | None = None
        self.by_band: dict = {}  # (kind, band)
        self.dock_kind: dict = {}  # (kind, stop kind)
        self.dock_place: dict = {}  # place
        self.wait: dict = {}  # (kind, early bucket)
        self.resid: dict = {}  # (kind, bucket) -> sorted minutes late against the learned estimate
        self.resid_all: dict = {}  # bucket -> the same over every kind

    # ------------------------------------------------------------------ fitting
    def fit(self, legs: list, marked: list, at: datetime | None = None) -> "Model":
        """``legs`` are EtaLeg rows (or anything with the same fields); ``marked`` are (kind, bucket, minutes late)."""
        self.__init__()
        self.fitted_at = at
        self.n_legs = len(legs)
        drive = [g for g in legs if g.plan_min >= 0.5 and g.drive_min > 0]
        for g in drive:
            _get(self.by_band, (g.trip_kind, band(g.miles))).add(g.drive_min, g.plan_min)
        docks = [g for g in legs if g.dwell_plan > 0 and g.stay_min > 0]
        on_time = [g for g in docks if g.early_min <= 5]
        for g in on_time:
            _get(self.dock_kind, (g.trip_kind, g.stop_kind)).add(g.stay_min, g.dwell_plan)
        for g in on_time:
            _get(self.dock_place, g.place).add(g.stay_min, g.dwell_plan * self._dock_kind(g.trip_kind, g.stop_kind))
        for g in docks:
            if g.early_min > 5:
                waited = g.stay_min - self.dock_minutes(g.trip_kind, g.stop_kind, g.place, g.dwell_plan)
                r = _get(self.wait, (g.trip_kind, early_bucket(g.early_min)))
                r.n += 1
                r.act += max(-g.early_min, min(1.2 * g.early_min, waited))
                r.exp += g.early_min
        for kind, b, late in marked:
            self.resid.setdefault((kind, b), []).append(late)
            self.resid_all.setdefault(b, []).append(late)
        for d in (self.resid, self.resid_all):
            for key in d:
                d[key] = sorted(d[key][-KEEP_RESID:])
        self.n_marked = len(marked)
        return self

    # ------------------------------------------------------------------ the pieces
    def _band(self, kind: str, miles: float) -> float:
        r = self.by_band.get((kind, band(miles)))
        return r.value(1.0, 10.0) if r else 1.0

    def _dock_kind(self, kind: str, stop_kind: str) -> float:
        r = self.dock_kind.get((kind, stop_kind))
        return r.value(1.0, 10.0) if r else 1.0

    # ------------------------------------------------------------------ what the engine asks
    def leg_minutes(self, kind: str, plan_min: float, miles: float) -> float:
        """Driving minutes for a leg that has not started."""
        return plan_min * self._band(kind, miles)

    def dock_minutes(self, kind: str, stop_kind: str, place: int, dwell_plan: float) -> float:
        r = self.dock_place.get(place)
        return dwell_plan * self._dock_kind(kind, stop_kind) * (r.value(1.0, 8.0) if r else 1.0)

    def wait_share(self, kind: str, early_min: float, prior: float) -> float:
        """The share of an early arrival spent waiting for the appointment to open."""
        if early_min <= 5:
            return prior
        r = self.wait.get((kind, early_bucket(early_min)))
        if r is None or r.n == 0:
            return prior
        k = 2.0
        return max(0.0, min(1.0, (r.act + k * prior * r.exp / r.n) / (r.exp + k * r.exp / r.n)))

    def spread(self, kind: str, minutes_ahead: float) -> tuple[float, float] | None:
        """Minutes to add to an estimate for the early and late ends of the likely range."""
        b = bucket(minutes_ahead)
        xs = self.resid.get((kind, b))
        if xs is None or len(xs) < MIN_SPREAD:
            xs = self.resid_all.get(b)
        if xs is None or len(xs) < MIN_SPREAD:
            return None
        tail = (1 - COVER) / 2
        n = len(xs)
        # the conformal correction: take the quantile a little further out, by 1/(n+1)
        lo = xs[max(0, int((n + 1) * tail) - 1)]
        hi = xs[min(n - 1, int(-(-(n + 1) * (1 - tail) // 1)) - 1)]
        return (min(lo, 0.0), max(hi, 0.0))

    # ------------------------------------------------------------------ for the screen
    def lessons(self, limit: int = 8) -> list[dict]:
        """The largest things learned, in plain words."""
        out = []

        def add(weight: float, text: str, n: int, ratio: float, group: str) -> None:
            out.append({"weight": weight, "text": text, "n": n, "ratio": round(ratio, 3), "group": group})

        def word(r: float, slow: str = "longer than planned", fast: str = "shorter than planned") -> str:
            return f"{abs(r - 1) * 100:.0f}% {slow if r > 1 else fast}"

        for (kind, b), r in self.by_band.items():
            v = r.value()
            if abs(v - 1) >= 0.02 and r.n >= 10:
                add(abs(v - 1) * r.exp, f"{KIND_LABELS.get(kind, kind)} legs of {BAND_LABELS[b]} take {word(v)} to drive.", r.n, v, "driving")
        for (kind, sk), r in self.dock_kind.items():
            v = r.value()
            if abs(v - 1) >= 0.02:
                what = {"pickup": "pickups", "delivery": "deliveries", "terminal": "terminal stops", "relocate": "yard stops"}.get(sk, sk)
                add(abs(v - 1) * r.exp, f"{KIND_LABELS.get(kind, kind)} {what} take {word(v)} at the dock.", r.n, v, "dock time")
        for kind in sorted({k for k, _ in self.wait}):
            if kind == "ftl":
                continue  # truckload docks hold to the appointment already in the plain estimate
            hit = [(eb, r) for (k, eb), r in sorted(self.wait.items()) if k == kind and r.n >= 8
                   and self.wait_share(kind, (EARLY[eb - 1] if eb else 5) + 1, 0.0) >= 0.5]
            if hit:
                eb = hit[0][0]
                n, act, exp = sum(r.n for _, r in hit), sum(r.act for _, r in hit), sum(r.exp for _, r in hit)
                share = max(0.0, min(1.0, act / exp)) if exp else 0.0
                add(act, f"{KIND_LABELS.get(kind, kind)} trucks that arrive more than {EARLY[eb - 1] if eb else 5} minutes early wait for the appointment "
                         f"(about {share * 100:.0f}% of the early time).", n, share, "waiting")
        out.sort(key=lambda x: -x["weight"])
        for o in out:
            del o["weight"]
        return out[:limit]


# ---------------------------------------------------------------------- reading and writing history
def load(db: Session, at: datetime | None = None) -> Model:
    """Fit a model from everything this company has recorded so far."""
    legs = db.scalars(select(M.EtaLeg).order_by(M.EtaLeg.id.desc()).limit(MAX_LEGS)).all()
    rows = db.execute(select(M.EtaCheck.trip_kind, M.EtaCheck.bucket, M.EtaCheck.learned, M.EtaCheck.actual)
                      .where(M.EtaCheck.actual.is_not(None)).order_by(M.EtaCheck.actual, M.EtaCheck.id)).all()
    marked = [(k, b, (actual - learned).total_seconds() / 60.0) for k, b, learned, actual in rows]
    return Model().fit(legs, marked, at)


def count_legs(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(M.EtaLeg)) or 0


def scoreboard(db: Session, since: datetime | None = None) -> dict:
    """How the plain and the learned estimate did on arrivals that have since happened.

    Every row was written before its truck arrived, so this is a test on trips the method had not seen.
    Forecasts made before there was any history are left out: there the two estimates are the same by definition.
    """
    q = select(M.EtaCheck).where(M.EtaCheck.actual.is_not(None), M.EtaCheck.history > 0)
    if since is not None:
        q = q.where(M.EtaCheck.made >= since)
    rows = db.scalars(q).all()
    return score(rows)


def score(rows: list) -> dict:
    def summary(rs: list) -> dict:
        n = len(rs)
        if not n:
            return {"n": 0}
        eb = [(r.actual - r.base).total_seconds() / 60.0 for r in rs]
        el = [(r.actual - r.learned).total_seconds() / 60.0 for r in rs]
        ranged = [r for r in rs if r.lo is not None and r.hi is not None]
        inside = sum(1 for r in ranged if r.lo <= r.actual <= r.hi)
        width = sum((r.hi - r.lo).total_seconds() / 60.0 for r in ranged) / len(ranged) if ranged else None
        mae_b, mae_l = sum(abs(x) for x in eb) / n, sum(abs(x) for x in el) / n
        med = lambda xs: sorted(abs(x) for x in xs)[n // 2]
        big = lambda xs: sum(1 for x in xs if abs(x) > 120)
        return {"n": n, "base_mae": round(mae_b, 1), "learned_mae": round(mae_l, 1), "base_bias": round(sum(eb) / n, 1), "learned_bias": round(sum(el) / n, 1),
                "base_typical": round(med(eb), 1), "learned_typical": round(med(el), 1), "base_over_2h": big(eb), "learned_over_2h": big(el),
                "gain_pct": round((1 - mae_l / mae_b) * 100, 1) if mae_b > 0 else 0.0,
                "base_within_15": round(sum(1 for x in eb if abs(x) <= 15) / n * 100, 1), "learned_within_15": round(sum(1 for x in el if abs(x) <= 15) / n * 100, 1),
                "ranged": len(ranged), "inside_pct": round(inside / len(ranged) * 100, 1) if ranged else None, "width_min": round(width, 1) if width is not None else None}

    by_bucket = []
    for b, label in enumerate(BUCKET_LABELS):
        s = summary([r for r in rows if r.bucket == b])
        if s["n"]:
            by_bucket.append({"bucket": b, "label": label, **s})
    by_kind = []
    for k in sorted({r.trip_kind for r in rows}):
        by_kind.append({"kind": k, "label": KIND_LABELS.get(k, k), **summary([r for r in rows if r.trip_kind == k])})
    return {"all": summary(rows), "by_bucket": by_bucket, "by_kind": by_kind, "cover_target_pct": COVER * 100}


def clamp_range(eta: datetime, lo_hi: tuple[float, float] | None, now: datetime) -> tuple[datetime | None, datetime | None]:
    if lo_hi is None:
        return None, None
    lo = max(now, eta + timedelta(minutes=lo_hi[0]))
    return lo, max(lo, eta + timedelta(minutes=lo_hi[1]))


# ---------------------------------------------------------------------- API
router = APIRouter(prefix="/api/eta", tags=["arrival times"])


@router.get("")
def overview():
    """What has been learned about arrival times so far, and how the learned estimate has done against the plain one."""
    with dbm.session_scope() as db:
        st = S.sim(db)
        m = load(db, st.now)
        waiting = db.scalar(select(func.count()).select_from(M.EtaCheck).where(M.EtaCheck.actual.is_(None))) or 0
        return {"enabled": bool(st.settings.get("learned_eta", True)), "now": st.now.isoformat(), "legs": m.n_legs, "marked": m.n_marked, "waiting": waiting,
                "min_for_range": MIN_SPREAD, "score": scoreboard(db), "last_3_days": scoreboard(db, st.now - timedelta(days=3))["all"],
                "lessons": m.lessons(10), "bucket_labels": BUCKET_LABELS}
