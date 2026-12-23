"""Known-answer cases for LTL load building and local routing."""
from tms_optimizer.ltl import Group, LinehaulParams, PndParams, PndStop, linehaul_all_direct, solve_linehaul, solve_pnd

T = ["BOS", "ALB", "HFD", "EWR"]
D = {("BOS", "ALB"): 170, ("BOS", "HFD"): 100, ("BOS", "EWR"): 220, ("ALB", "HFD"): 110, ("ALB", "EWR"): 150, ("HFD", "EWR"): 120}
MILES = {**D, **{(b, a): v for (a, b), v in D.items()}, **{(t, t): 0 for t in T}}


def test_small_lanes_are_combined_through_the_hub():
    # Two light shipments out of Albany. Direct needs two trailers; via Boston they share one.
    groups = [Group("ALB", "HFD", 3000, 3, 1), Group("ALB", "EWR", 3000, 3, 1), Group("BOS", "HFD", 20000, 12, 4), Group("BOS", "EWR", 20000, 12, 4)]
    s = solve_linehaul(groups, MILES, LinehaulParams(late_penalty=0))
    base = linehaul_all_direct(groups, MILES)
    assert s["status"] == "optimal"
    assert s["kpis"]["trailers"] < base["trailers"]
    assert s["kpis"]["total_cost"] < base["total_cost"]
    assert {a["path"] for a in s["assignments"] if a["origin"] == "ALB"} == {"hub"}


def test_full_trailers_run_direct():
    groups = [Group("ALB", "EWR", 40000, 24, 9)]
    s = solve_linehaul(groups, MILES)
    assert s["assignments"][0]["path"] == "direct" and s["kpis"]["trailers"] == 1


def test_trailer_capacity_is_respected_on_every_lane():
    groups = [Group("BOS", "EWR", 15000, 9, 3) for i in range(5)] + [Group("HFD", "EWR", 9000, 6, 2)]
    s = solve_linehaul(groups, MILES, LinehaulParams(max_trailers=6))
    for lane in s["lanes"]:
        assert lane["weight"] <= 42000 * lane["trailers"] + 1e-6 and lane["pallets"] <= 26 * lane["trailers"] + 1e-6
    assert sum(a["shipments"] for a in s["assignments"] if a["path"] != "hold") == 17


def test_no_tractor_means_the_freight_is_held():
    groups = [Group("ALB", "EWR", 5000, 4, 2)]
    s = solve_linehaul(groups, MILES, tractors={"ALB": 0, "BOS": 0, "HFD": 0, "EWR": 0})
    assert s["assignments"][0]["path"] == "hold" and s["kpis"]["held"] == 2


def grid(n):
    pts = [(0, 0)] + [((i % 5) * 4 - 8, (i // 5) * 4 + 2) for i in range(n)]
    return [[abs(a[0] - b[0]) + abs(a[1] - b[1]) for b in pts] for a in pts]


def test_city_routes_respect_capacity_and_windows():
    stops = [PndStop(f"S{i}", "delivery" if i % 2 else "pickup", 2500, 2, 8 * 60, 16 * 60) for i in range(14)]
    s = solve_pnd(stops, grid(14), PndParams(vehicles=3, time_limit=2))
    assert s["status"] in ("optimal", "feasible") and not s["dropped"]
    seen = [x["stop_id"] for r in s["routes"] for x in r["stops"]]
    assert sorted(seen) == sorted(x.id for x in stops)
    for r in s["routes"]:
        assert r["deliver_weight"] <= 24000 and r["pickup_weight"] <= 24000
        assert all(x["arrive"] <= 16 * 60 + 90 for x in r["stops"])
        assert r["end"] <= 17.5 * 60 + 1e-6


def test_stops_that_cannot_fit_are_dropped_not_forced():
    stops = [PndStop(f"S{i}", "delivery", 9000, 6, 8 * 60, 16 * 60) for i in range(6)]  # 54,000 lb on one 24,000 lb truck
    s = solve_pnd(stops, grid(6), PndParams(vehicles=1, time_limit=2))
    assert len(s["dropped"]) >= 3
    assert all(r["deliver_weight"] <= 24000 for r in s["routes"])


def test_no_stops_is_an_empty_plan():
    assert solve_pnd([], [[0]])["routes"] == []
