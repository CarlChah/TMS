"""Home screens by desk: each office job opens on its own work, and a desk changes nothing about access."""
from app import auth

from conftest import sign_in


def _account(anon, email="owner@example.com"):
    r = anon.post("/api/auth/signup", json={"email": email, "password": "a long password", "name": "Olive Owner", "company": "Test Freight"})
    assert r.status_code == 200, r.text
    return r.json()


def test_every_desk_has_a_home(client):
    client.post("/api/sim/step", json={"minutes": 600})
    desks = client.get("/api/home/desks").json()
    assert [d["id"] for d in desks] == list(auth.DESKS)
    for d in auth.DESKS:
        r = client.get(f"/api/home?desk={d}")
        assert r.status_code == 200, r.text
        h = r.json()
        assert h["desk"] == d and h["title"] and h["queue"] and h["tiles"] and h["shortcuts"]
        for q in h["queue"]:
            assert isinstance(q["n"], int) and q["href"].startswith("/") and q["label"] and q["hint"]
        for lst in h["lists"]:
            for row in lst["rows"]:
                assert len(row["cells"]) == len(lst["columns"])
    assert client.get("/api/home?desk=nonsense").status_code == 400


def test_home_counts_match_the_screens_they_link_to(client):
    client.post("/api/sim/step", json={"minutes": 1440})
    k = client.get("/api/analytics/overview").json()
    plan = {q["label"]: q["n"] for q in client.get("/api/home?desk=planning").json()["queue"]}
    assert plan["Truckloads with no truck"] == k["unassigned"] and plan["Spot offers open"] == k["spot_offers"]
    bill = client.get("/api/home?desk=billing").json()
    q = {x["label"]: x["n"] for x in bill["queue"]}
    assert q["Invoices unpaid"] == len(client.get("/api/invoices?status=issued&limit=1000").json())
    assert q["Delivered, not invoiced"] == client.get("/api/orders?status=delivered").json()["total"]
    fleet = {x["label"]: x["n"] for x in client.get("/api/home?desk=fleet").json()["queue"]}
    assert fleet["Trucks out of service"] == k["trucks_down"]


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
