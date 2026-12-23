"""Hours of service: the clocks must force the stops the law requires."""
from tms_optimizer.hos import FRESH, HosClock, drive, off_duty, on_duty, required_stop, transit_minutes


def test_short_drive_needs_no_stop():
    elapsed, clock, stops = drive(FRESH, 300)
    assert elapsed == 300 and stops == [] and clock.drive == 300


def test_break_after_eight_hours_of_driving():
    elapsed, clock, stops = drive(FRESH, 9 * 60)
    assert [s[0] for s in stops] == ["break"]
    assert stops[0][1] == 8 * 60 and elapsed == 9 * 60 + 30


def test_rest_after_eleven_hours_of_driving():
    elapsed, clock, stops = drive(FRESH, 12 * 60)
    assert [s[0] for s in stops] == ["break", "rest"]
    # 11 h driving + 30 min break + 10 h rest + 1 h driving
    assert elapsed == 12 * 60 + 30 + 600
    assert clock.drive == 60


def test_fourteen_hour_window_stops_a_driver_who_waited():
    c = on_duty(FRESH, 9 * 60)  # nine hours loading and waiting on duty
    assert c.shift_left() == 5 * 60
    elapsed, clock, stops = drive(c, 6 * 60)
    assert "rest" in [s[0] for s in stops]


def test_ten_hours_off_resets_the_day_but_not_the_cycle():
    c = HosClock(drive=600, window=800, since_break=100, cycle=3000)
    r = off_duty(c, 600)
    assert (r.drive, r.window, r.since_break, r.cycle) == (0, 0, 0, 3000)


def test_seventy_hour_cycle_forces_a_34_hour_restart():
    c = HosClock(cycle=70 * 60)
    assert required_stop(c) == ("restart", 34 * 60)
    assert off_duty(c, 34 * 60) == FRESH


def test_boston_to_chicago_takes_two_driving_days():
    # 985 miles at 55 mph is 17.9 h of driving: 11 h, a 10 h rest, then 6.9 h, plus two breaks' worth at most.
    hours = transit_minutes(985, 55) / 60
    assert 28 <= hours <= 29.5


def test_a_driver_never_exceeds_the_limits_on_a_week_of_driving():
    c, total = FRESH, 0.0
    for _ in range(40):
        _, c, _ = drive(c, 240)
        assert c.drive <= 11 * 60 + 1e-6 and c.window <= 14 * 60 + 1e-6 and c.cycle <= 70 * 60 + 1e-6 and c.since_break <= 8 * 60 + 1e-6
        c = on_duty(c, 45)
