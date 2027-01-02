"""One arm of a lab comparison, run start to finish in its own process.

    python -m app.lab.worker spec.json result.json

The spec names the seed, who plans the truckloads, and the shock (or none). Progress is
written beside the result as ``result.json.progress`` so the API can show a bar.
"""
from __future__ import annotations

import json
import os
import sys
import traceback


def run(spec: dict, progress=None) -> dict:
    from .. import db as dbm
    from .. import importer, seed
    from .. import models as M
    from .. import services as S
    from ..geo import graph
    from ..sim.engine import engine
    from . import metrics
    from .world import LabProvider, apply_surge

    from .. import carrier, tenant

    dbm.rebind("sqlite://")
    dbm.Base.metadata.drop_all(dbm.engine)
    dbm.Base.metadata.create_all(dbm.engine)
    shock = spec.get("shock")
    days = int(spec.get("days", 14))
    if spec.get("dataset_path"):
        # the company's own carrier, as it was first loaded; a shorter run keeps only the orders picked up inside it
        from datetime import timedelta

        from .. import workbook

        with open(spec["dataset_path"]) as f:
            ds = workbook.from_json(json.load(f))
        days = min(days, int(ds.get("days") or days))
        end = ds["start"].replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=days)
        ds["orders"] = [o for o in ds["orders"] if o["pickup_open"] < end]
        ds["days"] = days
    else:
        ds = seed.generate(int(spec["seed"]), days=days)
    extra = apply_surge(ds, shock) if shock and shock["type"] == "surge" else 0
    # This process has a database of its own with one company in it: the carrier being tested.
    with tenant.system(), dbm.session_scope() as db:
        cid = carrier.blank_company(db).id
    with tenant.use(cid):
        with dbm.session_scope() as db:
            importer.load_dataset(db, ds, company=db.get(M.Company, cid))
            st = S.sim(db)
            settings = {**st.settings, "ftl_policy": spec.get("policy", "optimizer"), "autopilot": True,
                        "learned_eta": False}  # the lab compares planners; arrival times stay on the plain estimate in every arm
            if spec.get("objective"):
                settings["objective"] = spec["objective"]
            st.settings = settings
        engine.reset_cache()
        graph().set_closed(set())
        engine.provider = LabProvider(int(spec["seed"]), int(spec.get("noise_seed", 0)), shock, float(spec.get("background", 1.0)))
        total = days + 2  # two more days so the last loads deliver and bill
        for day in range(total):
            with dbm.session_scope() as db:
                engine.advance(db, 1440)
            if progress:
                progress(day + 1, total)
        with dbm.session_scope() as db:
            out = metrics.score(db)
    out["surge_loads"] = extra
    return out


def solver_stats() -> dict:
    """What HiGHS did in this process: models solved, seconds spent, and how many ran into their time limit."""
    from tms_optimizer import lp

    return {k: (round(v, 1) if isinstance(v, float) else v) for k, v in lp.STATS.items()}


def benchmark(days: int = 1, profile: bool = True) -> int:
    """Time one optimizer run of the sample carrier on this computer and show where the time goes.

        python -m app.desktop --lab-benchmark        (or the packaged program with the same option)

    The what-if lab's speed differs a great deal between computers and systems; this is how to find out why.
    """
    import cProfile
    import io
    import pstats
    import time

    spec = {"seed": int(os.environ.get("TMS_SEED", "7")), "noise_seed": 0, "policy": "optimizer", "days": days, "shock": None}
    started = time.time()
    cpu = time.process_time()

    def progress(day: int, total: int) -> None:
        print(f"simulated day {day} of {total} done at {time.time() - started:.1f} s (processor time {time.process_time() - cpu:.1f} s)", flush=True)

    prof = cProfile.Profile()
    if profile:
        prof.enable()
    run(spec, progress)
    prof.disable()
    print(f"total {time.time() - started:.1f} s, processor time {time.process_time() - cpu:.1f} s, {os.cpu_count()} processors, {sys.platform}, "
          f"solver threads {os.environ.get('TMS_SOLVER_THREADS') or 'default'}, HiGHS {solver_stats()}", flush=True)
    if profile:
        for order, rows in (("cumulative", 40), ("tottime", 30)):
            text = io.StringIO()
            pstats.Stats(prof, stream=text).strip_dirs().sort_stats(order).print_stats(rows)
            print(text.getvalue(), flush=True)
    return 0


def main(argv: list[str]) -> int:
    spec_path, out_path = argv[1], argv[2]
    with open(spec_path) as f:
        spec = json.load(f)

    def progress(day: int, total: int) -> None:
        # Only a note for the screen's progress bar. On Windows a file cannot be replaced at the instant another
        # process is reading it, and a missed note must not cost the whole run.
        try:
            tmp = out_path + ".progress.tmp"
            with open(tmp, "w") as f:
                json.dump({"day": day, "days": total}, f)
            os.replace(tmp, out_path + ".progress")
        except OSError:
            pass

    import time

    started, cpu = time.time(), time.process_time()
    try:
        result = {"ok": True, "metrics": run(spec, progress)}
    except Exception as e:  # the parent shows the reason
        result = {"ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-2000:]}
    # How long it took, and how much of that the processor was really working on it. A wide gap between the two
    # means the computer was busy with something else.
    result["seconds"], result["cpu_seconds"] = round(time.time() - started, 1), round(time.process_time() - cpu, 1)
    result["solver"] = solver_stats()
    tmp = out_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(result, f)
    os.replace(tmp, out_path)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    os.environ["TMS_AUTOSTART"] = "0"
    sys.exit(main(sys.argv))
