"""Home screens by desk: each office job opens on its own work, and a desk changes nothing about access."""
import re
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from app import auth, home
from app import db as dbm
from app import models as M

from conftest import sign_in

WEB = Path(__file__).resolve().parents[2] / "web"


def _account(anon, email="owner@example.com"):
    r = anon.post("/api/auth/signup", json={"email": email, "password": "a long password", "name": "Olive Owner", "company": "Test Freight"})
    assert r.status_code == 200, r.text
    return r.json()


def _home(c, desk):
    r = c.get(f"/api/home?desk={desk}")
    assert r.status_code == 200, r.text
    return r.json()


def _by(items, key="key"):
    return {x[key]: x for x in items}


def _screens():
    """Every address in the staff menu, read from the one file the web app builds its menus from."""
    return set(re.findall(r'href: "([^"]+)"', (WEB / "lib" / "nav.ts").read_text()))


def test_every_desk_has_a_home(client):
    client.post("/api/sim/step", json={"minutes": 600})
    desks = client.get("/api/home/desks").json()
    assert [d["id"] for d in desks] == list(auth.DESKS)
    # the web app keeps its own short copy of the desk names for the menu; it must name the same desks in the same order
    assert re.findall(r'id: "(\w+)"', (WEB / "lib" / "desks.ts").read_text()) == list(auth.DESKS)
    screens = _screens()
    for d in auth.DESKS:
        h = _home(client, d)
        assert h["desk"] == d and h["title"] and h["lead"] and h["queue"] and h["shortcuts"]
        assert len({q["key"] for q in h["queue"]}) == len(h["queue"])
        for q in h["queue"]:
            assert isinstance(q["n"], int) and q["n"] >= 0 and q["label"] and q["hint"]
        for link in [*h["queue"], *h["lists"], *h["shortcuts"]]:  # every link leads to a screen that is in the menu
            assert link["href"].split("?")[0].split("#")[0] in screens, link["href"]
        for lst in h["lists"]:
            assert lst["title"] and lst["note"] and lst["empty"] and lst["more"]
            assert len(lst["rows"]) <= home.ROWS and lst["total"] >= len(lst["rows"])
            assert all(c["label"] and isinstance(c["num"], bool) for c in lst["columns"])
            for row in lst["rows"]:
                assert len(row["cells"]) == len(lst["columns"])
        for q in h["queue"]:  # a count and the list under the same name never disagree
            if q["key"] in _by(h["lists"]):
                assert q["n"] == _by(h["lists"])[q["key"]]["total"], (d, q["key"])
    # the dispatch desk works from the control tower, so its home is only the work list; the manager gets the map
    dispatch, manager = _home(client, "dispatch"), _home(client, "manager")
    assert dispatch["tower"] and not dispatch["tiles"] and not dispatch["lists"]
    assert manager["map"] and len(manager["tiles"]) == 6
    assert all(_home(client, d)["tiles"] and _home(client, d)["lists"] for d in auth.DESKS if d != "dispatch")
    assert client.get("/api/home?desk=nonsense").status_code == 400


def test_nothing_delivered_yet_is_not_a_perfect_score(client):
    """On the first morning no home screen claims 100% on time or a margin: there is nothing behind the figure yet."""
    tiles = {d: _by(_home(client, d)["tiles"], "label") for d in auth.DESKS}
    for d, label in [("manager", "On time"), ("manager", "Margin"), ("manager", "Empty miles"), ("planning", "On time"), ("planning", "Empty miles"),
                     ("service", "Delivered on time"), ("service", "Picked up on time"), ("fleet", "Empty miles")]:
        assert tiles[d][label]["value"] == "n/a" and tiles[d][label]["sub"], (d, label)
    assert not any("nan" in str(t["value"]).lower() or "-0" in str(t["value"]) for d in tiles for t in tiles[d].values())
    assert _by(_home(client, "manager")["lists"])["customers"]["rows"] == []
    # once freight has been delivered the same tiles carry real figures
    client.post("/api/sim/step", json={"minutes": 2160})  # Tuesday afternoon: the first deliveries are in
    after = _by(_home(client, "manager")["tiles"], "label")
    assert client.get("/api/analytics/overview").json()["delivered"] > 0
    assert after["On time"]["unit"] == "%" and float(after["On time"]["value"]) <= 100 and float(after["Margin"]["value"]) < 100
    assert _by(_home(client, "manager")["lists"])["customers"]["rows"]


