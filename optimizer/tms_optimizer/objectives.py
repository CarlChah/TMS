"""What "best" means. The planner picks a goal; this turns it into numbers.

Every route carries the same measured attributes (dollars, kilograms of CO2,
late hours, empty miles, miles from home). An objective is a weight on each.

Three ways to combine goals, each taken from the network-design models:

* ``single``      one goal; the others are only tie-breakers.
* ``weighted``    a dollar blend. Emissions enter as a carbon price in $/tonne.
* ``constrained`` one goal under limits (carbon cap, on-time target, ...).
"""
from __future__ import annotations

from dataclasses import dataclass, field

GOALS = {
    "profit": {"id": "profit", "label": "Dollars", "unit": "$", "sense": "max",
               "plain": "Profit: revenue minus fuel, driver pay, tolls, equipment cost and late penalties."},
    "emissions": {"id": "emissions", "label": "Emissions", "unit": "kg CO2", "sense": "min",
                  "plain": "Kilograms of CO2 from the diesel burned, loaded and empty."},
    "service": {"id": "service", "label": "Service level", "unit": "late hours", "sense": "min",
                "plain": "Hours late at pickups and deliveries, weighted by customer priority."},
    "empty_miles": {"id": "empty_miles", "label": "Empty miles", "unit": "mi", "sense": "min",
                    "plain": "Miles driven with no freight in the trailer (deadhead)."},
    "home_time": {"id": "home_time", "label": "Driver time at home", "unit": "mi from home", "sense": "min",
                  "plain": "How far from their home terminal drivers finish the plan."},
    # aliases used by the frontier
    "co2_kg": {"id": "emissions", "label": "Emissions", "unit": "kg CO2", "sense": "min", "plain": ""},
}

BIG = 1.0e6


@dataclass
class ObjectiveSpec:
    mode: str = "single"  # single | weighted | constrained
    primary: str = "profit"
    # weighted mode: dollars per unit of each goal
    carbon_price: float = 0.0  # $ per tonne CO2
    late_cost: float = 75.0  # $ per late hour (priority weighted)
    empty_cost: float = 0.0  # extra $ per empty mile
    home_cost: float = 0.0  # $ per mile from home at the end of the plan
    limits: dict = field(default_factory=dict)  # max_co2_kg, min_on_time_pct, max_empty_pct, min_served_pct, min_profit
    allow_decline: bool | None = None  # None = default for the goal
    risk: str = "expected"  # expected | worst | cvar
    cvar_alpha: float = 0.8

    def __post_init__(self) -> None:
        if self.primary in ("co2_kg",):
            self.primary = "emissions"
        if self.primary not in ("profit", "emissions", "service", "empty_miles", "home_time"):
            raise ValueError(f"unknown goal {self.primary!r}")
        if self.mode not in ("single", "weighted", "constrained"):
            raise ValueError(f"unknown mode {self.mode!r}")
        if self.risk not in ("expected", "worst", "cvar"):
            raise ValueError(f"unknown risk measure {self.risk!r}")

    def allows_decline(self) -> bool:
        if self.allow_decline is not None:
            return self.allow_decline
        return self.mode == "weighted" or self.primary == "profit"

    def coefficients(self, cost) -> dict[str, float]:
        """Weight on each route attribute in the minimised objective."""
        pull = cost.home_pull * (cost.per_mile() + cost.fuel_price / cost.mpg_empty)
        if self.mode == "weighted":
            return {"profit": -1.0, "late_weighted": self.late_cost, "co2_kg": self.carbon_price / 1000.0,
                    "empty_mi": self.empty_cost, "home_mi": pull + self.home_cost}
        tie = 1e-4  # the other goals only break ties
        if self.primary == "profit":
            return {"profit": -1.0, "late_weighted": cost.late_per_hour, "home_mi": pull}
        if self.primary == "emissions":
            # ending far from home means empty miles, and CO2, later
            return {"co2_kg": 1.0, "home_mi": cost.home_pull * cost.co2_per_gallon / cost.mpg_empty, "profit": -tie, "late_weighted": tie * 50}
        if self.primary == "service":
            return {"late_weighted": 100.0, "profit": -tie * 10, "home_mi": tie}
        if self.primary == "empty_miles":
            return {"empty_mi": 1.0, "home_mi": cost.home_pull, "profit": -tie, "late_weighted": tie * 50}
        return {"home_mi": 1.0, "profit": -tie * 10, "late_weighted": tie * 50}

    def late_weight(self, cost) -> float:
        return self.coefficients(cost).get("late_weighted", 0.0)

    def unserved_penalty(self, revenue: float, cost, must_serve: bool = False, priority: int = 1) -> float:
        if must_serve or not self.allows_decline():
            return BIG * (1 + 0.1 * priority)
        return cost.decline_pct * revenue * (0.5 + 0.5 * priority)

    def as_dict(self) -> dict:
        return {"mode": self.mode, "primary": self.primary, "carbon_price": self.carbon_price, "late_cost": self.late_cost,
                "empty_cost": self.empty_cost, "home_cost": self.home_cost, "limits": dict(self.limits),
                "allow_decline": self.allows_decline(), "risk": self.risk, "cvar_alpha": self.cvar_alpha}

    @staticmethod
    def from_dict(d: dict | None) -> "ObjectiveSpec":
        d = dict(d or {})
        keys = ("mode", "primary", "carbon_price", "late_cost", "empty_cost", "home_cost", "limits", "allow_decline", "risk", "cvar_alpha")
        clean = {k: d[k] for k in keys if k in d and d[k] is not None}
        clean["limits"] = {k: v for k, v in (clean.get("limits") or {}).items() if v is not None and v != ""}
        return ObjectiveSpec(**clean)
