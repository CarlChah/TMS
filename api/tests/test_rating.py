"""Pricing: the quote a customer sees must be explainable line by line."""
from app.rating import DEFAULT_RATES, detention_charge, rate_order


def ftl(**kw):
    return {"mode": "FTL", "miles": 900, "weight": 38000, "freight_class": 70, "equipment": "dryvan", "service": "standard", "accessorials": [],
            "origin_state": "MA", "dest_state": "IL", **kw}


def ltl(**kw):
    return {"mode": "LTL", "miles": 200, "weight": 1500, "freight_class": 70, "equipment": "dryvan", "service": "standard", "accessorials": [],
            "origin_state": "MA", "dest_state": "NJ", **kw}


def test_lines_add_up_to_the_total():
    for o in (ftl(), ftl(equipment="reefer", service="expedited", accessorials=["liftgate"]), ltl(), ltl(accessorials=["liftgate", "residential"])):
        r = rate_order(o)
        assert abs(sum(l["amount"] for l in r["lines"]) - r["total"]) < 0.01 and r["total"] > 0


def test_longer_hauls_cost_more_and_reefer_costs_extra():
    assert rate_order(ftl(miles=1200))["total"] > rate_order(ftl(miles=900))["total"]
    assert rate_order(ftl(equipment="reefer"))["total"] > rate_order(ftl())["total"]
    assert rate_order(ftl(service="expedited"))["total"] > rate_order(ftl())["total"]


def test_short_ftl_hauls_hit_the_minimum_charge():
    assert rate_order(ftl(miles=5))["lines"][0]["amount"] >= DEFAULT_RATES["ftl"]["minimum"]


def test_ltl_price_rises_with_weight_and_class_but_falls_per_pound():
    light, heavy = rate_order(ltl(weight=500))["total"], rate_order(ltl(weight=8000))["total"]
    assert heavy > light and heavy / 8000 < light / 500
    assert rate_order(ltl(freight_class=150))["total"] > rate_order(ltl(freight_class=60))["total"]


def test_unknown_accessorials_are_ignored():
    assert rate_order(ltl(accessorials=["teleport"]))["total"] == rate_order(ltl())["total"]


def test_detention_is_free_for_two_hours_then_billed():
    assert detention_charge(90) == 0
    assert detention_charge(240) > detention_charge(150) > 0
