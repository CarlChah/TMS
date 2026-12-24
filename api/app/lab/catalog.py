"""The shocks a user can pick, written so the screen can build its form from this file."""
from __future__ import annotations

POLICIES = {
    "optimizer": {"label": "Optimizer", "plain": "The planner from the Planning screen re-solves the truckload plan every few hours and chains loads into backhauls."},
    "out_and_back": {"label": "Out-and-back rule", "plain": "First come, first served: the nearest free truck takes the load, delivers it and drives home empty. "
                     "The same yardstick the Planning screen uses."},
    "greedy": {"label": "Nearest-truck dispatcher", "plain": "A sharper manual rule: the nearest free truck takes the load and then waits where it delivered, "
               "so it picks up a return load when one is nearby, including a close load-board offer that heads home."},
}

STORM_REGIONS = {
    "new_england": ("Nor'easter over southern New England", -71.8, 42.0, 150),
    "i90_ny": ("Lake-effect snow along I-90 in upstate New York", -76.2, 43.0, 170),
    "pennsylvania": ("Ice storm across central Pennsylvania", -77.5, 40.8, 140),
    "ohio_valley": ("Blizzard over Ohio and Indiana", -84.0, 40.6, 190),
    "southeast": ("Ice storm across the Carolinas and north Georgia", -82.5, 34.5, 200),
    "texas": ("Ice storm in north Texas", -97.0, 33.0, 170),
}

CLOSURES = {
    "i84_hartford": ("I-84 closed at Hartford", "I-84", -72.68, 41.76, 24),
    "i90_masspike": ("I-90 (Mass Pike) closed west of Worcester", "I-90", -72.1, 42.2, 26),
    "i95_newhaven": ("I-95 closed at New Haven", "I-95", -72.93, 41.31, 22),
    "i81_harrisburg": ("I-81 closed at Harrisburg", "I-81", -76.88, 40.3, 28),
    "i80_pennsylvania": ("I-80 closed in central Pennsylvania", "I-80", -77.6, 41.0, 45),
}

DOCK_AREAS = {
    "BOS": "Boston area", "EWR": "Newark and New York area", "HFD": "Hartford area", "CHI": "Chicago", "ATL": "Atlanta", "DAL": "Dallas",
}


def _choice(key, label, options, default):
    return {"key": key, "label": label, "type": "choice", "options": [{"value": k, "label": v} for k, v in options.items()], "default": default}


def _num(key, label, lo, hi, default, step=1, unit="", hint=""):
    return {"key": key, "label": label, "type": "number", "min": lo, "max": hi, "step": step, "default": default, "unit": unit, "hint": hint}


START = _num("start_day", "Starts on day", 1, 12, 3, unit="of 14", hint="Day 1 is the first day of the data.")
MARKUP = _num("partner_markup_pct", "Partner carriers charge more while it lasts", 0, 100, 0, 5, "%",
              "When trucks are scarce everywhere, handing a load to another carrier costs more.")
# What the shocks are fitted to when nothing else is said: the regional sample carrier.
SAMPLE = {"presets": True, "places": [], "otr": 33, "days": 14}


def build(ctx: dict | None = None) -> dict:
    """The shocks, fitted to one carrier.

    ``ctx`` says what the carrier looks like: ``places`` (its main terminals, each with ``code``, ``city``,
    ``lon``, ``lat`` and the ``road`` that can be closed there), ``otr`` (long-haul trucks), ``days`` (length
    of its data) and ``presets`` (whether the named Northeast storms and roads of the sample apply).
    """
    ctx = ctx or SAMPLE
    places, days, otr = ctx.get("places") or [], int(ctx.get("days") or 14), max(1, int(ctx.get("otr") or 1))
    last = max(1, days - 2)
    start = {**START, "max": last, "default": min(3, last), "unit": f"of {days}"}
    span = lambda default: _num("days", "For", 1, max(1, min(14, days)), min(default, max(1, days - 1)), 1, "days")  # noqa: E731
    hours = lambda lo, default, step: _num("hours", "Lasts", lo, min(168, days * 24), min(default, days * 24), step, "hours")  # noqa: E731
    storms = {k: v[0] for k, v in STORM_REGIONS.items()} if ctx.get("presets") else {}
    storms.update({f"at:{p['code']}": f"Winter storm over {p['city']}" for p in places})
    roads = {k: v[0] for k, v in CLOSURES.items()} if ctx.get("presets") else {}
    roads.update({f"at:{p['code']}": f"{p['road']} closed at {p['city']}" for p in places if p.get("road")})
    docks = dict(DOCK_AREAS) if ctx.get("presets") else {}
    docks.update({f"at:{p['code']}": f"{p['city']} area" for p in places})
    most = max(1, min(60, int(otr * 0.6)))
    out = {
        "storm": {
            "label": "Winter storm",
            "plain": "Every truck inside the storm crawls. Drivers run out of legal hours before they reach the dock, and deliveries slip.",
            "params": [_choice("region", "Where", storms, next(iter(storms), "")), start, hours(6, 48, 6),
                       _num("speed_pct", "Speed inside the storm", 10, 85, 30, 5, "% of normal"), {**MARKUP, "default": 20}],
        },
        "closure": {
            "label": "Highway closure",
            "plain": "A stretch of interstate is shut. Trucks reroute around it, which adds miles, fuel and driving hours.",
            "params": [_choice("road", "Which road", roads, next(iter(roads), "")), start, hours(3, 48, 3)],
        },
        "fleet_out": {
            "label": "Trucks out of service",
            "plain": "Part of the long-haul fleet is parked: a safety recall, or drivers out sick. The same freight has to move on fewer trucks.",
            "params": [_num("trucks", "Long-haul trucks parked", 1, most, max(1, min(most, round(otr * 0.25))), 1, f"of {otr}"), start, span(5),
                       {**MARKUP, "default": 0}],
        },
        "surge": {
            "label": "Demand surge",
            "plain": "Customers book more truckloads than usual, at short notice. More revenue is on offer if the fleet can cover it.",
            "params": [_num("pct", "Extra contract truckloads", 10, 100, 40, 5, "%"), start, span(5), {**MARKUP, "default": 25}],
        },
        "fuel": {
            "label": "Diesel price spike",
            "plain": "Diesel jumps overnight and stays up. Prices already quoted to customers do not change, so the carrier absorbs it.",
            "params": [_num("dollars", "Increase per gallon", 0.25, 3.0, 1.5, 0.25, "$"), start, span(12)],
        },
        "breakdowns": {
            "label": "Breakdown wave",
            "plain": "A cold snap: trucks on the road break down several times as often as normal.",
            "params": [_num("times", "Breakdowns", 2, 10, 5, 1, "times normal"), start, span(4)],
        },
        "docks": {
            "label": "Dock congestion",
            "plain": "Shippers and receivers in one area are short-staffed. Every truck waits longer at their docks, which burns driver hours.",
            "params": [_choice("area", "Where", docks, next(iter(docks), "")), start, span(3),
                       _num("extra_min", "Extra wait at each dock", 30, 240, 90, 15, "minutes")],
        },
    }
    # a shock with nowhere to happen is not offered (a carrier with no interstate near any terminal has no closure to pick)
    if "otr" in ctx and int(ctx["otr"] or 0) < 2:
        out.pop("fleet_out")  # no long-haul trucks to park
    return {k: v for k, v in out.items() if all(p["type"] != "choice" or p["options"] for p in v["params"])}


