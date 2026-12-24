"""The driver's phone view: sign-in, seeing only your own work, proof of delivery, reports and messages."""
import base64

PNG = "data:image/png;base64," + base64.b64encode(
    bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")).decode()


def step(client, minutes):
    r = client.post("/api/sim/step", json={"minutes": minutes})
    assert r.status_code == 200, r.text


def sign_in(client, driver_id):
    acc = client.post(f"/api/fleet/drivers/{driver_id}/phone-access").json()
    r = client.post("/api/driver/login", json={"c": acc["company"], "code": acc["code"], "pin": acc["pin"]})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}, acc


def driver_at_a_stop(client, kind="delivery", hands_on=True, limit_h=96):
    """Run the clock until some long-haul driver is standing at a stop of the given kind, with phone confirmation on."""
    drivers = [d for d in client.get("/api/fleet").json()["drivers"] if d["kind"] == "otr"]
    if hands_on:
        for d in drivers:
            assert client.post(f"/api/driver/hands-on?driver_id={d['id']}", json={"on": True}).status_code == 200
    for _ in range(limit_h * 2):
        step(client, 30)
        for t in client.get("/api/trips?status=in_progress&kind=ftl").json():
            for s in t["stops"]:
                if s["kind"] == kind and s["status"] == "arrived" and t["phase"] == "dwell":
                    return t["driver_id"], t, s
    raise AssertionError(f"no driver reached a {kind} in {limit_h} hours")


