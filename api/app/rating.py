"""Rating: what a load costs the customer.

FTL is priced per mile by lane, plus a fuel surcharge. LTL is priced per
hundred pounds ("cwt", hundredweight) by freight class and distance, with a
minimum charge. Accessorials are the extras: liftgate, residential delivery,
detention.
"""
from __future__ import annotations

DEFAULT_RATES = {
    "diesel_price": 3.85,
    "fsc_base_price": 1.20,  # fuel surcharge starts above this diesel price
    "fsc_mpg": 6.0,
    "ftl": {
        "headhaul_per_mile": 2.85,  # leaving the home region
        "backhaul_per_mile": 2.05,  # coming back to it
        "regional_per_mile": 3.40,  # short runs inside the Northeast
        "cross_per_mile": 2.35,  # between two outside markets
        "minimum": 650.0,
        "reefer_per_mile": 0.28,
        "expedited_pct": 18.0,
    },
    "ltl": {
        "base_cwt": 16.0,  # $ per 100 lb before distance and class
        "per_mile_cwt": 0.036,
        "class_factor": {"50": 0.72, "55": 0.78, "60": 0.84, "65": 0.9, "70": 0.96, "77.5": 1.04, "85": 1.12, "92.5": 1.22,
                          "100": 1.32, "110": 1.42, "125": 1.58, "150": 1.84, "175": 2.1, "200": 2.4, "250": 2.9, "300": 3.5,
                          "400": 4.4, "500": 5.5},
        "weight_breaks": [[0, 1.0], [500, 0.93], [1000, 0.86], [2000, 0.78], [5000, 0.68], [10000, 0.6]],
        "minimum": 165.0,
        "fsc_pct": 24.0,
        "expedited_pct": 25.0,
    },
    "accessorials": {
        "liftgate": {"label": "Liftgate", "amount": 85.0},
        "residential": {"label": "Residential delivery", "amount": 110.0},
        "inside": {"label": "Inside delivery", "amount": 95.0},
        "appointment": {"label": "Appointment", "amount": 35.0},
        "hazmat": {"label": "Hazardous materials", "amount": 120.0},
    },
    "detention": {"free_min": 120.0, "per_hour": 75.0},
}

NORTHEAST = {"MA", "ME", "NH", "VT", "RI", "CT", "NY", "NJ", "PA"}


def lane_type(origin_state: str, dest_state: str, home_states=None) -> str:
    """Which way a truckload runs relative to the carrier's home region (the sample carrier's is the Northeast)."""
    home = set(home_states) if home_states else NORTHEAST
    o, d = origin_state in home, dest_state in home
    if o and d:
        return "regional"
    if o:
        return "headhaul"
    if d:
        return "backhaul"
    return "cross"


def _class_factor(table: dict, freight_class: float) -> float:
    key = str(int(freight_class)) if float(freight_class).is_integer() else str(freight_class)
    if key in table:
        return table[key]
    ks = sorted(table, key=float)
    return table[min(ks, key=lambda k: abs(float(k) - freight_class))]


def rate_order(o: dict, rates: dict | None = None) -> dict:
    """Price an order. ``o`` needs mode, miles, weight, freight_class, equipment, service,
    accessorials, origin_state and dest_state. Returns priced lines and a total."""
    R = rates or DEFAULT_RATES
    miles = max(1.0, float(o["miles"]))
    lines = []
    if o["mode"] == "FTL":
        F = R["ftl"]
        lt = lane_type(o["origin_state"], o["dest_state"], R.get("home_states"))
        rpm = F[f"{lt}_per_mile"]
        if miles < 250:
            rpm *= 1.0 + (250 - miles) / 250 * 0.6  # short hauls tie up a truck for most of a day
        base = max(F["minimum"], miles * rpm)
        lines.append({"code": "linehaul", "label": f"Linehaul, {miles:,.0f} mi at ${rpm:.2f}/mi ({lt})", "amount": round(base, 2)})
        if o.get("equipment") == "reefer":
            lines.append({"code": "reefer", "label": "Refrigerated trailer", "amount": round(miles * F["reefer_per_mile"], 2)})
        if o.get("service") == "expedited":
            lines.append({"code": "expedite", "label": f"Expedited service, {F['expedited_pct']:.0f}%", "amount": round(base * F["expedited_pct"] / 100, 2)})
        fsc = max(0.0, (R["diesel_price"] - R["fsc_base_price"]) / R["fsc_mpg"]) * miles
        lines.append({"code": "fuel", "label": f"Fuel surcharge, ${fsc / miles:.3f}/mi", "amount": round(fsc, 2)})
    else:
        L = R["ltl"]
        weight = max(1.0, float(o["weight"]))
        cf = _class_factor(L["class_factor"], float(o.get("freight_class", 70)))
        disc = 1.0
        for brk, f in L["weight_breaks"]:
            if weight >= brk:
                disc = f
        cwt_rate = (L["base_cwt"] + L["per_mile_cwt"] * miles) * cf * disc
        base = max(L["minimum"], weight / 100.0 * cwt_rate)
        lines.append({"code": "linehaul", "label": f"{weight:,.0f} lb at ${cwt_rate:.2f}/cwt, class {o.get('freight_class', 70):g}", "amount": round(base, 2)})
        if o.get("service") == "expedited":
            lines.append({"code": "expedite", "label": f"Guaranteed service, {L['expedited_pct']:.0f}%", "amount": round(base * L["expedited_pct"] / 100, 2)})
        lines.append({"code": "fuel", "label": f"Fuel surcharge, {L['fsc_pct']:.0f}%", "amount": round(base * L["fsc_pct"] / 100, 2)})
    for a in o.get("accessorials") or []:
        spec = R["accessorials"].get(a)
        if spec:
            lines.append({"code": a, "label": spec["label"], "amount": spec["amount"]})
    return {"lines": lines, "total": round(sum(l["amount"] for l in lines), 2)}


def detention_charge(minutes: float, rates: dict | None = None) -> float:
    """Detention: the fee when a dock holds the truck past the free time."""
    D = (rates or DEFAULT_RATES)["detention"]
    over = max(0.0, minutes - D["free_min"])
    return round(over / 60.0 * D["per_hour"], 2)