SHOCKS = build()
WHERE = {"storm": "region", "closure": "road", "docks": "area"}


def clean_shock(body: dict | None, ctx: dict | None = None) -> dict:
    """Validate a shock from a request and fill in defaults. Raises ValueError with a plain reason.

    A place chosen from the carrier's own terminals is written into the result as ``place``, so the
    run needs nothing but the shock itself.
    """
    shocks = build(ctx)
    if not isinstance(body, dict) or body.get("type") not in shocks:
        raise ValueError("Pick a shock: " + ", ".join(shocks) + ".")
    spec = shocks[body["type"]]
    out = {"type": body["type"]}
    for p in spec["params"]:
        v = body.get(p["key"], p["default"])
        if p["type"] == "choice":
            if v not in [o["value"] for o in p["options"]]:
                raise ValueError(f"{p['label']}: choose one of " + ", ".join(o["value"] for o in p["options"]) + ".")
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError(f"{p['label']} must be a number.")
            if not p["min"] <= v <= p["max"]:
                raise ValueError(f"{p['label']} must be between {p['min']} and {p['max']}.")
        out[p["key"]] = v
    key = WHERE.get(out["type"])
    if key and str(out[key]).startswith("at:"):
        p = next(x for x in (ctx or SAMPLE)["places"] if x["code"] == out[key][3:])
        label = next(o["label"] for prm in spec["params"] if prm["key"] == key for o in prm["options"] if o["value"] == out[key])
        out["place"] = {"label": label, "city": p["city"], "lon": p["lon"], "lat": p["lat"], "road": p.get("road") or ""}
    return out


def describe(shock: dict) -> str:
    """One plain sentence for a validated shock."""
    t = shock["type"]
    day = f"day {int(shock['start_day'])}"
    place = shock.get("place") or {}
    if t == "storm":
        s = f"{place.get('label') or STORM_REGIONS[shock['region']][0]} from {day} for {shock['hours']:g} hours, trucks inside at {shock['speed_pct']:g}% of normal speed"
    elif t == "closure":
        s = f"{place.get('label') or CLOSURES[shock['road']][0]} from {day} for {shock['hours']:g} hours"
    elif t == "fleet_out":
        s = f"{int(shock['trucks'])} long-haul trucks parked from {day} for {shock['days']:g} days"
    elif t == "surge":
        s = f"{shock['pct']:g}% more contract truckloads from {day} for {shock['days']:g} days"
    elif t == "fuel":
        s = f"Diesel up ${shock['dollars']:.2f} a gallon from {day} for {shock['days']:g} days"
    elif t == "breakdowns":
        s = f"Breakdowns at {shock['times']:g} times the normal rate from {day} for {shock['days']:g} days"
    else:
        s = f"Docks in the {place.get('label') or DOCK_AREAS[shock['area']]} run {shock['extra_min']:g} minutes behind from {day} for {shock['days']:g} days"
    if shock.get("partner_markup_pct"):
        s += f"; partner carriers charge {shock['partner_markup_pct']:g}% more while it lasts"
    return s.replace(" for 1 days", " for 1 day").replace(" for 1 hours", " for 1 hour") + "."


def catalog(ctx: dict | None = None) -> dict:
    return {"shocks": [{"type": k, **v} for k, v in build(ctx).items()], "policies": [{"id": k, **v} for k, v in POLICIES.items()]}
