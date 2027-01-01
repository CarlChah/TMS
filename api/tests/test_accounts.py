"""Accounts: signing in, roles, and above all that one company can never see or change another's data."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import sign_in


def browser(anon):
    """Another browser talking to the same server."""
    from app import main
    return TestClient(main.app)


def signup(c, email, company="Acme Trucking", name="Ada", password="correct horse battery", **extra):
    r = c.post("/api/auth/signup", json={"email": email, "password": password, "name": name, "company": company, **extra})
    assert r.status_code == 200, r.text
    return sign_in(c, r.json()), r.json()


def step(c, minutes):
    r = c.post("/api/sim/step", json={"minutes": minutes})
    assert r.status_code == 200, r.text


READS = ["/api/meta", "/api/live", "/api/orders?limit=1000", "/api/trips?limit=1000", "/api/dispatch/board", "/api/fleet", "/api/plans",
         "/api/planning/ltl", "/api/planning/problem", "/api/signals?active=false", "/api/alerts?status=all", "/api/events?limit=500",
         "/api/analytics/overview", "/api/analytics/daily", "/api/analytics/service", "/api/analytics/finance", "/api/invoices",
         "/api/settlements", "/api/locations", "/api/sim", "/api/team"]


def test_nothing_is_served_without_signing_in(anon):
    assert anon.get("/api/health").status_code == 200
    for path in READS:
        assert anon.get(path).status_code == 401, path
    assert anon.post("/api/sim/step", json={"minutes": 60}).status_code == 401
    assert anon.post("/api/sim/reset", json={}).status_code == 401
    anon.headers["Authorization"] = "Bearer not-a-real-token"
    assert anon.get("/api/orders").status_code == 401


def test_every_route_is_behind_the_gate(anon):
    """A route added later is closed unless it is put under an open prefix on purpose."""
    from app import auth, main
    opened = []
    for r in main.app.routes:
        path = getattr(r, "path", "")
        if not path.startswith("/api/") or "GET" not in getattr(r, "methods", set()) or "{" in path:
            continue
        if anon.get(path).status_code != 401:
            opened.append(path)
    assert all(p in auth.OPEN_PATHS or p.startswith(auth.OPEN_PREFIXES) for p in opened), opened


def test_sign_up_sign_out_and_sign_back_in_keeps_the_data(anon):
    c, me = signup(anon, "Ada@Example.com")
    assert me["user"]["role"] == "owner" and me["company"]["name"] == "Acme Trucking" and not me["company"]["guest"]
    step(c, 600)
    now = c.get("/api/sim").json()["now"]
    made = c.get("/api/trips?limit=1000").json()
    assert made
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/orders").status_code == 401  # the old token is dead
    r = anon.post("/api/auth/login", json={"email": "ada@example.com", "password": "correct horse battery"})
    assert r.status_code == 200, r.text
    sign_in(c, r.json())
    assert c.get("/api/sim").json()["now"] == now
    assert len(c.get("/api/trips?limit=1000").json()) == len(made)


@pytest.mark.parametrize("body,needle", [
    ({"email": "nope", "password": "correct horse battery", "name": "A", "company": "C"}, "email"),
    ({"email": "a@b.co", "password": "short", "name": "A", "company": "C"}, "10 characters"),
    ({"email": "a@b.co", "password": "correct horse battery", "name": "", "company": "C"}, "name"),
    ({"email": "a@b.co", "password": "correct horse battery", "name": "A", "company": ""}, "company"),
    ({"email": "a@b.co", "password": 12345678901, "name": ["x"], "company": {"a": 1}}, ""),
])
def test_bad_sign_ups_are_refused_with_a_reason(anon, body, needle):
    r = anon.post("/api/auth/signup", json=body)
    if needle:
        assert r.status_code == 400 and needle in r.json()["detail"], r.text
    else:
        assert r.status_code in (200, 400)


def test_wrong_password_and_duplicate_email(anon):
    signup(anon, "ada@example.com")
    other = browser(anon)
    assert other.post("/api/auth/login", json={"email": "ada@example.com", "password": "wrong password!!"}).status_code == 401
    assert other.post("/api/auth/login", json={"email": "nobody@example.com", "password": "correct horse battery"}).status_code == 401
    assert other.post("/api/auth/login", json={}).status_code == 401
    r = other.post("/api/auth/signup", json={"email": "ADA@example.com", "password": "correct horse battery", "name": "Eve", "company": "Evil"})
    assert r.status_code == 409


def test_passwords_and_tokens_are_not_stored_readably(anon):
    from app import db as dbm
    from app import models as M
    from app import tenant
    _, me = signup(anon, "ada@example.com")
    with tenant.system(), dbm.session_scope() as db:
        u = db.scalars(select(M.User)).one()
        s = db.scalars(select(M.AuthSession)).one()
        assert "correct horse" not in u.password_hash and u.password_hash.startswith("scrypt$")
        assert s.token_hash != me["token"] and len(s.token_hash) == 64


def test_password_guessing_is_slowed_down(anon, monkeypatch):
    from app import auth, config
    signup(anon, "ada@example.com")
    monkeypatch.setattr(config, "THROTTLE", True)
    auth._hits.clear()
    other = browser(anon)
    codes = [other.post("/api/auth/login", json={"email": "ada@example.com", "password": f"guess number {i}"}).status_code for i in range(10)]
    assert codes[:8] == [401] * 8 and codes[8:] == [429, 429]
    # even the right password waits once the limit is hit
    assert other.post("/api/auth/login", json={"email": "ada@example.com", "password": "correct horse battery"}).status_code == 429
    auth._hits.clear()


def test_change_password_signs_out_other_browsers(anon):
    c, _ = signup(anon, "ada@example.com")
    phone = browser(anon)
    sign_in(phone, phone.post("/api/auth/login", json={"email": "ada@example.com", "password": "correct horse battery"}).json())
    assert phone.get("/api/sim").status_code == 200
    assert c.post("/api/auth/password", json={"current": "wrong", "new": "a brand new password"}).status_code == 400
    assert c.post("/api/auth/password", json={"current": "correct horse battery", "new": "a brand new password"}).status_code == 200
    assert c.get("/api/sim").status_code == 200
    assert phone.get("/api/sim").status_code == 401
    assert phone.post("/api/auth/login", json={"email": "ada@example.com", "password": "a brand new password"}).status_code == 200


# ----------------------------------------------------------------------------- isolation
def ids(payload, out=None):
    """Every (key, id) pair found anywhere in a JSON reply."""
    out = set() if out is None else out
    if isinstance(payload, dict):
        for k, v in payload.items():
            if k == "number" and isinstance(v, str):
                out.add(v)
            ids(v, out)
    elif isinstance(payload, list):
        for v in payload:
            ids(v, out)
    return out


def test_two_companies_never_see_each_other(anon):
    a, _ = signup(anon, "ada@example.com", company="Acme Trucking")
    b, _ = signup(browser(anon), "bob@example.com", company="Bolt Freight")
    before = {p: a.get(p).json() for p in READS}
    a_orders = a.get("/api/orders?limit=1000").json()

    # B works for a day and a half, books an order, adds a storm and changes settings. A does nothing.
    step(b, 2000)
    assert b.patch("/api/sim/settings", json={"speed_policy": "fast", "autopilot": False}).status_code == 200
    assert b.post("/api/signals/scenario", json={"name": b.get("/api/meta").json()["scenarios"][0]["id"]}).status_code in (200, 400)
    assert b.post("/api/sim/control", json={"speed": 600}).status_code == 200
    assert b.get("/api/trips?limit=1000").json()
    assert b.get("/api/events?limit=500").json()

    after = {p: a.get(p).json() for p in READS}
    for p in READS:
        assert before[p] == after[p], f"{p} changed for company A after company B worked"
    assert a.get("/api/trips?limit=1000").json() == []

    # A cannot open or act on B's records by id.
    bt = b.get("/api/trips?limit=1000").json()[0]
    bo = [o for o in b.get("/api/orders?limit=1000").json()["orders"] if o["status"] not in ("booked", "forecast")][0]
    assert a.get(f"/api/trips/{bt['id']}").status_code == 404
    assert a.post(f"/api/trips/{bt['id']}/cancel", json={}).status_code == 404
    a_ids = {o["id"] for o in a_orders["orders"]}
    assert bo["id"] not in a_ids
    assert a.get(f"/api/orders/{bo['id']}").status_code == 404
    assert a.post(f"/api/orders/{bo['id']}/cancel", json={}).status_code == 404
    assert b.get(f"/api/orders/{bo['id']}").status_code == 200

    # A restart of B's carrier leaves A alone, and the other way round.
    step(a, 600)
    a_now, a_trips = a.get("/api/sim").json()["now"], a.get("/api/trips?limit=1000").json()
    assert b.post("/api/sim/reset", json={}).status_code == 200
    assert b.get("/api/trips?limit=1000").json() == [] and b.get("/api/sim").json()["now"] == "2027-01-11T04:00:00"
    assert a.get("/api/sim").json()["now"] == a_now and a.get("/api/trips?limit=1000").json() == a_trips
    assert b.get("/api/auth/me").json()["user"]["email"] == "bob@example.com"  # the account survives a restart


def test_a_road_closed_for_one_company_stays_open_for_the_other(anon):
    from app import tenant
    from app.geo import graph
    g = graph()
    with tenant.use(1):
        base = g.miles(-71.06, 42.36, -87.63, 41.88)
        r = g.route(-71.06, 42.36, -87.63, 41.88)
        g.set_closed({e for e in r["edges"] if e >= 0})
        assert g.miles(-71.06, 42.36, -87.63, 41.88) > base
    with tenant.use(2):
        assert g.miles(-71.06, 42.36, -87.63, 41.88) == base
    with tenant.use(1):
        g.set_closed(set())
        assert g.miles(-71.06, 42.36, -87.63, 41.88) == base


def test_the_database_layer_filters_every_table(anon):
    """Below the API: any ORM query inside a company only returns that company's rows, whatever its shape."""
    from app import db as dbm
    from app import models as M
    from app import tenant
    a, _ = signup(anon, "ada@example.com")
    b, _ = signup(browser(anon), "bob@example.com", company="Bolt Freight")
    for c in (a, b):
        step(c, 1500)
    with tenant.system(), dbm.session_scope() as db:
        ca, cb = list(db.scalars(select(M.Company.id).order_by(M.Company.id)))
    owned = [m.class_ for m in dbm.Base.registry.mappers if issubclass(m.class_, dbm.Owned)]
    assert len(owned) >= 17
    with tenant.use(ca), dbm.session_scope() as db:
        assert [c.id for c in db.scalars(select(M.Company))] == [ca]
        assert db.get(M.Company, cb) is None
        for cls in owned:
            rows = db.scalars(select(cls)).all()
            assert all(r.company_id == ca for r in rows), cls
            n = db.scalar(select(func.count()).select_from(cls))
            assert n == len(rows), cls
            assert len(db.query(cls).all()) == len(rows), cls
            assert len(db.execute(select(cls.id)).all()) == len(rows), cls
        with tenant.system():
            theirs = db.scalars(select(M.Order).where(M.Order.company_id == cb)).first()
            their_trip = db.scalars(select(M.Trip).where(M.Trip.company_id == cb)).first()
            total = db.scalar(select(func.count()).select_from(M.Order))
        db.expunge_all()
        assert db.get(M.Order, theirs.id) is None
        assert db.scalar(select(func.count()).select_from(M.Order)) < total
        # joins and relationships
        assert all(s.trip.company_id == ca for s in db.scalars(select(M.Stop).join(M.Trip)).all())
        assert db.scalars(select(M.Stop).where(M.Stop.trip_id == their_trip.id)).all() == []
        # bulk changes
        from sqlalchemy import delete, update
        db.execute(update(M.Order).values(commodity="touched"))
        db.execute(delete(M.Event))
    with tenant.system(), dbm.session_scope() as db:
        assert db.scalar(select(func.count()).select_from(M.Order).where(M.Order.company_id == cb, M.Order.commodity == "touched")) == 0
        assert db.scalar(select(func.count()).select_from(M.Event).where(M.Event.company_id == cb)) > 0
        assert db.scalar(select(func.count()).select_from(M.Event).where(M.Event.company_id == ca)) == 0


