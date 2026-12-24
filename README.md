# Harborline TMS

A transportation management system for a trucking company that owns its trucks.
It plans full-truckload and less-than-truckload freight, finds paying loads for the
trip home, runs the fleet live on a map of the United States, reacts to traffic,
weather and breakdowns as they happen, and bills the customer when the freight is delivered.

It ships with a sample carrier, **Harborline Freight** of Boston, so everything runs on
realistic made-up data with one command.

![Control tower](docs/img/control-tower.png)

| Dispatch board | LTL network |
|---|---|
| ![Dispatch board](docs/img/dispatch.png) | ![LTL network](docs/img/ltl.png) |

## What it does

| Area | What you get |
| --- | --- |
| **Control tower** | Every truck moving on a live map, alerts with costed fixes, a feed of what just happened |
| **Dispatch board** | One row per truck, one block per trip. Drag a load onto a truck; the board checks driver hours and the pickup window |
| **Orders** | Quote, book, track and cancel loads. Each order shows its price line by line, its trips and its full history |
| **Planning** | The optimizer. Choose what "best" means (dollars, emissions, service, empty miles, driver home time), solve, compare scenarios, trace trade-off curves, commit |
| **What-if lab** | Pick a shock (storm, highway closure, trucks out of service, demand surge, diesel spike, breakdown wave, dock congestion) and replay the same two weeks with and without it, under the optimizer and under a manual rule |
| **LTL network** | Six terminals in the Northeast. City routes by day, trailers between terminals overnight, small lanes combined through the Boston hub |
| **Fleet** | Tractors, trailers, drivers, legal driving hours left, maintenance due |
| **Service** | On-time performance by customer, lane and terminal, and the cause of every late order |
| **Finance** | Revenue, cost, margin by customer and lane, invoices, driver pay, emissions, and what the backhauls saved |
| **Learn** | A guided tour, a plain-language glossary, and the optimization models written out in math |

## Run it

With Docker:

```bash
docker compose up --build
```

Then open <http://localhost:3000>. The API is at <http://localhost:8000/docs>.

Without Docker (Python 3.11+ and Node 20+):

```bash
make setup      # once: Python environment, optimizer, web packages
make api        # terminal 1: API on :8000, SQLite file database
make web        # terminal 2: web app on :3000
```

Press **Run** in the bar at the top. One real second is one simulated minute by default;
speed it up to 1800x to watch a full day in under a minute. **Restart demo** replays the
same two weeks from the start.

## The sample carrier

- Hub in Boston. LTL terminals in Portland ME, Hartford, Albany, Newark and Harrisburg.
- Long-haul lanes to Chicago, Columbus, Charlotte, Atlanta, Jacksonville and Dallas.
- 62 tractors (33 long-haul sleepers, 16 city trucks, 13 linehaul tractors), 110 trailers of which 20 are refrigerated, 70 drivers.
- About 150 contract truckloads, 90 spot-market offers and 480 LTL shipments over two weeks, from 40 customers.
- Everything is generated from a seed, so the demo is the same every time. Change `TMS_SEED` for a different fortnight.

Distances come from a real highway graph built from Natural Earth data (public domain):
interstates, US highways and state highways, about 11,000 road segments. Routed mileage is
within a few percent of the real thing (Boston to Chicago: 960 miles here, 983 on the road).
No map key is needed.

## The optimizer, and where the theory comes from

