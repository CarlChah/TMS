"""Real weather alerts: parsing the weather service's answer, lining it up with the simulated clock, slowing trucks."""
import urllib.error
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

NOW = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
ZONE = "https://api.weather.gov/zones/forecast/PAZ036"
BOSTON = (-71.06, 42.36)
HARRISBURG = (-76.88, 40.27)
DALLAS = (-96.8, 32.78)


def square(lon, lat, d=0.6):
    return [[[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d], [lon - d, lat - d]]]


def alert(aid, event, hours, geometry=None, zones=(), ugc=("MAZ014",), refs=(), mtype="Alert", onset_h=-1.0, area="Suffolk; Eastern Norfolk"):
    iso = lambda h: (NOW + timedelta(hours=h)).isoformat()
    return {"id": f"https://api.weather.gov/alerts/{aid}", "type": "Feature", "geometry": geometry,
            "properties": {"@id": f"https://api.weather.gov/alerts/{aid}", "id": aid, "areaDesc": area, "geocode": {"UGC": list(ugc)},
                           "affectedZones": list(zones), "references": [{"identifier": r} for r in refs], "onset": iso(onset_h), "expires": iso(hours),
                           "ends": iso(hours), "status": "Actual", "messageType": mtype, "severity": "Severe", "event": event,
                           "senderName": "NWS Boston/Norton MA", "headline": f"{event} until later"}}


class Service:
    """Stands in for api.weather.gov."""

    def __init__(self, features):
        self.features = features
        self.calls = []
        self.down = False

    def __call__(self, url):
        self.calls.append(url)
        if self.down:
            raise urllib.error.URLError("no route")
        if "/alerts/active" in url:
            return {"type": "FeatureCollection", "features": self.features}
        if url == ZONE:
            return {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [square(*HARRISBURG)]}, "properties": {"id": "PAZ036"}}
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)


@pytest.fixture()
def wx(client, tmp_path):
    from app.sim import weather

    svc = Service([
        alert("urn:storm", "Winter Storm Warning", 6, {"type": "Polygon", "coordinates": square(*BOSTON)}),
        alert("urn:fog", "Dense Fog Advisory", 3, None, zones=[ZONE], ugc=("PAZ036",), area="Dauphin"),
        alert("urn:marine", "Small Craft Advisory", 6, {"type": "Polygon", "coordinates": square(*BOSTON)}),
        alert("urn:cancelled", "Blizzard Warning", 6, {"type": "Polygon", "coordinates": square(*DALLAS)}, mtype="Cancel"),
        alert("urn:over", "Ice Storm Warning", -1, {"type": "Polygon", "coordinates": square(*DALLAS)}),
        alert("urn:alaska", "Winter Storm Warning", 6, {"type": "Polygon", "coordinates": square(-150.0, 61.0)}, ugc=("AKZ101",)),
    ])
    client.patch("/api/sim/settings", json={"random_signals": False})  # only real weather moves speeds in these tests
    clock = SimpleNamespace(now=NOW)
    old = weather.feed
    feed = weather.use(weather.NwsFeed(fetch=svc, clock=lambda: clock.now, cache_dir=str(tmp_path), background=False))
    yield SimpleNamespace(svc=svc, feed=feed, clock=clock, client=client, weather=weather)
    weather.use(old)


def real(client):
    return [s for s in client.get("/api/signals").json() if s["source"] == "nws"]


def mph(lonlat):
    from app import db as dbm
    from app import services as S
    from app.sim.engine import engine

    with dbm.session_scope() as db:
        return engine.speed(SimpleNamespace(kind="ftl"), -1, lonlat[0], lonlat[1], S.costs(db))[0]


def test_off_by_default_and_never_calls_the_service(wx):
    assert wx.client.get("/api/sim").json()["settings"]["real_weather"] is False
    wx.client.post("/api/sim/step", json={"minutes": 30})
    assert wx.svc.calls == [] and real(wx.client) == []
    assert wx.client.get("/api/weather").json()["enabled"] is False
    assert wx.client.post("/api/weather/refresh").status_code == 400
    assert wx.client.patch("/api/sim/settings", json={"real_weather": "yes"}).status_code == 400