def test_queries_and_saves_outside_a_company_are_stopped(anon):
    from app import db as dbm
    from app import models as M
    from app import tenant
    signup(anon, "ada@example.com")
    with dbm.session_scope() as db:
        with pytest.raises(RuntimeError):
            db.scalars(select(M.Order)).all()
    with tenant.system(), dbm.session_scope() as db:
        ca = db.scalar(select(M.Company.id))
    with pytest.raises(RuntimeError):
        with tenant.use(ca), dbm.session_scope() as db:
            o = db.scalars(select(M.Order)).first()
            db.expunge(o)
            from sqlalchemy.orm import make_transient
            make_transient(o)
            o.id, o.company_id = None, ca + 99
            db.add(o)


def test_a_table_that_forgets_the_owner_marker_is_caught():
    from sqlalchemy import Integer
    from sqlalchemy.orm import DeclarativeBase, mapped_column
    from app import db as dbm

    class Other(DeclarativeBase):
        pass

    class Forgetful(Other):
        __tablename__ = "forgetful"
        id = mapped_column(Integer, primary_key=True)
        company_id = mapped_column(Integer)

    with pytest.raises(RuntimeError, match="forgetful"):
        dbm.check_owned(Other)
    dbm.check_owned()


# ----------------------------------------------------------------------------- guests, team, roles
def test_a_guest_gets_a_private_demo_and_can_keep_it(anon):
    g = sign_in(anon, anon.post("/api/auth/guest").json())
    me = g.get("/api/auth/me").json()
    assert me["company"]["guest"] and me["user"]["role"] == "owner"
    step(g, 600)
    now = g.get("/api/sim").json()["now"]
    assert g.post("/api/team/invites", json={"role": "dispatcher"}).status_code == 403
    r = g.post("/api/auth/signup", json={"email": "gia@example.com", "password": "correct horse battery", "name": "Gia", "company": "Gia Lines"})
    assert r.status_code == 200, r.text
    sign_in(g, r.json())
    me = g.get("/api/auth/me").json()
    assert not me["company"]["guest"] and me["company"]["name"] == "Gia Lines"
    assert g.get("/api/sim").json()["now"] == now  # the work done as a guest came along