def test_home_counts_match_the_screens_they_link_to(client):
    client.post("/api/sim/step", json={"minutes": 2160})  # Tuesday afternoon: the first deliveries are in
    k = client.get("/api/analytics/overview").json()
    total = lambda path: client.get(path).json()["total"]
    plan = _by(_home(client, "planning")["queue"])
    assert plan["unassigned"]["n"] == k["unassigned"] and plan["spot"]["n"] == k["spot_offers"]
    assert plan["spot"]["n"] == total(plan["spot"]["href"].replace("/orders", "/api/orders"))
    assert plan["declined"]["n"] == total("/api/orders?status=declined")

    bill = _home(client, "billing")
    q = _by(bill["queue"])
    assert q["unpaid"]["n"] == len(client.get("/api/invoices?status=issued&limit=1000").json()) > 0
    assert q["to_bill"]["n"] == total("/api/orders?status=delivered")

    service = _by(_home(client, "service")["queue"])
    assert service["due"]["href"] == "/orders?due=today" and service["due"]["n"] == total("/api/orders?due=today")

    fleet = client.get("/api/fleet").json()
    fq = _by(_home(client, "fleet")["queue"])
    assert fq["down"]["n"] == k["trucks_down"] == _by(_home(client, "manager")["queue"])["down"]["n"]
    assert fq["service"]["n"] == sum(1 for t in fleet["tractors"] if t["pm_due_in"] < home.PM_SOON_MI) == fleet["summary"]["pm_due_soon"]
    # the dispatch desk and the manager count alerts the way the control tower does
    alerts = len(client.get("/api/alerts?status=open").json())
    assert _by(_home(client, "dispatch")["queue"])["alerts"]["n"] == alerts == _by(_home(client, "manager")["queue"])["alerts"]["n"]


def test_promised_by_tonight_is_one_rule_for_the_count_the_list_and_the_orders_screen(client):
    client.post("/api/sim/step", json={"minutes": 1440})  # early Tuesday: Monday's pickups are promised for today
    now = datetime.fromisoformat(client.get("/api/sim").json()["now"])
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    got = client.get("/api/orders?due=today&limit=1000&sort=delivery").json()
    assert got["total"] == len(got["orders"]) > 0
    for o in got["orders"]:
        assert o["status"] not in ("delivered", "invoiced", "paid", "cancelled", "declined", "draft")
        assert datetime.fromisoformat(o["delivery_close"]) < midnight
        assert not (o["status"] == "booked" and o["source"] == "spot")  # an offer nobody took is not a promise
    lst = _by(_home(client, "service")["lists"])["due"]
    assert lst["total"] == got["total"]
    assert [r["cells"][0] for r in lst["rows"]] == [o["number"] for o in got["orders"][:home.ROWS]]
    # every order with an earlier promise that is still open is on it, none is missed
    every = client.get("/api/orders?limit=1000").json()["orders"]
    owed = {o["number"] for o in every if o["status"] in home.LIVE and not (o["status"] == "booked" and o["source"] == "spot")
            and datetime.fromisoformat(o["delivery_close"]) < midnight}
    assert client.get("/api/orders?limit=1000").json()["total"] <= 1000 and owed == {o["number"] for o in got["orders"]}


def test_a_shipment_is_at_risk_while_its_truck_runs_late(client):
    """Customer service sees a shipment from the truck's expected arrival, not only while an alert happens to be open."""
    client.post("/api/sim/step", json={"minutes": 600})
    with dbm.session_scope() as db:
        trip = next(t for t in db.scalars(select(M.Trip).where(M.Trip.status == "in_progress"))
                    if any(s.status == "pending" and s.kind == "delivery" and s.window_close and s.order_ids for s in t.stops))
        stop = next(s for s in trip.stops if s.status == "pending" and s.kind == "delivery" and s.window_close and s.order_ids)
        trip.risk, stop.eta, stop.rescheduled = "late", stop.window_close + timedelta(minutes=45), False
        number = db.get(M.Order, stop.order_ids[0]).number
        stop_id = stop.id
    service = _home(client, "service")
    row = next(r for r in _by(service["lists"])["risk"]["rows"] if r["cells"][0] == number)
    assert row["flag"] == {"label": "Late by 45 min", "tone": "bad"} and row["order_id"]
    assert _by(service["queue"])["risk"]["n"] == _by(service["lists"])["risk"]["total"] >= 1

    with dbm.session_scope() as db:  # 20 minutes in hand is still too close to promise
        stop = db.get(M.Stop, stop_id)
        stop.eta = stop.window_close - timedelta(minutes=20)
    row = next(r for r in _by(_home(client, "service")["lists"])["risk"]["rows"] if r["cells"][0] == number)
    assert row["flag"] == {"label": "20 min to spare", "tone": "warn"}

    with dbm.session_scope() as db:  # the appointment was moved and the customer told: no longer at risk
        db.get(M.Stop, stop_id).rescheduled = True
    assert number not in [r["cells"][0] for r in _by(_home(client, "service")["lists"])["risk"]["rows"]]


