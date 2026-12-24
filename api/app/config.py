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
CORS_ORIGINS = [o for o in os.environ.get("TMS_CORS", "*").split(",") if o]
DEMO_COMPANY = "Harborline Freight"
