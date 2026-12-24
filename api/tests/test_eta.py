"""Learned arrival times: the learner itself, what it is allowed to see, and the whole loop through the API."""
import inspect
from datetime import datetime, timedelta
from types import SimpleNamespace

from app import eta

T0 = datetime(2027, 1, 11, 8, 0)


def leg(kind="pnd", miles=10.0, plan=20.0, drive=20.0, stop_kind="delivery", place=1, dwell=30.0, stay=30.0, early=0.0, at=T0):
    return SimpleNamespace(trip_kind=kind, stop_kind=stop_kind, place=place, lon=-71.0, lat=42.3, miles=miles, depart=at, arrive=at, leave=at,
                           drive_min=drive, plan_min=plan, dwell_plan=dwell, early_min=early, stay_min=stay)


def test_no_history_means_the_plain_estimate_and_no_range():
    m = eta.Model()
    assert m.leg_minutes("ftl", 120.0, 110.0) == 120.0
    assert m.dock_minutes("ftl", "pickup", 5, 60.0) == 60.0
    assert m.wait_share("pnd", 90.0, 0.0) == 0.0 and m.wait_share("ftl", 90.0, 1.0) == 1.0
    assert m.spread("ftl", 200.0) is None
    assert m.lessons() == []


def test_a_few_odd_trips_barely_move_the_estimate_and_many_move_it_fully():
    few = eta.Model().fit([leg(drive=40.0)] * 2, [])  # two legs that took twice the plan
    many = eta.Model().fit([leg(drive=24.0)] * 400, [])  # four hundred that took 20% longer
    assert 20.0 < few.leg_minutes("pnd", 20.0, 10.0) < 24.0
    assert abs(many.leg_minutes("pnd", 20.0, 10.0) - 24.0) < 0.2
    # what was learned about short local legs says nothing about a kind or length of leg never seen
    assert many.leg_minutes("pnd", 100.0, 80.0) == 100.0
    assert many.leg_minutes("ftl", 20.0, 10.0) == 20.0


def test_one_freak_leg_counts_for_at_most_three_times_its_plan():
    m = eta.Model().fit([leg(drive=20.0)] * 30 + [leg(drive=2000.0)], [])
    assert m.leg_minutes("pnd", 20.0, 10.0) < 22.0


def test_dock_time_is_learned_by_kind_of_stop_and_by_place():
    legs = [leg(place=1, stay=30.0)] * 60 + [leg(place=2, stay=60.0)] * 60
    m = eta.Model().fit(legs, [])
    slow, quick, unseen = (m.dock_minutes("pnd", "delivery", p, 30.0) for p in (2, 1, 99))
    assert slow > unseen > quick and slow > 50 and quick < 35
    assert abs(unseen - 45.0) < 2  # a new dock gets the average for that kind of stop


def test_waiting_for_the_appointment_is_learned_from_early_arrivals():
    on_time = [leg(stay=30.0)] * 50
    waits = [leg(early=100.0, stay=130.0)] * 20  # arrived 100 minutes early and stayed 100 minutes longer
    rolls = [leg(early=15.0, stay=30.0)] * 20  # a little early and taken straight away
    m = eta.Model().fit(on_time + waits + rolls, [])
    assert m.wait_share("pnd", 100.0, 0.0) > 0.85
    assert m.wait_share("pnd", 15.0, 0.0) < 0.1


def test_the_range_comes_from_past_misses_and_needs_enough_of_them():
    b = eta.bucket(100.0)
    assert eta.Model().fit([], [("pnd", b, 5.0)] * (eta.MIN_SPREAD - 1)).spread("pnd", 100.0) is None
    misses = [("pnd", b, float(x)) for x in range(-20, 80)]  # one hundred forecasts, from 20 min early to 79 late
    m = eta.Model().fit([], misses)
    lo, hi = m.spread("pnd", 100.0)
    inside = sum(1 for _, _, x in misses if lo <= x <= hi)
    assert 80 <= inside <= 86 and lo < 0 < hi
    assert m.spread("ftl", 100.0) == (lo, hi)  # a kind with no record of its own borrows everyone's
    assert m.spread("pnd", 2000.0) is None  # nothing is known about forecasts that far ahead