def test_idle_guest_demos_are_removed_and_accounts_are_kept(anon, monkeypatch):
    from datetime import timedelta
    from app import auth, carrier, config
    from app import db as dbm
    from app import models as M
    from app import tenant
    acct, _ = signup(browser(anon), "ada@example.com")
    g = sign_in(anon, anon.post("/api/auth/guest").json())
    step(g, 300)
    with tenant.system(), dbm.session_scope() as db:
        for co in db.scalars(select(M.Company)):
            co.last_seen = carrier.utcnow() - timedelta(hours=config.GUEST_IDLE_HOURS + 1)
    with dbm.session_scope() as db:
        assert auth.sweep(db)["guests"] == 1
    assert g.get("/api/sim").status_code == 401
    assert acct.get("/api/sim").status_code == 200
    with tenant.system(), dbm.session_scope() as db:
        assert db.scalar(select(func.count()).select_from(M.Company)) == 1
        assert db.scalar(select(func.count()).select_from(M.Order).where(M.Order.company_id != db.scalar(select(M.Company.id)))) == 0


def test_the_demo_has_a_cap(anon, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "MAX_GUESTS", 1)
    assert anon.post("/api/auth/guest").status_code == 200
    assert anon.post("/api/auth/guest").status_code == 503


def test_owner_invites_a_dispatcher_who_shares_the_company(anon):
    owner, _ = signup(anon, "ada@example.com")
    inv = owner.post("/api/team/invites", json={"role": "dispatcher", "label": "Night desk"}).json()
    nb = browser(anon)
    assert nb.get(f"/api/auth/invite/{inv['code']}").json() == {"company": "Acme Trucking", "role": "dispatcher", "desk": "dispatch", "label": "Night desk"}
    d, me = signup(nb, "dan@example.com", invite=inv["code"], company="ignored")
    assert me["user"]["role"] == "dispatcher" and me["company"]["name"] == "Acme Trucking"
    step(owner, 600)
    assert d.get("/api/sim").json()["now"] == owner.get("/api/sim").json()["now"]
    # an invite works once; a dispatcher cannot invite; the owner can switch a person off
    assert browser(anon).post("/api/auth/signup", json={"email": "x@example.com", "password": "correct horse battery", "name": "X",
                                                         "invite": inv["code"]}).status_code == 400
    assert d.post("/api/team/invites", json={"role": "dispatcher"}).status_code == 403
    team = owner.get("/api/team").json()
    assert [u["email"] for u in team["users"]] == ["ada@example.com", "dan@example.com"] and team["can_manage"]
    dan = team["users"][1]["id"]
    assert owner.patch(f"/api/team/users/{dan}", json={"active": False}).status_code == 200
    assert d.get("/api/sim").status_code == 401
    assert nb.post("/api/auth/login", json={"email": "dan@example.com", "password": "correct horse battery"}).status_code == 401
    assert owner.patch(f"/api/team/users/{team['you']}", json={"active": False}).status_code == 400


