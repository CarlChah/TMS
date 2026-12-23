"""What a dispatcher does through the API, end to end."""
import pytest


def step(client, minutes):
    r = client.post("/api/sim/step", json={"minutes": minutes})
    assert r.status_code == 200, r.text
    return r.json()


def places(client):
    locs = client.get("/api/locations").json()
    return [l for l in locs if l["kind"] == "shipper"], [l for l in locs if l["kind"] == "receiver"]


def test_quote_book_and_cancel_an_order(client):
    ship, recv = places(client)
    body = {"mode": "FTL", "origin_id": ship[0]["id"], "dest_id": recv[0]["id"], "weight": 30000, "pallets": 20}
    q = client.post("/api/orders/quote", json=body).json()
    assert q["total"] > 0 and q["miles"] > 0
    o = client.post("/api/orders", json=body)
    assert o.status_code == 200, o.text
    o = o.json()
    assert o["status"] == "booked" and o["revenue"] == q["total"] and o["delivery_close"] > o["pickup_close"]
    c = client.post(f"/api/orders/{o['id']}/cancel", json={"reason": "test"}).json()
    assert c["status"] == "cancelled"
    assert client.post(f"/api/orders/{o['id']}/cancel", json={}).status_code == 400


@pytest.mark.parametrize("patch,needle", [
    ({"weight": 90000}, "45,000"), ({"weight": -1}, "45,000"), ({"pallets": 40}, "26"), ({"dest_id": None}, "origin"), ({"mode": "AIR"}, "FTL or LTL"),
    ({"pickup_open": "yesterday"}, "ISO"), ({"pickup_open": "2020-01-01T08:00"}, "past"), ({"mode": "LTL", "weight": 30000}, "too big"),
])
def test_bad_orders_are_refused_with_a_reason(client, patch, needle):
    ship, recv = places(client)
    body = {"mode": "FTL", "origin_id": ship[0]["id"], "dest_id": recv[0]["id"], "weight": 30000, "pallets": 20, **patch}
    r = client.post("/api/orders", json=body)
    assert r.status_code == 400 and needle in r.json()["detail"], r.text


def test_same_origin_and_destination_is_refused(client):
    ship, _ = places(client)
    r = client.post("/api/orders/quote", json={"mode": "FTL", "origin_id": ship[0]["id"], "dest_id": ship[0]["id"], "weight": 1000})
    assert r.status_code == 400


def test_manual_assignment_locks_the_trip_and_can_be_undone(client):
    client.patch("/api/sim/settings", json={"autopilot": False})
    board = client.get("/api/dispatch/board?role=otr").json()
    assert board["unassigned"], "the sample should start with unassigned truckloads"
    done = None
    for o in board["unassigned"][:12]:
        for row in board["rows"]:
            if row["blocks"] or row["status"] != "available":
                continue
            r = client.post(f"/api/orders/{o['id']}/assign", json={"tractor_id": row["tractor_id"]})
            if r.status_code == 200:
                done = (o, row, r.json())
                break
            assert r.status_code == 400 and r.json()["detail"]
        if done:
            break
    assert done, "no feasible manual assignment found"
    o, row, trip = done
    assert trip["locked"] and trip["status"] == "planned" and trip["tractor_id"] == row["tractor_id"]
    assert client.get(f"/api/orders/{o['id']}").json()["status"] == "planned"
    # the optimizer plans around a locked trip
    p = client.post("/api/planning/ftl/run", json={}).json()
    assert all(m["order_id"] != o["id"] for m in p["solution"]["load_meta"].values())
    assert client.post(f"/api/plans/{p['id']}/commit").status_code == 200
    assert client.get(f"/api/trips/{trip['id']}").json()["status"] == "planned"
    back = client.post(f"/api/orders/{o['id']}/unassign").json()
    assert back["status"] == "booked"
    assert client.post("/api/orders/999999/assign", json={"tractor_id": 1}).status_code == 404


