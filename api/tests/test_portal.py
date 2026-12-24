"""The customer portal: a shipper sees its own freight and nobody else's, asks for a price and books it."""
import pytest


def step(client, minutes):
    r = client.post("/api/sim/step", json={"minutes": minutes})
    assert r.status_code == 200, r.text


def link(client, customer_id):
    r = client.post("/api/portal-admin/links", json={"customer_id": customer_id})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["key"]}


def two_customers(client):
    """Two customers that both have freight, with a sign-in each."""
    cs = [c for c in client.get("/api/portal-admin/customers").json() if c["active"] >= 2]
    a, b = cs[0], cs[1]
    return (a, link(client, a["id"])), (b, link(client, b["id"]))


def test_no_key_no_portal(anon):
    client = anon  # a browser that never signed in
    for path in ("/api/portal/me", "/api/portal/shipments", "/api/portal/shipments/1", "/api/portal/quotes", "/api/portal/invoices", "/api/portal/summary", "/api/portal/locations"):
        assert client.get(path).status_code == 401, path
        assert client.get(path, headers={"Authorization": "Bearer hl_made_up"}).status_code == 401, path
        assert client.get(path + "?customer_id=1").status_code == 401, path
    assert client.post("/api/portal/quotes", json={}).status_code == 401
    assert client.get("/api/public/track/made-up").status_code == 404


def test_a_customer_sees_only_its_own_freight(client):
    (a, ha), (b, hb) = two_customers(client)
    step(client, 60 * 30)
    assert client.get("/api/portal/me", headers=ha).json()["customer"]["name"] == a["name"]
    mine = client.get("/api/portal/shipments?show=all&limit=300", headers=ha).json()["shipments"]
    theirs = client.get("/api/portal/shipments?show=all&limit=300", headers=hb).json()["shipments"]
    assert mine and theirs and not {s["id"] for s in mine} & {s["id"] for s in theirs}
    staff = {o["id"]: o for o in client.get("/api/orders?limit=1000").json()["orders"]}
    assert all(staff[s["id"]]["customer_id"] == a["id"] for s in mine if s["id"] in staff)
    # the other customer's shipment answers exactly like one that does not exist, on every route that takes an id
    other = theirs[0]["id"]
    assert client.get(f"/api/portal/shipments/{other}", headers=ha).status_code == 404
    assert client.post(f"/api/portal/shipments/{other}/cancel", headers=ha).status_code == 404
    assert client.post(f"/api/portal/shipments/{other}/share", headers=ha).status_code == 404
    # naming another customer in the address changes nothing for a customer's key
    again = client.get(f"/api/portal/shipments?show=all&limit=300&customer_id={b['id']}", headers=ha).json()["shipments"]
    assert {s["id"] for s in again} == {s["id"] for s in mine}
    assert client.get(f"/api/portal/shipments/{other}?customer_id={b['id']}", headers=ha).status_code == 404
    inv_a = client.get("/api/portal/invoices", headers=ha).json()
    assert all(i["order_id"] in {s["id"] for s in mine} for i in inv_a)


def test_what_a_customer_is_shown_leaves_out_the_carriers_numbers(client):
    (a, ha), _ = two_customers(client)
    step(client, 60 * 40)
    ships = client.get("/api/portal/shipments?show=all&limit=300", headers=ha).json()["shipments"]
    for s in ships[:25]:
        d = client.get(f"/api/portal/shipments/{s['id']}", headers=ha)
        assert d.status_code == 200, d.text
        d = d.json()
        assert not {"cost", "margin", "notes", "rate", "late_cause", "customer_id", "priority"} & set(d)
        assert "broker" not in str(d) and "buy" not in d
        assert d["milestones"][0]["key"] == "booked" and sum(m["state"] == "now" for m in d["milestones"]) <= 1
        if d["live"] and d["live"]["truck"]:
            assert -130 < d["live"]["truck"]["lon"] < -60 and len(d["live"]["route"]) >= 2
    assert any(s["phase"] == "delivered" for s in ships)
    s = client.get("/api/portal/summary", headers=ha).json()
    assert s["active"] + s["delivered"] <= len(ships) and s["delivered"] > 0 and 0 <= s["on_time_pct"] <= 100


