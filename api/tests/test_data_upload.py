"""A company's own data: the workbook format, its checks, and swapping the loaded carrier."""
import io
from datetime import datetime

import openpyxl

from app import seed, workbook


def make_xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def texas() -> dict[str, list[list]]:
    """The least a workbook can hold: a truckload-only carrier, no optional sheets, cities instead of coordinates."""
    return {
        "terminals": [["code", "city", "state"], ["DAL", "Dallas", "TX"], ["HOU", "Houston", "TX"]],
        "customers": [["code", "name"], ["ACME", "Acme Supply"]],
        "locations": [["code", "city", "state", "customer"], ["A", "Fort Worth", "TX", "ACME"], ["B", "San Antonio", "TX", ""], ["C", "Oklahoma City", "OK", ""],
                      ["D", "Houston", "TX", ""]],
        "tractors": [["unit", "home"], ["101", "DAL"], ["102", "DAL"], ["103", "HOU"]],
        "orders": [["mode", "customer", "origin", "dest", "pickup_open", "weight", "revenue", "reference"],
                   ["FTL", "ACME", "A", "B", datetime(2027, 3, 1, 8, 0), 40000, 1234.5, "PO-1"],
                   ["truckload", "acme", "a", "c", "2027-03-01 09:00", "38,000", None, None],
                   ["FTL", "ACME", "D", "A", "3/2/2027", 30000, None, None],
                   ["FTL", "ACME", "B", "D", datetime(2027, 3, 2, 10, 0), 22000, None, None]],
    }


def test_template_is_a_working_example():
    ds, rep = workbook.read_workbook(workbook.template_bytes(), "template.xlsx")
    assert rep["ok"] and not rep["errors"] and not rep["warnings"], rep
    assert ds["company"]["name"] == "Great Lakes Example Freight"
    s = rep["summary"]
    assert s["orders_ftl"] > 20 and s["orders_ltl"] > 40 and s["tractors"] == 18
    assert all(-125 < l["lon"] < -66 and 24 < l["lat"] < 50 for l in ds["locations"])  # found from city and state
    assert ds["company"]["home_states"] == ["IN", "OH"]
    # stored and read back unchanged
    assert workbook.from_json(workbook.to_json(ds)) == ds


def test_sample_carrier_survives_the_workbook_format():
    src = seed.generate()
    ds, rep = workbook.read_workbook(workbook.write_workbook(src), "sample.xlsx")
    assert rep["ok"] and rep["error_count"] == 0, rep["errors"]
    for k in ("terminals", "customers", "locations", "tractors", "trailers", "drivers", "orders"):
        assert len(ds[k]) == len(src[k]), k
    assert ds["start"] == src["start"]
    a, b = src["orders"][0], ds["orders"][0]
    assert (a["pickup_open"], a["pickup_close"], a["weight"], a["mode"]) == (b["pickup_open"], b["pickup_close"], b["weight"], b["mode"])


def test_minimal_workbook_fills_in_the_rest():
    ds, rep = workbook.read_workbook(make_xlsx(texas()), "lone_star-freight.xlsx")
    assert rep["ok"], rep["errors"]
    assert ds["company"]["name"] == "lone star freight"
    assert len(ds["drivers"]) == 3 and len(ds["trailers"]) == 5
    assert ds["terminals"][0]["kind"] == "hub" and ds["terminals"][1]["kind"] == "terminal"
    assert [t["role"] for t in ds["tractors"]] == ["otr"] * 3
    o = {x.get("reference") or x["origin"] + x["dest"]: x for x in ds["orders"]}
    assert o["PO-1"]["revenue"] == 1234.5 and o["AC"]["weight"] == 38000
    assert o["DA"]["pickup_open"] == datetime(2027, 3, 2, 7, 0)  # a date with no time means the dock's opening hour
    assert o["DA"]["pickup_close"] == datetime(2027, 3, 2, 11, 0)
    assert ds["start"] == datetime(2027, 3, 1, 4, 0)
    assert any("drivers" in n for n in rep["notes"]) and any("trailers" in n for n in rep["notes"])


