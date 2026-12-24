"""Full-truckload planning: which truck hauls which load, and in what order.

Two model families from the network-optimization course are used.

**Transportation problem.** Trucks are the sources (supply 1 each), loads are the
customers (demand 1 each) and the lane cost is the empty drive to the pickup plus
the loaded trip. One load per truck. This is ``max_chain=1``.

**Transshipment problem.** A truck that delivers a load does not vanish: it
flows on, to another pickup (a *backhaul*), to a wait, or home. On a network
whose nodes are places at times, flow in equals flow out at every node, loaded
arcs earn revenue and empty arcs only cost. That is the backhaul planner.

The transshipment model is solved in its *path* form: every column is one
truck's whole route through the time-space network (a chain of loads), built
by simulating the trip minute by minute so hours-of-service rest, dock time and
time windows are exact. The master problem then picks one path per truck so
every load is hauled at most once. This is the Dantzig-Wolfe / column form of
the same flow model, and HiGHS solves it to proven optimality over the
generated columns.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable

from .hos import FRESH, REST_LEN, HosClock, drive, off_duty, on_duty, wait
from .lp import Model
from .objectives import GOALS, ObjectiveSpec

Point = tuple[float, float]
DistFn = Callable[[Point, Point], float]


@dataclass
class CostParams:
    fuel_price: float = 3.85  # $ per gallon of diesel
    mpg_empty: float = 7.8
    mpg_full: float = 6.0  # at full_weight
    full_weight: float = 44000.0
    driver_per_mile: float = 0.62
    equipment_per_mile: float = 0.38  # maintenance, tires, depreciation
    toll_per_mile: float = 0.04
    co2_per_gallon: float = 10.18  # kg CO2 per gallon of diesel (EPA)
    mph: float = 55.0
    late_per_hour: float = 75.0  # service penalty in the dollar objective
    decline_pct: float = 0.12  # goodwill cost of turning a load down, share of its revenue
    home_pull: float = 0.35  # share of the empty trip home charged for ending away

    def mpg(self, weight: float, factor: float = 1.0) -> float:
        w = max(0.0, min(1.0, weight / self.full_weight))
        return (self.mpg_empty - (self.mpg_empty - self.mpg_full) * w) * factor

    def gallons(self, miles: float, weight: float = 0.0, factor: float = 1.0) -> float:
        return miles / self.mpg(weight, factor)

    def per_mile(self) -> float:
        return self.driver_per_mile + self.equipment_per_mile + self.toll_per_mile


@dataclass
class Truck:
    id: str
    pos: Point
    home: Point
    available: float = 0.0  # minutes from the plan's time zero
    clock: HosClock = FRESH
    equipment: str = "dryvan"  # dryvan | reefer
    kind: str = "sleeper"  # sleeper | daycab
    mpg_factor: float = 1.0
    driver_per_mile: float | None = None
    label: str = ""


@dataclass
class Load:
    id: str
    pickup: Point
    drop: Point
    pu_open: float
    pu_close: float
    dl_open: float
    dl_close: float
    revenue: float
    miles: float | None = None  # loaded miles; computed when missing
    weight: float = 30000.0
    equipment: str = "dryvan"
    priority: int = 2  # 1 standard, 2 preferred, 3 key account
    pu_dwell: float = 60.0
    dl_dwell: float = 60.0
    must_serve: bool = False
    optional: bool = False  # a spot-market offer: free to leave, no penalty
    label: str = ""


@dataclass
class Settings:
    max_chain: int = 4
    max_deadhead: float = 450.0  # miles of empty drive allowed to reach a pickup
    max_late_pickup: float = 120.0  # minutes
    max_late_delivery: float = 480.0
    first_k: int = 24  # candidate first loads per truck
    next_k: tuple[int, ...] = (6, 4, 3)
    max_columns: int = 60000
    time_limit: float = 20.0
    mip_gap: float = 1e-4
    scenarios: tuple[tuple[float, float], ...] = ((0.6, 1.0), (0.3, 1.12), (0.1, 1.35))  # (probability, travel-time multiplier)
    daycab_radius: float = 260.0


@dataclass
class Leg:
    load_id: str
    deadhead_mi: float
    loaded_mi: float
    depart: float
    arrive_pu: float
    start_pu: float
    depart_pu: float
    arrive_dl: float
    start_dl: float
    finish: float
    late_pu: float
    late_dl: float
    rests: int = 0

    def as_dict(self) -> dict:
        return {k: (round(v, 1) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


@dataclass
class Path:
    truck: int
    loads: tuple[int, ...]
    legs: list[Leg]
    attrs: dict[str, float]
    scen_late: list[float] = field(default_factory=list)  # weighted late hours per scenario
    end: Point = (0.0, 0.0)


def _equip_ok(truck: Truck, load: Load) -> bool:
    return load.equipment == "dryvan" or truck.equipment == load.equipment


class Simulator:
    """Exact trip timing with hours of service, shared by every planner."""

    def __init__(self, dist: DistFn, cost: CostParams, settings: Settings):
        self.dist, self.cost, self.s = dist, cost, settings
        self._cache: dict[tuple[Point, Point], float] = {}

    def d(self, a: Point, b: Point) -> float:
        k = (a, b)
        v = self._cache.get(k)
        if v is None:
            v = self._cache[k] = float(self.dist(a, b))
        return v

    def loaded_miles(self, load: Load) -> float:
        return load.miles if load.miles is not None else self.d(load.pickup, load.drop)

    def step(self, pos: Point, t: float, clock: HosClock, load: Load, mult: float = 1.0):
        """Run one load from a state. Returns (leg, new position, time, clock)."""
        mph = self.cost.mph / mult
        dh = self.d(pos, load.pickup)
        el, clock, st1 = drive(clock, dh / mph * 60.0)
        arrive_pu = t + el
        if arrive_pu < load.pu_open:
            clock = wait(clock, load.pu_open - arrive_pu)
        start_pu = max(arrive_pu, load.pu_open)
        clock = on_duty(clock, load.pu_dwell)
        depart_pu = start_pu + load.pu_dwell
        lm = self.loaded_miles(load)
        el, clock, st2 = drive(clock, lm / mph * 60.0)
        arrive_dl = depart_pu + el
        if arrive_dl < load.dl_open:
            clock = wait(clock, load.dl_open - arrive_dl)
        start_dl = max(arrive_dl, load.dl_open)
        clock = on_duty(clock, load.dl_dwell)
        finish = start_dl + load.dl_dwell
        leg = Leg(load.id, dh, lm, t, arrive_pu, start_pu, depart_pu, arrive_dl, start_dl, finish,
                  max(0.0, arrive_pu - load.pu_close), max(0.0, arrive_dl - load.dl_close),
                  sum(1 for s in st1 + st2 if s[0] != "break"))
        return leg, load.drop, finish, clock

    def leg_attrs(self, truck: Truck, load: Load, leg: Leg) -> dict[str, float]:
        c = self.cost
        gal = c.gallons(leg.deadhead_mi, 0.0, truck.mpg_factor) + c.gallons(leg.loaded_mi, load.weight, truck.mpg_factor)
        miles = leg.deadhead_mi + leg.loaded_mi
        dpm = truck.driver_per_mile if truck.driver_per_mile is not None else c.driver_per_mile
        late_h = (leg.late_pu + leg.late_dl) / 60.0
        return {
            "revenue": load.revenue,
            "fuel_cost": gal * c.fuel_price,
            "driver_cost": miles * dpm,
            "equipment_cost": miles * c.equipment_per_mile,
            "toll_cost": miles * c.toll_per_mile,
            "gallons": gal,
            "co2_kg": gal * c.co2_per_gallon,
            "loaded_mi": leg.loaded_mi,
            "empty_mi": leg.deadhead_mi,
            "late_hours": late_h,
            "late_weighted": late_h * load.priority,
            "late_stops": float(leg.late_pu > 1.0) + float(leg.late_dl > 1.0),
            "stops": 2.0,
            "loads": 1.0,
        }

    def home_leg(self, truck: Truck, pos: Point, clock: HosClock) -> tuple[float, float, HosClock, int]:
        """Empty drive home: (miles, elapsed minutes, clock, 10-hour rests needed)."""
        mi = self.d(pos, truck.home)
        el, clock, stops = drive(clock, mi / self.cost.mph * 60.0)
        return mi, el, clock, sum(1 for s in stops if s[0] != "break")


def _finish_attrs(sim: Simulator, truck: Truck, attrs: dict[str, float], pos: Point, extra_empty: float = 0.0) -> dict[str, float]:
    a = dict(attrs)
    c = sim.cost
    if extra_empty:
        gal = c.gallons(extra_empty, 0.0, truck.mpg_factor)
        dpm = truck.driver_per_mile if truck.driver_per_mile is not None else c.driver_per_mile
        a["fuel_cost"] += gal * c.fuel_price
        a["driver_cost"] += extra_empty * dpm
        a["equipment_cost"] += extra_empty * c.equipment_per_mile
        a["toll_cost"] += extra_empty * c.toll_per_mile
        a["gallons"] += gal
        a["co2_kg"] += gal * c.co2_per_gallon
        a["empty_mi"] += extra_empty
    a["cost"] = a["fuel_cost"] + a["driver_cost"] + a["equipment_cost"] + a["toll_cost"]
    a["home_mi"] = sim.d(pos, truck.home)
    a["ends_home"] = float(a["home_mi"] <= 60.0)
    a["profit"] = a["revenue"] - a["cost"]
    return a


def _add(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0.0) + v
    return out


def enumerate_paths(trucks: list[Truck], loads: list[Load], sim: Simulator) -> tuple[list[Path], dict]:
    """Generate the columns: feasible load chains for every truck."""
    s = sim.s
    ks = [s.first_k] + list(s.next_k)
    scale = 1.0
    for _attempt in range(6):
        paths: list[Path] = []
        over = False
        for ti, truck in enumerate(trucks):
            daycab = truck.kind == "daycab"

            def candidates(pos, t, clock, used, depth):
                out = []
                for li, load in enumerate(loads):
                    if li in used or not _equip_ok(truck, load):
                        continue
                    dh = sim.d(pos, load.pickup)
                    if dh > s.max_deadhead:
                        continue
                    if daycab and (sim.d(truck.home, load.pickup) > s.daycab_radius or sim.d(truck.home, load.drop) > s.daycab_radius):
                        continue
                    if t + dh / sim.cost.mph * 60.0 > load.pu_close + s.max_late_pickup:
                        continue
                    leg, npos, nt, nclock = sim.step(pos, t, clock, load)
                    if leg.late_pu > s.max_late_pickup or leg.late_dl > s.max_late_delivery:
                        continue
                    if daycab:
                        # A day cab has no bunk: the driver must be home before the shift runs out.
                        _, _, _, rests = sim.home_leg(truck, npos, nclock)
                        if leg.rests or rests:
                            continue
                    wait_cost = max(0.0, load.pu_open - leg.arrive_pu) / 60.0 * 8.0
                    out.append((dh * sim.cost.per_mile() + wait_cost + (leg.late_pu + leg.late_dl), li, leg, npos, nt, nclock))
                out.sort(key=lambda x: x[0])
                k = max(1, int(ks[min(depth, len(ks) - 1)] * scale))
                return out[:k]

            def extend(pos, t, clock, used, legs, attrs, depth):
                nonlocal over
                if depth >= s.max_chain or over:
                    return
                for _, li, leg, npos, nt, nclock in candidates(pos, t, clock, used, depth):
                    load = loads[li]
                    nattrs = _add(attrs, sim.leg_attrs(truck, load, leg))
                    nlegs = legs + [leg]
                    nused = used + (li,)
                    if daycab:
                        mi, _, _, _ = sim.home_leg(truck, npos, nclock)
                        final = _finish_attrs(sim, truck, nattrs, truck.home, extra_empty=mi)
                        end = truck.home
                    else:
                        final = _finish_attrs(sim, truck, nattrs, npos)
                        end = npos
                    paths.append(Path(ti, nused, nlegs, final, end=end))
                    if len(paths) > s.max_columns:
                        over = True
                        return
                    if daycab:
                        # Next shift starts from home after a 10-hour rest.
                        mi, el, hclock, _ = sim.home_leg(truck, npos, nclock)
                        base = dict(nattrs)
                        gal = sim.cost.gallons(mi, 0.0, truck.mpg_factor)
                        base = _add(base, {"fuel_cost": gal * sim.cost.fuel_price, "driver_cost": mi * (truck.driver_per_mile or sim.cost.driver_per_mile),
                                           "equipment_cost": mi * sim.cost.equipment_per_mile, "toll_cost": mi * sim.cost.toll_per_mile,
                                           "gallons": gal, "co2_kg": gal * sim.cost.co2_per_gallon, "empty_mi": mi})
                        extend(truck.home, nt + el + REST_LEN, off_duty(hclock, REST_LEN), nused, nlegs, base, depth + 1)
                    else:
                        extend(npos, nt, nclock, nused, nlegs, nattrs, depth + 1)

            extend(truck.pos, truck.available, truck.clock, (), [], {}, 0)
            if over:
                break
        if not over:
            break
        scale *= 0.6
    # scenario lateness for the risk measures
    if len(s.scenarios) > 1:
        for p in paths:
            truck = trucks[p.truck]
            if truck.kind == "daycab":
                p.scen_late = [p.attrs["late_weighted"]] * len(s.scenarios)
                continue
            p.scen_late = []
            for _, mult in s.scenarios:
                if abs(mult - 1.0) < 1e-9:
                    p.scen_late.append(p.attrs["late_weighted"])
                    continue
                pos, t, clock, late = truck.pos, truck.available, truck.clock, 0.0
                for li in p.loads:
                    leg, pos, t, clock = sim.step(pos, t, clock, loads[li], mult)
                    late += (leg.late_pu + leg.late_dl) / 60.0 * loads[li].priority
                p.scen_late.append(late)
    return paths, {"columns": len(paths), "pruning_scale": round(scale, 3)}


KPI_KEYS = ["revenue", "cost", "profit", "fuel_cost", "driver_cost", "equipment_cost", "toll_cost", "gallons", "co2_kg",
            "loaded_mi", "empty_mi", "late_hours", "late_weighted", "late_stops", "stops", "loads", "home_mi", "ends_home"]


def kpis(paths: list[Path], n_loads: int, n_trucks: int, loads: list[Load] | None = None) -> dict:
    tot = {k: 0.0 for k in KPI_KEYS}
    for p in paths:
        for k in KPI_KEYS:
            tot[k] += p.attrs.get(k, 0.0)
    miles = tot["loaded_mi"] + tot["empty_mi"]
    out = {k: round(v, 2) for k, v in tot.items()}
    spot_offered = sum(1 for l in loads if l.optional) if loads else 0
    spot_taken = sum(1 for p in paths for li in p.loads if loads[li].optional) if loads else 0
    firm_total = n_loads - spot_offered
    firm_served = int(round(tot["loads"])) - spot_taken
    out.update({
        # contract loads, plus the spot offers the plan chose to take
        "loads_total": firm_total + spot_taken,
        "loads_served": int(round(tot["loads"])),
        "contract_total": firm_total,
        "contract_served": firm_served,
        "spot_offered": spot_offered,
        "spot_taken": spot_taken,
        "trucks_used": len(paths),
        "trucks_total": n_trucks,
        "total_mi": round(miles, 1),
        "empty_pct": round(100.0 * tot["empty_mi"] / miles, 2) if miles else 0.0,
        "on_time_pct": round(100.0 * (1 - tot["late_stops"] / tot["stops"]), 2) if tot["stops"] else 100.0,
        "served_pct": round(100.0 * firm_served / firm_total, 2) if firm_total else 100.0,
        "revenue_per_mile": round(tot["revenue"] / miles, 3) if miles else 0.0,
        "co2_t": round(tot["co2_kg"] / 1000.0, 3),
        "home_pct": round(100.0 * tot["ends_home"] / len(paths), 1) if paths else 100.0,
    })
    if loads is not None:
        out["revenue_offered"] = round(sum(l.revenue for l in loads if not l.optional), 2)
    return out


def solve_ftl(trucks: list[Truck], loads: list[Load], dist: DistFn, spec: ObjectiveSpec | None = None,
              cost: CostParams | None = None, settings: Settings | None = None) -> dict:
    """Plan the fleet. Returns routes, unserved loads, KPIs, duals and solver facts."""
    spec = spec or ObjectiveSpec()
    cost = cost or CostParams()
    settings = settings or Settings()
    t0 = time.time()
    sim = Simulator(dist, cost, settings)
    paths, gen = enumerate_paths(trucks, loads, sim)
    gen_seconds = time.time() - t0

    def build(relax_limits: bool = False) -> tuple[Model, list[int], list[int], dict]:
        m = Model()
        coef = spec.coefficients(cost)
        zs = []
        for p in paths:
            zs.append(m.var(cost=sum(coef[k] * p.attrs.get(k, 0.0) for k in coef), ub=1.0, integer=True))
        us = []  # u_l = 1 when load l is left unserved
        for load in loads:
            pen = 0.0 if load.optional else spec.unserved_penalty(load.revenue, cost, load.must_serve, load.priority)
            us.append(m.var(cost=pen, ub=1.0))
        rows = {"truck": [], "load": [], "limits": {}}
        by_truck: dict[int, dict[int, float]] = {}
        by_load: dict[int, dict[int, float]] = {i: {} for i in range(len(loads))}
        for j, p in enumerate(paths):
            by_truck.setdefault(p.truck, {})[zs[j]] = 1.0
            for li in p.loads:
                by_load[li][zs[j]] = 1.0
        for ti in range(len(trucks)):
            rows["truck"].append(m.row(by_truck.get(ti, {}), ub=1.0, name=f"truck[{trucks[ti].id}]"))
        for li in range(len(loads)):
            c = dict(by_load[li])
            c[us[li]] = 1.0
            rows["load"].append(m.row(c, lb=1.0, ub=1.0, name=f"load[{loads[li].id}]"))
        # risk measure on lateness across travel-time scenarios
        lw = spec.late_weight(cost)
        if lw > 0 and spec.risk != "expected" and len(settings.scenarios) > 1 and paths:
            for j in range(len(paths)):
                m.cost[zs[j]] -= lw * paths[j].attrs["late_weighted"]
            probs = [p for p, _ in settings.scenarios]
            if spec.risk == "worst":
                t = m.var(cost=lw)
                for si in range(len(probs)):
                    c = {zs[j]: paths[j].scen_late[si] for j in range(len(paths)) if paths[j].scen_late[si]}
                    c[t] = -1.0
                    m.row(c, ub=0.0, name=f"worst[{si}]")
            else:  # CVaR
                alpha = min(0.99, max(0.0, spec.cvar_alpha))
                eta = m.var(cost=lw, lb=-1e9)
                for si, pr in enumerate(probs):
                    u = m.var(cost=lw * pr / (1 - alpha))
                    c = {zs[j]: paths[j].scen_late[si] for j in range(len(paths)) if paths[j].scen_late[si]}
                    c[eta] = -1.0
                    c[u] = -1.0
                    m.row(c, ub=0.0, name=f"cvar[{si}]")
        elif lw > 0 and spec.risk == "expected" and len(settings.scenarios) > 1 and paths:
            for j in range(len(paths)):
                exp = sum(pr * paths[j].scen_late[si] for si, (pr, _) in enumerate(settings.scenarios))
                m.cost[zs[j]] += lw * (exp - paths[j].attrs["late_weighted"])
        # limits ("one goal under limits": the carbon-cap and delivery-time-target options)
        if not relax_limits:
            L = spec.limits
            if L.get("max_co2_kg") is not None:
                rows["limits"]["max_co2_kg"] = m.row({zs[j]: p.attrs["co2_kg"] for j, p in enumerate(paths)}, ub=float(L["max_co2_kg"]), name="carbon_cap")
            if L.get("min_on_time_pct") is not None:
                share = 1.0 - float(L["min_on_time_pct"]) / 100.0
                rows["limits"]["min_on_time_pct"] = m.row({zs[j]: p.attrs["late_stops"] - share * p.attrs["stops"] for j, p in enumerate(paths)}, ub=0.0, name="service_target")
            if L.get("max_empty_pct") is not None:
                q = float(L["max_empty_pct"]) / 100.0
                rows["limits"]["max_empty_pct"] = m.row({zs[j]: p.attrs["empty_mi"] - q * (p.attrs["empty_mi"] + p.attrs["loaded_mi"]) for j, p in enumerate(paths)}, ub=0.0, name="empty_cap")
            if L.get("min_served_pct") is not None:
                firm = [i for i, l in enumerate(loads) if not l.optional]  # the target is on contract freight
                need = math.ceil(len(firm) * float(L["min_served_pct"]) / 100.0 - 1e-9)
                rows["limits"]["min_served_pct"] = m.row({us[i]: 1.0 for i in firm}, ub=float(len(firm) - need), name="serve_target")
            if L.get("min_profit") is not None:
                rows["limits"]["min_profit"] = m.row({zs[j]: p.attrs["profit"] for j, p in enumerate(paths)}, lb=float(L["min_profit"]), name="profit_floor")
        return m, zs, us, rows

    m, zs, us, rows = build()
    res = m.solve(time_limit=settings.time_limit, mip_gap=settings.mip_gap)
    out: dict = {
        "model": "transportation" if settings.max_chain <= 1 else "transshipment_paths",
        "objective": spec.as_dict(),
        "status": res.status,
        "solver": {
            "name": "HiGHS", "columns": m.n_vars, "rows": m.n_rows, "paths": len(paths), "nodes": res.nodes,
            "gap": round(res.gap, 6), "bound": None if math.isnan(res.bound) else round(res.bound, 4),
            "generate_seconds": round(gen_seconds, 3), "solve_seconds": round(res.seconds, 3), **gen,
        },
    }
    if not res.ok:
        out["message"] = ("No plan satisfies every limit at once. Loosen a limit and solve again."
                          if spec.limits else "The solver found no plan.")
        out.update({"routes": [], "unserved": [{"load_id": l.id, "reason": "infeasible_limits"} for l in loads],
                    "kpis": kpis([], len(loads), len(trucks), loads), "duals": {}})
        return out

    chosen = [paths[j] for j in range(len(paths)) if res.x[zs[j]] > 0.5]
    out["objective_value"] = round(res.objective, 4)
    out["routes"] = [{
        "truck_id": trucks[p.truck].id,
        "load_ids": [loads[li].id for li in p.loads],
        "legs": [leg.as_dict() for leg in p.legs],
        "attrs": {k: round(v, 2) for k, v in p.attrs.items()},
        "end": list(p.end),
    } for p in sorted(chosen, key=lambda p: p.truck)]
    out["kpis"] = kpis(chosen, len(loads), len(trucks), loads)

    # Duals from the LP relaxation: what one more truck, or one more load, is worth.
    duals: dict = {"truck_value": {}, "load_value": {}, "limit_price": {}}
    lp = m.solve(time_limit=min(10.0, settings.time_limit), relax=True)
    if lp.ok and lp.row_dual:
        for ti, r in enumerate(rows["truck"]):
            duals["truck_value"][trucks[ti].id] = round(-lp.row_dual[r], 2)
        for li, r in enumerate(rows["load"]):
            duals["load_value"][loads[li].id] = round(lp.row_dual[r], 2)
        for k, r in rows["limits"].items():
            duals["limit_price"][k] = round(abs(lp.row_dual[r]), 4)
        out["solver"]["lp_bound"] = round(lp.objective, 4)
    out["duals"] = duals

    # Why each load went where it did, and why the rest were left.
    served = {li for p in chosen for li in p.loads}
    coef = spec.coefficients(cost)
    single: dict[int, list[tuple[float, int, Path]]] = {}
    for p in paths:
        if len(p.loads) == 1:
            single.setdefault(p.loads[0], []).append((sum(coef[k] * p.attrs.get(k, 0.0) for k in coef), p.truck, p))
    has_path = {li for p in paths for li in p.loads}
    unserved = []
    for li, load in enumerate(loads):
        if li in served:
            continue
        if load.optional:
            reason = "spot_not_taken"
            note = ("No truck can reach this load-board offer in time." if li not in has_path
                    else "A load-board offer that does not pay for the miles it adds, or that a better load displaced.")
        elif li not in has_path:
            reason = "no_feasible_truck"
            note = "No truck with the right equipment can reach the pickup inside its window."
        elif spec.allows_decline():
            reason = "declined"
            note = "Hauling it would cost more than it earns once the empty miles are counted."
        else:
            reason = "no_capacity"
            note = "Every truck that could reach it is better used on another load."
        best = min(single.get(li, []), default=None, key=lambda x: x[0])
        unserved.append({"load_id": load.id, "reason": reason, "note": note,
                         "best_standalone_profit": round(best[2].attrs["profit"], 2) if best else None})
    out["unserved"] = unserved
    alts = {}
    truck_of = {li: p.truck for p in chosen for li in p.loads}
    for li in served:
        opts = sorted(single.get(li, []), key=lambda x: x[0])
        rows_ = []
        for score, ti, p in opts:
            if ti == truck_of[li]:
                continue
            rows_.append({"truck_id": trucks[ti].id, "deadhead_mi": round(p.legs[0].deadhead_mi, 1),
                          "profit": round(p.attrs["profit"], 2), "late_hours": round(p.attrs["late_hours"], 2)})
            if len(rows_) >= 2:
                break
        alts[loads[li].id] = rows_
    out["alternatives"] = alts
    return out


def solve_baseline(trucks: list[Truck], loads: list[Load], dist: DistFn, cost: CostParams | None = None,
                   settings: Settings | None = None, return_home: bool = True, spot: str = "never") -> dict:
    """The unoptimized plan: first come, first served, nearest truck, drive home empty.

    This is how a dispatcher without a planner tends to work, and it is the
    yardstick the optimizer's savings are measured against.

    ``return_home=False`` gives a sharper dispatcher: the truck stays where it delivered,
    so the nearest-truck rule hands it a return load when one is waiting nearby.
    ``spot="homeward"`` lets that dispatcher take a load-board offer when it is close
    by and carries the truck toward home.
    """
    cost = cost or CostParams()
    settings = settings or Settings()
    sim = Simulator(dist, cost, settings)
    state = [{"pos": t.pos, "t": t.available, "clock": t.clock, "legs": [], "loads": [], "attrs": {}} for t in trucks]
    unserved = []
    for li in sorted(range(len(loads)), key=lambda i: loads[i].pu_open):
        load = loads[li]
        if load.optional and spot != "homeward":
            continue  # the manual rule does not chase load-board freight
        best = None
        for ti, truck in enumerate(trucks):
            if not _equip_ok(truck, load):
                continue
            st = state[ti]
            dh = sim.d(st["pos"], load.pickup)
            if dh > settings.max_deadhead:
                continue
            if load.optional and (dh > 120.0 or sim.d(load.drop, truck.home) > sim.d(st["pos"], truck.home) - 150.0):
                continue  # a load-board offer is only worth it close by and heading home
            if truck.kind == "daycab" and (sim.d(truck.home, load.pickup) > settings.daycab_radius or sim.d(truck.home, load.drop) > settings.daycab_radius):
                continue
            leg, npos, nt, nclock = sim.step(st["pos"], st["t"], st["clock"], load)
            if leg.late_pu > settings.max_late_pickup or leg.late_dl > settings.max_late_delivery:
                continue
            if truck.kind == "daycab" and (leg.rests or sim.home_leg(truck, npos, nclock)[3]):
                continue
            if best is None or dh < best[0]:
                best = (dh, ti, leg, npos, nt, nclock)
        if best is None:
            unserved.append({"load_id": load.id, "reason": "no_feasible_truck", "note": "No truck could reach it in time."})
            continue
        _, ti, leg, npos, nt, nclock = best
        truck, st = trucks[ti], state[ti]
        st["attrs"] = _add(st["attrs"], sim.leg_attrs(truck, load, leg))
        st["legs"].append(leg)
        st["loads"].append(li)
        if not return_home:
            st["pos"], st["t"], st["clock"] = npos, nt, nclock
            continue
        # out and back: return home empty, rest, and be ready for the next call
        mi, el, hclock, _ = sim.home_leg(truck, npos, nclock)
        gal = cost.gallons(mi, 0.0, truck.mpg_factor)
        st["attrs"] = _add(st["attrs"], {"fuel_cost": gal * cost.fuel_price, "driver_cost": mi * (truck.driver_per_mile or cost.driver_per_mile),
                                         "equipment_cost": mi * cost.equipment_per_mile, "toll_cost": mi * cost.toll_per_mile,
                                         "gallons": gal, "co2_kg": gal * cost.co2_per_gallon, "empty_mi": mi})
        st["pos"], st["t"], st["clock"] = truck.home, nt + el + REST_LEN, off_duty(hclock, REST_LEN)
    chosen = []
    for ti, st in enumerate(state):
        if st["loads"]:
            chosen.append(Path(ti, tuple(st["loads"]), st["legs"], _finish_attrs(sim, trucks[ti], st["attrs"], trucks[ti].home), end=trucks[ti].home))
    return {
        "model": "baseline_greedy",
        "status": "feasible",
        "routes": [{"truck_id": trucks[p.truck].id, "load_ids": [loads[li].id for li in p.loads],
                    "legs": [leg.as_dict() for leg in p.legs], "attrs": {k: round(v, 2) for k, v in p.attrs.items()},
                    "end": list(p.end)} for p in chosen],
        "unserved": unserved,
        "kpis": kpis(chosen, len(loads), len(trucks), loads),
    }


SWEEPS = {
    # goal traded against dollars -> (weight field on ObjectiveSpec, values swept)
    "emissions": ("carbon_price", (0.0, 50.0, 100.0, 200.0, 400.0, 800.0, 1600.0)),
    "service": ("late_cost", (0.0, 25.0, 75.0, 150.0, 300.0, 600.0, 1500.0)),
    "empty_miles": ("empty_cost", (0.0, 0.1, 0.25, 0.5, 1.0, 2.0, 4.0)),
    "home_time": ("home_cost", (0.0, 0.1, 0.25, 0.5, 1.0, 2.0, 4.0)),
}


def frontier(trucks: list[Truck], loads: list[Load], dist: DistFn, against: str = "emissions",
             cost: CostParams | None = None, settings: Settings | None = None, allow_decline: bool = False) -> list[dict]:
    """Trade-off curve between dollars and one other goal.

    The weighted-sum method: put a price on the other goal (for emissions, a
    carbon price in $ per tonne), solve, raise the price, solve again. Each solve
    is one efficient plan; together they trace the frontier. Loads are held
    must-serve by default so every point hauls the same freight.
    """
    if against == "co2_kg":
        against = "emissions"
    fld, values = SWEEPS[against]
    pts, seen = [], set()
    for v in values:
        spec = ObjectiveSpec(mode="weighted", late_cost=(cost or CostParams()).late_per_hour, allow_decline=allow_decline)
        setattr(spec, fld, v)
        sol = solve_ftl(trucks, loads, dist, spec, cost, settings)
        if not sol.get("routes"):
            continue
        k = sol["kpis"]
        key = (round(k["profit"]), round(k["co2_kg"]), round(k["empty_mi"]), round(k["late_hours"], 1))
        pts.append({"weight": v, "weight_field": fld, "profit": k["profit"], "co2_kg": k["co2_kg"], "empty_mi": k["empty_mi"],
                    "late_hours": k["late_hours"], "on_time_pct": k["on_time_pct"], "loads_served": k["loads_served"],
                    "home_mi": k["home_mi"], "home_pct": k["home_pct"], "duplicate": key in seen})
        seen.add(key)
    return pts
