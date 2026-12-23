# The optimization models

Notation follows the network-design models at [gehirn.cc/network](https://gehirn.cc/network). Each model names the course model it starts from and what was added. The same content, typeset, is in the app under **Planning → The model, in math**.

## FTL assignment

*LP.* One load per truck. The textbook starting point, and the planner's 'no chaining' mode.

**Starts from:** Transportation problem

| In the course material | In the TMS |
| --- | --- |
| Sources S with supply s_i | Trucks, each able to haul one load: s_i = 1 |
| Customers C with demand gamma_j | Loads, each needing one truck: gamma_j = 1 |
| Unit cost c_ij | Empty drive from truck i to the pickup of load j, plus the loaded trip, minus the revenue |
| Flow x_ij | x_ij = 1 when truck i hauls load j |

**Sets**

- $S$: Trucks available in the planning window
- $C$: Loads to haul
- $A$: Feasible pairs (i,j): right equipment, pickup reachable inside its window

**Parameters**

- $c_{ij}$: Cost of truck i hauling load j: deadhead + loaded miles, fuel, driver pay
- $p_j$: Revenue of load j
- $s_i = 1$: One load per truck

**Decisions**

- $x_{ij} \ge 0$: Truck i hauls load j. The LP gives 0 or 1 by itself.

**Objective**

$$\min \sum_{(i,j)\in A} (c_{ij} - p_j)\, x_{ij}$$

**Subject to**

- $\sum_{j\in C} x_{ij} \le s_i$ $\forall i\in S$: A truck hauls at most one load (supply)
- $\sum_{i\in S} x_{ij} \le \gamma_j$ $\forall j\in C$: A load is hauled at most once (demand, as an inequality: lost sales allowed)
- $x_{ij} \ge 0$ $\forall (i,j)\in A$: Non-negative flows

> The constraint matrix is totally unimodular, so the LP optimum is integral: no branching is needed.
> Its weakness is the reason for the next model: every truck is assumed to vanish after one load.

## Backhaul planning

*LP / MILP.* Chains of loads per truck, so trucks come home paid. This is the default FTL planner.

**Starts from:** Transshipment problem with lost sales, direct shipment

| In the course material | In the TMS |
| --- | --- |
| Transshipment points W | Places at times: a node is 'Chicago, Tuesday 14:00' |
| Flow balance at every l in W | A truck that arrives somewhere must leave it: loaded, empty, or by waiting |
| Arc cost c_ij | Loaded arcs earn revenue minus cost. Empty arcs (deadhead) and waiting arcs only cost. |
| Supply s_i | Where each truck is when the plan starts |
| Lost sales u_j | A load left unserved, at a penalty: decline it or hand it to a partner carrier |

**Sets**

- $N$: Nodes of the time-space network: (place, time)
- $L$: Loads. Each is an arc from its pickup node to its delivery node.
- $E$: Empty moves and waits between nodes
- $K$: Trucks

**Parameters**

- $p_l,\ c_l$: Revenue and cost of hauling load l
- $c_{ij}$: Cost of an empty move or a wait on arc (i,j)
- $b_i$: Trucks that start at node i (+1) or may end there
- $\pi_l$: Penalty for leaving load l unserved

**Decisions**

- $y_l \in \{0,1\}$: Load l is hauled
- $x_{ij} \ge 0$: Trucks moving empty, or waiting, on arc (i,j)
- $u_l = 1 - y_l$: Load l is declined (lost sales)

**Objective**

$$\max \sum_{l\in L} (p_l - c_l)\, y_l \;-\; \sum_{(i,j)\in E} c_{ij}\, x_{ij} \;-\; \sum_{l\in L} \pi_l\, u_l$$

**Subject to**

- $\sum_{l\in L:\,\mathrm{to}(l)=i} y_l + \sum_{(j,i)\in E} x_{ji} + b_i \;=\; \sum_{l\in L:\,\mathrm{from}(l)=i} y_l + \sum_{(i,j)\in E} x_{ij}$ $\forall i\in N$: Flow balance: trucks in = trucks out at every place and time
- $y_l + u_l = 1$ $\forall l\in L$: Each load is hauled once or declined
- $y_l\in\{0,1\},\; x_{ij}\ge 0$ : Domains

**Path form, as solved**

$$\min \sum_{k\in K}\sum_{r\in R_k} c_r\, z_r \;+\; \sum_{l\in L} \pi_l\, u_l$$

- $\sum_{r\in R_k} z_r \le 1$ $\forall k\in K$: One route per truck (supply). Its dual is what one more truck there is worth.
- $\sum_{k}\sum_{r\in R_k:\, l\in r} z_r + u_l = 1$ $\forall l\in L$: Each load on one route, or declined (demand, single sourcing)
- $z_r\in\{0,1\},\; u_l\ge 0$ : Domains

**Beyond the course model**

- Path form. The solver works with whole routes instead of single arcs: a column is one truck's chain of loads through the network. The master problem picks one route per truck so each load is covered once. This is the same model after Dantzig-Wolfe decomposition.
- Exact clocks. Each route is simulated minute by minute, so time windows, dock time and the hours-of-service limits (11 h driving, 14 h on duty, 30 min break, 10 h rest, 70 h in 8 days) are exact and never approximated by a big-M constraint.
- End-of-plan value. A truck that finishes far from home is charged a share of the empty trip back, so the plan does not strand drivers at the horizon.
- Rolling horizon. The plan is solved again every few hours. Trucks on the road are fixed; everything else is re-decided.

> With no side limits the LP relaxation is almost always integral; HiGHS proves optimality over the generated routes and reports the gap.
> Duals are business answers: the truck dual is the value of one more truck at that location tonight; the load dual is how much a load is worth to the plan.

## Choosing the goal

*MILP.* Dollars, emissions, service level, empty miles or driver home time: alone, blended, or one under limits.

**Starts from:** Advanced network design with carbon price, carbon cap, service level, lost sales, scenarios, robust minmax, cvar

| In the course material | In the TMS |
| --- | --- |
| Carbon price | Weighted blend: every tonne of CO2 costs a price in the objective |
| Carbon cap | One goal under limits: total CO2 at most a cap |
| Service level: share delivered within X days | At least a chosen share of stops inside their window |
| Lost sales with penalty | Declined loads |
| Scenarios, robust min-max, CVaR | Travel times are uncertain: plan for the expected day, the worst day, or the bad tail |

**Sets**

- $R$: Routes
- $\Xi$: Travel-time scenarios with probability \pi_\xi

**Parameters**

- $e_r$: Kilograms of CO2 on route r: gallons burned times 10.18
- $\ell_r^{\xi}$: Late hours on route r in scenario \xi, weighted by customer priority
- $m^{0}_r$: Empty miles on route r
- $h_r$: Miles from home where route r ends
- $\lambda^{CO2},\lambda^{late},\lambda^{0},\lambda^{h}$: Prices: $ per tonne, per late hour, per empty mile, per mile from home

**Decisions**

- $z_r$: Route r is used
- $\zeta,\ \phi_\xi$: CVaR auxiliaries (Rockafellar-Uryasev)

**Objective**

$$\min \sum_{r\in R} \big(c_r - p_r + \lambda^{CO2} e_r + \lambda^{0} m^{0}_r + \lambda^{h} h_r\big) z_r \;+\; \lambda^{late}\,\rho\big[\textstyle\sum_r \ell_r^{\xi} z_r\big]$$

**Subject to**

- $\sum_{r} e_r z_r \le E^{cap}$ : Carbon cap
- $\sum_{r} \mathrm{late}_r\, z_r \le (1-\alpha)\sum_{r} \mathrm{stops}_r\, z_r$ : Service level: at least a share alpha of stops on time
- $\sum_{r} m^{0}_r z_r \le q \sum_{r} (m^{0}_r + m_r) z_r$ : Empty-mile cap
- $\rho = \mathbb{E}:\ \sum_\xi \pi_\xi \textstyle\sum_r \ell_r^{\xi} z_r$ : Expected lateness
- $\rho = \max:\ \eta \ge \textstyle\sum_r \ell_r^{\xi} z_r$ $\forall \xi$: Worst case (robust min-max)
- $\rho = \mathrm{CVaR}_\alpha:\ \zeta + \tfrac{1}{1-\alpha}\sum_\xi \pi_\xi \phi_\xi,\quad \phi_\xi \ge \textstyle\sum_r \ell_r^{\xi} z_r - \zeta$ $\forall \xi$: Risk-averse: the average of the worst (1-alpha) share of days

> Single goal: one term carries weight 1 and the others a tiny weight, so they only break ties.
> The trade-off frontier is the weighted-sum method: raise the price on one goal step by step and re-solve. Each point is an efficient plan.
> The dual of a limit is its price: the dual of the carbon cap is the cost of the last tonne avoided.

## LTL load building and linehaul

*MILP.* Each evening: which freight rides a direct trailer, which is consolidated through the Boston hub, and how many trailers run on each lane.

**Starts from:** Capacitated facility location with single sourcing assignment, direct shipment, max transit time direct, variable facility cost, lost sales, carbon price

| In the course material | In the TMS |
| --- | --- |
| Warehouse l opened by binary y_l at fixed cost f_l | A trailer running on lane (a,b): integer y_ab at the cost of the trip |
| Capacity activation: use_l <= beta_l y_l | Freight rides only trailers that run, up to weight and pallet capacity |
| Single sourcing z_lj | Each origin-destination group takes one path: direct or through the hub |
| Direct shipment arcs S to C | The direct lane that skips the hub |
| Variable facility cost q_l | Cross-dock handling per hundredweight at the hub |
| Max transit time | A path that misses the morning cutoff is allowed only at a late penalty |

**Sets**

- $T$: Terminals, with hub h
- $G$: Freight groups g = (origin o_g, destination d_g)
- $P_g$: Paths for group g: direct, via hub, or hold a night
- $A$: Lanes (a,b) between terminals

**Parameters**

- $w_g,\ \kappa_g$: Weight and pallets of group g
- $\beta^{w},\ \beta^{\kappa}$: Trailer capacity: 42,000 lb and 26 pallets
- $f_{ab}$: Cost of one trailer on lane (a,b): miles times cost per mile
- $q$: Handling cost per cwt at the hub
- $\pi_{gp}$: Late or hold penalty of path p for group g
- $n_a$: Linehaul tractors at terminal a tonight

**Decisions**

- $z_{gp}\in\{0,1\}$: Group g takes path p
- $y_{ab}\in\mathbb{Z}_{\ge 0}$: Trailers on lane (a,b)

**Objective**

$$\min \sum_{(a,b)\in A} f_{ab}\, y_{ab} \;+\; \sum_{g\in G}\sum_{p\in P_g} \big(q\,w_g\,[p=\mathrm{hub}] + \pi_{gp}\big) z_{gp}$$

**Subject to**

- $\sum_{p\in P_g} z_{gp} = 1$ $\forall g\in G$: Single sourcing: one path per group
- $\sum_{g,p:\,(a,b)\in p} w_g\, z_{gp} \le \beta^{w}\, y_{ab}$ $\forall (a,b)\in A$: Weight link: freight needs a trailer that runs
- $\sum_{g,p:\,(a,b)\in p} \kappa_g\, z_{gp} \le \beta^{\kappa}\, y_{ab}$ $\forall (a,b)\in A$: Pallet link
- $\sum_{b} y_{ab} \le n_a$ $\forall a\in T$: No more departures than tractors at the terminal
- $z_{gp}\in\{0,1\},\; y_{ab}\in\mathbb{Z}_{\ge 0}$ : Domains

> The trade-off is the transshipment one: consolidation through the hub fills trailers, at the price of a detour and a handling.
> The yardstick shown beside each plan is 'every lane direct', the plan with no consolidation at all.

## Pickup and delivery routes

*VRP with time windows.* Each morning: which local truck visits which stops, in what order.

**Starts from:** Beyond the course models

| In the course material | In the TMS |
| --- | --- |
| Single sourcing | Each stop is visited by exactly one truck |
| Capacity | Weight and pallets on board never exceed the truck, counting deliveries going out and pickups coming back |
| No course equivalent | Sequence and clock: arrival at each stop inside its window, and back at the terminal by the end of the shift |

**Sets**

- $V$: Stops, plus the terminal 0
- $K$: Local trucks

**Parameters**

- $d_{ij},\ \tau_{ij}$: Miles and minutes between stops
- $[a_i, b_i]$: Time window of stop i
- $q_i$: Load change at stop i: + for a pickup, - for a delivery
- $Q$: Truck capacity

**Decisions**

- $x_{ijk}\in\{0,1\}$: Truck k drives from i to j
- $t_i$: Arrival time at stop i
- $\ell_i$: Load on board after stop i

**Objective**

$$\min \sum_{k}\sum_{i,j} (c^{mi} d_{ij} + c^{h}\tau_{ij})\, x_{ijk} + \sum_k F\, x_{0\cdot k} + \sum_i \pi_i\,(1-\textstyle\sum_{j,k} x_{ijk})$$

**Subject to**

- $\sum_{k}\sum_{j} x_{ijk} \le 1$ $\forall i\in V$: Each stop on one route, or dropped to tomorrow at a penalty
- $\sum_j x_{ijk} = \sum_j x_{jik}$ $\forall i, k$: Flow balance: a truck that enters a stop leaves it
- $t_j \ge t_i + s_i + \tau_{ij} - M(1 - x_{ijk})$ $\forall i,j,k$: Time moves forward along a route
- $a_i \le t_i \le b_i$ $\forall i$: Time windows (late arrival allowed at a penalty)
- $0 \le \ell_i \le Q,\quad \ell_j = \ell_i + q_j \text{ if } x_{ijk}=1$ : Capacity on board

> Solved with Google OR-Tools: cheapest insertion for a first plan, then guided local search, a large-neighbourhood method that keeps removing and rebuilding parts of the routes.
> This is a heuristic: it returns a good plan in a second or two and does not prove optimality.
