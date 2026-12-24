import os
import sys

os.environ.setdefault("TMS_AUTOSTART", "0")
os.environ.setdefault("TMS_THROTTLE", "0")
os.environ.setdefault("TMS_BACKGROUND_CLOCK", "0")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest


@pytest.fixture()
def anon():
    """A browser that has not signed in, on an empty database."""
    from fastapi.testclient import TestClient

    from app import db as dbm
    from app import main

    dbm.rebind(os.environ.get("TMS_TEST_DATABASE_URL", "sqlite://"))
    main.init_db(reset=True)
    with TestClient(main.app) as c:
        yield c


def sign_in(c, reply):
    c.headers["Authorization"] = "Bearer " + reply["token"]
    return c


@pytest.fixture()
def client(anon):
    """A dispatcher's browser: signed in to a company that holds its own copy of the sample carrier."""
    r = anon.post("/api/auth/guest")
    assert r.status_code == 200, r.text
    return sign_in(anon, r.json())
