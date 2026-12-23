r"""The models, written out. The planning screen renders this as "The model, in math".

Notation follows the network-optimization course material on gehirn.cc:
sources S, customers C, transshipment points W, arcs A, supply s_i,
demand gamma_j, unit cost c_ij, flow x_ij, open/close y_l with capacity
beta_l and fixed cost f_l, assignment z_lj. Each entry names the course model
it starts from and then says what the carrier needs beyond it.
"""
from __future__ import annotations

COURSE_URL = "https://gehirn.cc/network"

MODELS = [
    {
        "id": "ftl_transportation",
        "name": "FTL assignment",
        "course_model": "Transportation problem",
        "course_variations": [],
        "klass": "LP",
        "used_for": "One load per truck. The textbook starting point, and the planner's 'no chaining' mode.",
        "mapping": [
            ["Sources S with supply s_i", "Trucks, each able to haul one load: s_i = 1"],
            ["Customers C with demand gamma_j", "Loads, each needing one truck: gamma_j = 1"],
            ["Unit cost c_ij", "Empty drive from truck i to the pickup of load j, plus the loaded trip, minus the revenue"],
            ["Flow x_ij", "x_ij = 1 when truck i hauls load j"],
        ],
        "sets": [["S", "Trucks available in the planning window"], ["C", "Loads to haul"],
                 ["A", r"Feasible pairs (i,j): right equipment, pickup reachable inside its window"]],
        "parameters": [["c_{ij}", "Cost of truck i hauling load j: deadhead + loaded miles, fuel, driver pay"],
                       ["p_j", "Revenue of load j"], ["s_i = 1", "One load per truck"]],
        "variables": [["x_{ij} \\ge 0", "Truck i hauls load j. The LP gives 0 or 1 by itself."]],
        "objective": r"\min \sum_{(i,j)\in A} (c_{ij} - p_j)\, x_{ij}",
        "constraints": [
            [r"\sum_{j\in C} x_{ij} \le s_i", r"\forall i\in S", "A truck hauls at most one load (supply)"],
            [r"\sum_{i\in S} x_{ij} \le \gamma_j", r"\forall j\in C", "A load is hauled at most once (demand, as an inequality: lost sales allowed)"],
            [r"x_{ij} \ge 0", r"\forall (i,j)\in A", "Non-negative flows"],
        ],
        "notes": ["The constraint matrix is totally unimodular, so the LP optimum is integral: no branching is needed.",
                  "Its weakness is the reason for the next model: every truck is assumed to vanish after one load."],
    },
    {
        "id": "ftl_transshipment",
        "name": "Backhaul planning",
        "course_model": "Transshipment problem",
        "course_variations": ["lost_sales", "direct_shipment"],
        "klass": "LP / MILP",
        "used_for": "Chains of loads per truck, so trucks come home paid. This is the default FTL planner.",
        "mapping": [
            ["Transshipment points W", "Places at times: a node is 'Chicago, Tuesday 14:00'"],
            ["Flow balance at every l in W", "A truck that arrives somewhere must leave it: loaded, empty, or by waiting"],
            ["Arc cost c_ij", "Loaded arcs earn revenue minus cost. Empty arcs (deadhead) and waiting arcs only cost."],
            ["Supply s_i", "Where each truck is when the plan starts"],
            ["Lost sales u_j", "A load left unserved, at a penalty: decline it or hand it to a partner carrier"],
        ],
        "sets": [["N", "Nodes of the time-space network: (place, time)"], ["L", "Loads. Each is an arc from its pickup node to its delivery node."],
                 ["E", "Empty moves and waits between nodes"], ["K", "Trucks"]],
        "parameters": [["p_l,\\ c_l", "Revenue and cost of hauling load l"], ["c_{ij}", "Cost of an empty move or a wait on arc (i,j)"],
                       ["b_i", "Trucks that start at node i (+1) or may end there"], ["\\pi_l", "Penalty for leaving load l unserved"]],
        "variables": [["y_l \\in \\{0,1\\}", "Load l is hauled"], ["x_{ij} \\ge 0", "Trucks moving empty, or waiting, on arc (i,j)"],
                      ["u_l = 1 - y_l", "Load l is declined (lost sales)"]],
        "objective": r"\max \sum_{l\in L} (p_l - c_l)\, y_l \;-\; \sum_{(i,j)\in E} c_{ij}\, x_{ij} \;-\; \sum_{l\in L} \pi_l\, u_l",
        "constraints": [
            [r"\sum_{l\in L:\,\mathrm{to}(l)=i} y_l + \sum_{(j,i)\in E} x_{ji} + b_i \;=\; \sum_{l\in L:\,\mathrm{from}(l)=i} y_l + \sum_{(i,j)\in E} x_{ij}",
             r"\forall i\in N", "Flow balance: trucks in = trucks out at every place and time"],
            [r"y_l + u_l = 1", r"\forall l\in L", "Each load is hauled once or declined"],
            [r"y_l\in\{0,1\},\; x_{ij}\ge 0", "", "Domains"],
        ],
        "beyond": [
            "Path form. The solver works with whole routes instead of single arcs: a column is one truck's chain of loads through the network. "
            "The master problem picks one route per truck so each load is covered once. This is the same model after Dantzig-Wolfe decomposition.",
            "Exact clocks. Each route is simulated minute by minute, so time windows, dock time and the hours-of-service limits "
            "(11 h driving, 14 h on duty, 30 min break, 10 h rest, 70 h in 8 days) are exact and never approximated by a big-M constraint.",
            "End-of-plan value. A truck that finishes far from home is charged a share of the empty trip back, so the plan does not strand drivers at the horizon.",
            "Rolling horizon. The plan is solved again every few hours. Trucks on the road are fixed; everything else is re-decided.",
        ],
        "path_form": {
            "objective": r"\min \sum_{k\in K}\sum_{r\in R_k} c_r\, z_r \;+\; \sum_{l\in L} \pi_l\, u_l",
            "constraints": [
                [r"\sum_{r\in R_k} z_r \le 1", r"\forall k\in K", "One route per truck (supply). Its dual is what one more truck there is worth."],
                [r"\sum_{k}\sum_{r\in R_k:\, l\in r} z_r + u_l = 1", r"\forall l\in L", "Each load on one route, or declined (demand, single sourcing)"],
                [r"z_r\in\{0,1\},\; u_l\ge 0", "", "Domains"],
            ],
        },
        "notes": ["With no side limits the LP relaxation is almost always integral; HiGHS proves optimality over the generated routes and reports the gap.",
                  "Duals are business answers: the truck dual is the value of one more truck at that location tonight; the load dual is how much a load is worth to the plan."],
    },
    {
        "id": "objectives",
        "name": "Choosing the goal",
        "course_model": "Advanced network design",
        "course_variations": ["carbon_price", "carbon_cap", "service_level", "lost_sales", "scenarios", "robust_minmax", "cvar"],
        "klass": "MILP",
        "used_for": "Dollars, emissions, service level, empty miles or driver home time: alone, blended, or one under limits.",
        "mapping": [
            ["Carbon price", "Weighted blend: every tonne of CO2 costs a price in the objective"],
            ["Carbon cap", "One goal under limits: total CO2 at most a cap"],
            ["Service level: share delivered within X days", "At least a chosen share of stops inside their window"],
            ["Lost sales with penalty", "Declined loads"],
            ["Scenarios, robust min-max, CVaR", "Travel times are uncertain: plan for the expected day, the worst day, or the bad tail"],
        ],
        "sets": [["R", "Routes"], ["\\Xi", "Travel-time scenarios with probability \\pi_\\xi"]],
        "parameters": [["e_r", "Kilograms of CO2 on route r: gallons burned times 10.18"], ["\\ell_r^{\\xi}", "Late hours on route r in scenario \\xi, weighted by customer priority"],
                       ["m^{0}_r", "Empty miles on route r"], ["h_r", "Miles from home where route r ends"],
                       ["\\lambda^{CO2},\\lambda^{late},\\lambda^{0},\\lambda^{h}", "Prices: $ per tonne, per late hour, per empty mile, per mile from home"]],
        "variables": [["z_r", "Route r is used"], ["\\zeta,\\ \\phi_\\xi", "CVaR auxiliaries (Rockafellar-Uryasev)"]],
        "objective": r"\min \sum_{r\in R} \big(c_r - p_r + \lambda^{CO2} e_r + \lambda^{0} m^{0}_r + \lambda^{h} h_r\big) z_r \;+\; \lambda^{late}\,\rho\big[\textstyle\sum_r \ell_r^{\xi} z_r\big]",
        "constraints": [
            [r"\sum_{r} e_r z_r \le E^{cap}", "", "Carbon cap"],
            [r"\sum_{r} \mathrm{late}_r\, z_r \le (1-\alpha)\sum_{r} \mathrm{stops}_r\, z_r", "", "Service level: at least a share alpha of stops on time"],
            [r"\sum_{r} m^{0}_r z_r \le q \sum_{r} (m^{0}_r + m_r) z_r", "", "Empty-mile cap"],
            [r"\rho = \mathbb{E}:\ \sum_\xi \pi_\xi \textstyle\sum_r \ell_r^{\xi} z_r", "", "Expected lateness"],
            [r"\rho = \max:\ \eta \ge \textstyle\sum_r \ell_r^{\xi} z_r", r"\forall \xi", "Worst case (robust min-max)"],
            [r"\rho = \mathrm{CVaR}_\alpha:\ \zeta + \tfrac{1}{1-\alpha}\sum_\xi \pi_\xi \phi_\xi,\quad \phi_\xi \ge \textstyle\sum_r \ell_r^{\xi} z_r - \zeta", r"\forall \xi", "Risk-averse: the average of the worst (1-alpha) share of days"],
        ],
        "notes": ["Single goal: one term carries weight 1 and the others a tiny weight, so they only break ties.",
                  "The trade-off frontier is the weighted-sum method: raise the price on one goal step by step and re-solve. Each point is an efficient plan.",
                  "The dual of a limit is its price: the dual of the carbon cap is the cost of the last tonne avoided."],
    },
    {
        "id": "ltl_linehaul",
        "name": "LTL load building and linehaul",
        "course_model": "Capacitated facility location",
        "course_variations": ["single_sourcing_assignment", "direct_shipment", "max_transit_time_direct", "variable_facility_cost", "lost_sales", "carbon_price"],
        "klass": "MILP",
        "used_for": "Each evening: which freight rides a direct trailer, which is consolidated through the Boston hub, and how many trailers run on each lane.",
        "mapping": [
            ["Warehouse l opened by binary y_l at fixed cost f_l", "A trailer running on lane (a,b): integer y_ab at the cost of the trip"],
            ["Capacity activation: use_l <= beta_l y_l", "Freight rides only trailers that run, up to weight and pallet capacity"],
            ["Single sourcing z_lj", "Each origin-destination group takes one path: direct or through the hub"],
            ["Direct shipment arcs S to C", "The direct lane that skips the hub"],
            ["Variable facility cost q_l", "Cross-dock handling per hundredweight at the hub"],
            ["Max transit time", "A path that misses the morning cutoff is allowed only at a late penalty"],
        ],
        "sets": [["T", "Terminals, with hub h"], ["G", "Freight groups g = (origin o_g, destination d_g)"], ["P_g", "Paths for group g: direct, via hub, or hold a night"],
                 ["A", "Lanes (a,b) between terminals"]],
        "parameters": [["w_g,\\ \\kappa_g", "Weight and pallets of group g"], ["\\beta^{w},\\ \\beta^{\\kappa}", "Trailer capacity: 42,000 lb and 26 pallets"],
                       ["f_{ab}", "Cost of one trailer on lane (a,b): miles times cost per mile"], ["q", "Handling cost per cwt at the hub"],
                       ["\\pi_{gp}", "Late or hold penalty of path p for group g"], ["n_a", "Linehaul tractors at terminal a tonight"]],
        "variables": [["z_{gp}\\in\\{0,1\\}", "Group g takes path p"], ["y_{ab}\\in\\mathbb{Z}_{\\ge 0}", "Trailers on lane (a,b)"]],
        "objective": r"\min \sum_{(a,b)\in A} f_{ab}\, y_{ab} \;+\; \sum_{g\in G}\sum_{p\in P_g} \big(q\,w_g\,[p=\mathrm{hub}] + \pi_{gp}\big) z_{gp}",
        "constraints": [
            [r"\sum_{p\in P_g} z_{gp} = 1", r"\forall g\in G", "Single sourcing: one path per group"],
            [r"\sum_{g,p:\,(a,b)\in p} w_g\, z_{gp} \le \beta^{w}\, y_{ab}", r"\forall (a,b)\in A", "Weight link: freight needs a trailer that runs"],
            [r"\sum_{g,p:\,(a,b)\in p} \kappa_g\, z_{gp} \le \beta^{\kappa}\, y_{ab}", r"\forall (a,b)\in A", "Pallet link"],
            [r"\sum_{b} y_{ab} \le n_a", r"\forall a\in T", "No more departures than tractors at the terminal"],
            [r"z_{gp}\in\{0,1\},\; y_{ab}\in\mathbb{Z}_{\ge 0}", "", "Domains"],
        ],
        "notes": ["The trade-off is the transshipment one: consolidation through the hub fills trailers, at the price of a detour and a handling.",
                  "The yardstick shown beside each plan is 'every lane direct', the plan with no consolidation at all."],
    },
    {
        "id": "ltl_pnd",
        "name": "Pickup and delivery routes",
        "course_model": "Beyond the course models",
        "course_variations": [],
        "klass": "VRP with time windows",
        "used_for": "Each morning: which local truck visits which stops, in what order.",
        "mapping": [
            ["Single sourcing", "Each stop is visited by exactly one truck"],
            ["Capacity", "Weight and pallets on board never exceed the truck, counting deliveries going out and pickups coming back"],
            ["No course equivalent", "Sequence and clock: arrival at each stop inside its window, and back at the terminal by the end of the shift"],
        ],
        "sets": [["V", "Stops, plus the terminal 0"], ["K", "Local trucks"]],
        "parameters": [["d_{ij},\\ \\tau_{ij}", "Miles and minutes between stops"], ["[a_i, b_i]", "Time window of stop i"], ["q_i", "Load change at stop i: + for a pickup, - for a delivery"],
                       ["Q", "Truck capacity"]],
        "variables": [["x_{ijk}\\in\\{0,1\\}", "Truck k drives from i to j"], ["t_i", "Arrival time at stop i"], ["\\ell_i", "Load on board after stop i"]],
        "objective": r"\min \sum_{k}\sum_{i,j} (c^{mi} d_{ij} + c^{h}\tau_{ij})\, x_{ijk} + \sum_k F\, x_{0\cdot k} + \sum_i \pi_i\,(1-\textstyle\sum_{j,k} x_{ijk})",
        "constraints": [
            [r"\sum_{k}\sum_{j} x_{ijk} \le 1", r"\forall i\in V", "Each stop on one route, or dropped to tomorrow at a penalty"],
            [r"\sum_j x_{ijk} = \sum_j x_{jik}", r"\forall i, k", "Flow balance: a truck that enters a stop leaves it"],
            [r"t_j \ge t_i + s_i + \tau_{ij} - M(1 - x_{ijk})", r"\forall i,j,k", "Time moves forward along a route"],
            [r"a_i \le t_i \le b_i", r"\forall i", "Time windows (late arrival allowed at a penalty)"],
            [r"0 \le \ell_i \le Q,\quad \ell_j = \ell_i + q_j \text{ if } x_{ijk}=1", "", "Capacity on board"],
        ],
        "notes": ["Solved with Google OR-Tools: cheapest insertion for a first plan, then guided local search, a large-neighbourhood method that keeps removing and rebuilding parts of the routes.",
                  "This is a heuristic: it returns a good plan in a second or two and does not prove optimality."],
    },
]


def catalog() -> dict:
    return {"course_url": COURSE_URL, "models": MODELS}
