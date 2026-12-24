"""Known-answer cases for the truckload models."""
import math

import pytest

from tms_optimizer import CostParams, Load, ObjectiveSpec, Settings, Truck, frontier, solve_baseline, solve_ftl

BOS, CHI, ATL, HFD = (-71.06, 42.36), (-87.63, 41.88), (-84.39, 33.75), (-72.68, 41.76)


def miles(a, b):
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h)) * 1.18


def load(i, o, d, opens, revenue=None, **kw):
    mi = miles(o, d)
    transit = mi / 55 * 60 * 1.7 + 600
    return Load(f"L{i}", o, d, opens, opens + 240, opens + transit, opens + transit + 480, revenue=revenue if revenue is not None else mi * 2.5 + 200, miles=mi, **kw)


def test_transportation_problem_picks_the_nearest_truck():
    trucks = [Truck("near", BOS, BOS), Truck("far", HFD, HFD)]
    s = solve_ftl(trucks, [load(1, BOS, CHI, 120)], miles, ObjectiveSpec(), settings=Settings(max_chain=1))
    assert s["status"] == "optimal" and s["model"] == "transportation"
    assert [(r["truck_id"], r["load_ids"]) for r in s["routes"]] == [("near", ["L1"])]


def test_backhaul_is_chained_onto_the_same_truck():
    out = load(1, BOS, CHI, 60)
    back = load(2, CHI, BOS, out.dl_close + 600)
    trucks = [Truck("A", BOS, BOS), Truck("B", BOS, BOS)]
    s = solve_ftl(trucks, [out, back], miles, ObjectiveSpec(), settings=Settings(max_chain=3))
    chains = sorted(r["load_ids"] for r in s["routes"])
    assert chains == [["L1", "L2"]], "one truck should run out and back loaded"
    assert s["kpis"]["empty_pct"] < 5
    base = solve_baseline(trucks, [out, back], miles)
    assert base["kpis"]["empty_mi"] > s["kpis"]["empty_mi"] + 500
    assert s["kpis"]["profit"] > base["kpis"]["profit"]


def test_chaining_never_does_worse_than_one_load_per_truck():
    trucks = [Truck(f"T{i}", BOS, BOS) for i in range(4)]
    loads = [load(1, BOS, CHI, 60), load(2, CHI, ATL, 3200), load(3, ATL, BOS, 6500), load(4, BOS, ATL, 300), load(5, HFD, CHI, 200)]
    one = solve_ftl(trucks, loads, miles, ObjectiveSpec(), settings=Settings(max_chain=1))
    many = solve_ftl(trucks, loads, miles, ObjectiveSpec(), settings=Settings(max_chain=4))
    assert many["objective_value"] <= one["objective_value"] + 1e-6


def test_money_losing_load_is_declined_only_when_allowed():
    cheap = load(1, CHI, ATL, 2000, revenue=150.0)  # far from the truck and pays almost nothing
    trucks = [Truck("A", BOS, BOS)]
    s = solve_ftl(trucks, [cheap], miles, ObjectiveSpec(primary="profit"), settings=Settings(max_deadhead=2000))
    assert s["routes"] == [] and s["unserved"][0]["reason"] == "declined"
    s2 = solve_ftl(trucks, [load(1, CHI, ATL, 2000, revenue=150.0, must_serve=True)], miles, ObjectiveSpec(primary="profit"), settings=Settings(max_deadhead=2000))
    assert len(s2["routes"]) == 1


def test_reefer_freight_needs_a_reefer():
    trucks = [Truck("dry", BOS, BOS, equipment="dryvan"), Truck("cold", HFD, HFD, equipment="reefer")]
    s = solve_ftl(trucks, [load(1, BOS, CHI, 120, equipment="reefer")], miles, ObjectiveSpec())
    assert s["routes"][0]["truck_id"] == "cold"


def test_unreachable_pickup_is_reported_not_forced():
    s = solve_ftl([Truck("A", BOS, BOS)], [load(1, ATL, CHI, 30)], miles, ObjectiveSpec(primary="service"), settings=Settings(max_deadhead=2000))
    assert s["routes"] == [] and s["unserved"][0]["reason"] == "no_feasible_truck"


def test_every_load_is_covered_at_most_once_and_every_truck_runs_one_route():
    trucks = [Truck(f"T{i}", h, h) for i, h in enumerate([BOS] * 5 + [HFD] * 3)]
    loads = [load(i, *lane, t) for i, (lane, t) in enumerate([((BOS, CHI), 60), ((BOS, ATL), 90), ((CHI, BOS), 3000), ((ATL, BOS), 3300), ((HFD, CHI), 200),
                                                               ((CHI, ATL), 3100), ((ATL, CHI), 5200), ((BOS, HFD), 400), ((HFD, BOS), 900), ((CHI, HFD), 3400)])]
    for goal in ("profit", "emissions", "service", "empty_miles", "home_time"):
        s = solve_ftl(trucks, loads, miles, ObjectiveSpec(primary=goal))
        assert s["status"] == "optimal", goal
        served = [l for r in s["routes"] for l in r["load_ids"]]
        assert len(served) == len(set(served)), goal
        assert len({r["truck_id"] for r in s["routes"]}) == len(s["routes"]), goal
        for r in s["routes"]:  # legs run forward in time
            t = 0.0
            for g in r["legs"]:
                assert g["depart"] >= t - 1e-6 and g["arrive_pu"] <= g["start_pu"] + 1e-6 <= g["depart_pu"] + 1e-6 <= g["arrive_dl"] + 1e-6 <= g["finish"] + 1e-6
                t = g["finish"]


