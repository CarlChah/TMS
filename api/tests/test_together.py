"""Where the features meet: a driver's proof of delivery reaching the customer, links surviving a restart, closed docks."""
import io
import uuid

from tests.test_driver import PNG, driver_at_a_stop, sign_in, step


def _link(client, customer_id):
    r = client.post("/api/portal-admin/links", json={"customer_id": customer_id})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["key"]}


def test_the_customer_sees_the_drivers_signature_and_the_public_link_does_not(client):
    driver_id, trip, stop = driver_at_a_stop(client, "delivery")
    head, _ = sign_in(client, driver_id)
    r = client.post(f"/api/driver/stops/{stop['id']}/confirm", headers=head, json={"uid": uuid.uuid4().hex, "received_by": "Sam Dock", "signature": PNG, "photos": [PNG]})
    assert r.status_code == 200, r.text
    oid = stop["order_ids"][0]
    for _ in range(12):
        step(client, 30)
        o = client.get(f"/api/orders/{oid}").json()
        if o["status"] in ("delivered", "invoiced"):
            break
    assert o["status"] in ("delivered", "invoiced")
    cust = _link(client, o["customer_id"])
    pod = client.get(f"/api/portal/shipments/{oid}", headers=cust).json()["pod"]
    assert pod["signed_by"] == "Sam Dock" and pod["by"] == "driver" and "uid" not in pod
    kinds = sorted(d["kind"] for d in pod["docs"])
    assert kinds == ["photo", "signature"]
    pic = client.get(f"/api/portal/shipments/{oid}/pictures/{pod['docs'][0]['id']}", headers=cust)
    assert pic.status_code == 200 and pic.headers["content-type"] == "image/png"
    # a picture is served only for the shipment it belongs to, and only to that shipment's customer
    assert client.get(f"/api/portal/shipments/{oid}/pictures/999999", headers=cust).status_code == 404
    other = next(c for c in client.get("/api/portal-admin/customers").json() if c["id"] != o["customer_id"])
    assert client.get(f"/api/portal/shipments/{oid}/pictures/{pod['docs'][0]['id']}", headers=_link(client, other["id"])).status_code == 404
    code = client.post("/api/portal-admin/track-links", json={"order_id": oid}).json()["code"]
    shared = client.get(f"/api/public/track/{code}").json()["pod"]
    assert shared["signed_by"] == "Sam Dock" and "docs" not in shared and "uid" not in shared and "note" not in shared


def test_a_driver_cannot_sign_off_a_delivery_while_the_dock_is_closed(client):
    client.patch("/api/sim/settings", json={"random_signals": False})
    found = None
    for _ in range(96):
        step(client, 30)
        now = client.get("/api/sim").json()["now"]
        for t in client.get("/api/trips?status=in_progress&kind=ftl").json():
            for s in t["stops"]:
                if s["kind"] == "delivery" and s["status"] == "arrived" and s["window_open"] > now:
                    found = (t, s)
        if found:
            break
    assert found, "no truck reached a delivery before its dock opened"
    t, s = found
    head, _ = sign_in(client, t["driver_id"])
    mine = next(x for x in client.get("/api/driver/home", headers=head).json()["current"]["stops"] if x["id"] == s["id"])
    assert mine["status"] == "arrived" and not mine["can_confirm"]
    r = client.post(f"/api/driver/stops/{s['id']}/confirm", headers=head, json={"uid": uuid.uuid4().hex, "received_by": "Sam Dock", "signature": PNG})
    assert r.status_code == 400 and "not open yet" in r.json()["detail"]


def test_links_survive_a_restart_and_end_when_other_data_is_loaded(client):
    cust = max(client.get("/api/portal-admin/customers").json(), key=lambda c: c["active"])
    head = _link(client, cust["id"])
    ship = client.get("/api/portal/shipments", headers=head).json()["shipments"][0]
    code = client.post("/api/portal-admin/track-links", json={"order_id": ship["id"]}).json()["code"]
    step(client, 6 * 60)
    assert client.post("/api/sim/reset", json={"running": False}).status_code == 200
    assert client.get("/api/portal/me", headers=head).json()["customer"]["name"] == cust["name"]
    assert client.get(f"/api/public/track/{code}").json()["number"] == ship["number"]
    assert len(client.get("/api/portal-admin/links").json()) == 2
    # a different carrier under the same account: the old links must not open somebody else's freight
    book = client.get("/api/data/template.xlsx").content
    assert client.post("/api/data/upload?filename=other.xlsx", content=book).json()["loaded"]
    assert client.get("/api/portal/me", headers=head).status_code == 401
    assert client.get(f"/api/public/track/{code}").status_code == 404
    assert client.get("/api/portal-admin/links").json() == []