def test_sign_in_needs_the_right_pin_and_guessing_is_cut_off(client, monkeypatch):
    from app import auth, config
    monkeypatch.setattr(config, "THROTTLE", True)  # the other tests run with guessing limits off
    auth._hits.clear()
    d = client.get("/api/fleet").json()["drivers"][0]
    assert client.post("/api/driver/login", json={"code": d["code"], "pin": "000000"}).status_code == 401  # no PIN issued yet
    head, acc = sign_in(client, d["id"])
    home = client.get("/api/driver/home", headers=head).json()
    assert home["driver"]["code"] == d["code"] and home["hos"]["drive_left_min"] > 0
    wrong = "111111" if acc["pin"] != "111111" else "222222"
    codes = [client.post("/api/driver/login", json={"c": acc["company"], "code": d["code"], "pin": wrong}).status_code for _ in range(8)]
    assert 401 in codes and codes[-1] == 429
    # a new PIN ends the old sign-in
    client.post(f"/api/fleet/drivers/{d['id']}/phone-access")
    assert client.get("/api/driver/home", headers=head).status_code == 401
    assert client.get("/api/driver/home", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_a_driver_sees_only_their_own_work(client):
    step(client, 8 * 60)
    trips = client.get("/api/trips?status=in_progress").json()
    mine, other = trips[0], next(t for t in trips if t["driver_id"] != trips[0]["driver_id"])
    head, _ = sign_in(client, mine["driver_id"])
    home = client.get("/api/driver/home", headers=head).json()
    assert home["current"]["id"] == mine["id"]
    text = str(home)
    assert "revenue" not in text and "margin" not in text and "rate\"" not in text
    # asking for someone else by id changes nothing for a signed-in driver
    assert client.get(f"/api/driver/home?driver_id={other['driver_id']}", headers=head).json()["driver"]["id"] == mine["driver_id"]
    assert client.post(f"/api/driver/trips/{other['id']}/ack", headers=head).status_code == 404
    stop = other["stops"][0]
    assert client.post(f"/api/driver/stops/{stop['id']}/confirm", headers=head, json={"pieces": 1, "received_by": "X", "signature": PNG}).status_code == 404
    assert client.post(f"/api/driver/trips/{mine['id']}/ack", headers=head).status_code == 200
    assert client.get("/api/driver/home", headers=head).json()["current"]["acknowledged"]
    assert client.get("/api/driver/route", headers=head).json()["points"]


def test_proof_of_delivery_from_the_phone_reaches_the_order(client):
    client.patch("/api/sim/settings", json={"random_signals": False})
    did, trip, stop = driver_at_a_stop(client, "delivery", hands_on=False)
    head, _ = sign_in(client, did)
    assert client.post("/api/driver/hands-on", headers=head, json={"on": True}).json()["hands_on"] is True
    # with phone confirmation on, the truck waits on the dock for the driver
    step(client, 150)
    home = client.get("/api/driver/home", headers=head).json()
    cur = next(s for s in home["current"]["stops"] if s["id"] == stop["id"])
    assert cur["status"] == "arrived" and cur["can_confirm"] and home["current"]["awaiting_you"]["stop_id"] == stop["id"]
    url = f"/api/driver/stops/{stop['id']}/confirm"
    assert client.post(url, headers=head, json={"pieces": cur["expected_pieces"], "received_by": "Dana Whitfield"}).status_code == 400  # no signature
    assert client.post(url, headers=head, json={"pieces": "many", "received_by": "Dana", "signature": PNG}).status_code == 400
    assert client.post(url, headers=head, json={"pieces": 1, "received_by": "Dana", "signature": "data:image/png;base64,AAAA"}).status_code == 400
    body = {"pieces": cur["expected_pieces"] - 1, "received_by": "Dana Whitfield", "signature": PNG, "photos": [PNG],
            "exception": {"type": "damage", "note": "One pallet crushed on a corner."}, "uid": "abc-1"}
    r = client.post(url, headers=head, json=body)
    assert r.status_code == 200, r.text
    pod = r.json()["pod"]
    assert [x["kind"] for x in pod["docs"]] == ["signature", "photo"] and pod["exceptions"].startswith("Damage")
    assert client.post(url, headers=head, json=body).json()["repeat"] is True  # a resend from a phone with poor signal
    step(client, 10)
    t = client.get(f"/api/trips/{trip['id']}").json()
    done = next(s for s in t["stops"] if s["id"] == stop["id"])
    assert done["status"] == "done" and done["pod"]["signed_by"] == "Dana Whitfield" and done["pod"]["by"] == "driver"
    order = client.get(f"/api/orders/{stop['order_ids'][0]}").json()
    assert order["status"] == "delivered"
    assert any("Dana Whitfield" in e["message"] for e in client.get(f"/api/events?entity=order&entity_id={order['id']}").json())
    assert any(a["kind"] == "freight_exception" and "crushed" in a["message"] for a in client.get("/api/alerts").json())
    doc = pod["docs"][0]["id"]
    assert client.get(f"/api/driver/documents/{doc}", headers=head).headers["content-type"] == "image/png"
    assert client.get(f"/api/documents/{doc}").status_code == 200
    other = [d for d in client.get("/api/fleet").json()["drivers"] if d["id"] != did][-1]
    head2, _ = sign_in(client, other["id"])
    assert client.get(f"/api/driver/documents/{doc}", headers=head2).status_code == 404


def test_an_unconfirmed_stop_closes_itself_after_four_hours(client):
    client.patch("/api/sim/settings", json={"random_signals": False})
    did, trip, stop = driver_at_a_stop(client, "pickup")
    step(client, 6 * 60)
    t = client.get(f"/api/trips/{trip['id']}").json()
    assert next(s for s in t["stops"] if s["id"] == stop["id"])["status"] == "done"
    assert client.get(f"/api/driver/home?driver_id={did}").json()["driver"]["hands_on"] is False
    assert any(e["kind"] == "driver_timeout" for e in t["events"])


def test_reports_inspection_and_messages_reach_dispatch(client):
    step(client, 8 * 60)
    trip = next(t for t in client.get("/api/trips?status=in_progress&kind=ftl").json() if t["phase"] == "driving")
    did = trip["driver_id"]
    head, _ = sign_in(client, did)
    assert client.post("/api/driver/report", headers=head, json={"type": "nonsense"}).status_code == 400
    assert client.post("/api/driver/report", headers=head, json={"type": "other"}).status_code == 400
    assert client.post("/api/driver/report", headers=head, json={"type": "delay", "note": "Stopped traffic past exit 14", "uid": "r1"}).status_code == 200
    assert client.post("/api/driver/report", headers=head, json={"type": "delay", "note": "Stopped traffic past exit 14", "uid": "r1"}).json()["repeat"]
    assert sum("exit 14" in a["message"] for a in client.get("/api/alerts").json()) == 1
    items = client.get("/api/driver/home", headers=head).json()["inspection_items"]
    assert client.post(f"/api/driver/trips/{trip['id']}/inspection", headers=head, json={"failed": [items[1]]}).status_code == 400
    assert client.post(f"/api/driver/trips/{trip['id']}/inspection", headers=head, json={"failed": [items[1]], "defects": "Low tread, left steer"}).status_code == 200
    assert client.get("/api/driver/home", headers=head).json()["current"]["inspection"]["defects"]
    # messages both ways, and unread counts on each side
    assert client.post("/api/driver/messages", headers=head, json={"body": "  "}).status_code == 400
    assert client.post("/api/driver/messages", headers=head, json={"body": "Running 20 minutes behind", "uid": "m1"}).status_code == 200
    client.post("/api/driver/messages", headers=head, json={"body": "Running 20 minutes behind", "uid": "m1"})
    assert client.get("/api/fleet/phones").json()[str(did)]["unread"] == 2  # the report and the message
    office = client.get(f"/api/fleet/drivers/{did}/phone").json()
    assert [m["body"] for m in office["messages"]].count("Running 20 minutes behind") == 1 and office["access"]["active"]
    assert client.get("/api/fleet/phones").json()[str(did)]["unread"] == 0
    client.post(f"/api/fleet/drivers/{did}/messages", json={"body": "Thanks. The receiver knows."})
    assert client.get("/api/driver/home", headers=head).json()["unread"] == 1
    assert client.get("/api/driver/messages", headers=head).json()[-1]["sender"] == "dispatch"
    assert client.get("/api/driver/home", headers=head).json()["unread"] == 0
    # a breakdown stops the truck and gives the dispatcher the usual choices
    r = client.post("/api/driver/report", headers=head, json={"type": "breakdown", "note": "Coolant on the ground, temperature climbing"})
    assert r.status_code == 200, r.text
    step(client, 10)
    assert client.get(f"/api/trips/{trip['id']}").json()["phase"] == "breakdown"
    alert = next(a for a in client.get("/api/alerts").json() if a["kind"] == "breakdown")
    assert "Coolant" in alert["message"] and alert["options"]
    assert client.post("/api/driver/report", headers=head, json={"type": "breakdown"}).status_code == 400
    assert client.get("/api/driver/pay", headers=head).status_code == 200


def test_malformed_requests_get_a_reason_not_a_crash(client):
    d = client.get("/api/fleet").json()["drivers"][0]
    q = f"?driver_id={d['id']}"
    assert client.get("/api/driver/home").status_code == 400  # staff preview must name a driver
    assert client.get("/api/driver/home?driver_id=999999").status_code == 404
    assert client.post("/api/driver/login", json={"code": 12, "pin": None}).status_code == 400
    assert client.post("/api/driver/hands-on" + q, json={}).status_code == 200
    assert client.post("/api/driver/stops/999999/confirm" + q, json={}).status_code == 404
    assert client.post("/api/driver/messages" + q, json={"body": "x" * 700}).status_code == 400
    assert client.post("/api/driver/messages" + q, json={"body": ["a"]}).status_code == 400
    assert client.delete(f"/api/fleet/drivers/{d['id']}/phone-access").status_code == 200
    assert client.get("/api/documents/999999").status_code == 404
