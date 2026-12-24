def test_boot_and_run(client):
    assert client.get("/api/health").json()["ok"]
    m = client.get("/api/meta").json()
    assert m["company"] == "GehirnTruckOp" and len(m["terminals"]) == 12
    r = client.post("/api/sim/step", json={"minutes": 600})
    assert r.status_code == 200, r.text
    for path in ["/api/live", "/api/orders", "/api/trips", "/api/dispatch/board", "/api/fleet", "/api/plans", "/api/planning/ltl", "/api/planning/models",
                 "/api/planning/problem", "/api/signals", "/api/alerts?status=all", "/api/events", "/api/analytics/overview", "/api/analytics/daily",
                 "/api/analytics/service", "/api/analytics/finance", "/api/invoices", "/api/settlements", "/api/locations"]:
        r = client.get(path)
        assert r.status_code == 200, (path, r.text[:300])
    p = client.post("/api/planning/ftl/run", json={"objective": {"primary": "emissions"}}).json()
    assert p["solve_status"] in ("optimal", "feasible")
    assert client.post(f"/api/plans/{p['id']}/commit").status_code == 200
    assert client.post("/api/planning/ftl/frontier", json={}).status_code == 200
    for s in client.get("/api/meta").json()["scenarios"]:
        r = client.post("/api/signals/scenario", json={"name": s["id"]})
        assert r.status_code in (200, 400), (s, r.text)
    assert client.post("/api/sim/step", json={"minutes": 900}).status_code == 200
    o = client.get("/api/orders?limit=5").json()["orders"][0]
    assert client.get(f"/api/orders/{o['id']}").status_code == 200
    t = client.get("/api/trips?limit=3").json()[0]
    assert client.get(f"/api/trips/{t['id']}").status_code == 200


def test_saved_sample_company_takes_the_new_name(client):
    """A company created while the sample carrier had its old name is renamed at startup; a company's own name is kept."""
    from sqlalchemy import select, update

    from app import config, main
    from app import db as dbm
    from app import models as M

    with dbm.engine.begin() as con:
        con.execute(update(M.Company).values(name=config.FORMER_DEMO_COMPANIES[0]))
        con.execute(M.Company.__table__.insert().values(name="Lone Star Haulage", account_name="Lone Star Haulage", kind="account", settings={}, public_id="keepme123",
                                                        created=main.carrier.utcnow(), last_seen=main.carrier.utcnow()))
    main._rename_sample_carrier()
    with dbm.engine.connect() as con:
        names = set(con.execute(select(M.Company.name)).scalars())
    assert names == {config.DEMO_COMPANY, "Lone Star Haulage"}