def test_problems_are_named_by_sheet_row_and_column():
    x = texas()
    x["terminals"].append(["DAL", "Dallas", "TX"])  # duplicate code
    x["locations"].append(["E", "Atlantis", "TX", ""])  # not a real city
    x["locations"].append(["F", "Austin", "ZZ", ""])  # not a state
    x["tractors"].append(["104", "NOPE"])  # unknown terminal
    x["orders"] += [
        ["FTL", "ACME", "A", "A", datetime(2027, 3, 1, 8), 1000, None, None],  # same place
        ["FTL", "GHOST", "A", "B", datetime(2027, 3, 1, 8), 1000, None, None],  # unknown customer
        ["FTL", "ACME", "A", "B", "next tuesday", 1000, None, None],  # not a date
        ["FTL", "ACME", "A", "B", datetime(2027, 3, 1, 8), "heavy", None, None],  # not a number
        ["FTL", "ACME", "A", "B", datetime(2027, 3, 1, 8), 90000, None, None],  # too heavy
        ["LTL", "ACME", "A", "B", datetime(2027, 3, 1, 8), 500, None, None],  # B is not near an LTL terminal
        ["AIR", "ACME", "A", "B", datetime(2027, 3, 1, 8), 500, None, None],  # not a mode
        ["FTL", "ACME", "A", None, datetime(2027, 3, 1, 8), 500, None, None],  # blank required
    ]
    ds, rep = workbook.read_workbook(make_xlsx(x), "bad.xlsx")
    assert ds is None and not rep["ok"]
    got = {(e["sheet"], e["row"], e["column"]) for e in rep["errors"]}
    for want in [("terminals", 4, "code"), ("locations", 6, "city"), ("locations", 7, "state"), ("tractors", 5, "home"), ("orders", 6, "dest"),
                 ("orders", 7, "customer"), ("orders", 8, "pickup_open"), ("orders", 9, "weight"), ("orders", 10, "weight"), ("orders", 11, "dest"),
                 ("orders", 12, "mode"), ("orders", 13, "dest")]:
        assert want in got, (want, rep["errors"])
    assert rep["error_count"] == len(rep["errors"])
    assert all(e["message"] and "Traceback" not in e["message"] for e in rep["errors"])


def test_missing_sheets_columns_and_junk_files():
    x = texas()
    del x["orders"]
    x["tractors"] = [["unit"], ["101"]]
    _, rep = workbook.read_workbook(make_xlsx(x), "x.xlsx")
    msgs = " ".join(e["message"] for e in rep["errors"])
    assert "no sheet named orders" in msgs and "Missing: home" in msgs
    for junk in (b"", b"not a workbook", b"PK\x03\x04 broken zip"):
        ds, rep = workbook.read_workbook(junk, "x.xlsx")
        assert ds is None and rep["error_count"] == 1 and rep["errors"][0]["sheet"] == "file"
    # LTL with nothing to move it is flagged before loading, not discovered later
    y = texas()
    y["tractors"].append(["201", "DAL"])
    y["orders"].append(["LTL", "ACME", "A", "D", datetime(2027, 3, 1, 9), 800, None, None])
    ds, rep = workbook.read_workbook(make_xlsx(y), "y.xlsx")
    assert rep["ok"] and any("no city tractor" in w["message"] for w in rep["warnings"]) and any("linehaul" in w["message"] for w in rep["warnings"])


def test_upload_replaces_the_carrier_and_the_sample_comes_back(client):
    assert client.get("/api/data").json()["source"] == "sample"
    # a broken file changes nothing
    r = client.post("/api/data/upload?filename=bad.xlsx", content=b"nope").json()
    assert r["loaded"] is False and r["errors"]
    assert client.get("/api/meta").json()["company"] == "Harborline Freight"
    # the check endpoint reports without loading
    r = client.post("/api/data/check?filename=lone-star.xlsx", content=make_xlsx(texas())).json()
    assert r["ok"] and r["summary"]["orders"] == 4
    assert client.get("/api/meta").json()["company"] == "Harborline Freight"
    # load it
    r = client.post("/api/data/upload?filename=lone-star.xlsx", content=make_xlsx(texas())).json()
    assert r["loaded"] and r["state"]["source"] == "upload" and r["state"]["loaded"]["tractors"] == 3
    meta = client.get("/api/meta").json()
    assert meta["company"] == "lone star" and meta["source"] == "upload" and len(meta["terminals"]) == 2
    assert meta["bounds"][0][0] < -97 and meta["bounds"][1][1] > 35
    orders = client.get("/api/orders?limit=50").json()["orders"]
    assert len(orders) == 4
    po1 = next(o for o in orders if "PO-1" in o["notes"])
    assert po1["revenue"] == 1234.5 and po1["miles"] > 200
    # it runs: two days on, freight has moved and nothing crashed
    for _ in range(8):
        assert client.post("/api/sim/step", json={"minutes": 360}).status_code == 200
    ov = client.get("/api/analytics/overview").json()
    assert ov["trucks_total"] == 3 and ov["loaded_mi"] > 300
    assert client.get("/api/sim").json()["error"] == ""
    for path in ("/api/fleet", "/api/dispatch/board", "/api/planning/ltl", "/api/analytics/finance", "/api/analytics/service", "/api/planning/problem"):
        assert client.get(path).status_code == 200, path
    assert client.post("/api/signals/scenario", json={"name": "rush_order"}).status_code == 200
    # restart keeps the uploaded carrier and clears the run
    sim = client.post("/api/sim/reset", json={}).json()
    assert sim["now"] == "2027-03-01T04:00:00"
    assert client.get("/api/meta").json()["company"] == "lone star"
    assert client.get("/api/analytics/overview").json()["loaded_mi"] == 0
    # the sample is one call away, and the upload stays saved
    st = client.post("/api/data/activate", json={"source": "sample"}).json()
    assert st["source"] == "sample" and st["company"] == "Harborline Freight" and st["upload"]["company"] == "lone star" and st["loaded"]["tractors"] == 62
    assert client.post("/api/sim/step", json={"minutes": 120}).status_code == 200
    assert client.post("/api/data/activate", json={"source": "upload"}).json()["company"] == "lone star"
    # forgetting the upload falls back to the sample
    st = client.delete("/api/data/upload").json()
    assert st["source"] == "sample" and st["upload"] is None
    assert client.post("/api/data/activate", json={"source": "upload"}).status_code == 404
    assert client.delete("/api/data/upload").status_code == 404


