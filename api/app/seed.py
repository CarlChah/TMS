"""The sample carrier: Harborline Freight, a fictional Boston-based fleet.

``generate(seed)`` builds a plain dictionary (terminals, customers, locations,
tractors, trailers, drivers, orders). ``importer.load_dataset`` writes it to
the database. A company's uploaded spreadsheet will arrive as the same
dictionary, so the upload feature reuses this path.

The same seed always gives the same company.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

from . import config
from .rating import DEFAULT_RATES

TERMINALS = [
    # code, name, city, state, lon, lat, kind, ltl, doors
    ("BOS", "Boston Hub", "Boston", "MA", -71.0275, 42.3885, "hub", True, 48),
    ("PWM", "Portland Terminal", "Portland", "ME", -70.3094, 43.6465, "terminal", True, 14),
    ("HFD", "Hartford Terminal", "Hartford", "CT", -72.6506, 41.7360, "terminal", True, 18),
    ("ALB", "Albany Terminal", "Albany", "NY", -73.8040, 42.7040, "terminal", True, 16),
    ("EWR", "Newark Terminal", "Newark", "NJ", -74.1550, 40.7050, "terminal", True, 24),
    ("HAR", "Harrisburg Terminal", "Harrisburg", "PA", -76.8530, 40.2510, "terminal", True, 16),
    ("CHI", "Chicago Yard", "Chicago", "IL", -87.7500, 41.7900, "market", False, 0),
    ("CMH", "Columbus Yard", "Columbus", "OH", -82.9400, 39.9300, "market", False, 0),
    ("CLT", "Charlotte Yard", "Charlotte", "NC", -80.8800, 35.2600, "market", False, 0),
    ("ATL", "Atlanta Yard", "Atlanta", "GA", -84.4300, 33.7000, "market", False, 0),
    ("JAX", "Jacksonville Yard", "Jacksonville", "FL", -81.7000, 30.3400, "market", False, 0),
    ("DAL", "Dallas Yard", "Dallas", "TX", -96.8500, 32.7300, "market", False, 0),
]

# Towns around each terminal where customers sit: (city, state, lon, lat)
TOWNS = {
    "BOS": [("Boston", "MA", -71.058, 42.360), ("Worcester", "MA", -71.802, 42.262), ("Lowell", "MA", -71.316, 42.633),
            ("Brockton", "MA", -71.018, 42.083), ("Framingham", "MA", -71.416, 42.279), ("Providence", "RI", -71.412, 41.824),
            ("Nashua", "NH", -71.467, 42.765), ("Manchester", "NH", -71.455, 42.995), ("Taunton", "MA", -71.090, 41.900),
            ("Woburn", "MA", -71.152, 42.479), ("Fall River", "MA", -71.155, 41.701), ("Lawrence", "MA", -71.163, 42.707)],
    "PWM": [("Portland", "ME", -70.255, 43.661), ("Lewiston", "ME", -70.215, 44.100), ("Biddeford", "ME", -70.453, 43.492),
            ("Augusta", "ME", -69.780, 44.310), ("Portsmouth", "NH", -70.763, 43.072), ("Brunswick", "ME", -69.965, 43.914)],
    "HFD": [("Hartford", "CT", -72.685, 41.764), ("New Haven", "CT", -72.928, 41.308), ("Springfield", "MA", -72.590, 42.101),
            ("Waterbury", "CT", -73.051, 41.558), ("Bridgeport", "CT", -73.195, 41.186), ("New London", "CT", -72.100, 41.356),
            ("Meriden", "CT", -72.807, 41.538)],
    "ALB": [("Albany", "NY", -73.756, 42.652), ("Schenectady", "NY", -73.940, 42.814), ("Troy", "NY", -73.692, 42.728),
            ("Saratoga Springs", "NY", -73.785, 43.083), ("Pittsfield", "MA", -73.245, 42.450), ("Kingston", "NY", -74.000, 41.927),
            ("Utica", "NY", -75.233, 43.101)],
    "EWR": [("Newark", "NJ", -74.172, 40.736), ("Elizabeth", "NJ", -74.211, 40.664), ("Edison", "NJ", -74.412, 40.519),
            ("Paterson", "NJ", -74.172, 40.917), ("Secaucus", "NJ", -74.056, 40.789), ("Trenton", "NJ", -74.743, 40.217),
            ("Brooklyn", "NY", -73.950, 40.650), ("Yonkers", "NY", -73.899, 40.931), ("Carteret", "NJ", -74.228, 40.577)],
    "HAR": [("Harrisburg", "PA", -76.884, 40.273), ("York", "PA", -76.728, 39.962), ("Lancaster", "PA", -76.306, 40.038),
            ("Carlisle", "PA", -77.189, 40.201), ("Reading", "PA", -75.927, 40.336), ("Allentown", "PA", -75.490, 40.608),
            ("Chambersburg", "PA", -77.661, 39.938)],
    "CHI": [("Chicago", "IL", -87.650, 41.850), ("Joliet", "IL", -88.082, 41.525), ("Elk Grove Village", "IL", -87.970, 42.004),
            ("Gary", "IN", -87.346, 41.593), ("Aurora", "IL", -88.320, 41.760)],
    "CMH": [("Columbus", "OH", -82.999, 39.961), ("Dayton", "OH", -84.192, 39.759), ("Springfield", "OH", -83.809, 39.924),
            ("Newark", "OH", -82.401, 40.058)],
    "CLT": [("Charlotte", "NC", -80.843, 35.227), ("Greensboro", "NC", -79.792, 36.073), ("Gastonia", "NC", -81.187, 35.262),
            ("Rock Hill", "SC", -81.025, 34.925)],
    "ATL": [("Atlanta", "GA", -84.388, 33.749), ("Marietta", "GA", -84.550, 33.953), ("Macon", "GA", -83.632, 32.840),
            ("McDonough", "GA", -84.147, 33.447)],
    "JAX": [("Jacksonville", "FL", -81.656, 30.332), ("Savannah", "GA", -81.100, 32.080), ("Gainesville", "FL", -82.325, 29.652)],
    "DAL": [("Dallas", "TX", -96.797, 32.777), ("Fort Worth", "TX", -97.330, 32.755), ("Arlington", "TX", -97.108, 32.736),
            ("Garland", "TX", -96.639, 32.913)],
}

SHIPPERS = [
    ("Bay State Paper", "Paper and packaging"), ("Merrimack Valley Foods", "Food and beverage"), ("Quabbin Building Supply", "Building materials"),
    ("North Shore Seafood", "Refrigerated food"), ("Patriot Medical Devices", "Medical devices"), ("Blackstone Plastics", "Plastics"),
    ("Charles River Beverage", "Food and beverage"), ("Pioneer Valley Tool", "Machinery"), ("Cape Ann Marine", "Marine equipment"),
    ("Granite State Furniture", "Furniture"), ("Casco Bay Cold Storage", "Refrigerated food"), ("Kennebec Timber", "Lumber"),
    ("Nutmeg Aerospace Parts", "Aerospace parts"), ("Connecticut River Hardware", "Hardware"), ("Elm City Pharma", "Pharmaceuticals"),
    ("Hudson Valley Orchards", "Produce"), ("Mohawk Industrial", "Industrial supply"), ("Capital Region Printing", "Printed matter"),
    ("Garden State Chemicals", "Chemicals"), ("Port Newark Imports", "Consumer goods"), ("Meadowlands Apparel", "Apparel"),
    ("Raritan Electronics", "Electronics"), ("Keystone Confection", "Food and beverage"), ("Susquehanna Steel", "Metals"),
    ("Lehigh Valley Auto Parts", "Auto parts"), ("Dutch Country Dairy", "Refrigerated food"), ("Lakeshore Appliances", "Appliances"),
    ("Prairie State Grain Products", "Food and beverage"), ("Windy City Retail Supply", "Consumer goods"), ("Buckeye Home Goods", "Consumer goods"),
    ("Scioto Packaging", "Paper and packaging"), ("Piedmont Textiles", "Textiles"), ("Carolina Furniture Works", "Furniture"),
    ("Peachtree Beverage", "Food and beverage"), ("Chattahoochee Building Products", "Building materials"), ("First Coast Citrus", "Produce"),
    ("St. Johns Paper", "Paper and packaging"), ("Lone Star Oilfield Supply", "Industrial supply"), ("Trinity Consumer Brands", "Consumer goods"),
    ("Red River Foods", "Refrigerated food"),
]
SHIPPER_HOME = (["BOS"] * 10 + ["PWM"] * 2 + ["HFD"] * 3 + ["ALB"] * 3 + ["EWR"] * 4 + ["HAR"] * 4 + ["CHI"] * 3 + ["CMH"] * 2 +
                ["CLT"] * 2 + ["ATL"] * 2 + ["JAX"] * 2 + ["DAL"] * 3)

FIRST = ["James", "Maria", "Robert", "Linda", "Michael", "Patricia", "David", "Jennifer", "William", "Elena", "Richard", "Susan",
         "Joseph", "Karen", "Thomas", "Nancy", "Carlos", "Lisa", "Daniel", "Sandra", "Anthony", "Ashley", "Mark", "Kim", "Paul",
         "Donna", "Steven", "Carol", "Andre", "Michelle", "Kevin", "Amanda", "Brian", "Melissa", "George", "Deborah", "Luis", "Rosa",
         "Tyrone", "Hannah", "Omar", "Priya", "Sean", "Fatima", "Victor", "Grace", "Dmitri", "Naomi", "Hector", "Ingrid"]
LAST = ["Sullivan", "Murphy", "Santos", "Nguyen", "O'Brien", "Kowalski", "Johnson", "Rodriguez", "Chen", "Patel", "Williams", "Dubois",
        "Costa", "Fitzgerald", "Ramirez", "Okafor", "Petrov", "Kim", "Gagnon", "Silva", "Andersson", "MacDonald", "Russo", "Thompson",
        "Baker", "Pereira", "Walsh", "Jackson", "Lavoie", "Ortiz", "Schmidt", "Brennan", "Hassan", "Carvalho", "Donovan", "Ito"]
MAKES = {"sleeper": ["Freightliner Cascadia", "Kenworth T680", "Volvo VNL 860", "Peterbilt 579"],
         "daycab": ["Freightliner Cascadia DC", "Volvo VNR 300", "Mack Anthem DC", "International LT"]}
COMMODITY_CLASS = {"Paper and packaging": 55, "Food and beverage": 60, "Building materials": 65, "Refrigerated food": 65,
                   "Medical devices": 92.5, "Plastics": 100, "Machinery": 85, "Marine equipment": 110, "Furniture": 125, "Lumber": 55,
                   "Aerospace parts": 92.5, "Hardware": 70, "Pharmaceuticals": 85, "Produce": 65, "Industrial supply": 70,
                   "Printed matter": 60, "Chemicals": 70, "Consumer goods": 85, "Apparel": 100, "Electronics": 92.5, "Metals": 50,
                   "Auto parts": 77.5, "Appliances": 110, "Textiles": 100}
REEFER = {"Refrigerated food", "Produce", "Pharmaceuticals"}

# tractors by home terminal: (sleepers for long haul, city day cabs, linehaul day cabs)
FLEET = {"BOS": (14, 5, 5), "PWM": (2, 2, 1), "HFD": (4, 2, 2), "ALB": (3, 2, 1), "EWR": (6, 3, 2), "HAR": (4, 2, 2)}


# ---------------------------------------------------------------------------
# The national network: the same carrier grown to a few hundred trucks, with yards across the
# country and drivers domiciled at the larger ones. It exists to show the planner at scale.
# ---------------------------------------------------------------------------
NATIONAL_MARKETS = [
    ("LAX", "Los Angeles Yard", "Los Angeles", "CA", -118.2200, 33.9900), ("PHX", "Phoenix Yard", "Phoenix", "AZ", -112.1500, 33.4300),
    ("DEN", "Denver Yard", "Denver", "CO", -104.9400, 39.7900), ("MCI", "Kansas City Yard", "Kansas City", "MO", -94.5300, 39.1300),
    ("MSP", "Minneapolis Yard", "Minneapolis", "MN", -93.2100, 44.9500), ("STL", "St. Louis Yard", "St. Louis", "MO", -90.2300, 38.6600),
    ("MEM", "Memphis Yard", "Memphis", "TN", -90.0000, 35.0700), ("BNA", "Nashville Yard", "Nashville", "TN", -86.7200, 36.1400),
    ("HOU", "Houston Yard", "Houston", "TX", -95.2900, 29.7700), ("MIA", "Miami Yard", "Miami", "FL", -80.3100, 25.8300),
    ("IND", "Indianapolis Yard", "Indianapolis", "IN", -86.2300, 39.7300), ("DTW", "Detroit Yard", "Detroit", "MI", -83.1500, 42.3000),
]
NATIONAL_TOWNS = {
    "LAX": [("Los Angeles", "CA", -118.243, 34.052), ("Ontario", "CA", -117.651, 34.063), ("Long Beach", "CA", -118.193, 33.770), ("Fontana", "CA", -117.435, 34.092)],
    "PHX": [("Phoenix", "AZ", -112.074, 33.448), ("Mesa", "AZ", -111.831, 33.415), ("Glendale", "AZ", -112.186, 33.539)],
    "DEN": [("Denver", "CO", -104.990, 39.739), ("Aurora", "CO", -104.832, 39.729), ("Commerce City", "CO", -104.934, 39.808)],
    "MCI": [("Kansas City", "MO", -94.579, 39.100), ("Olathe", "KS", -94.819, 38.881), ("Independence", "MO", -94.415, 39.091)],
    "MSP": [("Minneapolis", "MN", -93.265, 44.978), ("St. Paul", "MN", -93.090, 44.954), ("Eagan", "MN", -93.167, 44.804)],
    "STL": [("St. Louis", "MO", -90.199, 38.627), ("Edwardsville", "IL", -89.953, 38.811), ("St. Charles", "MO", -90.481, 38.784)],
    "MEM": [("Memphis", "TN", -90.049, 35.150), ("Southaven", "MS", -90.012, 34.989), ("West Memphis", "AR", -90.185, 35.147)],
    "BNA": [("Nashville", "TN", -86.781, 36.163), ("Murfreesboro", "TN", -86.390, 35.846), ("Lebanon", "TN", -86.291, 36.208)],
    "HOU": [("Houston", "TX", -95.369, 29.760), ("Pasadena", "TX", -95.209, 29.691), ("Katy", "TX", -95.824, 29.786)],
    "MIA": [("Miami", "FL", -80.192, 25.762), ("Hialeah", "FL", -80.278, 25.858), ("Fort Lauderdale", "FL", -80.137, 26.122)],
    "IND": [("Indianapolis", "IN", -86.158, 39.768), ("Plainfield", "IN", -86.399, 39.704), ("Greenwood", "IN", -86.107, 39.614)],
    "DTW": [("Detroit", "MI", -83.046, 42.331), ("Dearborn", "MI", -83.176, 42.322), ("Toledo", "OH", -83.556, 41.653)],
}
NATIONAL_SHIPPERS = [
    ("Pacific Harbor Imports", "Consumer goods", "LAX"), ("Inland Empire Apparel", "Apparel", "LAX"), ("San Gabriel Produce", "Produce", "LAX"),
    ("Sonoran Electronics", "Electronics", "PHX"), ("Salt River Building Supply", "Building materials", "PHX"),
    ("Front Range Brewing", "Food and beverage", "DEN"), ("Mile High Outdoor Gear", "Consumer goods", "DEN"),
    ("Heartland Grain Foods", "Food and beverage", "MCI"), ("Missouri Valley Auto Parts", "Auto parts", "MCI"),
    ("North Star Medical", "Medical devices", "MSP"), ("Twin Cities Dairy", "Refrigerated food", "MSP"),
    ("Gateway Chemicals", "Chemicals", "STL"), ("Riverfront Packaging", "Paper and packaging", "STL"),
    ("Bluff City Distribution", "Consumer goods", "MEM"), ("Delta Appliance", "Appliances", "MEM"), ("Mid-South Hardware", "Hardware", "MEM"),
    ("Cumberland Auto Components", "Auto parts", "BNA"), ("Music City Printing", "Printed matter", "BNA"),
    ("Gulf Coast Plastics", "Plastics", "HOU"), ("Bayou Industrial Supply", "Industrial supply", "HOU"), ("Ship Channel Chemicals", "Chemicals", "HOU"),
    ("Biscayne Imports", "Consumer goods", "MIA"), ("Everglades Produce", "Produce", "MIA"),
    ("Crossroads Pharma", "Pharmaceuticals", "IND"), ("Hoosier Machinery", "Machinery", "IND"),
    ("Motor City Stamping", "Metals", "DTW"), ("Great Lakes Furniture", "Furniture", "DTW"), ("River Rouge Auto Parts", "Auto parts", "DTW"),
]
# long-haul sleepers domiciled away from the Northeast, and extra ones at the Northeast terminals
NATIONAL_SLEEPERS = {"BOS": 22, "PWM": 3, "HFD": 6, "ALB": 5, "EWR": 12, "HAR": 10, "CHI": 16, "CMH": 8, "CLT": 8, "ATL": 14, "DAL": 14,
                     "MEM": 8, "MCI": 6, "IND": 6, "LAX": 8, "HOU": 6}
NATIONAL_MARKET_W = {"CHI": 0.13, "CMH": 0.05, "CLT": 0.06, "ATL": 0.10, "JAX": 0.03, "DAL": 0.09, "LAX": 0.09, "PHX": 0.03, "DEN": 0.04,
                     "MCI": 0.05, "MSP": 0.04, "STL": 0.04, "MEM": 0.07, "BNA": 0.04, "HOU": 0.06, "MIA": 0.03, "IND": 0.05, "DTW": 0.04}
NETWORKS = ("regional", "national")


def _jitter(rng: random.Random, lon: float, lat: float, miles: float) -> tuple[float, float]:
    ang, r = rng.uniform(0, 2 * math.pi), miles * math.sqrt(rng.random())
    return round(lon + r * math.cos(ang) / (69.17 * math.cos(math.radians(lat))), 4), round(lat + r * math.sin(ang) / 69.05, 4)


def generate(seed: int | None = None, start: datetime | None = None, days: int | None = None, scale: float = 1.0, network: str = "regional") -> dict:
    """The sample carrier. `network` is "regional" (62 trucks around the Northeast) or "national" (about 220 trucks coast to coast)."""
    if network not in NETWORKS:
        raise ValueError("Network is regional or national.")
    national = network == "national"
    seed = config.SEED if seed is None else seed
    start = start or config.SIM_START
    days = days or config.SIM_DAYS
    rng = random.Random(seed)
    terminals = [dict(code=c, name=n, city=ci, state=st, lon=lo, lat=la, kind=k, ltl=l, doors=d) for c, n, ci, st, lo, la, k, l, d in TERMINALS]
    TOWNS_ = dict(TOWNS)
    shippers, shipper_home = list(SHIPPERS), list(SHIPPER_HOME)
    n_recv_extra: dict[str, int] = {}
    if national:
        terminals += [dict(code=c, name=n, city=ci, state=st, lon=lo, lat=la, kind="market", ltl=False, doors=0) for c, n, ci, st, lo, la in NATIONAL_MARKETS]
        TOWNS_.update(NATIONAL_TOWNS)
        shippers += [(n, ind) for n, ind, _ in NATIONAL_SHIPPERS]
        shipper_home += [h for _, _, h in NATIONAL_SHIPPERS]
        n_recv_extra = {c: 9 for c, *_ in NATIONAL_MARKETS}
    ltl_terms = [t["code"] for t in terminals if t["ltl"]]

    customers, locations = [], []
    for i, ((name, industry), home) in enumerate(zip(shippers, shipper_home)):
        code = f"C{i + 1:03d}"
        customers.append(dict(code=code, name=name, industry=industry, priority=rng.choices([1, 2, 3], [0.55, 0.3, 0.15])[0],
                              terms_days=rng.choice([15, 30, 30, 45]), home=home))
        town = rng.choice(TOWNS_[home])
        lon, lat = _jitter(rng, town[2], town[3], 6)
        locations.append(dict(code=f"{code}-DC", customer=code, name=f"{name} DC", city=town[0], state=town[1], lon=lon, lat=lat,
                              kind="shipper", open_hour=rng.choice([6, 7, 7, 8]), close_hour=rng.choice([16, 17, 18, 20]),
                              dwell_min=rng.choice([45, 60, 60, 75, 90]), residential=False, liftgate=False, terminal=home))
    # receivers: stores, plants and job sites around every terminal and market
    kinds = ["Store", "Distribution Center", "Plant", "Warehouse", "Job Site", "Depot", "Outlet", "Clinic", "Workshop"]
    n_recv = {"BOS": 44, "PWM": 16, "HFD": 24, "ALB": 20, "EWR": 34, "HAR": 24, "CHI": 12, "CMH": 8, "CLT": 8, "ATL": 9, "JAX": 6, "DAL": 9}
    n_recv.update(n_recv_extra)
    r = 0
    for term, n in n_recv.items():
        for _ in range(n):
            r += 1
            town = rng.choice(TOWNS_[term])
            lon, lat = _jitter(rng, town[2], town[3], 9)
            cust = rng.choice(customers)
            kind = rng.choice(kinds)
            residential = kind in ("Job Site", "Workshop") and rng.random() < 0.5
            locations.append(dict(code=f"R{r:03d}", customer=cust["code"], name=f"{cust['name'].split()[0]} {town[0]} {kind}", city=town[0],
                                  state=town[1], lon=lon, lat=lat, kind="receiver", open_hour=rng.choice([7, 7, 8, 8, 9]),
                                  close_hour=rng.choice([15, 16, 17, 17, 18]), dwell_min=rng.choice([20, 25, 30, 40]),
                                  residential=residential, liftgate=kind in ("Store", "Job Site", "Clinic", "Workshop") and rng.random() < 0.5,
                                  terminal=term))

    tractors, drivers, unit = [], [], 100
    names = set()

    def new_name() -> str:
        while True:
            nm = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            if nm not in names:
                names.add(nm)
                return nm

    def add_unit(home: str, kind: str, role: str) -> None:
        nonlocal unit
        unit += 1
        code = f"D{len(drivers) + 1:03d}"
        tractors.append(dict(unit=f"T-{unit}", kind=kind, role=role, make=rng.choice(MAKES[kind]), year=rng.choice([2020, 2021, 2022, 2023, 2024, 2025]),
                             home=home, mpg_factor=round(rng.uniform(0.92, 1.08), 3), odometer=round(rng.uniform(40000, 420000)),
                             pm_in=round(rng.uniform(1500, 24000)), driver=code))
        otr = role == "otr"
        drivers.append(dict(code=code, name=new_name(), kind=role, home=home, pay_type="mile" if role != "city" else "hour",
                            pay_rate=round(rng.uniform(0.58, 0.68), 2) if otr else (round(rng.uniform(0.60, 0.66), 2) if role == "linehaul" else round(rng.uniform(27, 33), 2)),
                            endorsements=rng.choice(["", "", "H", "T", "HT"]), tractor=f"T-{unit}", spare=False,
                            cycle_used=round(rng.uniform(0, 26) * 60) if otr else round(rng.uniform(0, 12) * 60)))

    fleet = dict(FLEET)
    if national:  # more long-haul trucks everywhere, and half again as many local and linehaul trucks for a busier LTL network
        fleet = {h: (NATIONAL_SLEEPERS[h], c + (c + 1) // 2, l + (l + 1) // 2) for h, (s, c, l) in FLEET.items()}
        fleet.update({h: (n, 0, 0) for h, n in NATIONAL_SLEEPERS.items() if h not in FLEET})
    for home, (s, c, l) in fleet.items():
        for _ in range(s):
            add_unit(home, "sleeper", "otr")
        for _ in range(c):
            add_unit(home, "daycab", "city")
        for _ in range(l):
            add_unit(home, "daycab", "linehaul")
    # The demo opens mid-week in spirit: some long-haul trucks are already out in the markets.
    away = ["CHI", "CHI", "CHI", "ATL", "ATL", "CLT", "CLT", "CMH", "CMH", "DAL", "DAL", "JAX"]
    otr = [t for t in tractors if t["role"] == "otr"]
    rng.shuffle(otr)
    if national:
        away = [m for m in NATIONAL_MARKET_W for _ in range(max(1, round(NATIONAL_MARKET_W[m] * 60)))]
    for t, where in zip(otr, away):
        if where != t["home"]:
            t["start_at"] = where
    for home in ["BOS"] * 4 + ["EWR"] * 2 + ["HFD", "ALB", "HAR", "PWM"]:
        drivers.append(dict(code=f"D{len(drivers) + 1:03d}", name=new_name(), kind="otr" if len(drivers) % 2 else "city", home=home, pay_type="mile",
                            pay_rate=0.62, endorsements="", tractor=None, spare=True, cycle_used=0))

    trailers = []
    homes = [h for h, f in fleet.items() for _ in range(sum(f))]
    n_trl = int(round(len(tractors) * 1.78)) if national else 110
    for i in range(n_trl):
        kind = "reefer" if i < (n_trl * 2) // 11 else "dryvan"
        trailers.append(dict(unit=f"{'R' if kind == 'reefer' else 'V'}-{5000 + i}", kind=kind, terminal=homes[i % len(homes)],
                             cap_weight=43500.0 if kind == "reefer" else 44000.0, cap_pallets=26.0, year=rng.choice([2017, 2018, 2019, 2020, 2021, 2022, 2023])))

    # ---- orders ---------------------------------------------------------
    by_term: dict[str, list[dict]] = {}
    for loc in locations:
        by_term.setdefault(loc["terminal"], []).append(loc)
    cust_by_code = {c["code"]: c for c in customers}
    shipper_locs = [l for l in locations if l["kind"] == "shipper"]
    ne, markets = ltl_terms, [t["code"] for t in terminals if t["kind"] == "market"]
    market_w = {"CHI": 0.28, "CMH": 0.14, "CLT": 0.16, "ATL": 0.18, "JAX": 0.10, "DAL": 0.14}
    if national:
        market_w = dict(NATIONAL_MARKET_W)
    orders = []

    def window(day: datetime, loc: dict, span: float) -> tuple[datetime, datetime]:
        o = day.replace(hour=0, minute=0) + timedelta(hours=float(loc["open_hour"]) + rng.choice([0, 0, 1, 2, 3]))
        return o, min(o + timedelta(hours=span), day.replace(hour=0, minute=0) + timedelta(hours=float(loc["close_hour"])))

    n_ftl = int(round((600 if national else 150) * scale * days / 14))
    n_ltl = int(round((720 if national else 480) * scale * days / 14))
    # share of contract truckloads: out of the Northeast, into it, within it; the rest run market to market
    mix = (0.24, 0.46, 0.52) if national else (0.44, 0.80, 0.92)
    weekday_w = [1.0, 1.1, 1.1, 1.05, 0.95, 0.25, 0.1]

    def pick_day() -> datetime:
        while True:
            d = start.replace(hour=0, minute=0) + timedelta(days=rng.randrange(days))
            if rng.random() < weekday_w[d.weekday()] / 1.1:
                return d

    def created(pu: datetime, lead_hours: tuple[float, float]) -> datetime:
        c = pu - timedelta(hours=rng.uniform(*lead_hours))
        c = c.replace(minute=rng.randrange(60))
        return max(start - timedelta(days=2), c)

    for i in range(n_ftl):
        roll = rng.random()
        if roll < mix[0]:  # headhaul out of the Northeast
            o_term = rng.choices(ne, [10, 2, 3, 3, 5, 4])[0]
            d_term = rng.choices(markets, [market_w[m] for m in markets])[0]
        elif roll < mix[1]:  # backhaul into the Northeast: a little scarcer than the freight going out
            o_term = rng.choices(markets, [market_w[m] for m in markets])[0]
            d_term = rng.choices(ne, [10, 2, 3, 3, 5, 4])[0]
        elif roll < mix[2]:  # regional
            o_term = rng.choice(ne)
            d_term = rng.choice([t for t in ne if t != o_term])
        else:  # market to market: the third side of a triangle
            o_term = rng.choices(markets, [market_w[m] for m in markets])[0] if national else rng.choice(markets)
            others = [t for t in markets if t != o_term]
            d_term = rng.choices(others, [market_w[m] for m in others])[0] if national else rng.choice(others)
        ships = [l for l in shipper_locs if l["terminal"] == o_term]
        origin = rng.choice(ships) if ships else rng.choice(by_term[o_term])
        dest = rng.choice([l for l in by_term[d_term] if l["code"] != origin["code"]])
        cust = cust_by_code[origin["customer"]]
        day = pick_day()
        pu_o, pu_c = window(day, origin, rng.choice([3, 4, 4, 6]))
        reefer = cust["industry"] in REEFER
        orders.append(dict(mode="FTL", customer=cust["code"], origin=origin["code"], dest=dest["code"], pickup_open=pu_o, pickup_close=pu_c,
                           weight=round(rng.uniform(18000, 44000), -2), pallets=rng.choice([18, 20, 22, 24, 26]),
                           freight_class=COMMODITY_CLASS.get(cust["industry"], 70), equipment="reefer" if reefer else "dryvan",
                           commodity=cust["industry"], service="expedited" if rng.random() < 0.08 else "standard", accessorials=[],
                           created_at=created(pu_o, (20, 110)), transit_slack=rng.uniform(1.25, 1.6)))
    # Load-board offers: freight other shippers post on the spot market, mostly out of the
    # markets where trucks end up. It pays less than contract freight and nobody is let
    # down if it is left, so the planner takes it only when it beats driving home empty.
    for i in range(int(round(n_ftl * 0.65))):
        roll = rng.random()
        if roll < (0.30 if national else 0.62):
            o_term = rng.choices(markets, [market_w[m] for m in markets])[0]
            d_term = rng.choices(ne, [10, 2, 3, 3, 5, 4])[0]
        elif roll < (0.86 if national else 0.82):
            o_term = rng.choice(markets)
            d_term = rng.choice([t for t in markets if t != o_term])
        else:
            o_term = rng.choices(ne, [10, 2, 3, 3, 5, 4])[0]
            d_term = rng.choices(markets, [market_w[m] for m in markets])[0]
        ships = [l for l in shipper_locs if l["terminal"] == o_term]
        origin = rng.choice(ships) if ships else rng.choice(by_term[o_term])
        dest = rng.choice([l for l in by_term[d_term] if l["code"] != origin["code"]])
        cust = cust_by_code[origin["customer"]]
        if cust["industry"] in REEFER:
            continue
        day = pick_day()
        pu_o, pu_c = window(day, origin, rng.choice([4, 6, 8]))
        orders.append(dict(mode="FTL", customer=cust["code"], origin=origin["code"], dest=dest["code"], pickup_open=pu_o, pickup_close=pu_c,
                           weight=round(rng.uniform(18000, 44000), -2), pallets=rng.choice([18, 20, 22, 24, 26]),
                           freight_class=COMMODITY_CLASS.get(cust["industry"], 70), equipment="dryvan", commodity=cust["industry"],
                           service="standard", accessorials=[], created_at=created(pu_o, (8, 40)), transit_slack=rng.uniform(1.35, 1.7),
                           source="spot", spot_factor=round(rng.uniform(0.62, 0.9), 2)))
    for i in range(n_ltl):
        o_term = rng.choices(ltl_terms, [10, 2, 4, 3, 6, 4])[0]
        d_term = rng.choices(ltl_terms, [9, 3, 4, 3, 6, 4])[0]
        ships = [l for l in shipper_locs if l["terminal"] == o_term]
        origin = rng.choice(ships if rng.random() < 0.8 else by_term[o_term])
        dest = rng.choice([l for l in by_term[d_term] if l["code"] != origin["code"] and l["kind"] == "receiver"])
        cust = cust_by_code[origin["customer"]]
        day = pick_day()
        while day.weekday() >= 5:  # LTL terminals work Monday to Friday
            day = pick_day()
        while day.weekday() >= 5:
            day = pick_day()
        o = day + timedelta(hours=max(float(origin["open_hour"]), rng.choice([8, 9, 10, 11, 12, 13])))
        c = day + timedelta(hours=min(float(origin["close_hour"]), 17.0))
        if c <= o:
            c = o + timedelta(hours=2)
        pallets = rng.choices([1, 2, 3, 4, 5, 6, 8], [22, 24, 18, 14, 9, 8, 5])[0]
        acc = []
        if dest["liftgate"]:
            acc.append("liftgate")
        if dest["residential"]:
            acc.append("residential")
        if rng.random() < 0.06:
            acc.append("appointment")
        orders.append(dict(mode="LTL", customer=cust["code"], origin=origin["code"], dest=dest["code"], pickup_open=o, pickup_close=c,
                           weight=round(pallets * rng.uniform(280, 1350), -1), pallets=pallets, freight_class=COMMODITY_CLASS.get(cust["industry"], 70),
                           equipment="dryvan", commodity=cust["industry"], service="expedited" if rng.random() < 0.07 else "standard",
                           accessorials=acc, created_at=created(o, (6, 60)), transit_slack=1.0))
    orders.sort(key=lambda o: (o["pickup_open"], o["mode"]))
    return {"company": {"name": config.DEMO_COMPANY, "rates": DEFAULT_RATES}, "seed": seed, "start": start, "days": days,
            "network": network, "terminals": terminals, "customers": customers, "locations": locations, "tractors": tractors, "trailers": trailers,
            "drivers": drivers, "orders": orders}