def test_drivers_and_customers_are_kept_out_of_the_carriers_screens(anon):
    owner, _ = signup(anon, "ada@example.com")
    other, _ = signup(browser(anon), "bob@example.com", company="Bolt Freight")
    fleet = owner.get("/api/fleet").json()
    driver_id = fleet["drivers"][0]["id"]
    cust_id = owner.get("/api/meta").json()["customers"][0]["id"]
    for role, key, ref in (("driver", "driver_id", driver_id), ("customer", "customer_id", cust_id)):
        r = owner.post("/api/team/preview", json={"role": role, key: ref})
        assert r.status_code == 200, r.text
        c = sign_in(browser(anon), r.json())
        me = c.get("/api/auth/me").json()
        assert me["user"]["role"] == role and me["user"][key] == ref and not me["user"]["staff"]
        for path in READS:
            if path != "/api/meta" or True:
                assert c.get(path).status_code == 403, (role, path)
        assert c.post("/api/sim/reset", json={}).status_code == 403
        assert c.post("/api/team/invites", json={"role": "dispatcher"}).status_code == 403
        # an invite turns the same person into a real login
        inv = owner.post("/api/team/invites", json={"role": role, key: ref}).json()
        u, me2 = signup(browser(anon), f"{role}@example.com", invite=inv["code"])
        assert me2["user"]["role"] == role and me2["user"][key] == ref
        assert u.get("/api/orders").status_code == 403
    # a link cannot be made for another company's driver
    theirs = other.get("/api/fleet").json()["drivers"][0]["id"]
    if theirs != driver_id:
        assert owner.post("/api/team/preview", json={"role": "driver", "driver_id": theirs}).status_code == 400
    assert owner.post("/api/team/preview", json={"role": "driver", "driver_id": 10 ** 9}).status_code == 400
    assert owner.post("/api/team/preview", json={"role": "owner"}).status_code == 400


