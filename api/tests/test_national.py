"""The national network: the same carrier at a few hundred trucks, to show planning at scale."""
import hashlib
import json
import time

import pytest

from app import seed


def test_the_regional_sample_is_untouched_by_the_national_option():
    a, b = seed.generate(), seed.generate(network="regional")
    assert a == b and a["network"] == "regional"
    assert len(a["tractors"]) == 62 and sum(o["mode"] == "FTL" and o.get("source") != "spot" for o in a["orders"]) == 150
    digest = lambda d: hashlib.md5(json.dumps(d, default=str, sort_keys=True).encode()).hexdigest()
    assert digest(seed.generate(seed=3)) == digest(seed.generate(seed=3))  # the same seed gives the same fortnight


def test_the_national_sample_is_about_three_times_the_size():
    d = seed.generate(network="national")
    otr = [t for t in d["tractors"] if t["role"] == "otr"]
    assert len(d["terminals"]) == 24 and len(d["tractors"]) > 180 and len(otr) > 140
    assert sum(o["mode"] == "FTL" and o.get("source") != "spot" for o in d["orders"]) == 600
    codes = {t["code"] for t in d["terminals"]}
    assert {"LAX", "DEN", "MEM", "MIA"} <= codes
    assert {t["home"] for t in otr} <= codes and {l["terminal"] for l in d["locations"]} <= codes
    assert len({x["name"] for x in d["drivers"]}) == len(d["drivers"])
    reefers = sum(t["kind"] == "reefer" for t in d["trailers"])
    assert reefers >= 0.15 * len(d["trailers"]) and len(d["trailers"]) >= len(d["tractors"])
    with pytest.raises(ValueError):
        seed.generate(network="galactic")


def test_planning_stays_fast_and_the_day_runs_at_national_size(client):
    assert client.post("/api/sim/reset", json={"network": "galactic"}).status_code == 400
    r = client.post("/api/sim/reset", json={"network": "national"})
    assert r.status_code == 200 and r.json()["network"] == "national"
    assert len(client.get("/api/fleet").json()["tractors"]) > 180
    for _ in range(3):
        assert client.post("/api/sim/step", json={"minutes": 480}).status_code == 200
    t0 = time.time()
    plan = client.post("/api/planning/ftl/run", json={"objective": {"mode": "single", "primary": "profit"}}).json()
    took = time.time() - t0
    k = plan["kpis"]
    assert plan["solve_status"] in ("optimal", "feasible") and k["contract_total"] > 50 and k["contract_served"] >= 0.85 * k["contract_total"]
    assert took < 30, f"a national plan took {took:.0f} s"
    trips = client.get("/api/trips?status=in_progress&limit=1000").json()
    assert len(trips) > 40 and len({t["tractor_id"] for t in trips}) == len(trips)
    back = client.post("/api/sim/reset", json={"network": "regional"}).json()
    assert back["network"] == "regional" and len(client.get("/api/fleet").json()["tractors"]) == 62
