"""Less-than-truckload planning: consolidate shipments and route the local trucks.

Two decisions, made every day:

**Linehaul load building** (evening). Freight collected during the day sits at
each terminal. Each origin-destination group either rides a direct trailer or
goes through the Boston hub, where it is cross-docked onto another trailer.
A trailer on a lane is a yes-or-no decision with a fixed cost, exactly like
opening a facility: freight may only use a lane that has a trailer on it, up
to the trailer's weight and pallet capacity. This is the capacitated
facility-location link constraint, with single sourcing (one path per group).

**Pickup and delivery routes** (morning). Local trucks leave the terminal with
the freight that arrived overnight, deliver it, collect new shipments and
return. This is a vehicle routing problem with time windows and capacities,
solved with Google OR-Tools.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from .lp import Model


# --------------------------------------------------------------------------
# Linehaul load building
# --------------------------------------------------------------------------
@dataclass
class Group:
    """All shipments at one terminal bound for another."""

    origin: str
    dest: str
    weight: float
    pallets: float
    shipments: int = 1
    revenue: float = 0.0
    priority: float = 1.0
    ids: list = field(default_factory=list)


@dataclass
class LinehaulParams:
    hub: str = "BOS"
    cap_weight: float = 42000.0
    cap_pallets: float = 26.0
    cost_per_mile: float = 1.85  # driver, fuel, equipment for a loaded linehaul tractor
    mpg: float = 6.5
    co2_per_gallon: float = 10.18
    handling_per_cwt: float = 0.85  # cross-dock labour per 100 lb at the hub
    mph: float = 52.0
    depart_hour: float = 20.0  # trailers close at 8 pm
    cutoff_hour: float = 30.0  # must reach the destination terminal by 6 am next day
    hub_dwell_hours: float = 1.5
    late_penalty: float = 150.0  # $ per shipment that misses next-morning delivery
    hold_penalty: float = 400.0  # $ per shipment left on the dock tonight
    carbon_price: float = 0.0
    goal: str = "profit"  # profit | emissions | service
    time_limit: float = 15.0
    max_trailers: int = 6
    allow_hold: bool = True


def solve_linehaul(groups: list[Group], miles: dict[tuple[str, str], float], params: LinehaulParams | None = None,
                   tractors: dict[str, int] | None = None) -> dict:
    """Choose a path for each group and the number of trailers on each lane."""
    P = params or LinehaulParams()
    t0 = time.time()
    m = Model()
    lanes: dict[tuple[str, str], int] = {}
    lane_w: dict[tuple[str, str], dict[int, float]] = {}
    lane_p: dict[tuple[str, str], dict[int, float]] = {}
    choice: list[dict[str, int]] = []
    info: list[dict[str, dict]] = []

    def lane_cost(a: str, b: str) -> float:
        mi = miles[(a, b)]
        co2 = mi / P.mpg * P.co2_per_gallon
        if P.goal == "emissions":
            return co2
        if P.goal == "service":
            return 1e-3 * mi * P.cost_per_mile
        return mi * P.cost_per_mile + P.carbon_price * co2 / 1000.0

    def lane(a: str, b: str) -> int:
        if (a, b) not in lanes:
            lanes[(a, b)] = m.var(cost=lane_cost(a, b), ub=float(P.max_trailers), integer=True, name=f"y[{a}>{b}]")
            lane_w[(a, b)], lane_p[(a, b)] = {}, {}
        return lanes[(a, b)]

    budget = P.cutoff_hour - P.depart_hour
    for gi, g in enumerate(groups):
        opts: dict[str, int] = {}
        meta: dict[str, dict] = {}
        paths = {"direct": [(g.origin, g.dest)]}
        if g.origin != P.hub and g.dest != P.hub:
            paths["hub"] = [(g.origin, P.hub), (P.hub, g.dest)]
        for name, legs in paths.items():
            if any(l not in miles for l in legs):
                continue
            mi = sum(miles[l] for l in legs)
            hours = mi / P.mph + (P.hub_dwell_hours if name == "hub" else 0.0)
            late = hours > budget + 1e-9
            handling = (g.weight / 100.0) * P.handling_per_cwt if name == "hub" else 0.0
            if P.goal == "emissions":
                c = 1e-3 * handling + (1e3 * g.shipments if late else 0.0) * 1e-3
            elif P.goal == "service":
                c = (g.shipments * g.priority if late else 0.0) + 1e-3 * handling
            else:
                c = handling + (P.late_penalty * g.shipments * g.priority if late else 0.0)
            v = m.var(cost=c, ub=1.0, integer=True, name=f"x[{gi},{name}]")
            opts[name] = v
            meta[name] = {"miles": round(mi, 1), "hours": round(hours, 2), "late": late, "handling": round(handling, 2), "legs": legs}
            for a, b in legs:
                lane(a, b)
                lane_w[(a, b)][v] = g.weight
                lane_p[(a, b)][v] = g.pallets
        if P.allow_hold or not opts:
            big = {"profit": P.hold_penalty, "emissions": 1e5, "service": 50.0}[P.goal]
            opts["hold"] = m.var(cost=big * g.shipments * g.priority, ub=1.0, integer=True, name=f"x[{gi},hold]")
            meta["hold"] = {"miles": 0.0, "hours": 0.0, "late": True, "handling": 0.0, "legs": []}
        m.row({v: 1.0 for v in opts.values()}, lb=1.0, ub=1.0, name=f"assign[{gi}]")  # single sourcing
        choice.append(opts)
        info.append(meta)
    for l, y in lanes.items():
        # link constraints: freight rides only trailers that run
        cw = dict(lane_w[l]); cw[y] = -P.cap_weight
        m.row(cw, ub=0.0, name=f"weight[{l[0]}>{l[1]}]")
        cp = dict(lane_p[l]); cp[y] = -P.cap_pallets
        m.row(cp, ub=0.0, name=f"pallets[{l[0]}>{l[1]}]")
    if tractors:
        for term, n in tractors.items():
            out = {y: 1.0 for (a, _), y in lanes.items() if a == term}
            if out:
                m.row(out, ub=float(n), name=f"tractors[{term}]")
    res = m.solve(time_limit=P.time_limit)
    out = {"model": "ltl_linehaul", "status": res.status, "goal": P.goal,
           "solver": {"name": "HiGHS", "columns": m.n_vars, "rows": m.n_rows, "gap": round(res.gap, 6), "nodes": res.nodes,
                      "solve_seconds": round(time.time() - t0, 3)}}
    if not res.ok:
        out.update({"assignments": [], "lanes": [], "kpis": {}})
        return out
    assignments, lane_load = [], {l: {"weight": 0.0, "pallets": 0.0, "shipments": 0, "groups": []} for l in lanes}
    for gi, g in enumerate(groups):
        pick = max(choice[gi], key=lambda k: res.x[choice[gi][k]])
        meta = info[gi][pick]
        assignments.append({"group": gi, "origin": g.origin, "dest": g.dest, "path": pick, "weight": g.weight, "pallets": g.pallets,
                            "shipments": g.shipments, "ids": g.ids, **{k: meta[k] for k in ("miles", "hours", "late", "handling")}})
        for l in meta["legs"]:
            ll = lane_load[tuple(l)]
            ll["weight"] += g.weight; ll["pallets"] += g.pallets; ll["shipments"] += g.shipments; ll["groups"].append(gi)
    lane_rows, tot_mi, tot_cost, tot_co2 = [], 0.0, 0.0, 0.0
    for (a, b), y in lanes.items():
        n = int(round(res.x[y]))
        if n <= 0:
            continue
        mi = miles[(a, b)]
        ll = lane_load[(a, b)]
        tot_mi += n * mi
        tot_cost += n * mi * P.cost_per_mile
        tot_co2 += n * mi / P.mpg * P.co2_per_gallon
        lane_rows.append({"origin": a, "dest": b, "trailers": n, "miles": round(mi, 1), "weight": round(ll["weight"]),
                          "pallets": round(ll["pallets"], 1), "shipments": ll["shipments"], "groups": ll["groups"],
                          "fill_pct": round(100 * max(ll["weight"] / (n * P.cap_weight), ll["pallets"] / (n * P.cap_pallets)), 1)})
    handling = sum(a["handling"] for a in assignments)
    moved = [a for a in assignments if a["path"] != "hold"]
    out["assignments"] = assignments
    out["lanes"] = sorted(lane_rows, key=lambda r: (r["origin"], r["dest"]))
    out["kpis"] = {
        "trailers": sum(r["trailers"] for r in lane_rows), "linehaul_miles": round(tot_mi, 1), "linehaul_cost": round(tot_cost, 2),
        "handling_cost": round(handling, 2), "total_cost": round(tot_cost + handling, 2), "co2_kg": round(tot_co2, 1),
        "shipments": sum(g.shipments for g in groups), "shipments_moved": sum(a["shipments"] for a in moved),
        "via_hub": sum(a["shipments"] for a in moved if a["path"] == "hub"),
        "direct": sum(a["shipments"] for a in moved if a["path"] == "direct"),
        "late": sum(a["shipments"] for a in moved if a["late"]), "held": sum(a["shipments"] for a in assignments if a["path"] == "hold"),
        "avg_fill_pct": round(sum(r["fill_pct"] * r["trailers"] for r in lane_rows) / max(1, sum(r["trailers"] for r in lane_rows)), 1),
    }
    return out


def linehaul_all_direct(groups: list[Group], miles: dict[tuple[str, str], float], params: LinehaulParams | None = None) -> dict:
    """Baseline: every group gets its own direct trailers, no consolidation."""
    P = params or LinehaulParams()
    by_lane: dict[tuple[str, str], list[float]] = {}
    for g in groups:
        w = by_lane.setdefault((g.origin, g.dest), [0.0, 0.0, 0])
        w[0] += g.weight; w[1] += g.pallets; w[2] += g.shipments
    trailers = mi_tot = 0.0
    for l, (w, p, _) in by_lane.items():
        n = max(1, math.ceil(max(w / P.cap_weight, p / P.cap_pallets) - 1e-9))
        trailers += n
        mi_tot += n * miles[l]
    return {"trailers": int(trailers), "linehaul_miles": round(mi_tot, 1), "total_cost": round(mi_tot * P.cost_per_mile, 2),
            "co2_kg": round(mi_tot / P.mpg * P.co2_per_gallon, 1)}


# --------------------------------------------------------------------------
# Pickup-and-delivery routes
# --------------------------------------------------------------------------
@dataclass
class PndStop:
    id: str
    kind: str  # delivery | pickup
    weight: float
    pallets: float
    open: float  # minutes from midnight
    close: float
    service: float = 20.0
    priority: float = 1.0


@dataclass
class PndParams:
    vehicles: int = 4
    cap_weight: float = 24000.0
    cap_pallets: float = 14.0
    start: float = 7 * 60.0
    end: float = 17.5 * 60.0
    mph: float = 32.0  # on local streets
    highway_mph: float = 50.0  # beyond the first ``local_miles`` of a leg
    local_miles: float = 25.0
    cost_per_mile: float = 1.45
    cost_per_hour: float = 30.0
    vehicle_fixed: float = 180.0
    mpg: float = 8.5
    co2_per_gallon: float = 10.18
    drop_penalty: float = 2500.0
    goal: str = "profit"  # profit | emissions | service
    time_limit: float = 4.0
    allow_late: float = 90.0  # minutes past the window still accepted, at a penalty


def pnd_drive_minutes(miles: float, mph: float = 32.0, highway_mph: float = 50.0, local_miles: float = 25.0) -> float:
    """Drive time for a city truck: street speed for the first miles of a leg, highway speed beyond."""
    return (min(miles, local_miles) / mph + max(0.0, miles - local_miles) / highway_mph) * 60.0


def solve_pnd(stops: list[PndStop], dist: list[list[float]], params: PndParams | None = None) -> dict:
    """Route local trucks from one terminal. ``dist`` is miles, index 0 is the terminal."""
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    P = params or PndParams()
    t0 = time.time()
    n = len(stops)
    base = {"model": "ltl_pnd_routes", "goal": P.goal}
    if n == 0:
        return {**base, "status": "optimal", "routes": [], "dropped": [], "kpis": {"routes": 0, "miles": 0.0, "stops": 0, "cost": 0.0, "co2_kg": 0.0, "dropped": 0, "late_stops": 0}}
    mgr = pywrapcp.RoutingIndexManager(n + 1, P.vehicles, 0)
    routing = pywrapcp.RoutingModel(mgr)

    def minutes(i: int, j: int) -> int:
        return int(round(pnd_drive_minutes(dist[i][j], P.mph, P.highway_mph, P.local_miles) + (stops[i - 1].service if i > 0 else 0.0)))

    def arc_cost(i: int, j: int) -> int:
        mi = dist[i][j]
        if P.goal == "emissions":
            return int(round(mi / P.mpg * P.co2_per_gallon * 100))
        return int(round((mi * P.cost_per_mile + minutes(i, j) / 60.0 * P.cost_per_hour) * 100))

    N = n + 1
    time_m = [[minutes(i, j) for j in range(N)] for i in range(N)]
    cost_m = [[arc_cost(i, j) for j in range(N)] for i in range(N)]
    cost_idx = routing.RegisterTransitMatrix(cost_m)
    routing.SetArcCostEvaluatorOfAllVehicles(cost_idx)
    routing.SetFixedCostOfAllVehicles(int((P.vehicle_fixed if P.goal != "emissions" else 5.0) * 100))

    time_idx = routing.RegisterTransitMatrix(time_m)
    routing.AddDimension(time_idx, 240, int(P.end + 240), False, "Time")
    tdim = routing.GetDimensionOrDie("Time")
    late_coef = {"profit": 150, "emissions": 20, "service": 2000}[P.goal]
    for i, s in enumerate(stops):
        idx = mgr.NodeToIndex(i + 1)
        lo = int(max(P.start, s.open))
        hi = int(max(lo, min(P.end, s.close)))
        tdim.CumulVar(idx).SetRange(int(P.start), int(min(P.end + 120, hi + P.allow_late)))
        tdim.SetCumulVarSoftLowerBound(idx, lo, 0)
        tdim.CumulVar(idx).SetMin(lo)
        tdim.SetCumulVarSoftUpperBound(idx, hi, int(late_coef * s.priority))
        routing.AddDisjunction([idx], int(P.drop_penalty * s.priority * 100))
    for v in range(P.vehicles):
        tdim.CumulVar(routing.Start(v)).SetRange(int(P.start), int(P.end))
        tdim.CumulVar(routing.End(v)).SetRange(int(P.start), int(P.end + 90))
        tdim.SetCumulVarSoftUpperBound(routing.End(v), int(P.end), 400)

    # Load on board: deliveries leave the terminal on the truck, pickups come back on it.
    for name, attr, cap in (("Weight", "weight", P.cap_weight), ("Pallets", "pallets", P.cap_pallets)):
        scale = 1 if attr == "weight" else 10

        def demand(fi: int, attr=attr, scale=scale) -> int:
            node = mgr.IndexToNode(fi)
            if node == 0:
                return 0
            s = stops[node - 1]
            q = int(round(getattr(s, attr) * scale))
            return q if s.kind == "pickup" else -q

        d_idx = routing.RegisterUnaryTransitCallback(demand)
        routing.AddDimensionWithVehicleCapacity(d_idx, 0, [int(cap * scale)] * P.vehicles, False, name)
        dim = routing.GetDimensionOrDie(name)
        for v in range(P.vehicles):
            routing.AddVariableMinimizedByFinalizer(dim.CumulVar(routing.Start(v)))

    sp = pywrapcp.DefaultRoutingSearchParameters()
    sp.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    sp.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    sp.time_limit.FromMilliseconds(int(P.time_limit * 1000))
    sol = routing.SolveWithParameters(sp)
    if sol is None:
        return {**base, "status": "infeasible", "routes": [], "dropped": [s.id for s in stops],
                "kpis": {"routes": 0, "miles": 0.0, "stops": 0, "cost": 0.0, "co2_kg": 0.0, "dropped": n, "late_stops": 0},
                "solver": {"name": "OR-Tools", "solve_seconds": round(time.time() - t0, 3)}}
    routes, visited, tot_mi, tot_min, late = [], set(), 0.0, 0.0, 0
    for v in range(P.vehicles):
        idx = routing.Start(v)
        seq, mi = [], 0.0
        start_t = sol.Min(tdim.CumulVar(idx))
        while not routing.IsEnd(idx):
            nxt = sol.Value(routing.NextVar(idx))
            i, j = mgr.IndexToNode(idx), mgr.IndexToNode(nxt)
            mi += dist[i][j]
            if j != 0:
                s = stops[j - 1]
                arr = sol.Min(tdim.CumulVar(nxt))
                is_late = arr > min(P.end, s.close) + 0.5
                late += int(is_late)
                visited.add(j - 1)
                seq.append({"stop_id": s.id, "kind": s.kind, "arrive": arr, "depart": arr + s.service, "late": is_late,
                            "weight": s.weight, "pallets": s.pallets})
            idx = nxt
        if not seq:
            continue
        end_t = sol.Min(tdim.CumulVar(idx))
        out_w = sum(x["weight"] for x in seq if x["kind"] == "delivery")
        routes.append({"vehicle": v, "start": start_t, "end": end_t, "miles": round(mi, 1), "stops": seq,
                       "deliver_weight": out_w, "pickup_weight": sum(x["weight"] for x in seq if x["kind"] == "pickup")})
        tot_mi += mi
        tot_min += end_t - start_t
    dropped = [stops[i].id for i in range(n) if i not in visited]
    return {**base, "status": "feasible", "routes": routes, "dropped": dropped,
            "kpis": {"routes": len(routes), "miles": round(tot_mi, 1), "stops": len(visited), "hours": round(tot_min / 60.0, 1),
                     "cost": round(tot_mi * P.cost_per_mile + tot_min / 60.0 * P.cost_per_hour + len(routes) * P.vehicle_fixed, 2),
                     "co2_kg": round(tot_mi / P.mpg * P.co2_per_gallon, 1), "dropped": len(dropped), "late_stops": late},
            "solver": {"name": "OR-Tools routing (guided local search)", "solve_seconds": round(time.time() - t0, 3)}}
