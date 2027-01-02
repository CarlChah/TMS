"""The desktop app's side of the API: serving the screens itself, staying on one computer, keeping a demo."""
import asyncio
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth, config, desktop, tenant, webapp
from app import db as dbm
from app import models as M
from app.carrier import utcnow


@pytest.fixture()
def site(tmp_path: Path) -> Path:
    """A folder shaped like what `npm run build:desktop` writes."""
    files = {
        "index.html": "<h1>home</h1>", "orders.html": "<h1>orders</h1>", "orders.txt": "orders data", "404.html": "<h1>no such page</h1>",
        "portal.html": "<h1>portal</h1>", "portal/quote.html": "<h1>quote</h1>", "portal/shipments/_.html": "<h1>one shipment</h1>",
        "portal/shipments/_.txt": "shipment data", "track/_.html": "<h1>tracking</h1>", "track/_.txt": "tracking data",
        "_next/static/chunks/app.js": "console.log(1)", "fonts/fonts.css": "@font-face{}", "driver.webmanifest": "{}", "geo/states.json": "{}",
    }
    for name, text in files.items():
        f = tmp_path / "web" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    (tmp_path / "secret.txt").write_text("not for serving")
    return tmp_path / "web"


@pytest.fixture()
def web(site: Path) -> TestClient:
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"ok": True}

    assert webapp.attach(app, site) is True
    assert webapp.attach(app, site) is True  # asking twice adds it once
    assert sum(1 for r in app.router.routes if getattr(r, "name", "") == "web-files") == 1
    return TestClient(app)


def test_pages_are_served_by_their_address(web):
    assert "home" in web.get("/").text
    assert "orders" in web.get("/orders").text
    assert web.get("/orders?status=booked").status_code == 200
    assert "quote" in web.get("/portal/quote").text
    assert web.get("/orders.txt").text == "orders data"
    r = web.get("/orders")
    assert r.headers["content-type"].startswith("text/html") and r.headers["cache-control"] == "no-cache"


def test_files_get_the_right_type_and_fingerprinted_ones_are_kept(web):
    js = web.get("/_next/static/chunks/app.js")
    assert js.headers["content-type"].startswith("text/javascript") and "immutable" in js.headers["cache-control"]
    assert web.get("/fonts/fonts.css").headers["content-type"].startswith("text/css")
    assert web.get("/driver.webmanifest").headers["content-type"] == "application/manifest+json"
    assert web.get("/geo/states.json").headers["content-type"] == "application/json"


def test_a_changing_address_gets_the_prepared_page(web):
    assert "tracking" in web.get("/track/AbC-123_x").text
    assert web.get("/track/AbC-123_x.txt").text == "tracking data"
    assert "one shipment" in web.get("/portal/shipments/718").text
    assert web.get("/portal/shipments/718.txt").text == "shipment data"
    # only where a page was prepared for it
    assert web.get("/orders/718").status_code == 404


def test_the_api_still_answers_and_its_misses_stay_json(web):
    assert web.get("/api/health").json() == {"ok": True}
    miss = web.get("/api/nothing-here")
    assert miss.status_code == 404 and miss.json() == {"detail": "Not found"}
    assert web.post("/orders").status_code == 405


def test_unknown_pages_and_files_outside_the_folder(web):
    r = web.get("/no-such-page")
    assert r.status_code == 404 and "no such page" in r.text
    for sneaky in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/track/../../secret.txt", "/a/%2e%2e/%2e%2e/secret.txt"):
        assert "not for serving" not in web.get(sneaky).text


def test_attach_needs_built_screens(tmp_path):
    assert webapp.attach(FastAPI(), "") is False
    with pytest.raises(RuntimeError, match="build:desktop"):
        webapp.attach(FastAPI(), tmp_path)


def _ask(guard, headers: dict, kind: str = "http") -> int:
    """The status the guard answers with, or 200 when it lets the request through."""
    sent = []

    async def send(message):
        sent.append(message)

    scope = {"type": kind, "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}
    asyncio.run(guard(scope, None, send))
    first = sent[0]
    return first.get("status", 403 if first["type"] == "websocket.close" else 0)


def test_only_this_computers_own_app_is_answered():
    guard = desktop.LocalOnly(_through, 47815)
    ok = {"Host": "127.0.0.1:47815"}
    assert _ask(guard, ok) == 200
    assert _ask(guard, {**ok, "Origin": "http://127.0.0.1:47815"}) == 200
    assert _ask(guard, {"Host": "localhost:47815"}) == 200
    # a web page somewhere else, reaching in through the person's browser
    assert _ask(guard, {**ok, "Origin": "https://example.com"}) == 403
    assert _ask(guard, {**ok, "Origin": "null"}) == 403
    assert _ask(guard, {**ok, "Origin": "http://127.0.0.1:3000"}) == 403
    # a made-up name pointed at this computer
    assert _ask(guard, {"Host": "evil.example:47815"}) == 403
    assert _ask(guard, {}) == 403
    assert _ask(guard, {**ok, "Origin": "https://example.com"}, kind="websocket") == 403


async def _through(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})