def test_the_learner_cannot_see_the_simulator():
    """It may read the carrier's records only: no signal generator, no engine, no random numbers."""
    import ast

    tree = ast.parse(inspect.getsource(eta))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.update(f"{node.module or ''}.{a.name}".lstrip(".") for a in node.names)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
    assert names == {"__future__.annotations", "bisect.bisect_right", "datetime.datetime", "datetime.timedelta", "fastapi.APIRouter", "sqlalchemy.func",
                     "sqlalchemy.select", "sqlalchemy.orm.Session", "db", "models", "services"}, names
    cols = set(c.name for c in __import__("app.models", fromlist=["x"]).EtaLeg.__table__.columns)
    assert cols == {"id", "company_id", "trip_kind", "stop_kind", "place", "lon", "lat", "miles", "depart", "arrive", "leave", "drive_min", "plan_min",
                    "dwell_plan", "early_min", "stay_min"}


def run(client, minutes):
    left = minutes
    while left > 0:
        r = client.post("/api/sim/step", json={"minutes": min(left, 720)})
        assert r.status_code == 200, r.text
        left -= 720


def test_learning_through_the_api_from_nothing(client, anon):
    first = client.get("/api/eta").json()
    assert first["enabled"] and first["legs"] == 0 and first["score"]["all"]["n"] == 0 and first["lessons"] == []
    run(client, 36 * 60)  # Monday 05:00 to Tuesday 17:00
    e = client.get("/api/eta").json()
    assert e["legs"] > 120 and e["marked"] > 120
    s = e["score"]["all"]
    assert s["n"] > 100 and s["base_mae"] > 0 and s["learned_mae"] > 0
    assert s["learned_mae"] <= s["base_mae"] * 1.05, s  # on these unseen arrivals learning must not make things worse
    assert s["ranged"] > 50 and 65 <= s["inside_pct"] <= 97, s
    assert e["lessons"] and all(l["text"].endswith(".") for l in e["lessons"])
    # the range reaches the screens: live map, trip detail
    trips = [t for t in client.get("/api/trips?limit=1000").json() if t["status"] == "in_progress"]
    assert trips
    ranged = 0
    for t in trips:
        for st in client.get(f"/api/trips/{t['id']}").json()["stops"]:
            if st["status"] == "pending":
                assert st["eta"] and st["eta_base"]
                if st["eta_lo"]:
                    ranged += 1
                    assert st["eta_lo"] <= st["eta"] <= st["eta_hi"] or st["eta_lo"] <= st["eta_hi"]
    assert ranged > 0
    assert any(t["next"] and t["next"].get("eta_lo") for t in client.get("/api/live").json()["trucks"])

    # switching it off: plain estimate everywhere, nothing more recorded
    assert client.patch("/api/sim/settings", json={"learned_eta": "yes"}).status_code == 400
    assert client.patch("/api/sim/settings", json={"learned_eta": False}).status_code == 200
    run(client, 120)
    off = client.get("/api/eta").json()
    assert not off["enabled"] and off["legs"] == e["legs"]
    for t in [t for t in client.get("/api/trips?limit=1000").json() if t["status"] == "in_progress"][:10]:
        for st in client.get(f"/api/trips/{t['id']}").json()["stops"]:
            if st["status"] == "pending":
                assert st["eta"] == st["eta_base"] and st["eta_lo"] is None

    # history belongs to the run: a restart replays the same days, so keeping it would be marking its own homework
    assert client.post("/api/sim/reset", json={}).status_code == 200
    again = client.get("/api/eta").json()
    assert again["legs"] == 0 and again["marked"] == 0


def test_one_company_never_learns_from_another(client):
    from fastapi.testclient import TestClient

    from app import main

    run(client, 14 * 60)
    assert client.get("/api/eta").json()["legs"] > 0
    other = TestClient(main.app)
    r = other.post("/api/auth/guest")
    other.headers["Authorization"] = "Bearer " + r.json()["token"]
    assert other.get("/api/eta").json()["legs"] == 0
    for role_path in ("/api/eta",):
        assert TestClient(main.app).get(role_path).status_code == 401
