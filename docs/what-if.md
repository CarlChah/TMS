# The what-if lab

The lab replays the loaded carrier's freight (the sample carrier, or the company's own uploaded data)
with and without a disruption, and under different ways of planning the truckloads. It exists to answer one question honestly: **what is the optimizer
worth when things go wrong?**

## What a comparison is

A comparison is a grid of full simulation runs, called arms:

| | Normal fortnight | With the shock |
| --- | --- | --- |
| Optimizer | run | run |
| Out-and-back rule | run | run |
| Nearest-truck dispatcher (optional) | run | run |

Each arm is the same live engine that drives the Control tower, run for 14 days plus two more so
the last loads deliver and bill. It runs in its own process with its own in-memory database, so the
live demo is never touched. Up to `TMS_LAB_WORKERS` arms run at once. A finished arm is stored and
reused: the normal fortnight is simulated once per planner, then every later shock only needs the
shocked runs.

## The three planners

- **Optimizer.** The planner from the Planning screen. It re-solves the truckload plan every four
  hours with the standing goal and chains loads so a truck that delivers in Chicago picks up near Chicago.
- **Out-and-back rule.** First come, first served: the nearest free truck takes the load, delivers it,
  and drives home empty. This is the yardstick the Planning screen already uses.
- **Nearest-truck dispatcher.** A sharper manual rule. The truck stays where it delivered, so the
  nearest-truck rule gives it a return load when one is waiting nearby. It also takes a load-board
  offer when the pickup is within 120 miles and the load carries the truck at least 150 miles closer to home.

Only truckload planning differs between the columns. LTL routes and linehaul, the automatic fixes for
late and broken-down trucks, and handing overflow to partner carriers work the same way in all of them.
That keeps the comparison about one thing.

## Why the comparison is fair

Two runs are only comparable if they face the same world. The live simulator aims its random events
at wherever trucks happen to be (a crash near a truck that is driving, a slow dock at the next stop),
so two different plans would drift into two different worlds and the difference between them would be
partly luck.

The lab uses **common random numbers** instead. Before the first truck moves, the whole fortnight of
background events is drawn from the seed alone:

- rush hours in each metro area, by day;
- storms, crashes and short closures, at fixed times and at fixed places on the lanes out of the Boston hub;
- breakdowns and slow docks, at fixed times, each with a fixed ranking of which truck or dock is unluckiest.
  Truckload and LTL trucks have separate draws, so changing how truckloads are planned cannot move bad
  luck onto, or off, the LTL network;
- time spent at each dock, keyed by the stop itself (place, kind, orders), not by when it was planned.

The shock is added on top. Every background event of the normal fortnight is also in the shocked one.

Runs are repeatable: the same request gives the same numbers.

## Chance, and how the screen handles it

Even with the same world, a small change early on (one truck leaving ten minutes later) can cascade
into different choices later. So a difference between two runs is part signal and part chance.

- With **one world**, a gap is treated as real only above a fixed floor: about $6,000 of margin, one
  point of on-time delivery, and similar floors for the other rows.
- With **three worlds** (three different draws of background events, same orders and fleet), figures
  are averages, and a gap counts only when every world agrees on its direction.

Changes that pass are shown in green or red. The rest are shown in grey with an ≈ sign. The sentences
under "What it shows" follow the same rule, and they say so when the optimizer gains little, when a
shock hurts every planner alike, or when a simple rule comes out ahead.

## The shocks

| Shock | What changes in the simulation |
| --- | --- |
| Winter storm | A weather area over a region for a set number of hours. Trucks inside drive at the chosen share of normal speed |
| Highway closure | A named stretch of interstate is removed from the road graph. Trucks reroute |
| Trucks out of service | A fixed set of long-haul tractors is parked as each finishes its current load, until the end date |
| Demand surge | Extra contract truckloads on the lanes customers already ship, booked 10 to 30 hours before pickup |
| Diesel price spike | The pump price rises for the period. Prices quoted to customers stay as they were |
| Breakdown wave | Breakdowns arrive at a multiple of the normal rate |
| Dock congestion | Every dock within 60 miles of a city adds a fixed wait to each visit |

A shock can also raise what partner carriers charge while it lasts, because a storm or a surge makes
trucks scarce for everyone.

## Running it on a company's own data

A comparison replays whichever carrier the signed-in company has loaded. For an upload, each run
starts again from the workbook as it was uploaded (its trucks, drivers, orders and business rules),
not from the live screens, so the planners are compared on the same starting point and nothing live
changes. The shocks follow the company's own map: storms, closures and dock congestion are offered
at its twelve largest terminals, the closure is the interstate nearest each terminal, and the
number of trucks that can be parked is capped at 60% of its long-haul fleet. The replay can be
shorter than the data (2, 7, 14 or 28 days, or all of it); a shorter one keeps the orders picked up
inside those days.

## What a run costs

One run is one process that simulates every day of the replay. Measured on one full processor
core: the 62-truck sample takes about 13 seconds per simulated day and 160 MB; the 198-truck
national sample about 30 seconds and 220 MB. The lab estimates from that
(`0.18 s x trucks + 0.05 s x orders per day`, for each simulated day, divided by the processor share
it has) and shows the estimate before a comparison starts. An upload at the limit of 250 trucks and
5,000 orders over two weeks comes to about 17 minutes a run, so about 35 minutes for the smallest
comparison on four cores and 70 on two. That largest size is an estimate from the two measured sizes, not a measurement.

The server protects itself:

- It reads its processor share and memory from the container's limits (or from `TMS_LAB_CORES` and
  `TMS_LAB_MEMORY_MB`). With less than 600 MB it offers the saved examples only, because a run
  beside the live app would exhaust the memory. This is the case on a free hosting instance.
- It never starts more runs at once than fit in memory, and declines a comparison estimated to take
  longer than `TMS_LAB_MAX_MINUTES` (120 by default), saying how to make it smaller.
- A run that takes six times its estimate (at least 30 minutes) is stopped.
- Each company can have two comparisons waiting at a time.
- `TMS_LAB_RUNS=off` switches new comparisons off whatever the machine; `on` skips the memory check.

## What it leaves out

- Partner carriers are not slowed by the storm or the closure. Their price can rise; their transit time does not.
- Customers do not cancel or rebook when service slips, and a late delivery costs nothing in dollars. Service is reported beside margin, not folded into it.
- Prices already quoted do not follow the diesel price. A real fuel surcharge would pass part of a spike to the customer.
- The saved examples are the sample carrier's. A company's own comparisons are made on the machine the app runs on, and a small hosted instance declines them (see below).
- Margin counts freight delivered inside the 16 days. The "orders still open at the end" row shows what was left.

## API

| Call | What it does |
| --- | --- |
| `GET /api/lab/catalog` | The shocks, their settings and the planners |
| `POST /api/lab/runs` | Start a comparison: `{"shock": {"type": "storm", ...}, "policies": ["optimizer", "out_and_back"], "worlds": 1}` |
| `GET /api/lab/runs` | Every comparison, newest first |
| `GET /api/lab/runs/{id}` | Progress by arm, then the summary |
| `DELETE /api/lab/runs/{id}` | Stop a running comparison, or remove a finished one |

One arm can also be run from a shell: `python -m app.lab.worker spec.json result.json` from `api/`.
