"""Excel workbooks in and out: a company's own data as one .xlsx file.

``read_workbook`` turns an uploaded workbook into the same dataset dictionary
the sample carrier is generated as, so both enter the database through
``importer.load_dataset``. Every problem is reported in plain language with
its sheet, row and column, and nothing is written until the file is clean.

``write_workbook`` does the reverse. It makes the blank template (with a small
example carrier filled in) and exports the sample carrier, so a user can see
real rows in the exact shape the upload expects.
"""
from __future__ import annotations

import io
import json
import math
import random
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from . import rules as R
from .geo import haversine

MAX_BYTES = 10 * 1024 * 1024
MAX_UNZIPPED = 150 * 1024 * 1024
# Sized from a measured run: a carrier four times the sample (248 tractors, 2,855 orders) plans and runs correctly,
# with planning steps of up to about 20 seconds.
LIMITS = {"company": 1, "rules": 200, "terminals": 100, "customers": 2000, "locations": 5000, "tractors": 250, "trailers": 1000, "drivers": 600, "orders": 5000}
MAX_DAYS = 62
MAX_PROBLEMS = 200
LTL_REACH_MI = 120.0  # a location further than this from every LTL terminal is outside the LTL service area
CITIES = Path(__file__).parent / "data" / "us_cities.json"
STATES = set("AL AZ AR CA CO CT DE DC FL GA ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
FREIGHT_CLASSES = (50, 55, 60, 65, 70, 77.5, 85, 92.5, 100, 110, 125, 150, 175, 200, 250, 300, 400, 500)
ACCESSORIALS = ("liftgate", "residential", "inside", "appointment", "hazmat")


@dataclass
class Col:
    name: str
    kind: str = "text"  # text | code | int | float | bool | datetime | choice | list
    required: bool = False
    help: str = ""
    choices: tuple = ()
    lo: float | None = None
    hi: float | None = None
    aliases: tuple = ()
    words: dict = field(default_factory=dict)  # other spellings of a choice
    maxlen: int = 0  # longest text the database column holds; 0 means 120 for text and 12 for a code


def _c(name, kind="text", required=False, help="", **kw) -> Col:
    return Col(name=name, kind=kind, required=required, help=help, **kw)


SHEETS: dict[str, dict] = {
    "company": {
        "required": False, "aliases": ("carrier",),
        "what": "One row with the carrier's name. Leave the sheet out and the file name is used.",
        "cols": [_c("name", required=True, help="The carrier's name, shown at the top of every screen.")],
    },
    "rules": {
        "required": False, "aliases": ("business_rules", "settings", "rule"),
        "what": "Optional. Your business rules: what you charge, what things cost you, how you plan and what you promise. "
                "One row per rule. Leave a rule out, or the whole sheet, to use the standard value.",
        "cols": [
            _c("rule", required=True, help="The rule's name, from the list on the Instructions sheet.", aliases=("name", "setting", "key")),
            _c("value", required=True, help="A number, yes or no, or one of the listed choices."),
            _c("note", help="For your own notes. The TMS ignores it.", maxlen=300, aliases=("meaning", "what_it_means", "description", "notes")),
        ],
    },
    "terminals": {
        "required": True, "aliases": ("terminal", "yards", "facilities"),
        "what": "The carrier's own sites: the hub, LTL terminals where freight is sorted, and yards in outside markets where trucks park.",
        "cols": [
            _c("code", "code", True, "A short code you choose, such as BOS, up to 8 characters. Other sheets point to it.", maxlen=8),
            _c("name", help="Blank uses the city and the kind of site.", maxlen=80),
            _c("city", required=True, help="City name. Used to find the site on the map when lon and lat are blank.", maxlen=80),
            _c("state", "code", True, "Two-letter state. The lower 48 states and DC are covered."),
            _c("lon", "float", help="Longitude, negative in the US, such as -71.06. Blank looks the city up.", lo=-125.0, hi=-66.0, aliases=("lng", "long", "longitude")),
            _c("lat", "float", help="Latitude, such as 42.36. Blank looks the city up.", lo=24.0, hi=50.0, aliases=("latitude",)),
            _c("kind", "choice", help="hub: the main site. terminal: a regional LTL terminal. market: a yard in a market you haul to. Blank makes the first row the hub.",
               choices=("hub", "terminal", "market"), words={"yard": "market"}, aliases=("type",)),
            _c("ltl", "bool", help="yes if LTL freight is sorted here. Blank means yes for a hub or terminal and no for a market."),
            _c("doors", "int", help="Dock doors. Shown on the LTL screen.", lo=0, hi=500),
        ],
    },
    "customers": {
        "required": True, "aliases": ("customer", "shippers", "accounts"),
        "what": "The companies that pay for the freight.",
        "cols": [
            _c("code", "code", True, "A short code you choose. Orders and locations point to it."),
            _c("name", required=True),
            _c("industry", help="What they ship, such as Food and beverage.", maxlen=60),
            _c("priority", "int", help="1 standard, 2 preferred, 3 key account. The planner protects higher numbers first. Blank is 1.", lo=1, hi=3),
            _c("terms_days", "int", help="Days the customer has to pay an invoice. Blank is 30.", lo=0, hi=180, aliases=("payment_terms", "terms")),
        ],
    },
    "locations": {
        "required": True, "aliases": ("location", "sites", "stops", "addresses"),
        "what": "Every dock a truck picks up from or delivers to.",
        "cols": [
            _c("code", "code", True, "A short code you choose. Orders point to it.", maxlen=40),
            _c("name", help="Blank uses the city."),
            _c("customer", "code", help="The customer code this dock belongs to, if any."),
            _c("kind", "choice", help="shipper, receiver or both. Blank is both.", choices=("shipper", "receiver", "both"),
               words={"pickup": "shipper", "origin": "shipper", "delivery": "receiver", "consignee": "receiver", "destination": "receiver"}, aliases=("type",)),
            _c("city", required=True, maxlen=80),
            _c("state", "code", True),
            _c("lon", "float", help="Longitude. Blank looks the city up and places the dock near its centre.", lo=-125.0, hi=-66.0, aliases=("lng", "long", "longitude")),
            _c("lat", "float", help="Latitude. Blank looks the city up.", lo=24.0, hi=50.0, aliases=("latitude",)),
            _c("open_hour", "float", help="Hour the dock opens, 0 to 24. Blank is 7.", lo=0, hi=24, aliases=("open", "opens")),
            _c("close_hour", "float", help="Hour the dock closes. Blank is 17.", lo=0, hi=24, aliases=("close", "closes")),
            _c("dwell_min", "float", help="Typical minutes to load or unload here. Blank is 45.", lo=5, hi=480, aliases=("dwell", "dwell_minutes")),
            _c("residential", "bool", help="yes adds the residential delivery charge on LTL."),
            _c("liftgate", "bool", help="yes if there is no dock and the truck needs a liftgate."),
            _c("terminal", "code", help="The LTL terminal that serves this dock. Blank picks the nearest one within 120 miles."),
        ],
    },
    "tractors": {
        "required": True, "aliases": ("tractor", "trucks", "fleet", "power_units"),
        "what": "The trucks the carrier owns.",
        "cols": [
            _c("unit", "code", True, "The truck's unit number.", aliases=("unit_number", "truck", "tractor", "code")),
            _c("kind", "choice", help="sleeper (has a bunk, for long hauls) or daycab. Blank is sleeper.", choices=("sleeper", "daycab"),
               words={"day cab": "daycab", "day": "daycab", "sleeper cab": "sleeper"}, aliases=("cab", "type")),
            _c("role", "choice", help="otr: long-haul truckload. city: local LTL pickup and delivery. linehaul: LTL trailers between terminals at night. "
                                      "Blank is otr for a sleeper and city for a day cab.",
               choices=("otr", "city", "linehaul"), words={"long haul": "otr", "longhaul": "otr", "truckload": "otr", "ftl": "otr", "p&d": "city", "pnd": "city",
                                                           "local": "city", "line haul": "linehaul"}),
            _c("home", "code", True, "The terminal code the truck is based at.", aliases=("home_terminal", "terminal")),
            _c("make", help="Make and model, for the fleet screen.", maxlen=40),
            _c("year", "int", lo=1990, hi=2100),
            _c("odometer", "float", help="Miles on the truck today.", lo=0, hi=3_000_000),
            _c("start_at", "code", help="Terminal code where the truck is on the first morning, if not at home."),
        ],
    },
    "trailers": {
        "required": False, "aliases": ("trailer",),
        "what": "Optional. Leave it out and every tractor gets a 53-foot dry van.",
        "cols": [
            _c("unit", "code", True, "The trailer's unit number.", aliases=("unit_number", "trailer", "code")),
            _c("kind", "choice", help="dryvan, reefer (refrigerated) or pup (28-foot). Blank is dryvan.", choices=("dryvan", "reefer", "pup"),
               words={"dry van": "dryvan", "van": "dryvan", "dry": "dryvan", "refrigerated": "reefer", "refer": "reefer"}, aliases=("type",)),
            _c("terminal", "code", True, "The terminal code where the trailer is parked.", aliases=("home", "location")),
            _c("cap_weight", "float", help="Most freight it can carry, in pounds. Blank is 44,000.", lo=1000, hi=60000, aliases=("capacity_lb", "max_weight")),
            _c("cap_pallets", "float", help="Pallet positions on the floor. Blank is 26.", lo=1, hi=60, aliases=("pallet_positions",)),
            _c("year", "int", lo=1980, hi=2100),
        ],
    },
    "drivers": {
        "required": False, "aliases": ("driver",),
        "what": "Optional. Leave it out and every tractor gets one driver.",
        "cols": [
            _c("code", "code", True, "A short code or employee number.", aliases=("id", "employee", "driver_id")),
            _c("name", required=True, maxlen=80),
            _c("kind", "choice", help="otr, city or linehaul. Blank copies the role of the driver's tractor.", choices=("otr", "city", "linehaul"),
               words={"long haul": "otr", "longhaul": "otr", "local": "city", "p&d": "city", "line haul": "linehaul"}, aliases=("role", "type")),
            _c("home", "code", help="Home terminal code. Blank copies the tractor's home.", aliases=("home_terminal", "terminal")),
            _c("tractor", "code", help="The unit this driver runs. Blank makes a spare driver.", aliases=("unit", "truck")),
            _c("pay_type", "choice", help="mile or hour. Blank is hour for city drivers and mile for the rest.", choices=("mile", "hour"),
               words={"per mile": "mile", "mileage": "mile", "hourly": "hour", "per hour": "hour"}),
            _c("pay_rate", "float", help="Dollars per mile or per hour. Blank is 0.62 a mile or 30 an hour.", lo=0.05, hi=200),
            _c("endorsements", help="Licence endorsements, such as H for hazardous materials.", maxlen=40),
        ],
    },
    "orders": {
        "required": True, "aliases": ("order", "loads", "shipments"),
        "what": "The freight to move: one row per load or shipment.",
        "cols": [
            _c("mode", "choice", True, "FTL: one customer's freight fills the truck. LTL: a small shipment that shares a trailer.", choices=("FTL", "LTL"),
               words={"tl": "FTL", "truckload": "FTL", "full truckload": "FTL", "full": "FTL", "less than truckload": "LTL", "partial": "LTL"}),
            _c("customer", "code", True, "Customer code."),
            _c("origin", "code", True, "Location code of the pickup.", maxlen=40, aliases=("pickup", "from", "shipper", "origin_location")),
            _c("dest", "code", True, "Location code of the delivery.", maxlen=40, aliases=("destination", "delivery", "to", "receiver", "consignee", "dest_location")),
            _c("pickup_open", "datetime", True, "Earliest pickup, such as 2027-01-11 08:00. A date with no time means the dock's opening hour.",
               aliases=("pickup_start", "pickup_from", "pickup_date", "pickup", "ready")),
            _c("pickup_close", "datetime", help="Latest pickup. Blank is four hours after it opens, or the dock's closing hour if that comes first.",
               aliases=("pickup_end", "pickup_by", "pickup_to")),
            _c("delivery_open", "datetime", help="Earliest delivery. Leave both delivery columns blank and the TMS promises a window it can reasonably keep.",
               aliases=("delivery_start", "delivery_from", "deliver_from")),
            _c("delivery_close", "datetime", help="Latest delivery. On-time service is measured against this.", aliases=("delivery_end", "delivery_by", "deliver_by", "due")),
            _c("weight", "float", True, "Pounds.", lo=1, hi=48000, aliases=("weight_lb", "lbs", "pounds")),
            _c("pallets", "float", help="Pallet count. Blank is estimated from the weight.", lo=1, hi=30, aliases=("pallet_count", "skids")),
            _c("freight_class", "float", help="LTL freight class, 50 to 500. Denser freight has a lower class and a lower price. Blank is 70.", aliases=("class", "nmfc_class")),
            _c("equipment", "choice", help="dryvan or reefer (refrigerated). Blank is dryvan.", choices=("dryvan", "reefer"),
               words={"dry van": "dryvan", "van": "dryvan", "dry": "dryvan", "refrigerated": "reefer", "refer": "reefer"}, aliases=("trailer", "trailer_type")),
            _c("commodity", help="What the freight is.", maxlen=60),
            _c("service", "choice", help="standard or expedited. Blank is standard.", choices=("standard", "expedited"), words={"expedite": "expedited", "rush": "expedited", "guaranteed": "expedited"}),
            _c("accessorials", "list", help="Extras, separated by commas: liftgate, residential, inside, appointment, hazmat.", choices=ACCESSORIALS),
            _c("created_at", "datetime", help="When the customer booked it. The order appears in the TMS at that moment. Blank is two days before pickup.",
               aliases=("booked_at", "created", "order_date", "booked")),
            _c("revenue", "float", help="What the customer pays, in dollars. Blank prices the order from the rate card.", lo=1, hi=1_000_000, aliases=("price", "rate", "charge", "amount")),
            _c("source", "choice", help="contract: a customer's load, which should be covered. spot: an offer from the load board, free to leave. Blank is contract.",
               choices=("contract", "spot")),
            _c("reference", help="Your own order number. Kept in the order's notes.", maxlen=60, aliases=("ref", "order_number", "po", "bol", "number")),
        ],
    },
}
ORDER = list(SHEETS)


# ----------------------------------------------------------------------------- report
class Report:
    def __init__(self) -> None:
        self.errors: list[dict] = []
        self.warnings: list[dict] = []
        self.notes: list[str] = []
        self.n_errors = 0
        self.n_warnings = 0

    def err(self, sheet: str, row: int | None, column: str | None, message: str) -> None:
        self.n_errors += 1
        if len(self.errors) < MAX_PROBLEMS:
            self.errors.append({"sheet": sheet, "row": row, "column": column, "message": message})

    def warn(self, sheet: str, row: int | None, column: str | None, message: str) -> None:
        self.n_warnings += 1
        if len(self.warnings) < MAX_PROBLEMS:
            self.warnings.append({"sheet": sheet, "row": row, "column": column, "message": message})

    def note(self, message: str) -> None:
        self.notes.append(message)

    def as_dict(self, summary: dict | None = None) -> dict:
        order = {name: i for i, name in enumerate(["file", *SHEETS])}
        for rows in (self.errors, self.warnings):  # in the order someone would fix them: sheet by sheet, top to bottom
            rows.sort(key=lambda p: (order.get(p["sheet"], 99), p["row"] or 0))
        return {"ok": self.n_errors == 0, "errors": self.errors, "warnings": self.warnings, "notes": self.notes, "error_count": self.n_errors,
                "warning_count": self.n_warnings, "summary": summary}


# ----------------------------------------------------------------------------- cities
def _norm_city(s: str) -> str:
    s = re.sub(r"[.'’]", "", str(s).lower()).replace("-", " ")
    words = [{"st": "saint", "ste": "sainte", "ft": "fort", "mt": "mount"}.get(w, w) for w in s.split()]
    return " ".join(words)


@lru_cache(maxsize=1)
def _cities() -> dict[str, tuple[float, float]]:
    raw = json.loads(CITIES.read_text())
    out = {}
    for key, (lon, lat) in raw.items():
        city, st = key.rsplit("|", 1)
        out.setdefault(f"{_norm_city(city)}|{st}", (lon, lat))
    return out


def find_city(city: str, state: str) -> tuple[float, float] | None:
    """Longitude and latitude of a US city from the bundled list, or None."""
    return _cities().get(f"{_norm_city(city)}|{str(state).strip().upper()}")


# ----------------------------------------------------------------------------- cells
def _key(s) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").strip().lower()).strip("_")


_DT_FORMATS = ("%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %I:%M %p", "%m/%d/%Y", "%m/%d/%y %H:%M", "%m/%d/%y %I:%M %p", "%m/%d/%y",
               "%Y/%m/%d %H:%M", "%Y/%m/%d", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%d %b %Y %H:%M", "%d %b %Y", "%b %d, %Y %H:%M", "%b %d, %Y")


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _text(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _number(v) -> float:
    if isinstance(v, bool):
        raise ValueError
    if isinstance(v, (int, float)):
        x = float(v)
    else:
        x = float(str(v).strip().replace(",", "").replace("$", ""))
    if math.isnan(x) or math.isinf(x):
        raise ValueError
    return x


def _datetime(v) -> datetime:
    if isinstance(v, datetime):
        d = v
    elif isinstance(v, date):
        d = datetime(v.year, v.month, v.day)
    else:
        s = str(v).strip()
        d = None
        try:
            d = datetime.fromisoformat(s.replace("Z", ""))
        except ValueError:
            for f in _DT_FORMATS:
                try:
                    d = datetime.strptime(s, f)
                    break
                except ValueError:
                    continue
        if d is None:
            raise ValueError
    d = d.replace(tzinfo=None, second=0, microsecond=0)
    if not 2000 <= d.year <= 2100:
        raise ValueError
    return d


def _coerce(col: Col, v):
    """A cell as the column's type. Raises ValueError with a plain reason."""
    if col.kind == "text":
        return _text(v)[:col.maxlen or 120]
    if col.kind == "code":
        s = _text(v).upper()
        if len(s) > (col.maxlen or 12):
            raise ValueError(f"is \"{s[:20]}\", longer than the {col.maxlen or 12} characters a code can have")
        return s
    if col.kind in ("int", "float"):
        try:
            x = _number(v)
        except (ValueError, TypeError):
            raise ValueError(f"should be a number, but is \"{_text(v)[:30]}\"") from None
        if col.kind == "int":
            if not float(x).is_integer():
                raise ValueError(f"should be a whole number, but is {x:g}")
            x = int(x)
        if col.lo is not None and x < col.lo or col.hi is not None and x > col.hi:
            raise ValueError(f"is {x:g}, outside the range {col.lo:g} to {col.hi:g}")
        return x
    if col.kind == "bool":
        if isinstance(v, bool):
            return v
        s = _text(v).lower()
        if s in ("yes", "y", "true", "t", "1", "x"):
            return True
        if s in ("no", "n", "false", "f", "0"):
            return False
        raise ValueError(f"should be yes or no, but is \"{s[:30]}\"")
    if col.kind == "datetime":
        try:
            return _datetime(v)
        except (ValueError, TypeError):
            raise ValueError(f"should be a date and time such as 2027-01-11 08:00, but is \"{_text(v)[:30]}\"") from None
    if col.kind == "choice":
        s = re.sub(r"\s+", " ", _text(v).lower().replace("_", " ").replace("-", " "))
        for c in col.choices:
            if s == c.lower():
                return c
        if s in col.words:
            return col.words[s]
        raise ValueError(f"should be one of {', '.join(col.choices)}, but is \"{_text(v)[:30]}\"")
    if col.kind == "list":
        out = []
        for part in re.split(r"[,;|/]", _text(v)):
            p = _key(part)
            if not p:
                continue
            if p not in col.choices:
                raise ValueError(f"has \"{part.strip()[:30]}\", which is not one of {', '.join(col.choices)}")
            if p not in out:
                out.append(p)
        return out
    raise ValueError("has a value that could not be read")


def _read_sheet(ws, name: str, spec: dict, rep: Report) -> list[dict]:
    """Rows of one sheet as dictionaries of typed values, each with ``_row`` (the Excel row number)."""
    cols = {c.name: c for c in spec["cols"]}
    lookup = {}
    for c in spec["cols"]:
        lookup[_key(c.name)] = c.name
        for a in c.aliases:
            lookup.setdefault(_key(a), c.name)
    header: dict[int, str] | None = None
    rows: list[dict] = []
    limit = LIMITS[name]
    for r, raw in enumerate(ws.iter_rows(values_only=True, max_col=60), start=1):
        if r > limit + 5000 and header:
            break
        if raw is None or all(_blank(v) for v in raw):
            continue
        if header is None:
            header, unknown = {}, []
            for i, v in enumerate(raw):
                if _blank(v):
                    continue
                k = _key(v)
                if k in lookup and lookup[k] not in header.values():
                    header[i] = lookup[k]
                else:
                    unknown.append(_text(v)[:30])
            missing = [c.name for c in spec["cols"] if c.required and c.name not in header.values()]
            if missing:
                rep.err(name, r, None, f"The first row should hold the column names. Missing: {', '.join(missing)}.")
                return []
            if unknown:
                rep.warn(name, r, None, f"Ignored columns the TMS does not use: {', '.join(unknown[:8])}.")
            continue
        if len(rows) >= limit:
            rep.err(name, r, None, f"This sheet has more than {limit:,} rows, the most one upload can hold.")
            break
        row = {"_row": r}
        ok = True
        for i, cname in header.items():
            v = raw[i] if i < len(raw) else None
            if _blank(v):
                continue
            try:
                row[cname] = _coerce(cols[cname], v)
            except ValueError as e:
                rep.err(name, r, cname, f"{cname} {e}.")
                ok = False
        for c in spec["cols"]:
            if c.required and c.name not in row and ok:
                rep.err(name, r, c.name, f"{c.name} is blank.")
                ok = False
        row["_ok"] = ok
        rows.append(row)
    if header is None and spec["required"]:
        rep.err(name, None, None, "The sheet is empty.")
    return rows


def _open(data: bytes, rep: Report):
    import openpyxl

    if len(data) > MAX_BYTES:
        rep.err("file", None, None, f"The file is {len(data) / 1e6:.1f} MB. The most one upload can be is {MAX_BYTES // (1024 * 1024)} MB.")
        return None
    if not data:
        rep.err("file", None, None, "The file is empty.")
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                rep.err("file", None, None, "The workbook is too large once unpacked.")
                return None
        return openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        rep.err("file", None, None, "This file could not be read as an Excel workbook. Save it as .xlsx (not .xls or .csv) and try again.")
        return None


# ----------------------------------------------------------------------------- read
def read_workbook(data: bytes, filename: str = "") -> tuple[dict | None, dict]:
    """Parse and check an uploaded workbook. Returns (dataset or None, report)."""
    rep = Report()
    wb = _open(data, rep)
    if wb is None:
        return None, rep.as_dict()
    try:
        by_key = {}
        for ws in wb.worksheets:
            by_key.setdefault(_key(ws.title), ws)
        raw: dict[str, list[dict]] = {}
        for name, spec in SHEETS.items():
            ws = next((by_key[k] for k in (name, *spec["aliases"]) if k in by_key), None)
            if ws is None:
                if spec["required"]:
                    rep.err(name, None, None, f"The workbook has no sheet named {name}.")
                raw[name] = []
                continue
            try:
                raw[name] = _read_sheet(ws, name, spec, rep)
            except Exception:
                rep.err(name, None, None, "The sheet could not be read. Check it for merged cells or damaged rows.")
                raw[name] = []
    finally:
        wb.close()
    ds, summary = _build(raw, rep, filename)
    out = rep.as_dict(summary)
    return (ds if out["ok"] else None), out


def _unique(rows: list[dict], key: str, sheet: str, rep: Report) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows:
        k = r.get(key)
        if k is None:
            continue
        if k in out:
            rep.err(sheet, r["_row"], key, f"{key} {k} is used twice (also on row {out[k]['_row']}). Each one must be different.")
            r["_ok"] = False
        else:
            out[k] = r
    return out


def _place(r: dict, sheet: str, rep: Report, scatter: bool) -> bool:
    """Fill lon and lat for a row with a city and state. False if it cannot be placed."""
    row = r["_row"]
    st = r.get("state", "")
    if st not in STATES:
        rep.err(sheet, row, "state", f"state {st} is not a two-letter code for one of the lower 48 states or DC.")
        return False
    lon, lat = r.get("lon"), r.get("lat")
    if (lon is None) != (lat is None):
        rep.err(sheet, row, "lon" if lon is None else "lat", "Give both lon and lat, or leave both blank to look the city up.")
        return False
    if lon is None:
        hit = find_city(r.get("city", ""), st)
        if hit is None:
            rep.err(sheet, row, "city", f"{r.get('city')}, {st} is not in the built-in list of US cities. Check the spelling, or fill in lon and lat.")
            return False
        lon, lat = hit
        if scatter:  # docks in the same city should not sit on one point
            rng = random.Random(f"{sheet}:{r.get('code')}")
            ang, dist = rng.uniform(0, 2 * math.pi), 3.0 * math.sqrt(rng.random())
            lon += dist * math.cos(ang) / (69.17 * math.cos(math.radians(lat)))
            lat += dist * math.sin(ang) / 69.05
        r["lon"], r["lat"] = round(lon, 4), round(lat, 4)
        r["_looked_up"] = True
    return True


def _rules(rows: list[dict], rep: Report) -> dict:
    """The rules sheet as {rule name: typed value}, each checked against what the TMS can honour."""
    import difflib

    out: dict = {}
    seen: dict[str, int] = {}
    for r in rows:
        if not r["_ok"]:
            continue
        row, name = r["_row"], _key(r["rule"])
        rule = R.BY_NAME.get(name)
        if rule is None:
            close = difflib.get_close_matches(name, list(R.BY_NAME), n=1, cutoff=0.6)
            hint = f" Did you mean {close[0]}?" if close else " The Instructions sheet of the template lists every rule."
            rep.err("rules", row, "rule", f"\"{r['rule'][:40]}\" is not a rule the TMS knows.{hint}")
            continue
        if name in seen:
            rep.err("rules", row, "rule", f"{name} is set twice (also on row {seen[name]}).")
            continue
        seen[name] = row
        try:
            out[name] = _coerce(Col(name=name, kind=rule.kind, choices=rule.choices, lo=rule.lo, hi=rule.hi), r["value"])
        except ValueError as e:
            rep.err("rules", row, "value", f"{name} {e}.")
    if out.get("carbon_price_per_tonne") and out.get("planning_goal", "profit") != "profit":
        rep.warn("rules", seen["carbon_price_per_tonne"], "value", "carbon_price_per_tonne only applies when planning_goal is profit, so it is not used.")
    return out


def _build(raw: dict[str, list[dict]], rep: Report, filename: str) -> tuple[dict | None, dict | None]:
    rule_values = _rules(raw["rules"], rep)
    applied = R.apply(rule_values)
    # ---- terminals
    terms = _unique(raw["terminals"], "code", "terminals", rep)
    looked_up = 0
    any_hub = any(t.get("kind") == "hub" for t in terms.values())
    hubs = 0
    for i, t in enumerate(terms.values()):
        if not t["_ok"]:
            continue
        if not _place(t, "terminals", rep, scatter=False):
            t["_ok"] = False
            continue
        looked_up += bool(t.get("_looked_up"))
        if "kind" not in t:
            t["kind"] = "terminal" if any_hub or i else "hub"
        hubs += t["kind"] == "hub"
        if hubs > 1 and t["kind"] == "hub":
            rep.warn("terminals", t["_row"], "kind", f"{t['code']} is a second hub. The TMS routes LTL freight through one hub, so it is treated as a terminal.")
            t["kind"] = "terminal"
        t.setdefault("ltl", t["kind"] != "market")
        t.setdefault("name", f"{t['city']} {'Hub' if t['kind'] == 'hub' else 'Yard' if t['kind'] == 'market' else 'Terminal'}")
        t.setdefault("doors", 12 if t["ltl"] else 0)
    good_terms = {k: t for k, t in terms.items() if t["_ok"]}
    ltl_terms = [t for t in good_terms.values() if t["ltl"]]
    if good_terms and not any(t["kind"] == "hub" for t in good_terms.values()):
        first = (ltl_terms or list(good_terms.values()))[0]
        first["kind"] = "hub"
        rep.note(f"No terminal is marked as the hub, so {first['code']} is used as the hub.")

    # ---- customers
    custs = _unique(raw["customers"], "code", "customers", rep)
    for c in custs.values():
        c.setdefault("industry", "")
        c.setdefault("priority", 1)
        c.setdefault("terms_days", 30)

    # ---- locations
    locs = _unique(raw["locations"], "code", "locations", rep)
    for l in locs.values():
        if not l["_ok"]:
            continue
        row = l["_row"]
        if "customer" in l and l["customer"] not in custs:
            rep.err("locations", row, "customer", f"customer {l['customer']} is not on the customers sheet.")
            l["_ok"] = False
        if "terminal" in l and l["terminal"] not in terms:
            rep.err("locations", row, "terminal", f"terminal {l['terminal']} is not on the terminals sheet.")
            l["_ok"] = False
        if not _place(l, "locations", rep, scatter=True):
            l["_ok"] = False
            continue
        looked_up += bool(l.get("_looked_up"))
        l.setdefault("name", l["city"])
        l.setdefault("kind", "both")
        l.setdefault("open_hour", 7)
        l.setdefault("close_hour", 17)
        l.setdefault("dwell_min", 45)
        l.setdefault("residential", False)
        l.setdefault("liftgate", False)
        if l["close_hour"] - l["open_hour"] < 1:
            rep.err("locations", row, "close_hour", f"The dock closes at {l['close_hour']:g} and opens at {l['open_hour']:g}. It needs to be open for at least an hour.")
            l["_ok"] = False
        # the LTL terminal that serves this dock, worked out the way the importer does
        named = good_terms.get(l.get("terminal") or "")
        if named is not None and named["ltl"]:
            l["_term"] = named["code"]
        elif ltl_terms:
            near = min(ltl_terms, key=lambda t: haversine(l["lon"], l["lat"], t["lon"], t["lat"]))
            l["_term"] = near["code"] if haversine(l["lon"], l["lat"], near["lon"], near["lat"]) < LTL_REACH_MI else None
        else:
            l["_term"] = None
    if looked_up:
        rep.note(f"Looked up {looked_up} map position{'s' if looked_up != 1 else ''} from the city and state, because lon and lat were blank.")

    # ---- tractors
    tractors = _unique(raw["tractors"], "unit", "tractors", rep)
    for t in tractors.values():
        if not t["_ok"]:
            continue
        row = t["_row"]
        t.setdefault("kind", "sleeper")
        t.setdefault("role", "otr" if t["kind"] == "sleeper" else "city")
        t.setdefault("make", "")
        t.setdefault("year", 2023)
        t.setdefault("odometer", 0.0)
        home = terms.get(t["home"])
        if home is None:
            rep.err("tractors", row, "home", f"home {t['home']} is not on the terminals sheet.")
            t["_ok"] = False
        elif home["_ok"] and t["role"] in ("city", "linehaul") and not home.get("ltl"):
            rep.err("tractors", row, "home", f"{t['unit']} is a {t['role']} truck, which works LTL freight, but its home {t['home']} is not an LTL terminal.")
            t["_ok"] = False
        if "start_at" in t and t["start_at"] not in terms:
            rep.err("tractors", row, "start_at", f"start_at {t['start_at']} is not on the terminals sheet.")
            t["_ok"] = False
    good_tractors = {k: t for k, t in tractors.items() if t["_ok"]}
    if len(good_tractors) > 150:
        rep.warn("tractors", None, None, f"{len(good_tractors)} tractors is a large fleet for this planner. It works, but each planning run can take 10 to 20 seconds.")

    # ---- trailers
    trailers = _unique(raw["trailers"], "unit", "trailers", rep)
    for t in trailers.values():
        if not t["_ok"]:
            continue
        t.setdefault("kind", "dryvan")
        t.setdefault("cap_weight", 43500.0 if t["kind"] == "reefer" else 22000.0 if t["kind"] == "pup" else 44000.0)
        t.setdefault("cap_pallets", 12.0 if t["kind"] == "pup" else 26.0)
        t.setdefault("year", 2021)
        if t["terminal"] not in terms:
            rep.err("trailers", t["_row"], "terminal", f"terminal {t['terminal']} is not on the terminals sheet.")
            t["_ok"] = False
    trailer_list = [_clean(t) for t in trailers.values() if t["_ok"]]
    if not raw["trailers"] and good_tractors:
        n = math.ceil(len(good_tractors) * 1.5)
        units = list(good_tractors.values())
        trailer_list = [dict(unit=f"V-{i + 1:04d}", kind="dryvan", terminal=units[i % len(units)]["home"], cap_weight=44000.0, cap_pallets=26.0, year=2021) for i in range(n)]
        rep.note(f"Created {n} dry van trailers, because the workbook has no trailers sheet.")
    elif len(trailer_list) < len(good_tractors):
        rep.warn("trailers", None, None, f"There are {len(trailer_list)} trailers for {len(good_tractors)} tractors. A tractor with no trailer cannot haul freight.")

    # ---- drivers
    drivers = _unique(raw["drivers"], "code", "drivers", rep)
    driver_list: list[dict] = []
    if not raw["drivers"]:
        for i, t in enumerate(good_tractors.values()):
            hourly = t["role"] == "city"
            driver_list.append(dict(code=f"D{i + 1:03d}", name=f"Driver {t['unit']}", kind=t["role"], home=t["home"], tractor=t["unit"],
                                    pay_type="hour" if hourly else "mile", pay_rate=30.0 if hourly else 0.62, endorsements="", spare=False, cycle_used=0))
        if good_tractors:
            rep.note(f"Created {len(driver_list)} drivers, one for each tractor, because the workbook has no drivers sheet.")
    else:
        seated: dict[str, int] = {}
        for d in drivers.values():
            if not d["_ok"]:
                continue
            row = d["_row"]
            tr = None
            if "tractor" in d:
                tr = tractors.get(d["tractor"])
                if tr is None:
                    rep.err("drivers", row, "tractor", f"tractor {d['tractor']} is not on the tractors sheet.")
                    continue
                if d["tractor"] in seated:
                    rep.err("drivers", row, "tractor", f"tractor {d['tractor']} already has the driver on row {seated[d['tractor']]}. Leave tractor blank to make this one a spare.")
                    continue
                seated[d["tractor"]] = row
            d.setdefault("kind", tr["role"] if tr and "role" in tr else "otr")
            if "home" not in d:
                if tr is None:
                    rep.err("drivers", row, "home", "A driver with no tractor needs a home terminal.")
                    continue
                d["home"] = tr["home"]
            if d["home"] not in terms:
                rep.err("drivers", row, "home", f"home {d['home']} is not on the terminals sheet.")
                continue
            d.setdefault("pay_type", "hour" if d["kind"] == "city" else "mile")
            d.setdefault("pay_rate", 30.0 if d["pay_type"] == "hour" else 0.62)
            d.setdefault("endorsements", "")
            driver_list.append({**_clean(d), "tractor": d.get("tractor"), "spare": tr is None, "cycle_used": 0})
        idle = [u for u in good_tractors if u not in seated]
        if idle:
            rep.warn("drivers", None, None, f"{len(idle)} tractor{'s have' if len(idle) != 1 else ' has'} no driver and will sit idle: {', '.join(idle[:8])}{' and more' if len(idle) > 8 else ''}.")

    # ---- orders
    roles: dict[str, set[str]] = {}
    for t in good_tractors.values():
        roles.setdefault(t["role"], set()).add(t["home"])
    orders: list[dict] = []
    no_city: dict[str, int] = {}
    weekend_ltl = late = reefers = cross_terminal = 0
    for o in raw["orders"]:
        if not o["_ok"]:
            continue
        row = o["_row"]
        ok = True
        if o["customer"] not in custs:
            rep.err("orders", row, "customer", f"customer {o['customer']} is not on the customers sheet.")
            ok = False
        a, b = locs.get(o["origin"]), locs.get(o["dest"])
        if a is None:
            rep.err("orders", row, "origin", f"origin {o['origin']} is not on the locations sheet.")
            ok = False
        if b is None:
            rep.err("orders", row, "dest", f"dest {o['dest']} is not on the locations sheet.")
            ok = False
        if a is not None and b is not None and o["origin"] == o["dest"]:
            rep.err("orders", row, "dest", "The pickup and the delivery are the same location.")
            ok = False
        if not ok or not a["_ok"] or not b["_ok"]:
            continue
        ltl = o["mode"] == "LTL"
        o.setdefault("equipment", "dryvan")
        o.setdefault("service", "standard")
        o.setdefault("commodity", custs[o["customer"]].get("industry", ""))
        o.setdefault("accessorials", [])
        o.setdefault("source", "contract")
        fc = o.setdefault("freight_class", 70)
        if fc not in FREIGHT_CLASSES:
            rep.err("orders", row, "freight_class", f"freight_class {fc:g} is not a freight class. The classes are {', '.join(f'{c:g}' for c in FREIGHT_CLASSES)}.")
            ok = False
        o.setdefault("pallets", float(min(26 if not ltl else 12, max(1, math.ceil(o["weight"] / 1500.0)))))
        # pickup window
        pu = o["pickup_open"]
        if pu.hour == 0 and pu.minute == 0:
            pu = pu + timedelta(hours=float(a["open_hour"]))
        day = pu.replace(hour=0, minute=0)
        pc = o.get("pickup_close")
        if pc is None:
            pc = min(pu + timedelta(hours=4), day + timedelta(hours=float(a["close_hour"])))
            if pc <= pu:
                pc = pu + timedelta(hours=2)
        elif pc.hour == 0 and pc.minute == 0:
            pc = pc + timedelta(hours=float(a["close_hour"]))
        if pc <= pu:
            rep.err("orders", row, "pickup_close", f"The pickup window closes ({pc:%Y-%m-%d %H:%M}) before it opens ({pu:%Y-%m-%d %H:%M}).")
            ok = False
        elif pc - pu > timedelta(days=5):
            rep.err("orders", row, "pickup_close", "The pickup window is more than five days long.")
            ok = False
        o["pickup_open"], o["pickup_close"] = pu, pc
        # delivery window
        do, dc = o.get("delivery_open"), o.get("delivery_close")
        if dc is not None:
            if dc.hour == 0 and dc.minute == 0:
                dc = dc + timedelta(hours=float(b["close_hour"]))
            if do is None:
                do = max(pu, dc.replace(hour=0, minute=0) + timedelta(hours=float(b["open_hour"])))
                if do >= dc:
                    do = max(pu, dc - timedelta(hours=4))
            elif do.hour == 0 and do.minute == 0:
                do = do + timedelta(hours=float(b["open_hour"]))
            if dc <= do:
                rep.err("orders", row, "delivery_close", f"The delivery window closes ({dc:%Y-%m-%d %H:%M}) before it opens ({do:%Y-%m-%d %H:%M}).")
                ok = False
            elif dc <= pu:
                rep.err("orders", row, "delivery_close", "The delivery is due before the pickup opens.")
                ok = False
            else:
                drive_h = haversine(a["lon"], a["lat"], b["lon"], b["lat"]) * 1.15 / 55.0
                if dc < pu + timedelta(hours=drive_h + 1.0):
                    late += 1
                    if late <= 5:
                        rep.warn("orders", row, "delivery_close", f"The delivery is due {((dc - pu).total_seconds() / 3600):.0f} hours after pickup opens, but the drive alone "
                                                                  f"takes about {drive_h:.0f}. This order will be late.")
            o["delivery_open"], o["delivery_close"] = do, dc
        elif do is not None:
            rep.err("orders", row, "delivery_close", "delivery_open is filled in but delivery_close is blank. Give both, or leave both blank.")
            ok = False
        # booking time
        if "created_at" in o and o["created_at"] > pu:
            rep.err("orders", row, "created_at", "The order was booked after its pickup opens.")
            ok = False
        o.setdefault("created_at", pu - timedelta(hours=48))
        if "ftl_slack_pct" in applied["promise"]:
            o["transit_slack"] = 1.0 + applied["promise"]["ftl_slack_pct"] / 100.0
        # what the fleet can do with it
        if ltl:
            if o["weight"] > 20000 or o["pallets"] > 12:
                rep.err("orders", row, "weight", f"{o['weight']:,.0f} lb on {o['pallets']:g} pallets is too big for LTL (up to 20,000 lb and 12 pallets). Send it as FTL.")
                ok = False
            if o["equipment"] == "reefer":
                rep.err("orders", row, "equipment", "LTL here moves in dry vans. A refrigerated shipment has to go as FTL.")
                ok = False
            for end, loc in (("origin", a), ("dest", b)):
                if loc.get("_term") is None:
                    why = "there are no LTL terminals" if not ltl_terms else f"it is more than {LTL_REACH_MI:.0f} miles from every LTL terminal"
                    rep.err("orders", row, end, f"{end} {loc['code']} ({loc['city']}, {loc['state']}) is outside the LTL service area: {why}. Send the order as FTL or add a terminal.")
                    ok = False
                elif loc["_term"] not in roles.get("city", set()):
                    no_city[loc["_term"]] = no_city.get(loc["_term"], 0) + 1
            if a.get("_term") and b.get("_term") and a["_term"] != b["_term"]:
                cross_terminal += 1
            weekend_ltl += pu.weekday() >= 5
        else:
            reefers += o["equipment"] == "reefer"
        if ok:
            orders.append(o)
    if any(o["mode"] == "FTL" for o in orders) and "otr" not in roles:
        rep.err("tractors", None, "role", "There are FTL orders but no tractor with the role otr (long haul) to pull them.")
    for code, n in sorted(no_city.items()):
        rep.warn("tractors", None, "role", f"Terminal {code} has {n} LTL pickups or deliveries but no city tractor based there, so that freight will not move.")
    if cross_terminal and "linehaul" not in roles:
        rep.warn("tractors", None, "role", f"{cross_terminal} LTL shipments travel between terminals, but no tractor has the role linehaul to carry them.")
    if late > 5:
        rep.warn("orders", None, "delivery_close", f"{late} orders in all are due sooner than a truck can drive the distance.")
    if weekend_ltl:
        rep.warn("orders", None, "pickup_open", f"{weekend_ltl} LTL pickups fall on a weekend. LTL terminals here work Monday to Friday, so they wait for Monday.")
    if reefers and not any(t["kind"] == "reefer" for t in trailer_list):
        rep.warn("trailers", None, "kind", f"{reefers} orders need a refrigerated trailer and the fleet has none, so they go to partner carriers or are turned down.")

    # ---- the company and its calendar
    name = next((r["name"] for r in raw["company"] if r.get("name")), "")
    if not name:
        name = re.sub(r"\.xlsx?$", "", Path(filename or "").name, flags=re.I).replace("_", " ").replace("-", " ").strip()[:120] or "Uploaded carrier"
    start = days = None
    if orders:
        first = min(o["pickup_open"] for o in orders)
        last = max(o["pickup_open"] for o in orders)
        start = min(first.replace(hour=4, minute=0), (first - timedelta(hours=2)).replace(minute=0))
        days = (last.date() - start.date()).days + 1
        if days > MAX_DAYS:
            rep.err("orders", None, "pickup_open", f"The pickups run from {first:%Y-%m-%d} to {last:%Y-%m-%d}, {days} days. One upload can cover up to {MAX_DAYS} days.")
        # The clock runs two days past the last pickup day. Stretch that so it does not stop on a weekend
        # or first thing on a Monday, with Friday's LTL freight still waiting at a terminal for delivery.
        while (start + timedelta(days=days + 2)).weekday() in (5, 6, 0):
            days += 1
    elif raw["orders"] and not rep.n_errors:
        rep.err("orders", None, None, "No order could be used.")

    summary = {
        "company": name, "terminals": len(good_terms), "customers": len(custs), "locations": sum(1 for l in locs.values() if l["_ok"]),
        "tractors": len(good_tractors), "trailers": len(trailer_list), "drivers": len(driver_list),
        "orders": len(orders), "orders_ftl": sum(1 for o in orders if o["mode"] == "FTL"), "orders_ltl": sum(1 for o in orders if o["mode"] == "LTL"),
        "by_role": {r: sum(1 for t in good_tractors.values() if t["role"] == r) for r in ("otr", "city", "linehaul")},
        "start": start.isoformat() if start else None, "days": days,
        "first_pickup": min(o["pickup_open"] for o in orders).isoformat() if orders else None,
        "last_pickup": max(o["pickup_open"] for o in orders).isoformat() if orders else None,
        # the rules this file sets away from the standard value
        "rules": [{"rule": k, "value": v, "standard": R.BY_NAME[k].default, "group": R.BY_NAME[k].group} for k, v in rule_values.items() if v != R.BY_NAME[k].default],
    }
    if rep.n_errors:
        return None, summary
    home_states = sorted({t["state"] for t in good_terms.values() if t["kind"] != "market"})
    ds = {
        "company": {"name": name, "home_states": home_states, "rates": applied["rates"], "costs": applied["costs"],
                    "ltl_next_day_miles": applied["promise"].get("ltl_next_day_miles", 260.0)},
        "settings": applied["settings"], "rules": [{"rule": k, "value": v} for k, v in rule_values.items()], "source": "upload", "seed": 7, "start": start, "days": days,
        "terminals": [{k: t[k] for k in ("code", "name", "city", "state", "lon", "lat", "kind", "ltl", "doors")} for t in good_terms.values()],
        "customers": [_clean(c) for c in custs.values()],
        "locations": [_clean(l) for l in locs.values() if l["_ok"]],
        "tractors": [_clean(t) for t in good_tractors.values()],
        "trailers": trailer_list, "drivers": driver_list,
        "orders": sorted((_clean(o) for o in orders), key=lambda o: (o["pickup_open"], o["mode"])),
    }
    return ds, summary


def _clean(r: dict) -> dict:
    return {k: v for k, v in r.items() if not k.startswith("_")}


# ----------------------------------------------------------------------------- stored form
_DATES = ("pickup_open", "pickup_close", "delivery_open", "delivery_close", "created_at")


def to_json(ds: dict) -> dict:
    """A dataset with its dates as text, ready to be stored."""
    out = {**ds, "start": ds["start"].isoformat()}
    out["orders"] = [{k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in o.items()} for o in ds["orders"]]
    return out


def from_json(payload: dict) -> dict:
    out = {**payload, "start": datetime.fromisoformat(payload["start"])}
    out["orders"] = [{k: (datetime.fromisoformat(v) if k in _DATES and v else v) for k, v in o.items()} for o in payload["orders"]]
    return out


# ----------------------------------------------------------------------------- write
def _cell(col: Col, v):
    if v is None:
        return None
    if col.kind == "bool":
        return "yes" if v else "no"
    if col.kind == "list":
        return ", ".join(v)
    return v


def _rule_cell(rule, v):
    return ("yes" if v else "no") if rule.kind == "bool" else v


def write_workbook(ds: dict, intro: str = "") -> bytes:
    """A dataset as an .xlsx workbook in the upload format, with an Instructions sheet."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Instructions"
    bold, head = Font(bold=True), Font(bold=True, color="FFFFFF")
    req_fill, opt_fill = PatternFill("solid", fgColor="2F6FD0"), PatternFill("solid", fgColor="5B6470")
    lines = [
        ("How to use this workbook", True),
        (intro or "Replace the example rows with your own and upload the file on the Data screen of the TMS.", False),
        ("Each sheet is one table. Keep the sheet names and the column names in the first row. Blue columns must be filled in; grey ones can be left blank.", False),
        ("Codes tie the sheets together: an order names a customer code and two location codes, and a tractor names its home terminal code.", False),
        ("Business rules: the rules sheet holds your prices, costs, planning choices and service promises. The template lists every rule at its "
         "standard value; change the ones that differ for you. The list of rules is at the bottom of this sheet.", False),
        ("Positions: give a city and state and the TMS finds it on the map. Fill in lon and lat only if you want an exact point.", False),
        ("Times are written like 2027-01-11 08:00, all on one clock (the dispatch office's). The TMS replays your orders from the first pickup day.", False),
        (f"Limits: {LIMITS['orders']:,} orders, {LIMITS['tractors']} tractors and {MAX_DAYS} days in one file. Coverage is the lower 48 US states.", False),
        ("Nothing is saved until the file passes every check. The TMS lists each problem with its sheet, row and column.", False),
        ("", False),
    ]
    r = 1
    for text, is_head in lines:
        c = ws.cell(row=r, column=1, value=text)
        c.font = Font(bold=True, size=14) if is_head else Font()
        c.alignment = Alignment(wrap_text=True, vertical="top")
        r += 1
    for j, h in enumerate(("Sheet", "Column", "Needed", "Values", "What it means"), start=1):
        ws.cell(row=r, column=j, value=h).font = bold
    r += 1
    for name, spec in SHEETS.items():
        ws.cell(row=r, column=1, value=name).font = bold
        ws.cell(row=r, column=3, value="required sheet" if spec["required"] else "optional sheet")
        ws.cell(row=r, column=5, value=spec["what"]).alignment = Alignment(wrap_text=True, vertical="top")
        r += 1
        for col in spec["cols"]:
            ws.cell(row=r, column=2, value=col.name)
            ws.cell(row=r, column=3, value="required" if col.required else "optional")
            ws.cell(row=r, column=4, value=", ".join(col.choices) if col.choices else {"int": "whole number", "float": "number", "bool": "yes or no",
                                                                                      "datetime": "date and time", "code": "code"}.get(col.kind, "text"))
            ws.cell(row=r, column=5, value=col.help).alignment = Alignment(wrap_text=True, vertical="top")
            r += 1
    for letter, width in (("A", 16), ("B", 16), ("C", 15), ("D", 30), ("E", 110)):
        ws.column_dimensions[letter].width = width

    r += 1
    for j, h in enumerate(("Rule", "Group", "Standard", "Values", "What it changes"), start=1):
        ws.cell(row=r, column=j, value=h).font = bold
    r += 1
    for rule in R.RULES:
        std = ("yes" if rule.default else "no") if rule.kind == "bool" else rule.default
        rng = ", ".join(rule.choices) if rule.choices else "yes or no" if rule.kind == "bool" else f"{rule.lo:g} to {rule.hi:g}"
        for j, v in enumerate((rule.name, rule.group, std, rng, rule.help), start=1):
            ws.cell(row=r, column=j, value=v).alignment = Alignment(wrap_text=True, vertical="top")
        r += 1
    ws.column_dimensions["A"].width = 28

    given = {x["rule"]: x["value"] for x in ds.get("rules", [])}
    rule_rows = [{"rule": rule.name, "value": _rule_cell(rule, given.get(rule.name, rule.default)), "note": rule.help} for rule in R.RULES]
    tables = {**{k: ds.get(k, []) for k in SHEETS}, "company": [{"name": ds["company"]["name"]}], "rules": rule_rows}
    for name, spec in SHEETS.items():
        ws = wb.create_sheet(name)
        for j, col in enumerate(spec["cols"], start=1):
            c = ws.cell(row=1, column=j, value=col.name)
            c.font, c.fill = head, (req_fill if col.required else opt_fill)
            ws.column_dimensions[get_column_letter(j)].width = 18 if col.kind == "datetime" else max(11, min(28, len(col.name) + 4))
        for i, row in enumerate(tables[name], start=2):
            for j, col in enumerate(spec["cols"], start=1):
                v = _cell(col, row.get(col.name))
                if v is None or v == "":
                    continue
                c = ws.cell(row=i, column=j, value=v)
                if col.kind == "datetime":
                    c.number_format = "yyyy-mm-dd hh:mm"
        ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ----------------------------------------------------------------------------- the template's example
def example_dataset() -> dict:
    """A small made-up Midwest carrier that fills the template, so the format is shown with working rows."""
    rng = random.Random(11)
    start = datetime(2027, 1, 11, 4, 0)
    terminals = [
        dict(code="CMH", name="Columbus Hub", city="Columbus", state="OH", kind="hub", ltl=True, doors=30),
        dict(code="IND", name="Indianapolis Terminal", city="Indianapolis", state="IN", kind="terminal", ltl=True, doors=14),
        dict(code="CLE", name="Cleveland Terminal", city="Cleveland", state="OH", kind="terminal", ltl=True, doors=12),
        dict(code="CHI", name="Chicago Yard", city="Chicago", state="IL", kind="market", ltl=False, doors=0),
        dict(code="BNA", name="Nashville Yard", city="Nashville", state="TN", kind="market", ltl=False, doors=0),
        dict(code="STL", name="St. Louis Yard", city="Saint Louis", state="MO", kind="market", ltl=False, doors=0),
    ]
    customers = [
        dict(code="C01", name="Scioto Valley Foods", industry="Food and beverage", priority=3, terms_days=30),
        dict(code="C02", name="Hoosier Auto Components", industry="Auto parts", priority=2, terms_days=45),
        dict(code="C03", name="Lake Erie Steel Supply", industry="Metals", priority=1, terms_days=30),
        dict(code="C04", name="Prairie Home Goods", industry="Consumer goods", priority=1, terms_days=30),
        dict(code="C05", name="Music City Beverage", industry="Food and beverage", priority=2, terms_days=15),
        dict(code="C06", name="Gateway Packaging", industry="Paper and packaging", priority=1, terms_days=30),
    ]
    towns = {
        "CMH": [("Columbus", "OH"), ("Dublin", "OH"), ("Newark", "OH"), ("Springfield", "OH"), ("Zanesville", "OH"), ("Marysville", "OH")],
        "IND": [("Indianapolis", "IN"), ("Carmel", "IN"), ("Anderson", "IN"), ("Greenwood", "IN"), ("Lafayette", "IN")],
        "CLE": [("Cleveland", "OH"), ("Akron", "OH"), ("Elyria", "OH"), ("Mentor", "OH"), ("Canton", "OH")],
        "CHI": [("Chicago", "IL"), ("Joliet", "IL"), ("Aurora", "IL")],
        "BNA": [("Nashville", "TN"), ("Murfreesboro", "TN"), ("Franklin", "TN")],
        "STL": [("Saint Louis", "MO"), ("Saint Charles", "MO"), ("Belleville", "IL")],
    }
    homes = {"C01": "CMH", "C02": "IND", "C03": "CLE", "C04": "CHI", "C05": "BNA", "C06": "STL"}
    locations = []
    for c in customers:
        city, st = towns[homes[c["code"]]][0]
        locations.append(dict(code=f"{c['code']}-DC", name=f"{c['name']} DC", customer=c["code"], kind="shipper", city=city, state=st, open_hour=7, close_hour=18,
                              dwell_min=60, residential=False, liftgate=False, _t=homes[c["code"]]))
    n = 0
    for term, places in towns.items():
        for city, st in places:
            n += 1
            cust = customers[n % len(customers)]
            store = n % 3 == 0
            locations.append(dict(code=f"R{n:02d}", name=f"{cust['name'].split()[0]} {city} {'Store' if store else 'Warehouse'}", customer=cust["code"], kind="receiver",
                                  city=city, state=st, open_hour=8, close_hour=17, dwell_min=30, residential=False, liftgate=store, _t=term))
    tractors, unit = [], 200
    for home, sleepers, city_cabs, line_cabs in (("CMH", 5, 2, 2), ("IND", 3, 1, 1), ("CLE", 2, 1, 1)):
        for kind, role, count in (("sleeper", "otr", sleepers), ("daycab", "city", city_cabs), ("daycab", "linehaul", line_cabs)):
            for _ in range(count):
                unit += 1
                tractors.append(dict(unit=f"T-{unit}", kind=kind, role=role, home=home, make="Freightliner Cascadia", year=rng.choice([2021, 2022, 2023, 2024]),
                                     odometer=float(rng.randrange(60, 380) * 1000)))
    trailers = [dict(unit=f"{'R' if i < 3 else 'V'}-{700 + i}", kind="reefer" if i < 3 else "dryvan", terminal=tractors[i % len(tractors)]["home"],
                     cap_weight=43500.0 if i < 3 else 44000.0, cap_pallets=26.0, year=rng.choice([2019, 2020, 2021, 2022])) for i in range(27)]
    names = ["Ana Morales", "Ben Carter", "Chloe Nguyen", "Darius Reed", "Emma Kowalski", "Felix Grant", "Grace Okafor", "Hank Miller", "Iris Chen", "Jamal Brooks",
             "Kara Jensen", "Leo Martin", "Mina Patel", "Noah Fischer", "Olga Petrov", "Pete Sullivan", "Quinn Harper", "Rosa Delgado", "Sam Whitaker", "Tara Singh"]
    drivers = [dict(code=f"D{i + 1:02d}", name=names[i], kind=t["role"], home=t["home"], tractor=t["unit"], pay_type="hour" if t["role"] == "city" else "mile",
                    pay_rate=30.0 if t["role"] == "city" else 0.62, endorsements="") for i, t in enumerate(tractors)]
    drivers.append(dict(code="D19", name=names[18], kind="otr", home="CMH", tractor=None, pay_type="mile", pay_rate=0.62, endorsements=""))

    by_term: dict[str, list[dict]] = {}
    for l in locations:
        by_term.setdefault(l["_t"], []).append(l)
    ne, markets, orders = ["CMH", "IND", "CLE"], ["CHI", "BNA", "STL"], []

    def pick(o_term: str, d_term: str) -> tuple[dict, dict]:
        ships = [l for l in by_term[o_term] if l["kind"] == "shipper"]
        a = rng.choice(ships)
        return a, rng.choice([l for l in by_term[d_term] if l["code"] != a["code"] and l["kind"] == "receiver"])

    for i in range(34):
        roll = rng.random()
        if roll < 0.45:
            a, b = pick(rng.choice(ne), rng.choice(markets))
        elif roll < 0.85:
            a, b = pick(rng.choice(markets), rng.choice(ne))
        else:
            o_term = rng.choice(ne)
            a, b = pick(o_term, rng.choice([t for t in ne if t != o_term]))
        day = start.replace(hour=0) + timedelta(days=rng.randrange(5))
        pu = day + timedelta(hours=rng.choice([7, 8, 9, 10, 12]))
        food = "Food" in next(c["industry"] for c in customers if c["code"] == a["customer"])
        orders.append(dict(mode="FTL", customer=a["customer"], origin=a["code"], dest=b["code"], pickup_open=pu, pickup_close=pu + timedelta(hours=4),
                           weight=float(rng.randrange(180, 440) * 100), pallets=float(rng.choice([18, 20, 22, 24, 26])), freight_class=70,
                           equipment="reefer" if food and i % 5 == 0 else "dryvan", service="expedited" if i % 11 == 0 else "standard", accessorials=[],
                           created_at=pu - timedelta(hours=rng.choice([24, 36, 48, 72])), source="contract", reference=f"PO-{4100 + i}"))
    for i in range(70):
        o_term, d_term = rng.choice(ne), rng.choice(ne)
        a, b = pick(o_term, d_term)
        day = start.replace(hour=0) + timedelta(days=rng.randrange(5))
        pu = day + timedelta(hours=rng.choice([9, 10, 11, 13]))
        pallets = rng.choice([1, 2, 2, 3, 4, 6])
        orders.append(dict(mode="LTL", customer=a["customer"], origin=a["code"], dest=b["code"], pickup_open=pu, pickup_close=day + timedelta(hours=17),
                           weight=float(round(pallets * rng.uniform(300, 1300), -1)), pallets=float(pallets), freight_class=rng.choice([55, 60, 70, 85, 100]),
                           equipment="dryvan", service="standard", accessorials=["liftgate"] if b["liftgate"] else [],
                           created_at=pu - timedelta(hours=rng.choice([18, 24, 40])), source="contract", reference=f"BOL-{9000 + i}"))
    orders.sort(key=lambda o: (o["pickup_open"], o["mode"]))
    return {"company": {"name": "Great Lakes Example Freight"}, "start": start, "days": 5, "terminals": terminals, "customers": customers,
            "locations": [_clean(l) for l in locations], "tractors": tractors, "trailers": trailers, "drivers": drivers, "orders": orders}


def template_bytes() -> bytes:
    return write_workbook(example_dataset())


def spec() -> list[dict]:
    """The format, for the Data screen."""
    return [{"sheet": name, "required": s["required"], "what": s["what"], "limit": LIMITS[name],
             "columns": [{"name": c.name, "required": c.required, "kind": c.kind, "choices": list(c.choices), "help": c.help} for c in s["cols"]]}
            for name, s in SHEETS.items()]
