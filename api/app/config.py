"""Settings, read from the environment."""
from __future__ import annotations

import os
from datetime import datetime

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./tms.db")
SEED = int(os.environ.get("TMS_SEED", "7"))
NETWORK = os.environ.get("TMS_NETWORK", "regional")  # regional | national: the size of the sample carrier
# The demo's first morning, in network time (US Eastern). A Monday.
SIM_START = datetime.fromisoformat(os.environ.get("TMS_SIM_START", "2027-01-11T04:00:00"))
SIM_DAYS = int(os.environ.get("TMS_SIM_DAYS", "14"))
AUTOSTART = os.environ.get("TMS_AUTOSTART", "1") == "1"
def _origin(o: str) -> str:
    o = o.strip().rstrip("/")
    return o if o == "*" or "://" in o else "https://" + o  # a bare host name, as a hosting service hands it over


# Which web addresses may call the API from a browser. "*" (any) suits a laptop; online it is the web app's address.
CORS_ORIGINS = [_origin(o) for o in os.environ.get("TMS_CORS", "*").split(",") if o.strip()]
DEMO_COMPANY = "GehirnTruckOp"
# Names the sample carrier had before; companies still carrying one are renamed when the API starts.
FORMER_DEMO_COMPANIES = ("Harborline Freight",)
# Accounts and hosting
THROTTLE = os.environ.get("TMS_THROTTLE", "1") == "1"  # slow down password guessing; tests turn it off
MAX_GUESTS = int(os.environ.get("TMS_MAX_GUESTS", "150"))  # try-the-demo companies kept at once
GUEST_IDLE_HOURS = float(os.environ.get("TMS_GUEST_IDLE_HOURS", "24"))  # a guest demo nobody opened for this long is removed
IDLE_PAUSE_SECONDS = float(os.environ.get("TMS_IDLE_PAUSE_SECONDS", "120"))  # a company's clock waits when nobody has it open
BACKGROUND_CLOCK = os.environ.get("TMS_BACKGROUND_CLOCK", "1") == "1"  # tests turn it off and step the clock themselves
SESSION_DAYS = float(os.environ.get("TMS_SESSION_DAYS", "30"))  # how long a sign-in lasts
GUEST_DAYS = float(os.environ.get("TMS_GUEST_DAYS", "7"))  # how long the sign-in of a try-the-demo visitor lasts
# One program for the whole TMS (the desktop app, see app/desktop.py and app/webapp.py)
WEB_DIR = os.environ.get("TMS_WEB_DIR", "").strip()  # a folder of built screens for the API to serve itself; empty: it serves only the API
DESKTOP = os.environ.get("TMS_DESKTOP", "0") == "1"  # running as the desktop app, on the person's own computer
