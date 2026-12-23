import os
import sys

os.environ.setdefault("TMS_AUTOSTART", "0")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from app import db as dbm
    from app import main
    from app.geo import graph

    dbm.rebind("sqlite://")
    main.init_db(reset=True)
    graph().set_closed(set())
    with TestClient(main.app) as c:
        yield c