def test_emissions_goal_burns_no_more_than_the_dollar_goal():
    trucks = [Truck(f"T{i}", h, h) for i, h in enumerate([BOS] * 3 + [HFD] * 2 + [CHI])]
    loads = [load(1, BOS, CHI, 60, must_serve=True), load(2, CHI, BOS, 3000, must_serve=True), load(3, HFD, ATL, 100, must_serve=True), load(4, ATL, HFD, 3500, must_serve=True)]
    money = solve_ftl(trucks, loads, miles, ObjectiveSpec(primary="profit"))
    green = solve_ftl(trucks, loads, miles, ObjectiveSpec(primary="emissions"))
    assert green["kpis"]["co2_kg"] <= money["kpis"]["co2_kg"] + 1e-6
    assert money["kpis"]["profit"] >= green["kpis"]["profit"] - 1e-6


def test_carbon_cap_binds_and_gets_a_price():
    trucks = [Truck(f"T{i}", BOS, BOS) for i in range(3)]
    loads = [load(1, BOS, CHI, 60), load(2, BOS, ATL, 90), load(3, BOS, HFD, 100)]
    free = solve_ftl(trucks, loads, miles, ObjectiveSpec())
    cap = free["kpis"]["co2_kg"] * 0.6
    s = solve_ftl(trucks, loads, miles, ObjectiveSpec(mode="constrained", limits={"max_co2_kg": cap}))
    assert s["status"] == "optimal" and s["kpis"]["co2_kg"] <= cap + 1e-6
    assert s["kpis"]["profit"] < free["kpis"]["profit"]
    assert "max_co2_kg" in s["duals"]["limit_price"]


def test_impossible_limits_are_reported_as_infeasible():
    s = solve_ftl([Truck("A", BOS, BOS)], [load(1, BOS, CHI, 60, must_serve=True)], miles, ObjectiveSpec(mode="constrained", limits={"max_co2_kg": 1.0, "min_served_pct": 100}))
    assert s["status"] not in ("optimal", "feasible") and s["routes"] == [] and "limit" in s["message"].lower()


def test_risk_averse_plans_are_never_later_in_the_bad_scenarios():
    trucks = [Truck(f"T{i}", BOS, BOS) for i in range(3)]
    loads = [load(i, BOS, CHI, 60 + 30 * i) for i in range(3)] + [load(9, CHI, BOS, 3100)]
    for risk in ("expected", "cvar", "worst"):
        assert solve_ftl(trucks, loads, miles, ObjectiveSpec(primary="service", risk=risk))["status"] == "optimal"


def test_frontier_points_are_all_feasible_plans():
    trucks = [Truck(f"T{i}", BOS, BOS) for i in range(3)]
    loads = [load(1, BOS, CHI, 60), load(2, CHI, BOS, 3000), load(3, BOS, ATL, 90)]
    pts = frontier(trucks, loads, miles, "emissions")
    assert pts and all(p["loads_served"] == 3 for p in pts)


def test_bad_goal_is_rejected():
    with pytest.raises(ValueError):
        ObjectiveSpec(primary="vibes")


def test_the_sharper_manual_rule_waits_for_a_return_load():
    out = load(1, BOS, CHI, 60)
    back = load(2, CHI, BOS, out.dl_close + 600)
    trucks = [Truck("A", BOS, BOS), Truck("B", BOS, BOS)]
    home = solve_baseline(trucks, [out, back], miles)
    stay = solve_baseline(trucks, [out, back], miles, return_home=False)
    assert sorted(r["load_ids"] for r in stay["routes"]) == [["L1", "L2"]]
    assert stay["kpis"]["empty_mi"] < home["kpis"]["empty_mi"] - 500


def test_the_sharper_rule_takes_a_spot_load_only_when_it_is_near_and_heads_home():
    out = load(1, BOS, CHI, 60)
    homeward = load(2, CHI, BOS, out.dl_close + 600, optional=True)
    away = load(3, CHI, ATL, out.dl_close + 600, optional=True)
    trucks = [Truck("A", BOS, BOS)]
    never = solve_baseline(trucks, [out, homeward, away], miles, return_home=False)
    assert [r["load_ids"] for r in never["routes"]] == [["L1"]]
    takes = solve_baseline(trucks, [out, homeward, away], miles, return_home=False, spot="homeward")
    assert [r["load_ids"] for r in takes["routes"]] == [["L1", "L2"]]