The planning models start from the network-design models at [gehirn.cc/network](https://gehirn.cc/network)
and use the same notation. The **Planning → The model, in math** tab writes each one out in full.

| In the TMS | Course model it starts from | What was added |
| --- | --- | --- |
| One load per truck | Transportation problem | Equipment and time-window feasibility |
| Chained loads and backhauls | Transshipment (flow balance at every node) | Solved in path form: every feasible chain of loads per truck is a column, with driver hours, dock windows and dwell simulated exactly |
| Turning loads down | Demand as an inequality (lost sales) | A penalty by customer tier; spot-market offers are free to leave |
| Carbon price, carbon cap | Carbon price and carbon cap variations | Emissions from fuel burned loaded and empty, per tractor |
| On-time target | Service-level variation | Lateness weighted by customer tier |
| Uncertain travel times | Scenarios, robust min-max, CVaR | Applied to lateness across traffic scenarios |
| LTL trailers between terminals | Facility location: the link constraint | Integer trailers per lane, direct or via the hub, tractor availability |
| LTL city routes | Beyond the catalog | Vehicle routing with time windows and capacities (OR-Tools) |

You choose the goal in three ways: **one goal**, a **blend** (everything priced in dollars, for example
carbon at $100 a tonne), or **one goal under limits** (maximise profit subject to a carbon cap and an
on-time target). Limits that bind get a price, read from the dual of their constraint. Every solve is
kept as a scenario and compared with the manual rule of thumb: nearest free truck, drive home empty.

Solvers: [HiGHS](https://highs.dev) for the linear and integer programs, [OR-Tools](https://developers.google.com/optimization) for routing.

## Live operations

The database is the single source of truth and the simulation advances it in five-minute steps.

- **Trucks** follow the highway graph at the speed conditions allow.
- **Drivers** follow the US hours-of-service rules: 11 hours driving in a 14-hour day, a 30-minute break after 8 hours, 10 hours of rest, 70 hours in 8 days with a 34-hour restart.
- **Signals** arrive through one provider interface: rush hours, accidents, storms, road closures, breakdowns and slow docks. Today they are simulated; a Google Maps traffic provider can be dropped in behind the same interface.
- **Exceptions**: when a truck will miss a window the system raises an alert with costed options (reschedule the appointment, hand the load to another truck, send a rescue truck). On autopilot it applies the cheap ones and logs what it did.
- **Re-planning**: the truckload plan is re-solved every four hours and whenever something material changes. Trips you lock or dispatch by hand are planned around, never undone. A load that has been planned stays a commitment.
- **Spot market**: a simulated load board posts one-off loads, mostly out of the markets where trucks end up. The planner takes one only when it beats driving home empty.
- **Partner carriers**: when no truck of ours can reach a contract load in time, it is handed to a partner carrier at a quoted price. We keep the customer and the invoice, the screens show the margin kept or lost, and a load is only turned down when the partner price is too far above what the customer pays. A dispatcher can also hand a load over by hand from the order panel.
- **Real driver hours**: 11 hours driving, 14-hour day, 30-minute break, 10 hours rest, and 70 hours on duty counted over a rolling eight days from a daily log.
- **Speed policy**: tell the fleet to cruise eco, standard or fast. Slower trucks burn about 7% less fuel and CO2 per mile but spend more driver hours, so the emissions goal has a real lever to pull.

## The what-if lab

The lab answers one question: what is the optimizer worth when things go wrong? It replays the sample
fortnight several times in the background, each in its own process and database, and compares them.

- **Fair by construction.** Every run has the same orders, fleet and drivers. Background weather, rush
  hours, crashes, breakdowns and slow docks are drawn from the seed before any truck moves, so every
  planner faces the same ones. The only differences are the shock and who plans the truckloads.
- **Three planners.** The optimizer; the out-and-back rule the Planning screen uses as its yardstick; and a
  sharper nearest-truck dispatcher that waits for a return load.
- **Honest about chance.** A gap is coloured only when it is larger than a different draw of luck could
  produce. Run three worlds and a gap counts only if every world agrees on its direction. Where the
  optimizer gains little, or a simple rule comes out ahead, the screen says so.

Saved examples for each shock ship with the code, so the screen has results before the first run.
A fresh comparison takes roughly four minutes per batch of runs. [How it works and what it leaves out](docs/what-if.md).

## Layout

```
api/         FastAPI service: data model, live engine, planning layer, billing, analytics
  app/sim/   the simulation engine and signal providers
  scripts/   build_roadgraph.py rebuilds the highway graph from Natural Earth
optimizer/   tms_optimizer: FTL, LTL, hours of service, objectives (no web or database code)
web/         Next.js app (TypeScript, MapLibre)
docs/        plain-language notes on the models and the data
```

## Tests

```bash
make test
```

- `optimizer/tests`: known-answer cases for the truckload and LTL models and the hours-of-service rules.
- `api/tests`: pricing, the dispatcher workflows end to end, and a smoke test that also runs on PostgreSQL in CI.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./tms.db` | Use `postgresql://user:pass@host/db` for PostgreSQL |
| `TMS_SEED` | `7` | Seed for the sample carrier |
| `TMS_SIM_START` | `2027-01-11T04:00:00` | First morning of the demo, a Monday, in network (US Eastern) time |
| `TMS_AUTOSTART` | `1` | Start the clock when the API starts |
| `TMS_LAB_DIR` | `api/.lab` | Where what-if results are kept |
| `TMS_LAB_WORKERS` | CPU cores minus one, at most 4 | How many what-if runs go at once |
| `NEXT_PUBLIC_API_URL` | same host, port 8000 | Where the web app finds the API |

## What comes next

- **Your own data**: an Excel template upload. The sample carrier already enters through the same import path, with validation.
- **Accounts**: every record carries a company id, so sign-in and saved workspaces can be added without reshaping the data.
- **Google Maps**: live traffic and drive times behind the existing provider interface.

Map data: [Natural Earth](https://www.naturalearthdata.com), public domain.