def test_downloads_and_limits(client):
    r = client.get("/api/data/template.xlsx")
    assert r.status_code == 200 and r.content[:2] == b"PK" and "attachment" in r.headers["content-disposition"]
    assert workbook.read_workbook(r.content)[1]["ok"]
    r = client.get("/api/data/sample.xlsx")
    assert r.status_code == 200 and workbook.read_workbook(r.content)[1]["summary"]["tractors"] == 62
    fmt = client.get("/api/data/format").json()
    assert [s["sheet"] for s in fmt][-1] == "orders" and any(c["name"] == "pickup_open" and c["required"] for c in fmt[-1]["columns"])
    assert client.post("/api/data/check", content=b"0" * (workbook.MAX_BYTES + 1)).status_code == 413
    assert client.post("/api/data/activate", json={"source": "other"}).status_code == 400


def test_template_carrier_runs_ltl_and_truckload(client):
    r = client.post("/api/data/upload?filename=template.xlsx", content=workbook.template_bytes()).json()
    assert r["loaded"], r["errors"]
    for _ in range(12):  # three days
        assert client.post("/api/sim/step", json={"minutes": 360}).status_code == 200
    assert client.get("/api/sim").json()["error"] == ""
    orders = client.get("/api/orders?limit=500").json()["orders"]
    done = [o for o in orders if o["status"] in ("delivered", "invoiced")]
    assert sum(o["mode"] == "LTL" for o in done) >= 10 and sum(o["mode"] == "FTL" for o in done) >= 5


# ----------------------------------------------------------------------------- business rules
def with_rules(rows: list[list]) -> bytes:
    x = texas()
    x["rules"] = [["rule", "value"], *rows]
    return make_xlsx(x)


def test_rules_sheet_is_checked():
    ds, rep = workbook.read_workbook(with_rules([
        ["ftl_regional_per_mile", 5.0], ["Fuel Price", "4.50"], ["autopilot", "no"], ["planning_goal", "emissions"], ["speed_policy", "eco"],
        ["max_loads_per_truck_plan", 2]]), "r.xlsx")
    assert rep["ok"], rep["errors"]
    assert ds["company"]["rates"]["ftl"]["regional_per_mile"] == 5.0 and ds["company"]["rates"]["diesel_price"] == 4.5
    assert ds["company"]["costs"] == {"fuel_price": 4.5}
    assert ds["settings"] == {"autopilot": False, "speed_policy": "eco", "ftl_max_chain": 2, "objective": {"mode": "single", "primary": "emissions"}}
    assert {r["rule"] for r in rep["summary"]["rules"]} == {"ftl_regional_per_mile", "fuel_price", "autopilot", "planning_goal", "speed_policy", "max_loads_per_truck_plan"}
    # mistakes are named, with a hint for a near miss
    _, rep = workbook.read_workbook(with_rules([["fuel_prise", 4], ["mpg_loaded", "lots"], ["highway_mph", 120], ["speed_policy", "warp"], ["autopilot", "yes"],
                                                ["autopilot", "no"], ["driver_hours_limit", 14]]), "r.xlsx")
    got = {(e["row"], e["column"]) for e in rep["errors"] if e["sheet"] == "rules"}
    assert got == {(2, "rule"), (3, "value"), (4, "value"), (5, "value"), (7, "rule"), (8, "rule")}, rep["errors"]
    assert any("Did you mean fuel_price" in e["message"] for e in rep["errors"])
    # the template lists every rule at its standard value, so it changes nothing
    ds, rep = workbook.read_workbook(workbook.template_bytes(), "t.xlsx")
    assert len(ds["rules"]) > 40 and rep["summary"]["rules"] == [] and ds["company"]["costs"]["fuel_price"] == 3.85


