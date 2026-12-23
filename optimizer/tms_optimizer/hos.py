"""Hours of service: the US federal limits on a truck driver's day.

The rules modelled (property-carrying drivers, 49 CFR 395):

* 11 hours of driving at most after 10 consecutive hours off duty.
* A 14-hour window: no driving after the 14th hour since coming on duty.
* A 30-minute break after 8 cumulative hours of driving.
* 70 hours on duty in 8 days; 34 consecutive hours off restarts that count.

Simplification: the 70-hour count is kept as a running total that only a
34-hour restart clears, where the real rule rolls off the oldest day. This is
conservative: it never allows a plan the real rule would forbid.

The same functions serve the planner (how long will this trip really take?)
and the live simulation (when must this driver stop?).
"""
from __future__ import annotations

from dataclasses import dataclass, replace

DRIVE_LIMIT = 11 * 60
WINDOW_LIMIT = 14 * 60
BREAK_AFTER = 8 * 60
BREAK_LEN = 30
REST_LEN = 10 * 60
CYCLE_LIMIT = 70 * 60
RESTART_LEN = 34 * 60


@dataclass(frozen=True)
class HosClock:
    """Minutes used against each limit."""

    drive: float = 0.0  # driving since the last 10-hour rest
    window: float = 0.0  # elapsed since coming on duty after the last rest
    since_break: float = 0.0  # driving since the last 30-minute break
    cycle: float = 0.0  # on-duty minutes in the 70-hour cycle

    def drive_left(self) -> float:
        """Minutes of driving available before any stop is required."""
        return max(0.0, min(DRIVE_LIMIT - self.drive, WINDOW_LIMIT - self.window,
                            BREAK_AFTER - self.since_break, CYCLE_LIMIT - self.cycle))

    def shift_left(self) -> float:
        """Driving minutes left before a 10-hour rest (ignores the 30-minute break)."""
        return max(0.0, min(DRIVE_LIMIT - self.drive, WINDOW_LIMIT - self.window, CYCLE_LIMIT - self.cycle))

    def as_dict(self) -> dict:
        return {"drive": round(self.drive, 1), "window": round(self.window, 1),
                "since_break": round(self.since_break, 1), "cycle": round(self.cycle, 1)}

    @staticmethod
    def from_dict(d: dict | None) -> "HosClock":
        d = d or {}
        return HosClock(d.get("drive", 0.0), d.get("window", 0.0), d.get("since_break", 0.0), d.get("cycle", 0.0))


FRESH = HosClock()


def required_stop(c: HosClock) -> tuple[str, float] | None:
    """The stop a driver must take before driving again, if any: (kind, minutes)."""
    if c.cycle >= CYCLE_LIMIT - 1e-6:
        return ("restart", RESTART_LEN)
    if c.drive >= DRIVE_LIMIT - 1e-6 or c.window >= WINDOW_LIMIT - 1e-6:
        return ("rest", REST_LEN)
    if c.since_break >= BREAK_AFTER - 1e-6:
        return ("break", BREAK_LEN)
    return None


def off_duty(c: HosClock, minutes: float) -> HosClock:
    """Time off duty. Long enough rests reset the clocks."""
    if minutes >= RESTART_LEN - 1e-6:
        return FRESH
    if minutes >= REST_LEN - 1e-6:
        return HosClock(0.0, 0.0, 0.0, c.cycle)
    if minutes >= BREAK_LEN - 1e-6:
        # A break does not pause the 14-hour window.
        return replace(c, since_break=0.0, window=c.window + minutes) if c.window > 0 else c
    return replace(c, window=c.window + minutes) if c.window > 0 else c


def on_duty(c: HosClock, minutes: float) -> HosClock:
    """Working but not driving (loading, unloading, waiting at a dock)."""
    since = 0.0 if minutes >= BREAK_LEN else c.since_break  # 30 min not driving counts as the break
    return HosClock(c.drive, c.window + minutes, since, c.cycle + minutes)


def wait(c: HosClock, minutes: float) -> HosClock:
    """Idle time before an appointment. The driver rests whenever the wait is long enough."""
    return off_duty(c, minutes)


def drive(c: HosClock, minutes: float) -> tuple[float, HosClock, list[tuple[str, float, float]]]:
    """Drive ``minutes`` of wheel time, inserting every legally required stop.

    Returns (elapsed minutes, clock afterwards, stops) where each stop is
    (kind, minutes of driving completed when it starts, length in minutes).
    """
    elapsed, done, stops = 0.0, 0.0, []
    remaining = float(minutes)
    guard = 0
    while remaining > 1e-6:
        guard += 1
        if guard > 500:
            raise RuntimeError("hours-of-service loop did not converge")
        stop = required_stop(c)
        if stop:
            kind, length = stop
            stops.append((kind, done, length))
            elapsed += length
            c = off_duty(c, length)
            continue
        step = min(remaining, c.drive_left())
        c = HosClock(c.drive + step, c.window + step, c.since_break + step, c.cycle + step)
        elapsed += step
        done += step
        remaining -= step
    return elapsed, c, stops


def transit_minutes(miles: float, mph: float, c: HosClock = FRESH) -> float:
    """Elapsed minutes to cover ``miles`` including required stops."""
    return drive(c, miles / mph * 60.0)[0]