def test_only_alerts_that_slow_trucks_here_are_kept(wx):
    wx.feed.refresh()
    assert sorted(a.event for a in wx.feed.alerts.values()) == ["Dense Fog Advisory", "Winter Storm Warning"]
    assert "area=" in wx.svc.calls[0] and ZONE in wx.svc.calls
    st = wx.feed.status()
    assert st["alerts_in_feed"] == 6 and st["alerts_relevant"] == 2 and st["outlines_loading"] == 0 and st["error"] == ""
    # the zone outline is remembered on disk, so the next start does not ask for it again
    again = wx.weather.NwsFeed(fetch=wx.svc, clock=lambda: NOW, cache_dir=wx.feed.cache_dir, background=False)
    n = len(wx.svc.calls)
    again.refresh()
    assert len(wx.svc.calls) == n + 1


def test_real_alerts_become_signals_and_slow_trucks_inside_their_outline(wx):
    base_boston, base_pa, base_dallas = mph(BOSTON), mph(HARRISBURG), mph(DALLAS)
    wx.client.patch("/api/sim/settings", json={"real_weather": True})
    wx.feed.refresh()
    t0 = datetime.fromisoformat(wx.client.get("/api/sim").json()["now"])
    wx.client.post("/api/sim/step", json={"minutes": 10})
    sigs = {s["data"]["event"]: s for s in real(wx.client)}
    assert set(sigs) == {"Winter Storm Warning", "Dense Fog Advisory"}
    storm = sigs["Winter Storm Warning"]
    assert storm["kind"] == "weather" and storm["label"].startswith("Winter Storm Warning: Suffolk")
    # six real hours left means six hours on the simulated clock, from when it was picked up
    lasted = (datetime.fromisoformat(storm["end"]) - t0).total_seconds() / 3600
    assert 5.9 < lasted < 6.3
    assert mph(BOSTON) == pytest.approx(base_boston * 0.55)
    assert mph(HARRISBURG) == pytest.approx(base_pa * 0.8)  # the fog advisory came with zones, not its own outline
    assert mph(DALLAS) == base_dallas
    assert mph((BOSTON[0] + 1.0, BOSTON[1])) == mph(DALLAS)  # just outside the outline
    w = wx.client.get("/api/weather").json()
    assert w["enabled"] and w["applied"] == 2 and len(w["outlines"]["features"]) == 2
    live = [s for s in wx.client.get("/api/live").json()["signals"] if s["source"] == "nws"]
    assert len(live) == 2 and all(s["real"]["ends"] and s["real"]["event"] for s in live)
    assert any("Real weather alert" in e["message"] for e in wx.client.get("/api/events?limit=80").json())


def test_an_alert_runs_once_on_the_simulated_clock_unless_asked_again(wx):
    wx.client.patch("/api/sim/settings", json={"real_weather": True})
    wx.feed.refresh()
    wx.client.post("/api/sim/step", json={"minutes": 10})
    assert len(real(wx.client)) == 2
    wx.client.post("/api/sim/step", json={"minutes": 7 * 60})  # the clock runs past both alerts
    assert real(wx.client) == []
    wx.feed.refresh()  # still in effect in the real world: not applied twice
    wx.client.post("/api/sim/step", json={"minutes": 10})
    assert real(wx.client) == []
    assert wx.client.post("/api/weather/refresh").status_code == 200  # the dispatcher asks for today's weather again
    wx.client.post("/api/sim/step", json={"minutes": 10})
    assert len(real(wx.client)) == 2


