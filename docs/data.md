# Data model and import format

Every record carries a `company_id`. One carrier is loaded at a time: the sample or an uploaded one. Accounts
will add more without reshaping anything.

## Tables

| Table | What it holds |
| --- | --- |
| `company` | The carrier: name, cost settings, rate card |
| `terminal` | Hub, LTL terminals and market yards |
| `customer`, `location` | Shippers and receivers with dock hours and typical dwell |
| `tractor`, `trailer`, `driver` | The fleet, with position, status and hours-of-service clocks |
| `orders` | Loads from booking to invoice, with priced lines, windows and outcome |
| `trip`, `stop` | What a truck actually does: an ordered list of stops with planned, estimated and actual times |
| `plan` | Every optimizer run: goal, settings, KPIs, baseline and full solution |
| `signal`, `alert`, `event` | Outside conditions, exceptions with options, and the audit trail |
| `invoice`, `settlement` | Customer billing and driver pay |
| `sim_state` | The simulation clock and the operating settings |
| `dataset` | A company's uploaded workbook, kept whole so a restart can reload it |

## Upload format

A company's data arrives as one Excel workbook (`.xlsx`), read by `api/app/workbook.py` into the same dictionary the sample
carrier is generated as. Both are written by `api/app/importer.py`, so there is one import path. `api/app/carrier.py` swaps the
loaded carrier and keeps the upload in the `dataset` table, so a restart can load it again.

Sheet and column names are matched without regard to case, and common other names are accepted (`destination` for `dest`,
`longitude` for `lon`). A date with no time means the dock's opening hour. All times are on one clock, the dispatch office's.

### `company` (optional)

One row with the carrier's name. Leave the sheet out and the file name is used.

| Column | Needed | What it means |
| --- | --- | --- |
| `name` | required | The carrier's name, shown at the top of every screen. |

### `rules` (optional)

Optional. Your business rules: what you charge, what things cost you, how you plan and what you promise. One row per rule. Leave a rule out, or the whole sheet, to use the standard value.

| Column | Needed | What it means |
| --- | --- | --- |
| `rule` | required | The rule's name, from the list on the Instructions sheet. |
| `value` | required | A number, yes or no, or one of the listed choices. |
| `note` | optional | For your own notes. The TMS ignores it. |

Every rule below changes how the TMS prices, costs or plans; they are defined in `api/app/rules.py`. Driver hour limits are not on the list: they are the federal hours-of-service rules and are fixed.