def test_live_updates_need_a_sign_in_and_stay_inside_the_company(anon):
    import json
    from starlette.websockets import WebSocketDisconnect
    a, ra = signup(anon, "ada@example.com")
    with anon.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"token": "nope"}))
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()
    from app.runtime import hub
    with anon.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"token": ra["token"]}))
        ws.send_text("ping")
        import time
        for _ in range(50):
            if hub.clients:
                break
            time.sleep(0.05)
        assert len(hub.clients) == 1 and len(hub.active()) == 1
    for _ in range(50):
        if not hub.clients:
            break
        time.sleep(0.05)
    assert not hub.clients


def test_a_restart_keeps_driver_and_customer_logins_pointing_at_the_same_people(anon):
    owner, _ = signup(anon, "ada@example.com")
    fleet = owner.get("/api/fleet").json()["drivers"]
    drv = fleet[3]
    cust = owner.get("/api/meta").json()["customers"][2]
    d, _ = signup(browser(anon), "driver@example.com", invite=owner.post("/api/team/invites", json={"role": "driver", "driver_id": drv["id"]}).json()["code"])
    c, _ = signup(browser(anon), "cust@example.com", invite=owner.post("/api/team/invites", json={"role": "customer", "customer_id": cust["id"]}).json()["code"])
    link = sign_in(browser(anon), owner.post("/api/team/preview", json={"role": "customer", "customer_id": cust["id"]}).json())
    assert link.get("/api/portal/me").status_code == 200
    # another company makes rows in between, so the reloaded rows get different ids
    signup(browser(anon), "bob@example.com", company="Bolt Freight")
    assert owner.post("/api/sim/reset", json={}).status_code == 200
    by_code = {x["code"]: x for x in owner.get("/api/fleet").json()["drivers"]}
    new_cust = [x for x in owner.get("/api/meta").json()["customers"] if x["name"] == cust["name"]][0]
    assert by_code[drv["code"]]["id"] != drv["id"]
    assert d.get("/api/auth/me").json()["user"]["driver_id"] == by_code[drv["code"]]["id"]
    assert c.get("/api/auth/me").json()["user"]["customer_id"] == new_cust["id"]
    assert c.get("/api/portal/me").json()["customer"]["name"] == cust["name"]
    assert link.get("/api/portal/me").status_code == 401  # hand-out links end with the carrier they were made for


