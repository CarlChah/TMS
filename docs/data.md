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
- There is a long-haul tractor if there are truckloads, and the file stays inside the size limits.

Each problem is reported with its sheet, Excel row and column. The same checks run from `POST /api/data/check` (report only) and
`POST /api/data/upload` (report, then load if clean).
