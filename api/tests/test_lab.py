"""The what-if lab: the catalog, the fair-world provider, the summary, and one comparison end to end."""
import time

import pytest

from app.lab import catalog, summary
from app.lab.world import LabProvider, apply_surge, window


def test_catalog_lists_every_shock_with_defaults_that_validate(client):
    cat = client.get("/api/lab/catalog").json()
    assert {s["type"] for s in cat["shocks"]} == {"storm", "closure", "fleet_out", "surge", "fuel", "breakdowns", "docks"}
    assert [p["id"] for p in cat["policies"]] == ["optimizer", "out_and_back", "greedy"]
    for s in cat["shocks"]:
        clean = catalog.clean_shock({"type": s["type"]})
        assert catalog.describe(clean).endswith(".") and s["plain"]


@pytest.mark.parametrize("body,needle", [
    ({}, "Pick a shock"), ({"shock": {"type": "meteor"}}, "Pick a shock"), ({"shock": {"type": "storm", "hours": 9000}}, "between"),
    ({"shock": {"type": "storm", "region": "mars"}}, "choose one"), ({"shock": {"type": "storm", "hours": "long"}}, "number"),
    ({"shock": {"type": "fuel", "start_day": 9}, "days": 3}, "after"), ({"shock": {"type": "fuel"}, "policies": ["magic"]}, "Planning rules"),
    ({"shock": {"type": "fuel"}, "worlds": 40}, "Worlds"), ({"shock": {"type": "fuel"}, "days": 99}, "Days"),
])
def test_bad_requests_are_refused_with_a_reason(client, body, needle):
    r = client.post("/api/lab/runs", json=body)
    assert r.status_code == 400 and needle in r.json()["detail"], r.text


def test_unknown_run_is_a_404(client):
    assert client.get("/api/lab/runs/nope").status_code == 404
    assert client.delete("/api/lab/runs/nope").status_code == 404


def _schedule(shock=None, noise=0):
    from app import db as dbm
    from app import services as S

    p = LabProvider(7, noise, shock)
    with dbm.session_scope() as db:
        p._build(db, S.sim(db))
    return [(t, kind, repr(sorted(d.items()))) for t, _, kind, d in p.events]


def test_the_world_is_drawn_from_the_seed_alone(client):
    a, b = _schedule(), _schedule()
    assert a == b and len(a) > 100
    assert _schedule(noise=1) != a
    kinds = {k for _, k, _ in a}
    assert {"signal", "accident", "breakdown", "dock"} <= kinds


def test_a_shock_adds_to_the_world_without_changing_the_rest(client):
    base = _schedule()
    for shock in ({"type": "storm"}, {"type": "closure"}, {"type": "breakdowns"}, {"type": "docks"}, {"type": "fleet_out"}):
        shocked = _schedule(catalog.clean_shock(shock))
        assert len(shocked) > len(base), shock
        assert all(e in shocked for e in base), shock


def test_closure_shocks_name_real_roads(client):
    from app.geo import graph

    for label, road, lon, lat, rad in catalog.CLOSURES.values():
        assert graph().edges_named(road, lon, lat, rad), label


def test_a_surge_adds_short_notice_truckloads_inside_its_window():
    from app import seed

    ds = seed.generate(7)
    shock = catalog.clean_shock({"type": "surge", "pct": 50, "start_day": 2, "days": 4})
    t0, t1 = window(shock, ds["start"])

    def inside():
        return sum(1 for o in ds["orders"] if o["mode"] == "FTL" and o.get("source") != "spot" and t0 <= o["pickup_open"] < t1)

    before, base = len(ds["orders"]), inside()
    n = apply_surge(ds, shock)
    assert n == round(base * 0.5) > 5 and len(ds["orders"]) == before + n and inside() == base + n
    assert all(o["created_at"] <= o["pickup_open"] for o in ds["orders"])


def _arm(policy, shocked, world, margin, on_time):
    m = {k[0]: 0.0 for k in summary.METRICS}
    m.update({"margin": margin, "on_time_pct": on_time, "daily": [], "late_by_cause": {}})
    return {"policy": policy, "shocked": shocked, "world": world, "metrics": m}