def test_quote_book_track_and_cancel(client):
    (a, ha), (b, hb) = two_customers(client)
    locs = client.get("/api/portal/locations", headers=ha).json()
    own = [l for l in locs["locations"] if l["own"]]
    dest = next(l for l in locs["locations"] if l["id"] != own[0]["id"])
    body = {"origin_id": own[0]["id"], "dest_id": dest["id"], "weight": 1800, "pallets": 3, "freight_class": 70}
    q = client.post("/api/portal/quotes", json=body, headers=ha)
    assert q.status_code == 200, q.text
    q = q.json()
    assert q["status"] == "open" and q["options"] and all(o["total"] > 0 and o["delivery_close"] > q["inputs"]["pickup_open"] for o in q["options"])
    assert {o["mode"] for o in q["options"]} >= {"FTL"}
    cheapest = q["options"][0]
    # another customer can neither see nor book this quote
    assert all(x["id"] != q["id"] for x in client.get("/api/portal/quotes", headers=hb).json())
    assert client.post(f"/api/portal/quotes/{q['id']}/book", json={"option": cheapest["key"]}, headers=hb).status_code == 404
    assert client.post(f"/api/portal/quotes/{q['id']}/book", json={"option": "AIR-fast"}, headers=ha).status_code == 400
    r = client.post(f"/api/portal/quotes/{q['id']}/book", json={"option": cheapest["key"], "reference": "PO-4471"}, headers=ha)
    assert r.status_code == 200, r.text
    s = r.json()["shipment"]
    assert s["price"] == cheapest["total"] and s["reference"] == "PO-4471" and s["phase"] == "booked"
    assert client.post(f"/api/portal/quotes/{q['id']}/book", json={"option": cheapest["key"]}, headers=ha).status_code == 400  # once only
    staff = client.get(f"/api/orders/{s['id']}").json()
    assert staff["customer_id"] == a["id"] and staff["revenue"] == cheapest["total"] and staff["history"][0]["actor"] == "customer"
    assert client.get("/api/portal/shipments?q=PO-4471", headers=ha).json()["shipments"][0]["id"] == s["id"]
    # a share link shows this shipment to anyone, without prices
    code = client.post(f"/api/portal/shipments/{s['id']}/share", headers=ha).json()["code"]
    t = client.get(f"/api/public/track/{code}")
    assert t.status_code == 200, t.text
    t = t.json()
    assert t["number"] == s["number"] and "price" not in t and "lines" not in t and "invoice" not in t and "reference" not in t
    assert client.get(f"/api/public/track/{code}x").status_code == 404
    # the share code is not a portal key
    assert client.get("/api/portal/me", headers={"Authorization": "Bearer " + code}).status_code == 401
    c = client.post(f"/api/portal/shipments/{s['id']}/cancel", headers=ha)
    assert c.status_code == 200 and c.json()["phase"] == "cancelled"
    assert client.post(f"/api/portal/shipments/{s['id']}/cancel", headers=ha).status_code == 400


def test_a_booked_portal_order_gets_planned_and_delivered(client):
    (a, ha), _ = two_customers(client)
    locs = client.get("/api/portal/locations", headers=ha).json()["locations"]
    own = [l for l in locs if l["own"]][0]
    dest = next(l for l in locs if l["id"] != own["id"])
    q = client.post("/api/portal/quotes", json={"origin_id": own["id"], "dest_id": dest["id"], "weight": 30000, "pallets": 20}, headers=ha).json()
    opt = next(o for o in q["options"] if o["key"] == "FTL-standard")
    s = client.post(f"/api/portal/quotes/{q['id']}/book", json={"option": opt["key"]}, headers=ha).json()["shipment"]
    seen = set()
    for _ in range(40):
        step(client, 180)
        d = client.get(f"/api/portal/shipments/{s['id']}", headers=ha).json()
        seen.add(d["phase"])
        if d["phase"] in ("delivered", "declined"):
            break
    assert d["phase"] == "delivered", seen
    assert d["pod"] and d["pod"].get("signed_by") or d["carrier"]
    assert all(m["state"] == "done" for m in d["milestones"])