def test_every_goal_and_mode_solves_and_scenarios_are_kept(client):
    step(client, 300)
    specs = [{"primary": g} for g in ("profit", "emissions", "service", "empty_miles", "home_time")]
    specs += [{"mode": "weighted", "carbon_price": 200, "late_cost": 100}, {"mode": "constrained", "primary": "profit", "limits": {"min_on_time_pct": 99, "max_empty_pct": 30}},
              {"primary": "service", "risk": "cvar"}, {"primary": "profit", "risk": "worst"}]
    for spec in specs:
        r = client.post("/api/planning/ftl/run", json={"objective": spec, "overrides": {"max_chain": 3}})
        assert r.status_code == 200, r.text
        p = r.json()
        assert p["solve_status"] in ("optimal", "feasible"), (spec, p.get("message"))
        assert p["kpis"]["loads_served"] <= p["kpis"]["loads_total"]
    one = client.post("/api/planning/ftl/run", json={"overrides": {"max_chain": 1}}).json()
    many = client.post("/api/planning/ftl/run", json={"overrides": {"max_chain": 4}}).json()
    assert many["kpis"]["profit"] >= one["kpis"]["profit"] - 1.0
    assert many["kpis"]["profit"] > many["baseline"]["profit"]
    assert len(client.get("/api/plans").json()) >= len(specs) + 2
    assert client.post("/api/planning/ftl/run", json={"objective": {"primary": "vibes"}}).status_code == 400
    assert client.delete(f"/api/plans/{one['id']}").status_code == 200


def test_settings_are_validated(client):
    assert client.patch("/api/sim/settings", json={"nonsense": 1}).status_code == 400
    assert client.patch("/api/sim/settings", json={"objective": {"primary": "nope"}}).status_code == 400
    s = client.patch("/api/sim/settings", json={"objective": {"primary": "emissions"}, "autopilot": False}).json()
    assert s["settings"]["objective"]["primary"] == "emissions" and s["settings"]["autopilot"] is False
    assert client.post("/api/sim/control", json={"speed": 99999}).status_code == 400
    assert client.post("/api/sim/step", json={"minutes": 0}).status_code == 400


def test_a_breakdown_raises_an_alert_with_options_that_work(client):
    client.patch("/api/sim/settings", json={"autopilot_cost_limit": 0, "random_signals": False})
    step(client, 600)
    r = client.post("/api/signals/scenario", json={"name": "breakdown"})
    assert r.status_code == 200, r.text
    step(client, 30)
    alerts = client.get("/api/alerts?status=open").json()
    assert alerts, "a breakdown on a moving truck should raise an alert"
    a = alerts[0]
    assert a["options"] and all("label" in o for o in a["options"])
    done = client.post(f"/api/alerts/{a['id']}/apply", json={"option": 0})
    assert done.status_code == 200, done.text
    assert done.json()["status"] != "open"
    assert client.post(f"/api/alerts/{a['id']}/apply", json={"option": 0}).status_code == 400
    step(client, 600)


def test_signals_slow_trucks_and_can_be_ended(client):
    client.patch("/api/sim/settings", json={"random_signals": False})
    step(client, 480)
    for name in ("noreaster", "accident", "closure"):
        r = client.post("/api/signals/scenario", json={"name": name})
        assert r.status_code in (200, 400), r.text
    sigs = client.get("/api/signals").json()
    assert any(s["kind"] == "weather" for s in sigs)
    step(client, 120)
    for s in sigs:
        assert client.delete(f"/api/signals/{s['id']}").status_code == 200
    assert client.get("/api/signals").json() == []
    assert client.post("/api/signals/scenario", json={"name": "asteroid"}).status_code == 400


def test_reset_replays_the_same_demo(client):
    a = client.get("/api/orders?limit=20").json()
    step(client, 240)
    client.post("/api/sim/reset", json={})
    b = client.get("/api/orders?limit=20").json()
    assert [o["number"] for o in a["orders"]] == [o["number"] for o in b["orders"]] and a["total"] == b["total"]
    assert client.get("/api/sim").json()["now"] == "2027-01-11T04:00:00"


def test_two_days_of_operations_keep_the_books_straight(client):
    for _ in range(8):
        step(client, 360)
    ov = client.get("/api/analytics/overview").json()
    assert ov["delivered"] > 20 and ov["on_time_pct"] > 80
    fleet = client.get("/api/fleet").json()
    for d in fleet["drivers"]:
        assert d["drive_left_h"] >= 0 and d["cycle_left_h"] >= 0
    # no truck is on two running trips, no order on two open trips
    trips = client.get("/api/trips?status=in_progress&limit=1000").json()
    assert len({t["tractor_id"] for t in trips}) == len(trips)
    assert len({t["driver_id"] for t in trips}) == len(trips)
    inv = client.get("/api/invoices?limit=1000").json()
    assert inv and all(abs(sum(l["amount"] for l in i["lines"]) - i["total"]) < 0.02 for i in inv)
    paid = client.post(f"/api/invoices/{inv[0]['id']}/pay").json()
    assert paid["status"] == "paid"
    fin = client.get("/api/analytics/finance").json()
    assert fin["revenue"] > 0 and fin["cost"]["total"] > 0 and fin["backhaul"]["empty_pct"] < 50
    for path in ("/api/orders/424242", "/api/trips/424242", "/api/plans/424242"):
        assert client.get(path).status_code == 404


