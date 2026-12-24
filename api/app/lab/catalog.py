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


START = _num("start_day", "Starts on day", 1, 12, 3, unit="of 14", hint="Day 1 is the first Monday. Day 6 and 7 are the weekend.")
MARKUP = _num("partner_markup_pct", "Partner carriers charge more while it lasts", 0, 100, 0, 5, "%",
              "When trucks are scarce everywhere, handing a load to another carrier costs more.")

SHOCKS = {
    "storm": {
        "label": "Winter storm",
        "plain": "Every truck inside the storm crawls. Drivers run out of legal hours before they reach the dock, and deliveries slip.",
        "params": [_choice("region", "Where", {k: v[0] for k, v in STORM_REGIONS.items()}, "new_england"), START,
                   _num("hours", "Lasts", 6, 96, 48, 6, "hours"),
                   _num("speed_pct", "Speed inside the storm", 10, 85, 30, 5, "% of normal"),
                   {**MARKUP, "default": 20}],
    },
    "closure": {
        "label": "Highway closure",
        "plain": "A stretch of interstate is shut. Trucks reroute around it, which adds miles, fuel and driving hours.",
        "params": [_choice("road", "Which road", {k: v[0] for k, v in CLOSURES.items()}, "i84_hartford"), START,
                   _num("hours", "Lasts", 3, 168, 48, 3, "hours")],
    },
    "fleet_out": {
        "label": "Trucks out of service",
        "plain": "Part of the long-haul fleet is parked: a safety recall, or drivers out sick. The same freight has to move on fewer trucks.",
        "params": [_num("trucks", "Long-haul trucks parked", 2, 20, 8, 1, "of 33"), START, _num("days", "For", 1, 10, 5, 1, "days"),
                   {**MARKUP, "default": 0}],
    },
    "surge": {
        "label": "Demand surge",
        "plain": "Customers book more truckloads than usual, at short notice. More revenue is on offer if the fleet can cover it.",
        "params": [_num("pct", "Extra contract truckloads", 10, 100, 40, 5, "%"), START, _num("days", "For", 1, 10, 5, 1, "days"),
                   {**MARKUP, "default": 25}],
    },
    "fuel": {
        "label": "Diesel price spike",
        "plain": "Diesel jumps overnight and stays up. Prices already quoted to customers do not change, so the carrier absorbs it.",
        "params": [_num("dollars", "Increase per gallon", 0.25, 3.0, 1.5, 0.25, "$"), START, _num("days", "For", 1, 14, 12, 1, "days")],
    },
    "breakdowns": {
        "label": "Breakdown wave",
        "plain": "A cold snap: trucks on the road break down several times as often as normal.",
        "params": [_num("times", "Breakdowns", 2, 10, 5, 1, "times normal"), START, _num("days", "For", 1, 10, 4, 1, "days")],
    },
    "docks": {
        "label": "Dock congestion",
        "plain": "Shippers and receivers in one area are short-staffed. Every truck waits longer at their docks, which burns driver hours.",
        "params": [_choice("area", "Where", DOCK_AREAS, "BOS"), START, _num("days", "For", 1, 10, 3, 1, "days"),
                   _num("extra_min", "Extra wait at each dock", 30, 240, 90, 15, "minutes")],
    },
}


def clean_shock(body: dict | None) -> dict:
    """Validate a shock from a request and fill in defaults. Raises ValueError with a plain reason."""
    if not isinstance(body, dict) or body.get("type") not in SHOCKS:
        raise ValueError("Pick a shock: " + ", ".join(SHOCKS) + ".")
    spec = SHOCKS[body["type"]]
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
    return out


def describe(shock: dict) -> str:
    """One plain sentence for a validated shock."""
    t = shock["type"]
    day = f"day {int(shock['start_day'])}"
    if t == "storm":
        s = f"{STORM_REGIONS[shock['region']][0]} from {day} for {shock['hours']:g} hours, trucks inside at {shock['speed_pct']:g}% of normal speed"
    elif t == "closure":
        s = f"{CLOSURES[shock['road']][0]} from {day} for {shock['hours']:g} hours"
    elif t == "fleet_out":
        s = f"{int(shock['trucks'])} long-haul trucks parked from {day} for {shock['days']:g} days"
    elif t == "surge":
        s = f"{shock['pct']:g}% more contract truckloads from {day} for {shock['days']:g} days"
    elif t == "fuel":
        s = f"Diesel up ${shock['dollars']:.2f} a gallon from {day} for {shock['days']:g} days"
    elif t == "breakdowns":
        s = f"Breakdowns at {shock['times']:g} times the normal rate from {day} for {shock['days']:g} days"
    else:
        s = f"Docks in the {DOCK_AREAS[shock['area']]} run {shock['extra_min']:g} minutes behind from {day} for {shock['days']:g} days"
    if shock.get("partner_markup_pct"):
        s += f"; partner carriers charge {shock['partner_markup_pct']:g}% more while it lasts"
    return s + "."


def catalog() -> dict:
    return {"shocks": [{"type": k, **v} for k, v in SHOCKS.items()], "policies": [{"id": k, **v} for k, v in POLICIES.items()]}