| Rule | Group | Standard | Values | What it changes |
| --- | --- | --- | --- | --- |
| `ftl_headhaul_per_mile` | Prices | 2.85 | 0.5 to 15 | Truckload price per mile leaving your home states. |
| `ftl_backhaul_per_mile` | Prices | 2.05 | 0.5 to 15 | Truckload price per mile coming back into your home states. |
| `ftl_regional_per_mile` | Prices | 3.4 | 0.5 to 15 | Truckload price per mile for runs that stay inside your home states. |
| `ftl_cross_per_mile` | Prices | 2.35 | 0.5 to 15 | Truckload price per mile between two places outside your home states. |
| `ftl_minimum_charge` | Prices | 650.0 | 0 to 5000 | The least a truckload is billed, in dollars. |
| `reefer_per_mile` | Prices | 0.28 | 0 to 3 | Extra per mile for a refrigerated trailer. |
| `ftl_expedited_pct` | Prices | 18.0 | 0 to 200 | Percent added to a truckload for expedited service. |
| `fuel_surcharge_base_price` | Prices | 1.2 | 0 to 10 | Diesel price at which the fuel surcharge is zero. Above it, customers pay the difference per mile. |
| `ltl_base_per_cwt` | Prices | 16.0 | 1 to 200 | LTL price per 100 pounds (cwt, hundredweight) before distance and freight class. |
| `ltl_per_mile_per_cwt` | Prices | 0.036 | 0 to 1 | Added to the LTL price per 100 pounds for each mile. |
| `ltl_minimum_charge` | Prices | 165.0 | 0 to 2000 | The least an LTL shipment is billed, in dollars. |
| `ltl_fuel_surcharge_pct` | Prices | 24.0 | 0 to 100 | Fuel surcharge on LTL, as a percent of the base charge. |
| `ltl_expedited_pct` | Prices | 25.0 | 0 to 200 | Percent added to an LTL shipment for guaranteed service. |
| `liftgate_charge` | Prices | 85.0 | 0 to 2000 | Charge when the truck needs a liftgate. |
| `residential_charge` | Prices | 110.0 | 0 to 2000 | Charge for a residential delivery. |
| `inside_delivery_charge` | Prices | 95.0 | 0 to 2000 | Charge for carrying freight inside. |
| `appointment_charge` | Prices | 35.0 | 0 to 2000 | Charge for a delivery appointment. |
| `hazmat_charge` | Prices | 120.0 | 0 to 2000 | Charge for hazardous materials. |
| `detention_free_minutes` | Prices | 120.0 | 0 to 600 | Minutes a dock may hold a truck before detention is billed. |
| `detention_per_hour` | Prices | 75.0 | 0 to 500 | Detention charge per hour after the free time. |
| `fuel_price` | Costs | 3.85 | 1 to 15 | Diesel, dollars per gallon. Sets fuel cost and the fuel surcharge customers pay. |
| `mpg_loaded` | Costs | 6.0 | 3 to 12 | Miles per gallon with a full trailer. |
| `mpg_empty` | Costs | 7.8 | 3 to 14 | Miles per gallon running empty. |
| `driver_cost_per_mile` | Costs | 0.62 | 0.1 to 3 | What the planner assumes a driver costs per mile. Actual pay comes from the drivers sheet. |
| `equipment_cost_per_mile` | Costs | 0.38 | 0 to 3 | Tractor and trailer wear, tyres and maintenance per mile. |
| `toll_per_mile` | Costs | 0.04 | 0 to 1 | Average tolls per mile. |
| `overhead_per_truck_day` | Costs | 95.0 | 0 to 1000 | Fixed cost of owning a truck for a day: insurance, lease, office. |
| `terminal_handling_per_cwt` | Costs | 0.85 | 0 to 10 | Cost to move 100 pounds across an LTL dock. |
| `late_penalty_per_hour` | Costs | 75.0 | 0 to 1000 | What an hour late is worth to you, in dollars. The planner trades it against miles. |
| `highway_mph` | Costs | 55.0 | 35 to 75 | Average highway speed, including fuel stops and slowdowns. |
| `city_mph` | Costs | 32.0 | 10 to 55 | Average speed on city pickup and delivery routes. |
| `planning_goal` | Planning | profit | profit, emissions, service, empty_miles, home_time | What the planner optimises: profit, emissions, service (fewest late hours), empty_miles or home_time. |
| `carbon_price_per_tonne` | Planning | 0.0 | 0 to 2000 | Dollars charged against each tonne of CO2 when the goal is profit. Zero ignores emissions. |
| `ltl_goal` | Planning | profit | profit, emissions, service | What the LTL linehaul plan optimises: profit, emissions or service. |
| `speed_policy` | Planning | standard | eco, standard, fast | Cruising speed: eco (slower, about 7% less fuel), standard or fast. |
| `autopilot` | Planning | yes | yes or no | yes: the TMS plans and dispatches by itself. no: it waits for a dispatcher. |
| `use_partner_carriers` | Planning | yes | yes or no | yes: truckloads no truck of yours can cover go to a partner carrier instead of being turned down. |
| `partner_max_loss_pct` | Planning | 6.0 | 0 to 100 | Do not hand a load to a partner if their price is more than this percent above what the customer pays. |
| `autopilot_cost_limit` | Planning | 600.0 | 0 to 100000 | On autopilot, fixes to a disruption that cost up to this many dollars are applied without asking. |
| `max_loads_per_truck_plan` | Planning | 4 | 1 to 5 | Most loads the planner chains onto one truck in one plan. 1 means no planned backhauls. |
| `planning_horizon_hours` | Planning | 60 | 24 to 96 | How far ahead the truckload planner looks. |
| `replan_every_hours` | Planning | 4.0 | 1 to 24 | How often the autopilot re-plans truckloads. |
| `simulate_disruptions` | Planning | yes | yes or no | yes: the simulator invents traffic, weather, breakdowns and dock delays. |
| `ftl_delivery_slack_pct` | Service promises | 30.0 | 5 to 200 | For a truckload with no delivery window, promise this percent more than the bare driving time. |
| `ltl_next_day_miles` | Service promises | 260.0 | 0 to 1000 | LTL shipments going this far or less are promised next day; further ones the day after. |