def test_billing_works_its_lists_from_the_home_screen(client):
    client.post("/api/sim/step", json={"minutes": 2160})  # Tuesday afternoon: the first deliveries are in
    before = _home(client, "billing")
    lists, q = _by(before["lists"]), _by(before["queue"])
    unpaid = lists["unpaid"]["rows"][0]
    assert unpaid["action"]["label"] == "Mark paid"
    assert client.post(unpaid["action"]["post"], json={}).status_code == 200
    after = _home(client, "billing")
    assert _by(after["queue"])["unpaid"]["n"] == q["unpaid"]["n"] - 1
    assert unpaid["cells"][0] not in [r["cells"][0] for r in _by(after["lists"])["unpaid"]["rows"]]
    assert _by(after["tiles"], "label")["Paid"]["value"] != "$0"

    with dbm.session_scope() as db:  # a delivery whose invoice has not gone out yet
        inv = db.scalars(select(M.Invoice).where(M.Invoice.status == "issued")).first()
        order = db.get(M.Order, inv.order_id)
        number = order.number
        db.delete(inv)
        order.status = "delivered"
    waiting = _home(client, "billing")
    row = next(r for r in _by(waiting["lists"])["to_bill"]["rows"] if r["cells"][0] == number)
    assert row["action"]["label"] == "Send invoice" and _by(waiting["queue"])["to_bill"]["n"] == _by(waiting["lists"])["to_bill"]["total"]
    assert client.post(row["action"]["post"], json={}).status_code == 200
    done = _home(client, "billing")
    assert number not in [r["cells"][0] for r in _by(done["lists"])["to_bill"]["rows"]]
    assert _by(done["queue"])["to_bill"]["n"] == _by(waiting["queue"])["to_bill"]["n"] - 1


def test_a_guest_opens_on_the_manager_home_and_can_switch(client):
    assert client.get("/api/auth/me").json()["user"]["desk"] == "manager"
    assert client.get("/api/home").json()["desk"] == "manager"
    assert client.post("/api/auth/desk", json={"desk": "billing"}).status_code == 200
    assert client.get("/api/auth/me").json()["user"]["desk"] == "billing"
    assert client.get("/api/home").json()["desk"] == "billing"
    assert client.post("/api/auth/desk", json={"desk": "owner"}).status_code == 400


def test_owner_sets_a_desk_on_the_invite_and_later(anon):
    owner = _account(anon)
    assert owner["user"]["desk"] == "manager"
    sign_in(anon, owner)
    inv = anon.post("/api/team/invites", json={"role": "dispatcher", "desk": "billing"}).json()
    assert inv["desk"] == "billing"
    assert anon.get("/api/team").json()["invites"][0]["desk"] == "billing"
    assert anon.post("/api/team/invites", json={"role": "dispatcher", "desk": "boss"}).status_code == 400
    plain = anon.post("/api/team/invites", json={"role": "dispatcher"}).json()
    # the join page can say which desk the invite is for
    assert anon.get(f"/api/auth/invite/{inv['code']}").json()["desk"] == "billing"
    assert anon.get(f"/api/auth/invite/{plain['code']}").json()["desk"] == "dispatch"

    del anon.headers["Authorization"]
    clerk = anon.post("/api/auth/signup", json={"email": "clerk@example.com", "password": "a long password", "name": "Cal Clerk", "invite": inv["code"]}).json()
    assert clerk["user"]["role"] == "dispatcher" and clerk["user"]["desk"] == "billing"
    other = anon.post("/api/auth/signup", json={"email": "d@example.com", "password": "a long password", "name": "Dee", "invite": plain["code"]}).json()
    assert other["user"]["desk"] == "dispatch"  # nobody chose, so a dispatcher opens on dispatch

    # a desk is only a home screen: the billing clerk still reaches every staff screen
    sign_in(anon, clerk)
    assert anon.get("/api/home").json()["desk"] == "billing"
    assert anon.get("/api/dispatch/board").status_code == 200 and anon.get("/api/fleet").status_code == 200
    # ... and may not set someone else's desk
    assert anon.patch(f"/api/team/users/{other['user']['id']}", json={"desk": "fleet"}).status_code == 403

    # the owner moves the clerk to customer service, which does not sign the clerk out
    sign_in(anon, owner)
    r = anon.patch(f"/api/team/users/{clerk['user']['id']}", json={"desk": "service"})
    assert r.status_code == 200 and r.json()["desk"] == "service"
    assert anon.patch(f"/api/team/users/{clerk['user']['id']}", json={"desk": "nope"}).status_code == 400
    sign_in(anon, clerk)
    assert anon.get("/api/auth/me").json()["user"]["desk"] == "service"
    # the clerk changes it back themselves
    assert anon.post("/api/auth/desk", json={"desk": "billing"}).status_code == 200
    assert anon.get("/api/home").json()["desk"] == "billing"


def test_drivers_and_customers_have_no_desk(anon):
    owner = _account(anon)
    sign_in(anon, owner)
    cust = anon.get("/api/meta").json()["customers"][0]
    link = anon.post("/api/team/preview", json={"role": "customer", "customer_id": cust["id"]}).json()
    anon.headers["Authorization"] = "Bearer " + link["token"]
    assert anon.get("/api/auth/me").json()["user"]["desk"] is None
    assert anon.post("/api/auth/desk", json={"desk": "billing"}).status_code == 403
    assert anon.get("/api/home").status_code == 403
