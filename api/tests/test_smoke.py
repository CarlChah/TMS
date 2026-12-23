def test_boot_and_run(client):
    assert client.get("/api/health").json()["ok"]
    m = client.get("/api/meta").json()
    assert m["company"] == "Harborline Freight" and len(m["terminals"]) == 12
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
