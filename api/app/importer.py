"""Load a carrier dataset into the database.

The sample carrier and (later) a company's uploaded spreadsheet both pass
through here, so there is one import path to test and trust.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from . import models as M
from .geo import graph, haversine
from .rating import DEFAULT_RATES, rate_order

DEFAULT_SETTINGS = {
    "autopilot": True,  # plan and dispatch without waiting for a dispatcher
    "broker_overflow": True,  # hand truckloads no truck of ours can cover to a partner carrier
    "broker_max_loss_pct": 6.0,  # ... unless the partner's price is more than this far above what the customer pays
    "autopilot_cost_limit": 600.0,  # apply suggested fixes up to this cost automatically
    "random_signals": True,  # the simulator invents traffic, weather and breakdowns
    "signal_intensity": 1.0,
    "real_weather": False,  # also apply live National Weather Service alerts (the server asks api.weather.gov)
    "objective": {"mode": "single", "primary": "profit"},
    "ftl_horizon_hours": 60,
    "ftl_max_chain": 4,
    "replan_hours": 4,
    "ltl_goal": "profit",
    "speed_policy": "standard",  # eco | standard | fast: cruising speed, trading fuel and CO2 against time
    "ftl_policy": "optimizer",  # optimizer | out_and_back | greedy: who plans the truckloads (the what-if lab compares them)
    "learned_eta": True,  # correct arrival times from the carrier's own finished trips and show a likely range
    "broker_markup_pct": 0.0,  # partner carriers charge this much more when trucks are scarce
}

COST_DEFAULTS = {
    "fuel_price": 3.85, "mpg_empty": 7.8, "mpg_full": 6.0, "driver_per_mile": 0.62, "equipment_per_mile": 0.38,
    "toll_per_mile": 0.04, "co2_per_gallon": 10.18, "mph": 55.0, "late_per_hour": 75.0, "decline_pct": 0.12, "home_pull": 0.35,
    "city_mph": 32.0, "idle_gph": 0.8, "reefer_gph": 0.6, "overhead_per_truck_day": 95.0, "terminal_handling_per_cwt": 0.85,
}


def spot_rate(r: dict, factor: float) -> dict:
    """Load-board freight pays the market rate of the day, here a share of the contract price."""
    adj = round(r["total"] * (factor - 1.0), 2)
    word = "discount" if adj < 0 else "premium"
    lines = r["lines"] + [{"code": "spot", "label": f"Spot market {word}, {abs(factor - 1) * 100:.0f}%", "amount": adj}]
    return {"lines": lines, "total": round(r["total"] + adj, 2)}


def validate(ds: dict) -> list[str]:
    """Plain-language problems with a dataset. Empty means it can be loaded."""
    errs = []
    for key in ("terminals", "customers", "locations", "tractors", "drivers", "orders"):
        if not ds.get(key):
            errs.append(f"The dataset has no {key}.")
    tcodes = {t["code"] for t in ds.get("terminals", [])}
    lcodes = {l["code"] for l in ds.get("locations", [])}
    ccodes = {c["code"] for c in ds.get("customers", [])}
    for t in ds.get("tractors", []):
        if t["home"] not in tcodes:
            errs.append(f"Tractor {t['unit']} has home terminal {t['home']}, which is not in the terminal list.")
    for o in ds.get("orders", [])[:5000]:
        if o["origin"] not in lcodes or o["dest"] not in lcodes:
            errs.append(f"An order for {o.get('customer')} uses a location that is not in the location list.")
        if o["customer"] not in ccodes:
            errs.append(f"An order names customer {o['customer']}, which is not in the customer list.")
        if o["pickup_close"] < o["pickup_open"]:
            errs.append(f"An order for {o.get('customer')} has a pickup window that closes before it opens.")
        if o["weight"] <= 0:
            errs.append(f"An order for {o.get('customer')} has no weight.")
    return errs[:50]


def load_dataset(db: Session, ds: dict, company: M.Company | None = None) -> M.Company:
    """Write a dataset. ``company`` reuses an existing, emptied company row instead of making a new one."""
    errs = validate(ds)
    if errs:
        raise ValueError("; ".join(errs))
    g = graph()
    rates = ds["company"].get("rates") or DEFAULT_RATES
    if ds["company"].get("home_states"):  # truckload lanes are priced by direction relative to the carrier's home region
        rates = {**rates, "home_states": list(ds["company"]["home_states"])}
    settings = {"rates": rates, "costs": {**COST_DEFAULTS, **(ds["company"].get("costs") or {})}, "source": ds.get("source", "sample")}
    if company is None:
        from . import carrier
        company = carrier.blank_company(db)
    co = company
    co.name, co.settings = ds["company"]["name"], settings
    db.flush()
    cid = co.id
    terms = {}
    for t in ds["terminals"]:
        terms[t["code"]] = M.Terminal(company_id=cid, **t)
        db.add(terms[t["code"]])
    db.flush()
    custs = {}
    for c in ds["customers"]:
        custs[c["code"]] = M.Customer(company_id=cid, code=c["code"], name=c["name"], industry=c.get("industry", ""),
                                      priority=c.get("priority", 1), terms_days=c.get("terms_days", 30))
        db.add(custs[c["code"]])
    db.flush()
    ltl_terms = [t for t in terms.values() if t.ltl]
    locs = {}
    for l in ds["locations"]:
        term = terms.get(l.get("terminal") or "")
        if term is None or not term.ltl:
            near = min(ltl_terms, key=lambda t: haversine(l["lon"], l["lat"], t.lon, t.lat)) if ltl_terms else None
            term_id = near.id if near and haversine(l["lon"], l["lat"], near.lon, near.lat) < 120 else None
        else:
            term_id = term.id
        locs[l["code"]] = M.Location(company_id=cid, customer_id=custs[l["customer"]].id if l.get("customer") in custs else None,
                                     name=l["name"], city=l["city"], state=l["state"], lon=l["lon"], lat=l["lat"], kind=l.get("kind", "both"),
                                     open_hour=l.get("open_hour", 7), close_hour=l.get("close_hour", 17), dwell_min=l.get("dwell_min", 45),
                                     residential=bool(l.get("residential")), liftgate=bool(l.get("liftgate")), terminal_id=term_id)
        db.add(locs[l["code"]])
    db.flush()
    start = ds["start"]
    tractors = {}
    for t in ds["tractors"]:
        home = terms[t["home"]]
        tractors[t["unit"]] = M.Tractor(company_id=cid, unit=t["unit"], kind=t["kind"], role=t.get("role", "otr"), make=t.get("make", ""),
                                        year=t.get("year", 2023), home_terminal_id=home.id, terminal_id=home.id, mpg_factor=t.get("mpg_factor", 1.0),
                                        lon=home.lon, lat=home.lat, odometer=t.get("odometer", 0.0),
                                        next_pm_miles=t.get("odometer", 0.0) + t.get("pm_in", 20000))
        at = terms.get(t.get("start_at") or "")
        if at is not None:
            tr = tractors[t["unit"]]
            tr.lon, tr.lat, tr.terminal_id = at.lon, at.lat, at.id
        db.add(tractors[t["unit"]])
    db.flush()
    for d in ds["drivers"]:
        home = terms[d["home"]]
        tr = tractors.get(d.get("tractor") or "")
        drv = M.Driver(company_id=cid, code=d["code"], name=d["name"], kind=d.get("kind", "otr"), home_terminal_id=home.id,
                       endorsements=d.get("endorsements", ""), pay_type=d.get("pay_type", "mile"), pay_rate=d.get("pay_rate", 0.62),
                       hos={"drive": 0.0, "window": 0.0, "since_break": 0.0, "cycle": float(d.get("cycle_used", 0))},
                       off_since=start - timedelta(hours=12), tractor_id=tr.id if tr else None, spare=bool(d.get("spare")))
        db.add(drv)
        db.flush()
        if tr:
            tr.driver_id = drv.id
            if tr.terminal_id != tr.home_terminal_id:
                drv.left_home = start - timedelta(days=2)
                drv.off_since = start - timedelta(hours=10)
    for t in ds.get("trailers", []):
        db.add(M.Trailer(company_id=cid, unit=t["unit"], kind=t["kind"], terminal_id=terms[t["terminal"]].id,
                         cap_weight=t.get("cap_weight", 44000), cap_pallets=t.get("cap_pallets", 26), year=t.get("year", 2021)))
    db.flush()
    # Hook a trailer to every tractor. Every fourth long-haul tractor pulls a refrigerated one.
    pool = {"reefer": [], "dryvan": []}
    for tl in db.query(M.Trailer).filter(M.Trailer.company_id == cid).order_by(M.Trailer.id):
        pool.setdefault(tl.kind, []).append(tl)
    for i, tr in enumerate(tractors.values()):
        want = "reefer" if tr.role == "otr" and i % 4 == 0 and pool["reefer"] else "dryvan"
        if pool[want]:
            tl = pool[want].pop(0)
            tr.trailer_id, tl.status, tl.terminal_id = tl.id, "in_use", tr.home_terminal_id
    n = 0
    for o in ds["orders"]:
        n += 1
        a, b = locs[o["origin"]], locs[o["dest"]]
        miles = g.miles(a.lon, a.lat, b.lon, b.lat)
        if o.get("delivery_open") and o.get("delivery_close"):
            d_open, d_close = o["delivery_open"], o["delivery_close"]
        else:
            d_open, d_close = delivery_window(o["mode"], o["pickup_open"], o["pickup_close"], miles, b, o.get("service", "standard"), o.get("transit_slack", 1.3),
                                             float(ds["company"].get("ltl_next_day_miles", 260.0)))
        r = rate_order({**o, "miles": miles, "origin_state": a.state, "dest_state": b.state}, rates)
        if o.get("revenue"):  # the price the company actually charged, from its own data
            r = {"lines": [{"code": "linehaul", "label": "Price from the uploaded order", "amount": round(float(o["revenue"]), 2)}], "total": round(float(o["revenue"]), 2)}
        elif o.get("source") == "spot":
            r = spot_rate(r, float(o.get("spot_factor", 0.75)))
        ltl = o["mode"] == "LTL"
        db.add(M.Order(company_id=cid, number=f"{'F' if not ltl else 'L'}{100000 + n}", customer_id=custs[o["customer"]].id, mode=o["mode"],
                       origin_id=a.id, dest_id=b.id, pickup_open=o["pickup_open"], pickup_close=o["pickup_close"], delivery_open=d_open,
                       delivery_close=d_close, weight=o["weight"], pallets=o["pallets"], freight_class=o.get("freight_class", 70),
                       equipment=o.get("equipment", "dryvan"), commodity=o.get("commodity", ""), service=o.get("service", "standard"),
                       source=o.get("source", "contract"),
                       accessorials=o.get("accessorials", []), miles=miles, status="forecast" if o["created_at"] > start else "booked",
                       origin_terminal_id=a.terminal_id if ltl else None, dest_terminal_id=b.terminal_id if ltl else None,
                       created_at=o["created_at"], rate=r, revenue=r["total"],
                       notes=f"Customer reference {o['reference']}" if o.get("reference") else ""))
    db.add(M.SimState(company_id=cid, now=start, start=start, speed=60.0, running=False, seed=ds.get("seed", 7),
                      settings={**DEFAULT_SETTINGS, **(ds.get("settings") or {})}, counters={"order": n, "trip": 0, "invoice": 0, "days": ds.get("days", 14)}))
    db.flush()
    return co


def delivery_window(mode: str, pu_open, pu_close, miles: float, dest: M.Location, service: str = "standard", slack: float = 1.3,
                    next_day_miles: float = 260.0):
    """A delivery appointment the carrier can reasonably promise."""
    from tms_optimizer.hos import transit_minutes

    if mode == "LTL":
        days = 1 if service == "expedited" or miles < next_day_miles else 2  # next day on short lanes, second day beyond
        day = pu_open.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=days)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        return day + timedelta(hours=max(8.0, dest.open_hour)), day + timedelta(hours=min(17.0, max(dest.close_hour, 12.0)))
    drive = transit_minutes(miles, 55.0)
    if service == "expedited":
        slack = min(slack, 1.15)
    earliest = pu_open + timedelta(minutes=60 + drive)
    target = pu_close + timedelta(minutes=60 + drive * slack + 90)
    day = target.replace(hour=0, minute=0, second=0, microsecond=0)
    for _ in range(4):
        o, c = day + timedelta(hours=dest.open_hour), day + timedelta(hours=dest.close_hour)
        open_ = max(o, earliest)
        if target <= c and c - open_ >= timedelta(hours=2):
            return open_, c
        day += timedelta(days=1)
        target = day
    return open_, max(c, open_ + timedelta(hours=2))
