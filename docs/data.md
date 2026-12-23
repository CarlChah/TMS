# Data model and import format

Every record carries a `company_id`. Version 1 has one company (the sample carrier); accounts
and uploads will add more without reshaping anything.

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

## Import format

The sample carrier is generated as one dictionary and loaded by `api/app/importer.py`, the same
path an uploaded workbook will take. One list per sheet:

| Sheet | Required columns |
| --- | --- |
| `terminals` | `code`, `name`, `city`, `state`, `lon`, `lat`, `kind` (hub, terminal or market), `ltl` |
| `customers` | `code`, `name`, `industry`, `priority` (1 standard, 2 preferred, 3 key account) |
| `locations` | `code`, `name`, `customer`, `kind` (shipper or receiver), `city`, `state`, `lon`, `lat`, `open_hour`, `close_hour`, `dwell_min`, `terminal` |
| `tractors` | `unit`, `kind` (sleeper or daycab), `role` (otr, city or linehaul), `home` |
| `trailers` | `unit`, `kind` (dryvan, reefer or pup), `terminal` |
| `drivers` | `code`, `name`, `kind`, `home`, `tractor`, `pay_type`, `pay_rate` |
| `orders` | `mode` (FTL or LTL), `customer`, `origin`, `dest`, `pickup_open`, `pickup_close`, `weight`, `pallets`, `created_at` |

`importer.validate()` checks that every reference resolves, that pickup windows are in order and that
weights are positive, and reports each problem in plain language before anything is written.