def test_settings_point_at_the_computer(tmp_path, monkeypatch):
    for k in ("TMS_DESKTOP", "DATABASE_URL", "TMS_WEB_DIR", "TMS_LAB_DIR", "TMS_CACHE_DIR", "TMS_CORS", "TMS_SIGN_IN_MIN_DAYS", "TMS_GUEST_IDLE_HOURS"):
        monkeypatch.setenv(k, "before")
    data = tmp_path / "My Data"
    desktop.configure(data, tmp_path / "web", 47815)
    assert data.is_dir() and os.environ["TMS_DESKTOP"] == "1"
    assert os.environ["DATABASE_URL"] == "sqlite:///" + (data / "tms.db").resolve().as_posix()
    assert os.environ["TMS_LAB_DIR"].startswith(str(data)) and os.environ["TMS_CORS"] == "http://127.0.0.1:47815"
    assert float(os.environ["TMS_GUEST_IDLE_HOURS"]) > 24 * 365 and float(os.environ["TMS_SIGN_IN_MIN_DAYS"]) > 365


def test_one_copy_per_data_folder(tmp_path):
    first = desktop.hold_lock(tmp_path)
    assert first is not None
    if os.name != "nt":  # on POSIX a second lock from the same process is only refused through another open file, as here
        assert desktop.hold_lock(tmp_path) is None
    first.close()
    again = desktop.hold_lock(tmp_path)
    assert again is not None
    again.close()


def test_no_screens_is_said_plainly(tmp_path, capsys):
    assert desktop.main(["--web-dir", str(tmp_path / "missing"), "--data-dir", str(tmp_path / "data")]) == 2
    assert "build:desktop" in capsys.readouterr().err


def test_the_program_can_check_it_has_everything(monkeypatch, capsys):
    for k in ("TMS_AUTOSTART", "DATABASE_URL", "TMS_WEB_DIR"):
        monkeypatch.setenv(k, os.environ.get(k, ""))  # the check sets these for itself; put them back afterwards
    assert desktop.main(["--check"]) == 0
    said = capsys.readouterr().out
    assert said.startswith("ok: ") and all(name in said for name in ("highspy", "ortools.constraint_solver.pywrapcp", "app.main", "app.lab.worker"))


def test_lab_worker_command_from_source_and_packaged(monkeypatch, tmp_path):
    from app.lab import jobs
    spec, out = tmp_path / "a.spec.json", tmp_path / "a.json"
    assert jobs.worker_command(spec, out)[1:] == ["-m", "app.lab.worker", str(spec), str(out)]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert jobs.worker_command(spec, out) == [sys.executable, "--lab-worker", str(spec), str(out)]


def test_a_desktop_demo_goes_when_left_and_stays_otherwise(anon, monkeypatch):
    """Online, a demo is removed after a day unused. On a person's own computer it stays, until they leave it."""
    monkeypatch.setattr(config, "GUEST_IDLE_HOURS", 24 * 3650)
    kept = anon.post("/api/auth/guest").json()
    left = anon.post("/api/auth/guest").json()
    with tenant.system(), dbm.session_scope() as db:
        for co in db.scalars(select(M.Company)):
            co.last_seen = utcnow() - timedelta(days=90)  # three months unopened
    assert anon.post("/api/auth/logout", headers={"Authorization": "Bearer " + left["token"]}).status_code == 200

    def companies() -> set[str]:
        with tenant.system(), dbm.session_scope() as db:
            return {c.public_id for c in db.scalars(select(M.Company))}

    # not the desktop app: leaving changes nothing until the idle time is up
    with tenant.writing(), dbm.session_scope() as db:
        auth.sweep(db)
    assert {kept["company"]["public_id"], left["company"]["public_id"]} <= companies()
    monkeypatch.setattr(config, "DESKTOP", True)
    with tenant.writing(), dbm.session_scope() as db:
        auth.sweep(db)
    now = companies()
    assert kept["company"]["public_id"] in now and left["company"]["public_id"] not in now
    assert anon.get("/api/auth/me", headers={"Authorization": "Bearer " + kept["token"]}).status_code == 200


def test_on_the_desktop_a_sign_in_lasts(anon, monkeypatch):
    """Online a sign-in ends after 30 days (7 for a demo). On a person's own computer they stay signed in, while a
    link made to look at the TMS as a driver or customer keeps its one day."""
    def days_left(token: str) -> float:
        with tenant.system(), dbm.session_scope() as db:
            s = db.scalar(select(M.AuthSession).where(M.AuthSession.id == auth.token_id(db, token)))
            return (s.expires - utcnow()).total_seconds() / 86400

    online = anon.post("/api/auth/guest").json()["token"]
    assert 6.9 < days_left(online) < 7.1
    monkeypatch.setattr(config, "SIGN_IN_MIN_DAYS", desktop.LONG_DAYS)
    here = anon.post("/api/auth/guest").json()["token"]
    assert days_left(here) > 3000
    account = anon.post("/api/auth/signup", json={"name": "Ada", "email": "ada@example.com", "password": "a long password 1", "company": "Ada Freight"})
    assert account.status_code == 200, account.text
    assert days_left(account.json()["token"]) > 3000
    head = {"Authorization": "Bearer " + here}
    driver = anon.get("/api/fleet", headers=head).json()["drivers"][0]
    link = anon.post("/api/team/preview", headers=head, json={"role": "driver", "driver_id": driver["id"]})
    assert link.status_code == 200, link.text
    with tenant.system(), dbm.session_scope() as db:
        s = db.scalar(select(M.AuthSession).where(M.AuthSession.label == "preview link").order_by(M.AuthSession.id.desc()))
        assert 0.9 < (s.expires - utcnow()).total_seconds() / 86400 < 1.1