def test_small_gaps_are_called_chance_and_large_ones_are_not():
    run = {"worlds": 1, "policies": ["optimizer", "out_and_back"], "arms": [
        _arm("optimizer", False, 0, 200000, 95), _arm("optimizer", True, 0, 199000, 94.6),
        _arm("out_and_back", False, 0, 150000, 95), _arm("out_and_back", True, 0, 120000, 90)]}
    s = summary.summarize(run)
    assert not s["hit"]["optimizer"]["margin"]["real"] and s["hit"]["out_and_back"]["margin"]["real"]
    assert "absorbed" in s["findings"][0]["text"]
    assert "widened" in s["findings"][1]["text"] and s["value"][0]["change"]["mean"] == 29000


def test_several_worlds_must_agree_before_a_gap_counts():
    arms = []
    for w, (o, r) in enumerate([(10000, 0), (-9000, 0), (8000, 0)]):
        arms += [_arm("optimizer", False, w, 200000, 95), _arm("optimizer", True, w, 200000 + o, 95),
                 _arm("out_and_back", False, w, 150000, 95), _arm("out_and_back", True, w, 150000 + r, 95)]
    s = summary.summarize({"worlds": 3, "policies": ["optimizer", "out_and_back"], "arms": arms})
    assert not s["hit"]["optimizer"]["margin"]["real"]  # the three worlds disagree on the direction
    assert s["value"][0]["normal"]["margin"]["real"]  # all three agree the optimizer is ahead


def test_a_narrowed_gap_and_a_losing_optimizer_are_said_plainly():
    run = {"worlds": 1, "policies": ["optimizer", "greedy"], "arms": [
        _arm("optimizer", False, 0, 200000, 95), _arm("optimizer", True, 0, 150000, 90),
        _arm("greedy", False, 0, 190000, 95), _arm("greedy", True, 0, 160000, 93)]}
    text = summary.summarize(run)["findings"][1]["text"]
    assert "narrowed" in text and "came out ahead" in text and "worse under the optimizer" in text


def test_a_two_day_comparison_runs_end_to_end_and_reuses_the_normal_fortnight(client, tmp_path, monkeypatch):
    from app.lab.jobs import lab

    monkeypatch.setattr(lab, "root", tmp_path)
    monkeypatch.setattr(lab, "_loaded", False)
    monkeypatch.setattr(lab, "runs", {})
    monkeypatch.setattr(lab, "_examples", True, raising=False)

    def finish(body):
        r = client.post("/api/lab/runs", json=body)
        assert r.status_code == 200, r.text
        rid = r.json()["id"]
        for _ in range(900):
            run = client.get(f"/api/lab/runs/{rid}").json()
            if run["status"] not in ("queued", "running"):
                return run
            time.sleep(0.5)
        raise AssertionError("the comparison did not finish")

    run = finish({"shock": {"type": "fuel", "start_day": 1, "days": 4, "dollars": 2}, "days": 2})
    assert run["status"] == "done", run["error"]
    s = run["summary"]
    cells = s["cells"]["optimizer"]
    assert cells["shock"]["cost_fuel"] > cells["normal"]["cost_fuel"] * 1.2  # diesel went from $3.85 to $5.85
    assert s["cells"]["out_and_back"]["normal"]["tl_empty_pct"] > cells["normal"]["tl_empty_pct"]  # out-and-back drives home empty
    assert len(s["findings"]) == 3 and s["daily"]["optimizer"]["shock"]
    assert client.get("/api/lab/runs").json()[0]["id"] == run["id"]
    # a second shock reuses both normal runs
    again = finish({"shock": {"type": "fuel", "start_day": 1, "days": 4, "dollars": 1}, "days": 2})
    assert again["status"] == "done"
    assert sorted(a["status"] for a in again["arms"]) == ["cached", "cached", "done", "done"]
    assert client.delete(f"/api/lab/runs/{again['id']}").status_code == 200
    assert client.get(f"/api/lab/runs/{again['id']}").status_code == 404


def test_saved_examples_cover_every_shock_and_open(client, tmp_path, monkeypatch):
    from app.lab.jobs import lab

    monkeypatch.setattr(lab, "root", tmp_path)
    monkeypatch.setattr(lab, "_loaded", False)
    monkeypatch.setattr(lab, "runs", {})
    monkeypatch.setattr(lab, "_examples", False, raising=False)
    runs = client.get("/api/lab/runs").json()
    assert {r["shock"]["type"] for r in runs if r["example"]} == set(catalog.SHOCKS)
    for r in runs:
        full = client.get(f"/api/lab/runs/{r['id']}").json()
        assert full["status"] == "done" and len(full["summary"]["findings"]) >= 3 and full["summary"]["cells"]["optimizer"]["shock"]["margin"] > 0