### `terminals` (required)

The carrier's own sites: the hub, LTL terminals where freight is sorted, and yards in outside markets where trucks park.

| Column | Needed | What it means |
| --- | --- | --- |
| `code` | required | A short code you choose, such as BOS, up to 8 characters. Other sheets point to it. |
| `name` | optional | Blank uses the city and the kind of site. |
| `city` | required | City name. Used to find the site on the map when lon and lat are blank. |
| `state` | required | Two-letter state. The lower 48 states and DC are covered. |
| `lon` | optional | Longitude, negative in the US, such as -71.06. Blank looks the city up. |
| `lat` | optional | Latitude, such as 42.36. Blank looks the city up. |
| `kind` | optional | hub: the main site. terminal: a regional LTL terminal. market: a yard in a market you haul to. Blank makes the first row the hub. |
| `ltl` | optional | yes if LTL freight is sorted here. Blank means yes for a hub or terminal and no for a market. |
| `doors` | optional | Dock doors. Shown on the LTL screen. |

### `customers` (required)

The companies that pay for the freight.

| Column | Needed | What it means |
| --- | --- | --- |
| `code` | required | A short code you choose. Orders and locations point to it. |
| `name` | required |  |
| `industry` | optional | What they ship, such as Food and beverage. |
| `priority` | optional | 1 standard, 2 preferred, 3 key account. The planner protects higher numbers first. Blank is 1. |
| `terms_days` | optional | Days the customer has to pay an invoice. Blank is 30. |

### `locations` (required)

Every dock a truck picks up from or delivers to.

| Column | Needed | What it means |
| --- | --- | --- |
| `code` | required | A short code you choose. Orders point to it. |
| `name` | optional | Blank uses the city. |
| `customer` | optional | The customer code this dock belongs to, if any. |
| `kind` | optional | shipper, receiver or both. Blank is both. |
| `city` | required |  |
| `state` | required |  |
| `lon` | optional | Longitude. Blank looks the city up and places the dock near its centre. |
| `lat` | optional | Latitude. Blank looks the city up. |
| `open_hour` | optional | Hour the dock opens, 0 to 24. Blank is 7. |
| `close_hour` | optional | Hour the dock closes. Blank is 17. |
| `dwell_min` | optional | Typical minutes to load or unload here. Blank is 45. |
| `residential` | optional | yes adds the residential delivery charge on LTL. |
| `liftgate` | optional | yes if there is no dock and the truck needs a liftgate. |
| `terminal` | optional | The LTL terminal that serves this dock. Blank picks the nearest one within 120 miles. |

### `tractors` (required)

The trucks the carrier owns.

| Column | Needed | What it means |
| --- | --- | --- |
| `unit` | required | The truck's unit number. |
| `kind` | optional | sleeper (has a bunk, for long hauls) or daycab. Blank is sleeper. |
| `role` | optional | otr: long-haul truckload. city: local LTL pickup and delivery. linehaul: LTL trailers between terminals at night. Blank is otr for a sleeper and city for a day cab. |
| `home` | required | The terminal code the truck is based at. |
| `make` | optional | Make and model, for the fleet screen. |
| `year` | optional |  |
| `odometer` | optional | Miles on the truck today. |
| `start_at` | optional | Terminal code where the truck is on the first morning, if not at home. |

