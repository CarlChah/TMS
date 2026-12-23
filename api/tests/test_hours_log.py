"""The 70-hour rule counts the last eight days, so old hours fall away without a restart."""
from datetime import datetime, timedelta

from tms_optimizer.hos import HosClock, off_duty, on_duty

from app import planning


class FakeDriver:
    def __init__(self):
        self.hos = {"drive": 0.0, "window": 0.0, "since_break": 0.0, "cycle": 0.0}
        self.status, self.off_since = "driving", None


def work_day(d, day, hours):
    t = day.replace(hour=7)
    for _ in range(int(hours * 2)):
        c = planning.load_clock(d, t)
        d.__dict__["_cycle_loaded"] = c.cycle
        c = on_duty(c, 30)
        t += timedelta(minutes=30)
        planning.save_clock(d, HosClock(0.0, 0.0, 0.0, c.cycle), t)
    return t


def test_hours_older_than_eight_days_drop_out():
    d, day0 = FakeDriver(), datetime(2027, 1, 11)
    for k in range(12):
        end = work_day(d, day0 + timedelta(days=k), 8)
        assert planning.load_clock(d, end).cycle <= 8 * 8 * 60 + 1e-6
    assert abs(planning.load_clock(d, end).cycle - 8 * 8 * 60) < 1e-6
    assert len(d.hos["log"]) <= 8
    # a week later nothing from that stretch still counts
    assert planning.load_clock(d, end + timedelta(days=9)).cycle == 0.0


def test_a_restart_clears_the_log():
    d, day0 = FakeDriver(), datetime(2027, 1, 11)
    for k in range(5):
        end = work_day(d, day0 + timedelta(days=k), 10)
    assert planning.load_clock(d, end).cycle == 50 * 60
    c = planning.load_clock(d, end)
    d.__dict__["_cycle_loaded"] = c.cycle
    c = off_duty(c, 34 * 60)
    assert c.cycle == 0.0
    planning.save_clock(d, c, end + timedelta(hours=34))
    assert planning.load_clock(d, end + timedelta(hours=35)).cycle == 0.0