@pytest.mark.parametrize("patch,needle", [
    ({"weight": 90000}, "45,000"), ({"dest_id": None}, "Choose the delivery address"), ({"origin_id": None}, "Choose the pickup address"), ({"weight": None}, "total weight"), ({"pallets": 0}, "pallets"),
    ({"dest_id": None, "dest_new": {"zip": "1234"}}, "five digits"), ({"dest_id": None, "dest_new": {"zip": "99501"}}, "lower 48"), ({"dest_id": None, "dest_new": {"zip": "00000"}}, "not a ZIP"), ({"pickup_open": "soon"}, "date and time"), ({"pickup_open": "2020-01-01T08:00"}, "hour from now"),
    ({"pickup_open": "2028-01-01T08:00"}, "30 days"),
])
def test_bad_quote_requests_are_refused_with_a_reason(client, patch, needle):
    (a, ha), _ = two_customers(client)
    locs = client.get("/api/portal/locations", headers=ha).json()["locations"]
    body = {"origin_id": locs[0]["id"], "dest_id": locs[1]["id"], "weight": 2000, "pallets": 2, **patch}
    r = client.post("/api/portal/quotes", json=body, headers=ha)
    assert r.status_code == 400 and needle in r.json()["detail"], r.text


def test_quotes_only_between_a_customers_own_addresses(client):
    (a, ha), (b, hb) = two_customers(client)
    mine = {l["id"] for l in client.get("/api/portal/locations", headers=ha).json()["locations"]}
    theirs = [l for l in client.get("/api/portal/locations", headers=hb).json()["locations"] if l["id"] not in mine]
    r = client.post("/api/portal/quotes", json={"origin_id": theirs[0]["id"], "dest_id": sorted(mine)[0], "weight": 2000, "pallets": 2}, headers=ha)
    assert r.status_code == 400 and "not on your list" in r.json()["detail"]
    cities = client.get("/api/portal/locations", headers=ha).json()["cities"]
    new = client.post("/api/portal/locations", json={"name": "Test Receiving Dock", "city": cities[0]}, headers=ha)
    assert new.status_code == 200 and new.json()["own"], new.text
    again = client.post("/api/portal/locations", json={"name": "Test Receiving Dock", "city": cities[0]}, headers=ha)
    assert again.status_code == 200 and again.json()["id"] == new.json()["id"]  # the same place twice is one place
    assert client.post("/api/portal/locations", json={"name": "X", "city": "Nowhere, ZZ"}, headers=ha).status_code == 400
    assert new.json()["id"] not in {l["id"] for l in client.get("/api/portal/locations", headers=hb).json()["locations"]}


def test_a_revoked_link_stops_working(client):
    (a, _), _ = two_customers(client)
    made = client.post("/api/portal-admin/links", json={"customer_id": a["id"], "label": "for the test"}).json()
    h = {"Authorization": "Bearer " + made["key"]}
    assert client.get("/api/portal/me", headers=h).status_code == 200
    assert made["key"] not in str(client.get("/api/portal-admin/links").json())
    assert client.delete(f"/api/portal-admin/links/{made['id']}").status_code == 200
    assert client.get("/api/portal/me", headers=h).status_code == 401
    o = client.get("/api/orders?limit=1").json()["orders"][0]
    code = client.post("/api/portal-admin/track-links", json={"order_id": o["id"]}).json()["code"]
    assert client.get(f"/api/public/track/{code}").json()["number"] == o["number"]
    lid = next(l["id"] for l in client.get("/api/portal-admin/links").json() if l["kind"] == "shipment" and l["order"] == o["number"])
    client.delete(f"/api/portal-admin/links/{lid}")
    assert client.get(f"/api/public/track/{code}").status_code == 404


