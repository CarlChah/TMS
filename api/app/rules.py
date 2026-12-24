"""Business rules a carrier can set in its workbook: what it charges, what things cost it, and how it plans.

Each rule here changes how the TMS behaves. A rule the engine could not honour is not offered: driver hour
limits, for one, are the federal hours-of-service rules and are fixed in ``tms_optimizer.hos``.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from .rating import DEFAULT_RATES


@dataclass(frozen=True)
class Rule:
    name: str
    group: str  # Prices | Costs | Planning | Service promises
    kind: str  # float | int | bool | choice
    default: object
    help: str
    target: tuple  # where it lands: ("cost", key) | ("rate", *path) | ("setting", key) | ("promise", key) | ("special", name)
    lo: float | None = None
    hi: float | None = None
    choices: tuple = ()


def _r(name, group, kind, default, help, target, lo=None, hi=None, choices=()) -> Rule:
    return Rule(name, group, kind, default, help, target, lo, hi, choices)


P, C, PL, SV = "Prices", "Costs", "Planning", "Service promises"
RULES: list[Rule] = [
    # ---- what the carrier charges
    _r("ftl_headhaul_per_mile", P, "float", 2.85, "Truckload price per mile leaving your home states.", ("rate", "ftl", "headhaul_per_mile"), 0.5, 15),
    _r("ftl_backhaul_per_mile", P, "float", 2.05, "Truckload price per mile coming back into your home states.", ("rate", "ftl", "backhaul_per_mile"), 0.5, 15),
    _r("ftl_regional_per_mile", P, "float", 3.40, "Truckload price per mile for runs that stay inside your home states.", ("rate", "ftl", "regional_per_mile"), 0.5, 15),
    _r("ftl_cross_per_mile", P, "float", 2.35, "Truckload price per mile between two places outside your home states.", ("rate", "ftl", "cross_per_mile"), 0.5, 15),
    _r("ftl_minimum_charge", P, "float", 650.0, "The least a truckload is billed, in dollars.", ("rate", "ftl", "minimum"), 0, 5000),
    _r("reefer_per_mile", P, "float", 0.28, "Extra per mile for a refrigerated trailer.", ("rate", "ftl", "reefer_per_mile"), 0, 3),
    _r("ftl_expedited_pct", P, "float", 18.0, "Percent added to a truckload for expedited service.", ("rate", "ftl", "expedited_pct"), 0, 200),
    _r("fuel_surcharge_base_price", P, "float", 1.20, "Diesel price at which the fuel surcharge is zero. Above it, customers pay the difference per mile.", ("rate", "fsc_base_price"), 0, 10),
    _r("ltl_base_per_cwt", P, "float", 16.0, "LTL price per 100 pounds (cwt, hundredweight) before distance and freight class.", ("rate", "ltl", "base_cwt"), 1, 200),
    _r("ltl_per_mile_per_cwt", P, "float", 0.036, "Added to the LTL price per 100 pounds for each mile.", ("rate", "ltl", "per_mile_cwt"), 0, 1),
    _r("ltl_minimum_charge", P, "float", 165.0, "The least an LTL shipment is billed, in dollars.", ("rate", "ltl", "minimum"), 0, 2000),
    _r("ltl_fuel_surcharge_pct", P, "float", 24.0, "Fuel surcharge on LTL, as a percent of the base charge.", ("rate", "ltl", "fsc_pct"), 0, 100),
    _r("ltl_expedited_pct", P, "float", 25.0, "Percent added to an LTL shipment for guaranteed service.", ("rate", "ltl", "expedited_pct"), 0, 200),
    _r("liftgate_charge", P, "float", 85.0, "Charge when the truck needs a liftgate.", ("rate", "accessorials", "liftgate", "amount"), 0, 2000),
    _r("residential_charge", P, "float", 110.0, "Charge for a residential delivery.", ("rate", "accessorials", "residential", "amount"), 0, 2000),
    _r("inside_delivery_charge", P, "float", 95.0, "Charge for carrying freight inside.", ("rate", "accessorials", "inside", "amount"), 0, 2000),
    _r("appointment_charge", P, "float", 35.0, "Charge for a delivery appointment.", ("rate", "accessorials", "appointment", "amount"), 0, 2000),
    _r("hazmat_charge", P, "float", 120.0, "Charge for hazardous materials.", ("rate", "accessorials", "hazmat", "amount"), 0, 2000),
    _r("detention_free_minutes", P, "float", 120.0, "Minutes a dock may hold a truck before detention is billed.", ("rate", "detention", "free_min"), 0, 600),
    _r("detention_per_hour", P, "float", 75.0, "Detention charge per hour after the free time.", ("rate", "detention", "per_hour"), 0, 500),
    # ---- what running the fleet costs
    _r("fuel_price", C, "float", 3.85, "Diesel, dollars per gallon. Sets fuel cost and the fuel surcharge customers pay.", ("special", "fuel_price"), 1, 15),
    _r("mpg_loaded", C, "float", 6.0, "Miles per gallon with a full trailer.", ("cost", "mpg_full"), 3, 12),
    _r("mpg_empty", C, "float", 7.8, "Miles per gallon running empty.", ("cost", "mpg_empty"), 3, 14),
    _r("driver_cost_per_mile", C, "float", 0.62, "What the planner assumes a driver costs per mile. Actual pay comes from the drivers sheet.", ("cost", "driver_per_mile"), 0.1, 3),
    _r("equipment_cost_per_mile", C, "float", 0.38, "Tractor and trailer wear, tyres and maintenance per mile.", ("cost", "equipment_per_mile"), 0, 3),
    _r("toll_per_mile", C, "float", 0.04, "Average tolls per mile.", ("cost", "toll_per_mile"), 0, 1),
    _r("overhead_per_truck_day", C, "float", 95.0, "Fixed cost of owning a truck for a day: insurance, lease, office.", ("cost", "overhead_per_truck_day"), 0, 1000),
    _r("terminal_handling_per_cwt", C, "float", 0.85, "Cost to move 100 pounds across an LTL dock.", ("cost", "terminal_handling_per_cwt"), 0, 10),
    _r("late_penalty_per_hour", C, "float", 75.0, "What an hour late is worth to you, in dollars. The planner trades it against miles.", ("cost", "late_per_hour"), 0, 1000),
    _r("highway_mph", C, "float", 55.0, "Average highway speed, including fuel stops and slowdowns.", ("cost", "mph"), 35, 75),
    _r("city_mph", C, "float", 32.0, "Average speed on city pickup and delivery routes.", ("cost", "city_mph"), 10, 55),
    # ---- how the carrier plans
    _r("planning_goal", PL, "choice", "profit", "What the planner optimises: profit, emissions, service (fewest late hours), empty_miles or home_time.",
       ("special", "planning_goal"), choices=("profit", "emissions", "service", "empty_miles", "home_time")),
    _r("carbon_price_per_tonne", PL, "float", 0.0, "Dollars charged against each tonne of CO2 when the goal is profit. Zero ignores emissions.", ("special", "carbon_price"), 0, 2000),
    _r("ltl_goal", PL, "choice", "profit", "What the LTL linehaul plan optimises: profit, emissions or service.", ("setting", "ltl_goal"), choices=("profit", "emissions", "service")),
    _r("speed_policy", PL, "choice", "standard", "Cruising speed: eco (slower, about 7% less fuel), standard or fast.", ("setting", "speed_policy"), choices=("eco", "standard", "fast")),
    _r("autopilot", PL, "bool", True, "yes: the TMS plans and dispatches by itself. no: it waits for a dispatcher.", ("setting", "autopilot")),
    _r("use_partner_carriers", PL, "bool", True, "yes: truckloads no truck of yours can cover go to a partner carrier instead of being turned down.", ("setting", "broker_overflow")),
    _r("partner_max_loss_pct", PL, "float", 6.0, "Do not hand a load to a partner if their price is more than this percent above what the customer pays.", ("setting", "broker_max_loss_pct"), 0, 100),
    _r("autopilot_cost_limit", PL, "float", 600.0, "On autopilot, fixes to a disruption that cost up to this many dollars are applied without asking.", ("setting", "autopilot_cost_limit"), 0, 100000),
    _r("max_loads_per_truck_plan", PL, "int", 4, "Most loads the planner chains onto one truck in one plan. 1 means no planned backhauls.", ("setting", "ftl_max_chain"), 1, 5),
    _r("planning_horizon_hours", PL, "int", 60, "How far ahead the truckload planner looks.", ("setting", "ftl_horizon_hours"), 24, 96),
    _r("replan_every_hours", PL, "float", 4.0, "How often the autopilot re-plans truckloads.", ("setting", "replan_hours"), 1, 24),
    _r("simulate_disruptions", PL, "bool", True, "yes: the simulator invents traffic, weather, breakdowns and dock delays.", ("setting", "random_signals")),
    # ---- what the carrier promises customers
    _r("ftl_delivery_slack_pct", SV, "float", 30.0, "For a truckload with no delivery window, promise this percent more than the bare driving time.", ("promise", "ftl_slack_pct"), 5, 200),
    _r("ltl_next_day_miles", SV, "float", 260.0, "LTL shipments going this far or less are promised next day; further ones the day after.", ("promise", "ltl_next_day_miles"), 0, 1000),
]
BY_NAME = {r.name: r for r in RULES}


def defaults() -> dict:
    return {r.name: r.default for r in RULES}


def apply(values: dict) -> dict:
    """Turn rule values into the pieces of a dataset: rates, cost overrides, operating settings and promises."""
    rates = copy.deepcopy(DEFAULT_RATES)
    costs: dict = {}
    settings: dict = {}
    promise: dict = {}
    goal, carbon = values.get("planning_goal", "profit"), float(values.get("carbon_price_per_tonne", 0.0) or 0.0)
    for name, v in values.items():
        rule = BY_NAME[name]
        kind, *path = rule.target
        if kind == "rate":
            node = rates
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = v
        elif kind == "cost":
            costs[path[0]] = v
        elif kind == "setting":
            settings[path[0]] = v
        elif kind == "promise":
            promise[path[0]] = v
        elif path[0] == "fuel_price":
            costs["fuel_price"] = v
            rates["diesel_price"] = v  # the surcharge follows the price at the pump
    if "planning_goal" in values or carbon > 0:
        if carbon > 0 and goal == "profit":
            settings["objective"] = {"mode": "weighted", "primary": "profit", "carbon_price": carbon}
        else:
            settings["objective"] = {"mode": "single", "primary": goal}
    return {"rates": rates, "costs": costs, "settings": settings, "promise": promise}


def spec() -> list[dict]:
    return [{"name": r.name, "group": r.group, "kind": r.kind, "default": r.default, "help": r.help, "choices": list(r.choices), "lo": r.lo, "hi": r.hi} for r in RULES]
