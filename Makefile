# Run without Docker: `make setup` once, then `make api` and `make web` in two terminals.
PY ?= python3
VENV ?= .venv

.PHONY: setup api web test demo-reset docker roadgraph

setup:
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -r api/requirements-dev.txt -e optimizer
	cd web && npm ci

api:
	cd api && ../$(VENV)/bin/uvicorn app.main:app --port 8000

web:
	cd web && npm run dev

test:
	cd api && ../$(VENV)/bin/pytest -q
	cd optimizer && ../$(VENV)/bin/pytest -q
	cd web && npm run typecheck

demo-reset:
	curl -s -X POST localhost:8000/api/sim/reset -H 'content-type: application/json' -d '{}'

docker:
	docker compose up --build

# Rebuild the bundled highway graph from Natural Earth (only needed if you change the map).
roadgraph:
	cd api && ../$(VENV)/bin/python scripts/build_roadgraph.py