def test_updates_extensions_and_cancellations_follow_the_weather_service(wx):
    wx.client.patch("/api/sim/settings", json={"real_weather": True})
    wx.feed.refresh()
    wx.client.post("/api/sim/step", json={"minutes": 10})
    before = {s["data"]["event"]: s for s in real(wx.client)}
    # the storm warning is reissued under a new id, three hours longer; the fog advisory is dropped
    wx.svc.features = [alert("urn:storm2", "Winter Storm Warning", 9, {"type": "Polygon", "coordinates": square(*BOSTON)}, refs=["urn:storm"])]
    wx.feed.refresh()
    wx.client.post("/api/sim/step", json={"minutes": 10})
    after = real(wx.client)
    assert [s["data"]["event"] for s in after] == ["Winter Storm Warning"]
    assert after[0]["id"] == before["Winter Storm Warning"]["id"]
    grew = datetime.fromisoformat(after[0]["end"]) - datetime.fromisoformat(before["Winter Storm Warning"]["end"])
    assert grew == timedelta(hours=3)
    assert mph(BOSTON) < mph(DALLAS) and mph(HARRISBURG) == mph(DALLAS)


def test_a_later_onset_waits_on_the_simulated_clock(wx):
    wx.svc.features = [alert("urn:later", "Ice Storm Warning", 8, {"type": "Polygon", "coordinates": square(*BOSTON)}, onset_h=2)]
    wx.client.patch("/api/sim/settings", json={"real_weather": True})
    wx.feed.refresh()
    wx.client.post("/api/sim/step", json={"minutes": 30})
    assert real(wx.client) == [] and mph(BOSTON) == mph(DALLAS)
    wx.client.post("/api/sim/step", json={"minutes": 120})
    assert len(real(wx.client)) == 1 and mph(BOSTON) == pytest.approx(mph(DALLAS) * 0.4)


def test_switching_off_removes_real_alerts_and_on_brings_them_back(wx):
    wx.client.patch("/api/sim/settings", json={"real_weather": True})
    wx.feed.refresh()
    wx.client.post("/api/sim/step", json={"minutes": 10})
    wx.client.patch("/api/sim/settings", json={"real_weather": False})
    wx.client.post("/api/sim/step", json={"minutes": 10})
    assert real(wx.client) == [] and mph(BOSTON) == mph(DALLAS)
    wx.client.patch("/api/sim/settings", json={"real_weather": True})
    wx.client.post("/api/sim/step", json={"minutes": 10})
    assert len(real(wx.client)) == 2


def test_an_unreachable_service_is_reported_and_nothing_breaks(wx):
    wx.svc.down = True
    wx.client.patch("/api/sim/settings", json={"real_weather": True})
    wx.feed.refresh()
    wx.client.post("/api/sim/step", json={"minutes": 30})
    w = wx.client.get("/api/weather").json()
    assert w["enabled"] and w["applied"] == 0 and "could not be reached" in w["error"]
    # it comes back: the alerts apply and the error clears
    wx.svc.down = False
    wx.feed.refresh()
    wx.client.post("/api/sim/step", json={"minutes": 10})
    assert len(real(wx.client)) == 2 and wx.client.get("/api/weather").json()["error"] == ""


def test_odd_answers_do_not_crash(wx):
    wx.svc.features = [None, {}, {"properties": {"event": "Winter Storm Warning"}}, {"properties": {"event": "Winter Storm Warning", "id": "x", "expires": "soon"}},
                       alert("urn:bad", "Winter Storm Warning", 4, {"type": "Polygon", "coordinates": [[["a", "b"]]]}),
                       alert("urn:ok", "High Wind Warning", 4, {"type": "GeometryCollection", "geometries": [{"type": "Polygon", "coordinates": square(*BOSTON)}]})]
    wx.client.patch("/api/sim/settings", json={"real_weather": True})
    wx.feed.refresh()
    wx.client.post("/api/sim/step", json={"minutes": 10})
    assert [s["data"]["event"] for s in real(wx.client)] == ["High Wind Warning"]


def test_outline_simplifying_keeps_the_shape():
    import math

    from app.sim.weather import Shape, outlines

    ring = [[-72 + math.cos(a / 400 * 2 * math.pi), 42 + math.sin(a / 400 * 2 * math.pi)] for a in range(400)]
    ring.append(ring[0])
    out = outlines({"type": "Polygon", "coordinates": [ring]})
    assert len(out) == 1 and 8 < len(out[0]) < 80
    sh = Shape.of(out)
    assert sh.covers(-72, 42) and sh.covers(-72.9, 42) and not sh.covers(-73.1, 42) and not sh.covers(-72.8, 42.8)
