# GehirnTruckOp TMS

A transportation management system for a trucking company that owns its trucks.
It plans full-truckload and less-than-truckload freight, finds paying loads for the
trip home, runs the fleet live on a map of the United States, reacts to traffic,
weather and breakdowns as they happen, and bills the customer when the freight is delivered.

## Three ways to use it

| | How | Good to know |
| --- | --- | --- |
| **1. Online** | **[Open it in your browser](https://gehirn.cc/tms)** | Nothing to install. It runs on a free server, so if nobody has used it for a while it takes about a minute to wake up. |
| **2. Desktop app** | **[Download the app](#download-the-desktop-app)** for Mac, Windows or Linux | Installs like any other app: no Docker, no Terminal. Works without internet and keeps your work on your own computer. |
| **3. Run it yourself** | `docker compose up --build` | For developers, or to host it for your own company. See [Run it yourself](#run-it-yourself). |

Whichever you pick, choose **Try the demo without an account** and you are inside a working carrier, **GehirnTruckOp** of
Boston, with realistic made-up trucks, drivers and two weeks of freight.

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
| **Driver's phone** | A web page each driver opens on their phone, nothing to install: their trip and stops, legal hours, proof of delivery with a signature and photos, problem reports and messages with dispatch. See [docs/driver.md](docs/driver.md) |
| **Service** | On-time performance by customer, lane and terminal, and the cause of every late order |
| **Finance** | Revenue, cost, margin by customer and lane, invoices, driver pay, emissions, and what the backhauls saved |
| **Learn** | A guided tour, a plain-language glossary, and the optimization models written out in math |

**Customer portal.** Each shipper gets a private, phone-friendly site: live tracking of its own freight, instant prices it can book, invoices and printable paperwork, plus a public tracking link for one shipment. See [docs/customer-portal.md](docs/customer-portal.md).

**Paperwork, extra charges and files.** Staff and customers store documents with each shipment (signed bills of lading, delivery receipts, photos). Paperwork details and extra charges such as detention or lumper fees are typed in or uploaded in a spreadsheet, approved, and added to the customer's invoice. Customers can file damage claims. See [docs/paperwork.md](docs/paperwork.md).

**Arrival times that learn.** Every arrival time starts from miles, dock time and legal rest stops, then is corrected from the carrier's own finished trips and shown with a likely range ("ETA 14:20, likely 14:05 to 14:50"). Each forecast is stored and marked against what happened: over four simulated weeks the average miss fell from 23 to 14 minutes, almost all of it on local routes, and the range held 82% of arrivals against an aim of 80%. See [docs/arrival-times.md](docs/arrival-times.md).

![A public tracking page](docs/img/customer-tracking.png)

## Download the desktop app

| Your computer | Download |
| --- | --- |
| **Mac** with Apple silicon (M1 or later) | [GehirnTruckOp-mac-arm64.dmg](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-mac-arm64.dmg) |
| **Mac** with an Intel processor | [GehirnTruckOp-mac-x64.dmg](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-mac-x64.dmg) |
| **Windows** 10 or 11 | [GehirnTruckOp-windows-setup.exe](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-windows-setup.exe) |
| **Linux**, Ubuntu or Debian | [GehirnTruckOp-linux-amd64.deb](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-linux-amd64.deb) |
| **Linux**, anything else | [GehirnTruckOp-linux-x86_64.AppImage](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-linux-x86_64.AppImage) |

Open the download and install it like any other app. The app is free and not signed with a paid certificate, so the
first time you open it your computer asks whether you trust it:

- **Mac:** choose **Done** on the warning, then open **System Settings > Privacy & Security**, scroll to **Security** and choose **Open Anyway**.
- **Windows:** on the blue "Windows protected your PC" box choose **More info**, then **Run anyway**.

After that it opens normally. Your work is saved on your computer and is there when you open the app again. The app tells
you when a newer version is out. The full guide, with where your data is kept and how to update or remove the app, is in
[docs/desktop.md](docs/desktop.md).

The installers are built from this repository by [a public workflow](.github/workflows/desktop.yml). It starts each one on
a real Mac, Windows and Linux machine and runs a self-test (sign in, plan with both solvers, run a what-if, open a
tracking page) before anything is published.

## Run it yourself

With Docker:

```bash
docker compose up --build
```

Then open <http://localhost:3000> and choose **Try the demo without an account**, or create an account (see [Accounts](#accounts)).
The API is at <http://localhost:8000/docs>.

Without Docker (Python 3.11+ and Node 20+):

```bash
make setup      # once: Python environment, optimizer, web packages
make api        # terminal 1: API on :8000, SQLite file database
make web        # terminal 2: web app on :3000
```

`make desktop` runs the desktop app's one-program version from source, and [desktop/README.md](desktop/README.md) explains
how the app is put together.

## Using it

Press **Run** in the bar at the top. One real second is one simulated minute by default;
speed it up to 1800x to watch a full day in under a minute. **Run settings**, at the right of
that bar, holds autopilot, the signal switches, the network size and **Restart**, which replays
the same two weeks from the start.

### Finding your way around

The screens sit under five menus at the top: **Operations**, **Planning**, **Fleet and customers**,
**Billing and reports** and **Setup**. Each entry says in a line what the screen is for, and on a
phone the menus fold into one Menu button. **Search** (Ctrl or Cmd + K, or `/`) jumps to a screen,
an order, a trip, a truck, a driver or a customer. The control tower opens on **Needs attention**:
a count of everything waiting on a person (alerts, loads with no truck, spot offers, trucks out of
service, driver messages, charges to approve, claims), each linking to where it is handled.
To add a screen to the menu, add one line to `web/lib/nav.ts`.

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

## Your own data

The **Your data** screen runs the TMS on a company's own data instead of the sample carrier.

1. Download the template. It is one Excel workbook with a sheet per table, an instructions sheet, and a small example carrier
   already filled in, so it loads as it is.
2. Replace the example rows. Five sheets are needed: `terminals`, `customers`, `locations`, `tractors` and `orders`.
   Give a city and state and the TMS finds the place on the map; leave `drivers` and `trailers` out and each tractor gets one of each.
   The optional `rules` sheet holds the company's business rules: its prices and surcharges, what fuel, drivers and trucks cost,
   how it plans (goal, carbon price, speed, partner carriers, autopilot) and what it promises customers. There are 45, each one
   changes how the TMS behaves, and any left out stay at the standard value.
3. Drop the file on the screen. Every problem is listed with its sheet, Excel row and column, in plain words, and nothing is
   saved until the file is clean.
4. Load it. Every screen now shows that company: the map frames its network, the planner works its fleet, and prices come
   from the file's `revenue` column or the rate card. **Restart** replays it from its first morning.

The sample carrier is never lost: one button on the same screen loads it again, and the upload stays saved to switch back to.
One upload holds up to 250 tractors, 5,000 orders and 62 days, inside the lower 48 states. Those limits come from a measured
run of a carrier four times the sample's size. The full column list is in [docs/data.md](docs/data.md).

City positions come from the [US Cities Database](https://github.com/kelvins/US-Cities-Database) (MIT licence).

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
- **Signals** arrive through one provider interface: rush hours, accidents, storms, road closures, breakdowns and slow docks. The sample run simulates them; a Google Maps traffic provider can be dropped in behind the same interface.
- **Real weather** is the first real feed. Switch on *Real weather* in the top bar and the alerts in effect right now from the [National Weather Service](https://www.weather.gov/documentation/services-web-api) (free, no key) are drawn on the map with their true outlines and slow the trucks inside them, next to the simulated signals. Every signal is labelled Real, Simulated or Injected. See [how the two clocks line up](docs/how-it-works.md#real-weather).
- **Exceptions**: when a truck will miss a window the system raises an alert with costed options (reschedule the appointment, hand the load to another truck, send a rescue truck). On autopilot it applies the cheap ones and logs what it did.
- **Re-planning**: the truckload plan is re-solved every four hours and whenever something material changes. Trips you lock or dispatch by hand are planned around, never undone. A load that has been planned stays a commitment.
- **Spot market**: a simulated load board posts one-off loads, mostly out of the markets where trucks end up. The planner takes one only when it beats driving home empty.
- **Partner carriers**: when no truck of ours can reach a contract load in time, it is handed to a partner carrier at a quoted price. We keep the customer and the invoice, the screens show the margin kept or lost, and a load is only turned down when the partner price is too far above what the customer pays. A dispatcher can also hand a load over by hand from the order panel.
- **Real driver hours**: 11 hours driving, 14-hour day, 30-minute break, 10 hours rest, and 70 hours on duty counted over a rolling eight days from a daily log.
- **Speed policy**: tell the fleet to cruise eco, standard or fast. Slower trucks burn about 7% less fuel and CO2 per mile but spend more driver hours, so the emissions goal has a real lever to pull.
- **Two network sizes**: the chooser under **Run settings** (top right, with Restart) switches between the regional carrier (62 tractors around the Northeast) and a national one (198 tractors, 24 yards coast to coast, about 1,700 orders in two weeks). At national size a full truckload plan still solves to optimal in about a second. Set `TMS_NETWORK=national` to start there.

  ![National network](docs/img/national.png)

## The what-if lab

The lab answers one question: what is the optimizer worth when things go wrong? It replays the loaded
carrier's freight (the sample fortnight, or your own uploaded data) several times in the background, each in its own process and database, and compares them.

- **Fair by construction.** Every run has the same orders, fleet and drivers. Background weather, rush
  hours, crashes, breakdowns and slow docks are drawn from the seed before any truck moves, so every
  planner faces the same ones. The only differences are the shock and who plans the truckloads.
- **Three planners.** The optimizer; the out-and-back rule the Planning screen uses as its yardstick; and a
  sharper nearest-truck dispatcher that waits for a return load.
- **Honest about chance.** A gap is coloured only when it is larger than a different draw of luck could
  produce. Run three worlds and a gap counts only if every world agrees on its direction. Where the
  optimizer gains little, or a simple rule comes out ahead, the screen says so.

Saved examples for each shock ship with the code, so the screen has results before the first run.
A fresh comparison of the sample takes roughly four minutes per batch of runs; the screen shows an estimate for your carrier and server before it starts. A small hosted instance (under 600 MB of memory) shows the saved examples and declines new comparisons; the desktop app runs them on your own computer. [How it works and what it leaves out](docs/what-if.md).

## Layout

```
api/         FastAPI service: data model, live engine, planning layer, billing, analytics
  app/sim/   the simulation engine and signal providers
  scripts/   build_roadgraph.py rebuilds the highway graph from Natural Earth
optimizer/   tms_optimizer: FTL, LTL, hours of service, objectives (no web or database code)
web/         Next.js app (TypeScript, MapLibre)
desktop/     the desktop app: the window, the packaged server and the installers
docs/        plain-language notes on the models and the data
```

## Tests

```bash
make test
```

- `optimizer/tests`: known-answer cases for the truckload and LTL models and the hours-of-service rules.
- `api/tests`: pricing, the upload format and its checks, the dispatcher workflows end to end, and a smoke test that also runs on PostgreSQL in CI.
- `desktop`: every installer starts on its own system in CI and runs a built-in self-test before it is published. See [desktop/README.md](desktop/README.md).

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./tms.db` | Use `postgresql://user:pass@host/db` for PostgreSQL |
| `TMS_SEED` | `7` | Seed for the sample carrier |
| `TMS_SIM_START` | `2027-01-11T04:00:00` | First morning of the demo, a Monday, in network (US Eastern) time |
| `TMS_AUTOSTART` | `1` | Start the clock when the API starts |
| `TMS_LAB_DIR` | `api/.lab` | Where what-if results are kept |
| `TMS_LAB_WORKERS` | CPU cores minus one, at most 4 | How many what-if runs go at once |
| `TMS_ROUTE_CACHE` | `700` | Routes kept in memory across all companies, about 95 kB each. Lower it on a small server |
| `TMS_LAB_RUNS` | `auto` | `auto` offers new what-if comparisons when the machine has at least 600 MB of memory, `off` shows saved examples only, `on` always offers them |
| `TMS_LAB_CORES`, `TMS_LAB_MEMORY_MB` | read from the container | What the machine can spare for what-if runs, when the container does not report it |
| `TMS_LAB_MAX_MINUTES` | `120` | Longest what-if comparison the server accepts |
| `NEXT_PUBLIC_API_URL` | same host, port 8000 | Where the web app finds the API |
| `TMS_CORS` | `*` | Web addresses allowed to call the API from a browser. Online, the web app's address |
| `TMS_MAX_GUESTS` | 150 | How many try-the-demo companies are kept at once |
| `TMS_GUEST_IDLE_HOURS` | 24 | A guest demo nobody opened for this long is removed |
| `TMS_IDLE_PAUSE_SECONDS` | 120 | A company's clock waits when nobody has had it open for this long |

## What comes next

- **Accounts**: every record carries a company id, so sign-in and saved workspaces can be added without reshaping the data.
- **Google Maps**: live traffic and drive times behind the existing provider interface.

Map data: [Natural Earth](https://www.naturalearthdata.com), public domain.

## Accounts

Opening the app asks you to sign in. There are three ways in:

- **Try the demo without an account.** You get a private copy of the sample carrier. It is removed after a day without use.
- **Create an account.** Your company gets its own carrier, saved in the database: sign in from any device and it is as you left it.
  A guest demo can be turned into an account without losing anything (top right, "Save to an account").
- **An invite link** from a company's owner (Team page), for a dispatcher, a driver or a customer.

Who sees what:

| Role | Sees |
|---|---|
| Owner, dispatcher | Everything in their own company. The owner also manages the team |
| Driver | The phone view, for their own trips only |
| Customer | The customer portal, for their own shipments only |

Companies are kept apart below the screens, in the database layer: every request runs for one company and every query
is limited to it (`api/app/tenant.py`, `api/app/db.py`). A table that carries `company_id` must inherit `Owned`, and the API
refuses to start if one does not. `api/tests/test_accounts.py` checks that two companies never see or change each other's data.

Passwords are stored as scrypt hashes and sign-in tokens as SHA-256 hashes, so a copy of the database signs nobody in.
There is no "forgot my password" email yet, because the app sends no email.

A company's clock only runs while someone from that company has the app open, so idle companies cost nothing.

## Putting it online

`render.yaml` describes the whole stack for [Render](https://render.com): API, web app and PostgreSQL.

1. Create a Render account and connect it to GitHub.
2. Dashboard > New > Blueprint > choose this repository. Render reads `render.yaml` and builds everything.
3. Open the address Render shows for `gehirntruckop-web`.

After that every merge to `main` goes online by itself. As written it uses Render's free plan: services sleep after
15 minutes without visitors and take about a minute to wake, and the free database is removed after 30 days unless upgraded.
The comments in `render.yaml` say which three lines to change for an always-on site. A custom domain such as `tms.example.com`
is added in Render's dashboard under the web service's settings.

**Updates keep saved data.** When a new version starts, new tables are created and new columns are added to the
tables already there (`add_missing_columns` in `api/app/db.py`), so companies, accounts and uploads survive. This only
ever adds. When changing `api/app/models.py`: give a new column a plain default or make it optional; do not rename,
retype or remove a column that is already online without writing the step that moves its data.

The API must run as a single process (it keeps each company's live engine in memory), so it suits a host that runs a
long-lived container, not a serverless one.