def test_what_if_runs_belong_to_the_company_that_started_them(anon, tmp_path, monkeypatch):
    from app import db as dbm
    from app import models as M
    from app import tenant
    from app.lab.jobs import lab
    a, _ = signup(anon, "ada@example.com")
    b, _ = signup(browser(anon), "bob@example.com", company="Bolt Freight")
    with tenant.system(), dbm.session_scope() as db:
        ca, _cb = list(db.scalars(select(M.Company.id).order_by(M.Company.id)))
    monkeypatch.setattr(lab, "root", tmp_path)
    monkeypatch.setattr(lab, "_loaded", False)
    monkeypatch.setattr(lab, "runs", {})
    monkeypatch.setattr(lab, "_examples", True, raising=False)
    lab._load()
    run = {"id": "runofa", "created": "2026-12-24T00:00:00+00:00", "status": "done", "shock": {"type": "storm"}, "shock_text": "", "policies": ["optimizer"],
           "worlds": 1, "seed": 7, "days": 2, "objective": None, "arms": [], "summary": None, "error": "", "version": lab.version, "company_id": ca}
    lab.runs["runofa"] = run
    assert [r["id"] for r in a.get("/api/lab/runs").json()] == ["runofa"]
    assert a.get("/api/lab/runs/runofa").status_code == 200
    assert b.get("/api/lab/runs").json() == []
    assert b.get("/api/lab/runs/runofa").status_code == 404
    assert b.delete("/api/lab/runs/runofa").status_code == 404
    assert "runofa" in lab.runs
    assert a.delete("/api/lab/runs/runofa").status_code == 200
