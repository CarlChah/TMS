"""Measure learned arrival times against the plain estimate on trips the method has not seen.

    python scripts/eta_study.py [--seed 7] [--days 28] [--network regional] [--out result.json]

Runs the sample carrier for ``days`` days in a private in-memory database with learning switched on.
Every arrival time the system shows is stored before the truck arrives (table ``eta_check``) and marked
afterwards, so all figures are forecasts of arrivals that had not happened. The run is reported in two
halves: the first while history builds up from nothing, the second once there are two weeks behind it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

os.environ.setdefault("TMS_AUTOSTART", "0")
os.environ.setdefault("TMS_BACKGROUND_CLOCK", "0")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--days", type=int, default=28)
    ap.add_argument("--network", default="regional")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    from datetime import timedelta

    from sqlalchemy import select

    from app import carrier, eta, importer, seed, tenant
    from app import db as dbm
    from app import models as M
    from app import services as S
    from app.sim.engine import engine

    dbm.rebind("sqlite://")
    dbm.Base.metadata.drop_all(dbm.engine)
    dbm.Base.metadata.create_all(dbm.engine)
    ds = seed.generate(a.seed, days=a.days, network=a.network)
    with tenant.system(), dbm.session_scope() as db:
        cid = carrier.blank_company(db).id
    t0 = time.time()
    with tenant.use(cid):
        with dbm.session_scope() as db:
            importer.load_dataset(db, ds, company=db.get(M.Company, cid))
            start = S.sim(db).start
        engine.reset_cache()
        for day in range(a.days + 2):
            with dbm.session_scope() as db:
                engine.advance(db, 1440)
            print(f"day {day + 1}/{a.days + 2}  {time.time() - t0:.0f}s", file=sys.stderr, flush=True)
        with dbm.session_scope() as db:
            half = start + timedelta(days=a.days // 2)
            rows = db.scalars(select(M.EtaCheck).where(M.EtaCheck.actual.is_not(None), M.EtaCheck.history > 0)).all()
            m = eta.load(db)
            out = {"seed": a.seed, "days": a.days, "network": a.network, "legs": m.n_legs, "forecasts_marked": len(rows),
                   "whole_run": eta.score(rows), "first_half": eta.score([r for r in rows if r.made < half]),
                   "second_half": eta.score([r for r in rows if r.made >= half]), "lessons": m.lessons(12)}
            if a.out:
                import csv
                trips = {s_.id: (s_.trip.number, s_.seq, s_.kind) for s_ in db.scalars(select(M.Stop))}
                with open(a.out + ".csv", "w", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["kind", "bucket", "made", "base", "learned", "actual", "eb", "el", "history", "trip", "seq", "stop_kind"])
                    for r in rows:
                        w.writerow([r.trip_kind, r.bucket, r.made, r.base, r.learned, r.actual, round((r.actual - r.base).total_seconds() / 60, 1),
                                    round((r.actual - r.learned).total_seconds() / 60, 1), r.history, *trips.get(r.stop_id, ("", "", ""))])
    text = json.dumps(out, indent=1)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text)

    def line(name, s):
        if not s.get("n"):
            return
        print(f"{name:26s} n={s['n']:5d} avg miss {s['base_mae']:6.1f}->{s['learned_mae']:6.1f} ({s['gain_pct']:+.0f}%) typical {s['base_typical']:5.1f}->{s['learned_typical']:5.1f} "
              f">2h {s['base_over_2h']:3d}->{s['learned_over_2h']:3d} bias {s['base_bias']:+6.1f}->{s['learned_bias']:+6.1f} in15 {s['base_within_15']:.0f}%->{s['learned_within_15']:.0f}% "
              f"range holds {s['inside_pct']}% of {s['ranged']}, {s['width_min']} wide")

    for part in ("whole_run", "first_half", "second_half"):
        print(f"\n== {part.replace('_', ' ')}")
        line("all", out[part]["all"])
        for r in out[part]["by_kind"]:
            line(r["label"], r)
        for r in out[part]["by_bucket"]:
            line(r["label"], r)
    print("\nLearned:")
    for l in out["lessons"]:
        print(f"  {l['text']}  (from {l['n']} observations)")


if __name__ == "__main__":
    main()