def test_a_price_to_any_us_zip_code(client):
    (a, ha), (b, hb) = two_customers(client)
    own = [l for l in client.get("/api/portal/locations", headers=ha).json()["locations"] if l["own"]][0]
    z = client.get("/api/portal/zip/60607", headers=ha).json()
    assert z["city"] == "Chicago" and z["state"] == "IL" and z["ltl"] is False
    body = {"origin_id": own["id"], "dest_new": {"zip": "60607", "name": "West Loop Store", "street": "1200 W Madison St"}, "weight": 1500, "pallets": 2}
    q = client.post("/api/portal/quotes", json=body, headers=ha)
    assert q.status_code == 200, q.text
    q = q.json()
    assert q["dest"]["city"] == "Chicago" and q["dest"]["zip"] == "60607" and q["dest"]["street"] == "1200 W Madison St"
    assert q["inputs"]["miles"] > 700 and [o["mode"] for o in q["options"]] == ["FTL"] and "LTL" in q["inputs"]["not_offered"]
    # asking again does not pile up copies of the same place, and the other customer does not get it
    q2 = client.post("/api/portal/quotes", json=body, headers=ha).json()
    assert q2["inputs"]["dest_id"] == q["inputs"]["dest_id"]
    assert q["inputs"]["dest_id"] not in {l["id"] for l in client.get("/api/portal/locations", headers=hb).json()["locations"]}
    s = client.post(f"/api/portal/quotes/{q['id']}/book", json={"option": "FTL-standard"}, headers=ha).json()["shipment"]
    d = client.get(f"/api/portal/shipments/{s['id']}", headers=ha).json()
    assert d["dest"]["zip"] == "60607" and d["phase"] == "booked"
    # a ZIP inside the Northeast terminal network gets shared-truck prices too
    near = client.post("/api/portal/quotes", json={"origin_id": own["id"], "dest_new": {"zip": "06103"}, "weight": 1500, "pallets": 2}, headers=ha).json()
    assert near["dest"]["name"] == "Hartford 06103"
    both_ends = client.post("/api/portal/quotes", json={"origin_new": {"zip": "02134"}, "dest_new": {"zip": "06103"}, "weight": 1500, "pallets": 2}, headers=ha)
    assert both_ends.status_code == 200 and {o["mode"] for o in both_ends.json()["options"]} == {"LTL", "FTL"}, both_ends.text


def test_staff_price_and_book_for_a_client_without_a_customer_key(client):
    """The carrier's own staff work on any customer's behalf by naming the customer; a customer's key cannot do that."""
    (a, ha), (b, hb) = two_customers(client)
    assert client.get("/api/portal/me").status_code == 403  # staff must say which customer
    me = client.get(f"/api/portal/me?customer_id={a['id']}").json()
    assert me["customer"]["name"] == a["name"] and me["staff"] is True
    assert client.get("/api/portal/me", headers=ha).json()["staff"] is False
    own = [l for l in client.get(f"/api/portal/locations?customer_id={a['id']}").json()["locations"] if l["own"]][0]
    q = client.post(f"/api/portal/quotes?customer_id={a['id']}", json={"origin_id": own["id"], "dest_new": {"zip": "43215"}, "weight": 28000, "pallets": 20})
    assert q.status_code == 200, q.text
    q = q.json()
    r = client.post(f"/api/portal/quotes/{q['id']}/book?customer_id={a['id']}", json={"option": q["options"][0]["key"], "reference": "PHONE-1"})
    assert r.status_code == 200, r.text
    s = r.json()["shipment"]
    staff = client.get(f"/api/orders/{s['id']}").json()
    assert staff["customer_id"] == a["id"] and staff["history"][0]["actor"] == "dispatcher" and "booked for" in staff["history"][0]["message"]
    # the customer sees the order staff booked for it; the other customer does not
    assert client.get(f"/api/portal/shipments/{s['id']}", headers=ha).status_code == 200
    assert client.get(f"/api/portal/shipments/{s['id']}", headers=hb).status_code == 404
    assert client.get(f"/api/portal/shipments/{s['id']}?customer_id={a['id']}", headers=hb).status_code == 404