def test_a_truckload_can_be_handed_to_a_partner_carrier(client):
    ship, recv = places(client)
    body = {"mode": "FTL", "origin_id": ship[0]["id"], "dest_id": recv[0]["id"], "weight": 30000, "pallets": 20}
    o = client.post("/api/orders", json=body).json()
    q = client.get(f"/api/orders/{o['id']}/broker-quote").json()
    assert q["carrier"] and 0.8 * o["revenue"] < q["buy"] < 1.1 * o["revenue"] and q["deliver"] > q["pickup"]
    assert client.get(f"/api/orders/{o['id']}/broker-quote").json() == q  # the quote does not change between looks
    b = client.post(f"/api/orders/{o['id']}/broker").json()
    assert b["status"] == "brokered" and b["carrier"] == q["carrier"] and b["rate"]["broker"]["buy"] == q["buy"]
    assert client.post(f"/api/orders/{o['id']}/broker").status_code == 400  # already handed over
    for _ in range(40):  # the partner hauls it; no truck of ours is involved
        got = client.get(f"/api/orders/{o['id']}").json()
        if got["status"] in ("delivered", "invoiced"):
            break
        step(client, 360)
    assert got["status"] in ("delivered", "invoiced") and got["cost"] == q["buy"] and got["delivered_at"]
    trips = client.get("/api/trips?limit=1000").json()
    assert not any(o["id"] in (s.get("order_ids") or []) for t in trips for s in t.get("stops", []))
    fin = client.get("/api/analytics/finance").json()
    assert fin["brokered"]["loads"] >= 1 and fin["cost"]["purchased"] >= q["buy"]


def test_ltl_freight_cannot_be_brokered(client):
    ship, recv = places(client)
    o = client.post("/api/orders", json={"mode": "LTL", "origin_id": ship[0]["id"], "dest_id": recv[0]["id"], "weight": 1800, "pallets": 2})
    assert o.status_code == 200, o.text
    assert client.post(f"/api/orders/{o.json()['id']}/broker").status_code == 400


def test_a_dispatcher_can_run_the_day_by_hand_with_autopilot_off(client):
    assert client.patch("/api/sim/settings", json={"autopilot": False}).status_code == 200
    step(client, 180)  # 07:00 on the first morning
    routes = client.post("/api/planning/ltl/pnd/run", json={})
    assert routes.status_code == 200 and routes.json(), routes.text
    plan = client.post("/api/planning/ftl/run", json={"objective": {"mode": "single", "goal": "profit"}}).json()
    done = client.post(f"/api/plans/{plan['id']}/commit").json()
    assert done.get("released", 0) > 0  # committing by hand sends the trips to the drivers
    step(client, 600)
    trips = client.get("/api/trips?limit=1000").json()
    assert any(t["status"] in ("in_progress", "completed") and t["kind"] == "ftl" for t in trips)
    assert any(t["status"] == "completed" and t["kind"] == "pnd" for t in trips)
    line = client.post("/api/planning/ltl/linehaul/run", json={"commit": True})
    assert line.status_code in (200, 400), line.text


def test_speed_policy_trades_fuel_for_time(client):
    step(client, 240)
    run = lambda policy: client.post("/api/planning/ftl/run", json={"objective": {"mode": "single", "primary": "profit"}, "overrides": {"speed_policy": policy}}).json()
    eco, fast = run("eco"), run("fast")
    per_mile = lambda p: p["kpis"]["co2_kg"] / max(1.0, p["kpis"]["loaded_mi"] + p["kpis"]["empty_mi"])
    assert per_mile(eco) < per_mile(fast) * 0.92  # slower trucks burn less per mile
    assert eco["settings"]["speed_policy"] == "eco" and fast["settings"]["speed_policy"] == "fast"
    assert client.post("/api/planning/ftl/run", json={"overrides": {"speed_policy": "warp"}}).status_code == 400
    assert client.patch("/api/sim/settings", json={"speed_policy": "warp"}).status_code == 400
    assert client.patch("/api/sim/settings", json={"speed_policy": "eco"}).json()["settings"]["speed_policy"] == "eco"
    step(client, 600)  # the live engine keeps running under the new policy


@pytest.mark.parametrize("method,url,body", [
    ("post", "/api/sim/step", {"minutes": "x"}),
    ("post", "/api/orders/1/assign", {"tractor_id": "zz"}),
    ("post", "/api/planning/ftl/frontier", {"overrides": {"max_chain": "x"}}),
])
def test_wrongly_typed_values_get_a_400_not_a_crash(client, method, url, body):
    r = getattr(client, method)(url, json=body)
    assert r.status_code == 400 and "detail" in r.json(), r.text