### `trailers` (optional)

Optional. Leave it out and every tractor gets a 53-foot dry van.

| Column | Needed | What it means |
| --- | --- | --- |
| `unit` | required | The trailer's unit number. |
| `kind` | optional | dryvan, reefer (refrigerated) or pup (28-foot). Blank is dryvan. |
| `terminal` | required | The terminal code where the trailer is parked. |
| `cap_weight` | optional | Most freight it can carry, in pounds. Blank is 44,000. |
| `cap_pallets` | optional | Pallet positions on the floor. Blank is 26. |
| `year` | optional |  |

### `drivers` (optional)

Optional. Leave it out and every tractor gets one driver.

| Column | Needed | What it means |
| --- | --- | --- |
| `code` | required | A short code or employee number. |
| `name` | required |  |
| `kind` | optional | otr, city or linehaul. Blank copies the role of the driver's tractor. |
| `home` | optional | Home terminal code. Blank copies the tractor's home. |
| `tractor` | optional | The unit this driver runs. Blank makes a spare driver. |
| `pay_type` | optional | mile or hour. Blank is hour for city drivers and mile for the rest. |
| `pay_rate` | optional | Dollars per mile or per hour. Blank is 0.62 a mile or 30 an hour. |
| `endorsements` | optional | Licence endorsements, such as H for hazardous materials. |

### `orders` (required)

The freight to move: one row per load or shipment.

| Column | Needed | What it means |
| --- | --- | --- |
| `mode` | required | FTL: one customer's freight fills the truck. LTL: a small shipment that shares a trailer. |
| `customer` | required | Customer code. |
| `origin` | required | Location code of the pickup. |
| `dest` | required | Location code of the delivery. |
| `pickup_open` | required | Earliest pickup, such as 2027-01-11 08:00. A date with no time means the dock's opening hour. |
| `pickup_close` | optional | Latest pickup. Blank is four hours after it opens, or the dock's closing hour if that comes first. |
| `delivery_open` | optional | Earliest delivery. Leave both delivery columns blank and the TMS promises a window it can reasonably keep. |
| `delivery_close` | optional | Latest delivery. On-time service is measured against this. |
| `weight` | required | Pounds. |
| `pallets` | optional | Pallet count. Blank is estimated from the weight. |
| `freight_class` | optional | LTL freight class, 50 to 500. Denser freight has a lower class and a lower price. Blank is 70. |
| `equipment` | optional | dryvan or reefer (refrigerated). Blank is dryvan. |
| `commodity` | optional | What the freight is. |
| `service` | optional | standard or expedited. Blank is standard. |
| `accessorials` | optional | Extras, separated by commas: liftgate, residential, inside, appointment, hazmat. |
| `created_at` | optional | When the customer booked it. The order appears in the TMS at that moment. Blank is two days before pickup. |
| `revenue` | optional | What the customer pays, in dollars. Blank prices the order from the rate card. |
| `source` | optional | contract: a customer's load, which should be covered. spot: an offer from the load board, free to leave. Blank is contract. |
| `reference` | optional | Your own order number. Kept in the order's notes. |

## Checks before anything is saved

- Every code an order, location, tractor, trailer or driver points to exists, and no code is used twice.
- Numbers, dates, yes/no values and lists are of the right kind and inside sensible ranges.
- Every place is in the lower 48 states and can be found on the map.
- Pickup and delivery windows are in order, and a delivery is not due before a truck could drive there (a warning).
- LTL shipments start and end within 120 miles of an LTL terminal, fit LTL size limits, and have city and linehaul trucks to move them (warnings where they do not).
- Every business rule is one the TMS knows, with a value in range; a near miss gets a "did you mean".
- There is a long-haul tractor if there are truckloads, and the file stays inside the size limits.

Each problem is reported with its sheet, Excel row and column. The same checks run from `POST /api/data/check` (report only) and
`POST /api/data/upload` (report, then load if clean).