def test_uploaded_rules_change_how_the_tms_behaves(client):
    def load(rows):
        r = client.post("/api/data/upload?filename=lone-star.xlsx", content=with_rules(rows)).json()
        assert r["loaded"], r["errors"]
        orders = {o["origin"]["city"] + ">" + o["dest"]["city"]: o for o in client.get("/api/orders?limit=50").json()["orders"]}
        return client.get("/api/meta").json(), orders

    meta0, base = load([])
    meta, o = load([
        ["ftl_regional_per_mile", 6.80], ["ftl_cross_per_mile", 4.70], ["ftl_headhaul_per_mile", 5.70], ["fuel_price", 5.00], ["mpg_loaded", 5.0],
        ["highway_mph", 50], ["speed_policy", "eco"], ["autopilot", "no"], ["use_partner_carriers", "no"], ["planning_goal", "profit"],
        ["carbon_price_per_tonne", 150], ["ltl_goal", "service"], ["ftl_delivery_slack_pct", 150], ["detention_per_hour", 99], ["late_penalty_per_hour", 200],
    ])
    # prices: every lane rate doubled and dearer diesel, so every rate-card order costs the customer more; a price given in the file is kept
    for lane, was in base.items():
        if "PO-1" in was["notes"]:
            assert o[lane]["revenue"] == was["revenue"] == 1234.5
        else:
            assert o[lane]["revenue"] > was["revenue"] * 1.5, lane
    # costs
    c = meta["costs"]
    assert c["fuel_price"] == 5.0 and c["late_per_hour"] == 200 and c["speed_policy"] == "eco"
    assert c["mph"] == 47.0 and abs(c["mpg_full"] - 5.0 * 1.07) < 0.01  # 50 mph, less 3 for the eco policy
    assert meta["rates"]["detention"]["per_hour"] == 99 and meta["rates"]["diesel_price"] == 5.0
    assert meta0["costs"]["fuel_price"] == 3.85 and meta0["costs"]["mph"] == 55.0
    # planning
    s = meta["sim"]["settings"]
    assert s["autopilot"] is False and s["broker_overflow"] is False and s["ltl_goal"] == "service"
    assert s["objective"]["mode"] == "weighted" and s["objective"]["carbon_price"] == 150
    # promises: more slack means a later delivery deadline on the long run
    assert all(o[k]["delivery_close"] >= base[k]["delivery_close"] for k in base)
    ds, _ = workbook.read_workbook(with_rules([["ftl_delivery_slack_pct", 150], ["ltl_next_day_miles", 100]]), "r.xlsx")
    assert all(x["transit_slack"] == 2.5 for x in ds["orders"]) and ds["company"]["ltl_next_day_miles"] == 100
    from types import SimpleNamespace

    from app.importer import delivery_window
    dock, pu = SimpleNamespace(open_hour=7, close_hour=17), datetime(2027, 3, 1, 8)
    assert delivery_window("FTL", pu, pu, 900, dock, "standard", 2.5)[1] > delivery_window("FTL", pu, pu, 900, dock, "standard", 1.3)[1]
    assert delivery_window("LTL", pu, pu, 200, dock, "standard", 1.0, 100)[1] > delivery_window("LTL", pu, pu, 200, dock, "standard", 1.0, 260)[1]
    # with autopilot off nothing is planned by itself; with it on (the standard) trucks roll
    for _ in range(4):
        assert client.post("/api/sim/step", json={"minutes": 360}).status_code == 200
    assert client.get("/api/analytics/overview").json()["loaded_mi"] == 0
    # a restart keeps the uploaded rules
    client.post("/api/sim/reset", json={})
    assert client.get("/api/meta").json()["costs"]["fuel_price"] == 5.0
    # and the sample carrier is untouched by them
    client.post("/api/data/activate", json={"source": "sample"})
    m = client.get("/api/meta").json()
    assert m["costs"]["fuel_price"] == 3.85 and m["sim"]["settings"]["autopilot"] is True and "home_states" not in m["rates"]
    assert len(client.get("/api/data/rules").json()) > 40
