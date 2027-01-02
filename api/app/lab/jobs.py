"""Runs lab comparisons in the background and keeps their results.

A comparison is a grid of arms: every planning rule, with and without the shock, in one
or more worlds (a world is one draw of background weather, crashes and breakdowns). Each
arm is a worker process. Finished arms are kept on disk and reused, so the normal
fortnight is only ever simulated once per rule.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import config
from .catalog import POLICIES, SAMPLE, clean_shock, describe
from .summary import summarize

API_DIR = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def machine() -> dict:
    """What this server can spare: processor share and memory, read from the container's limits where there are any."""
    cores = float(os.cpu_count() or 1)
    quota = _read("/sys/fs/cgroup/cpu.max").split()
    if len(quota) == 2 and quota[0].isdigit() and int(quota[1]) > 0:
        cores = min(cores, int(quota[0]) / int(quota[1]))
    mem = None
    for f in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        v = _read(f)
        if v.isdigit() and int(v) < 1 << 50:
            mem = int(v) / 1e6
            break
    if os.environ.get("TMS_LAB_CORES"):
        cores = float(os.environ["TMS_LAB_CORES"])
    if os.environ.get("TMS_LAB_MEMORY_MB"):
        mem = float(os.environ["TMS_LAB_MEMORY_MB"])
    return {"cores": cores, "memory_mb": mem}


SERVER_MB = 350.0  # what the API itself needs left over


def arm_cost(tractors: int, orders: int, data_days: int, run_days: int, cores: float) -> tuple[float, float]:
    """Rough seconds and megabytes for one run, from measured runs of 62 and 198 trucks on one full core."""
    per_day = 0.18 * tractors + 0.05 * orders / max(1, data_days)
    return per_day * (run_days + 2) / min(1.0, max(0.02, cores)), 150.0 + 0.4 * tractors + 0.03 * orders


def source_hash() -> str:
    """Changes whenever the simulator or optimizer code changes, so stale results are never reused."""
    stamp = Path(__file__).resolve().parent / "source.hash"
    if getattr(sys, "frozen", False) and stamp.exists():
        # The desktop app is packaged without its source files; its build wrote the fingerprint beside the code.
        return stamp.read_text().strip()
    h = hashlib.sha1()
    roots = [API_DIR / "app"]
    try:
        import tms_optimizer
        roots.append(Path(tms_optimizer.__file__).resolve().parent)
    except Exception:
        pass
    for root in roots:
        for p in sorted(root.rglob("*.py")):
            if p.name in ("jobs.py", "routes.py", "summary.py", "main.py", "runtime.py", "glossary.py", "config.py", "db.py", "webapp.py", "desktop.py"):
                continue  # these cannot change what a run computes
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # on Windows, a worker must not flash a black console window


def worker_command(spec_path: Path, out: Path) -> list[str]:
    """How to start one worker process. From source that is Python running ``app.lab.worker``; the packaged desktop
    app has no separate Python, so it starts a second copy of itself in worker mode (see ``app/desktop.py``)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--lab-worker", str(spec_path), str(out)]
    return [sys.executable, "-m", "app.lab.worker", str(spec_path), str(out)]


class Lab:
    def __init__(self, root: str | None = None, workers: int | None = None):
        self.root = Path(root or os.environ.get("TMS_LAB_DIR") or (API_DIR / ".lab"))
        self.machine = machine()
        self.workers = workers or int(os.environ.get("TMS_LAB_WORKERS") or max(1, min(4, int(self.machine["cores"]) - 1)))
        self.max_minutes = float(os.environ.get("TMS_LAB_MAX_MINUTES") or 120)
        self.lock = threading.RLock()
        self.runs: dict[str, dict] = {}
        self.procs: dict[str, dict[str, subprocess.Popen]] = {}
        self.queue: list[str] = []
        self.thread: threading.Thread | None = None
        self.version = source_hash()
        self._loaded = False

    # ------------------------------------------------------------------ what a run would cost here
    def off(self) -> str:
        """Why new runs are not offered on this server, or an empty string when they are."""
        mode = (os.environ.get("TMS_LAB_RUNS") or "auto").lower()
        if mode == "off":
            return "New comparisons are switched off on this server. The saved examples still open."
        mem = self.machine["memory_mb"]
        if mode != "on" and mem is not None and mem < SERVER_MB + 250:
            return (f"This server has {mem:,.0f} MB of memory, which is not enough to replay a fortnight beside the live app. "
                    "The saved examples still open. Run the app on your own computer, or a larger server, to make new comparisons.")
        return ""

    def plan(self, carrier: dict, days: int, arms: int) -> dict:
        """How long a comparison of ``arms`` runs would take here, how many can go at once, and whether that is allowed."""
        secs, mb = arm_cost(carrier["tractors"], carrier["orders"], carrier["days"], days, self.machine["cores"])
        mem = self.machine["memory_mb"]
        at_once = self.workers if mem is None else int(min(self.workers, (mem - SERVER_MB) // mb))
        minutes = secs * -(-arms // max(1, at_once)) / 60.0
        why = self.off()
        if not why and at_once < 1:
            why = (f"A run of this carrier needs about {mb:,.0f} MB and this server has {mem:,.0f} MB. "
                   "Try a smaller upload, or run the app on a larger machine.")
        elif not why and minutes > self.max_minutes:
            why = (f"This comparison would take about {minutes:,.0f} minutes here, and the limit is {self.max_minutes:,.0f}. "
                   "Shorten the run, compare fewer planners, or use one world.")
        return {"minutes": round(minutes, 1), "arm_seconds": round(secs), "arm_mb": round(mb), "at_once": max(0, at_once), "refused": why}

    # ------------------------------------------------------------------ storage
    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        (self.root / "runs").mkdir(parents=True, exist_ok=True)
        (self.root / "arms").mkdir(parents=True, exist_ok=True)
        (self.root / "tmp").mkdir(parents=True, exist_ok=True)
        (self.root / "datasets").mkdir(parents=True, exist_ok=True)
        for p in sorted((self.root / "runs").glob("*.json")):
            try:
                run = json.loads(p.read_text())
            except Exception:
                continue
            if run.get("status") in ("queued", "running"):  # the server stopped mid-run
                run["status"], run["error"] = "failed", "The server restarted before this run finished. Run it again."
            self.runs[run["id"]] = run

    def _save(self, run: dict) -> None:
        tmp = self.root / "runs" / f"{run['id']}.json.tmp"
        tmp.write_text(json.dumps(run))
        os.replace(tmp, self.root / "runs" / f"{run['id']}.json")

    def _arm_path(self, spec: dict) -> Path:
        key = hashlib.sha1((json.dumps(spec, sort_keys=True) + self.version).encode()).hexdigest()[:20]
        return self.root / "arms" / f"{key}.json"

    # ------------------------------------------------------------------ public
    def create(self, body: dict, default_objective: dict | None = None, source: dict | None = None) -> dict:
        """Queue a comparison. ``source`` is the carrier to replay: ``{"dataset", "carrier", "ctx", "seed"}``; left out, the regional sample."""
        self._load()
        source = source or {}
        info = source.get("carrier") or {"name": config.DEMO_COMPANY, "source": "sample", "tractors": 62, "orders": 728, "days": config.SIM_DAYS}
        longest = int(info["days"])
        days = body.get("days", min(longest, 14))
        shortest = min(2, longest)
        if isinstance(days, bool) or not isinstance(days, int) or not shortest <= days <= longest:
            raise ValueError(f"Days must be a whole number from {shortest} to {longest}.")
        ctx = {**(source.get("ctx") or SAMPLE), "days": days}
        shock = clean_shock(body.get("shock"), ctx)
        if shock["start_day"] > days:
            raise ValueError(f"The shock starts on day {shock['start_day']:g}, after the {days}-day run ends.")
        policies = body.get("policies") or ["optimizer", "out_and_back"]
        if not isinstance(policies, list) or any(p not in POLICIES for p in policies) or len(set(policies)) != len(policies):
            raise ValueError("Planning rules are: " + ", ".join(POLICIES) + ".")
        if "optimizer" not in policies:
            policies = ["optimizer"] + policies
        worlds = body.get("worlds", 1)
        if isinstance(worlds, bool) or not isinstance(worlds, int) or not 1 <= worlds <= 5:
            raise ValueError("Worlds must be a whole number from 1 to 5.")
        seed = source.get("seed", body.get("seed", config.SEED))
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 10_000_000:
            raise ValueError("Seed must be a whole number.")
        plan = self.plan(info, days, len(policies) * 2 * worlds)
        if plan["refused"]:
            raise PermissionError(plan["refused"])
        dataset = None
        if source.get("dataset") is not None:
            text = json.dumps(source["dataset"], sort_keys=True, default=str)
            dataset = hashlib.sha1(text.encode()).hexdigest()[:16]
            path = self.root / "datasets" / f"{dataset}.json"
            if not path.exists():
                path.write_text(text)
        objective = body.get("objective") or default_objective
        if objective is not None:
            from tms_optimizer import ObjectiveSpec
            objective = ObjectiveSpec.from_dict(objective).as_dict()
        arms = []
        for w in range(worlds):
            for pol in policies:
                for shocked in (False, True):
                    spec = {"seed": seed, "noise_seed": w, "policy": pol, "days": days, "shock": shock if shocked else None, "objective": objective}
                    if dataset:
                        spec["dataset"] = dataset
                    arms.append({"key": f"{pol}-{'shock' if shocked else 'normal'}-{w}", "policy": pol, "shocked": shocked, "world": w, "status": "queued",
                                 "day": 0, "days": days + 2, "spec": spec, "metrics": None})
        run = {"id": uuid.uuid4().hex[:10], "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "status": "queued", "shock": shock,
               "shock_text": describe(shock), "policies": policies, "worlds": worlds, "seed": seed, "days": days, "objective": objective, "arms": arms,
               "summary": None, "error": "", "version": self.version, "carrier": info, "estimate_minutes": plan["minutes"],
               "at_once": plan["at_once"], "arm_limit_s": max(1800.0, plan["arm_seconds"] * 6.0)}
        with self.lock:
            self.runs[run["id"]] = run
            self.queue.append(run["id"])
            self._save(run)
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, name="lab", daemon=True)
                self.thread.start()
        return self.public(run)

    def list(self) -> list[dict]:
        self._load()
        with self.lock:
            return [self.public(r, brief=True) for r in sorted(self.runs.values(), key=lambda r: r["created"], reverse=True)]

    def get(self, rid: str) -> dict | None:
        self._load()
        with self.lock:
            run = self.runs.get(rid)
            return self.public(run) if run else None

    def cancel(self, rid: str) -> bool:
        """Stop a run that is waiting or running, or delete a finished one."""
        self._load()
        with self.lock:
            run = self.runs.get(rid)
            if run is None:
                return False
            if run["status"] in ("queued", "running"):
                run["status"], run["error"] = "cancelled", "Stopped."
                for p in self.procs.get(rid, {}).values():
                    p.kill()
                self._save(run)
            else:
                del self.runs[rid]
                (self.root / "runs" / f"{rid}.json").unlink(missing_ok=True)
            return True

    def public(self, run: dict, brief: bool = False) -> dict:
        arms = [{**{k: a[k] for k in ("key", "policy", "shocked", "world", "status", "day", "days")}, "seconds": a.get("seconds"), "cpu_seconds": a.get("cpu_seconds"), "solver": a.get("solver")}
                for a in run["arms"]]
        done = sum(a["day"] if a["status"] not in ("done", "cached") else a["days"] for a in run["arms"])
        out = {k: run[k] for k in ("id", "created", "status", "shock", "shock_text", "policies", "worlds", "seed", "days", "objective", "error")}
        out["carrier"] = run.get("carrier") or {"name": config.DEMO_COMPANY, "source": "sample"}
        out["estimate_minutes"] = run.get("estimate_minutes")
        out["example"] = bool(run.get("example"))
        out["stale"] = run.get("version") != self.version
        out["progress"] = round(done / max(1, sum(a["days"] for a in run["arms"])), 3)
        out["arms"] = arms
        if run.get("summary"):
            out["headline"] = run["summary"].get("headline")
        if not brief:
            out["summary"] = run.get("summary")
            out["waiting_behind"] = self.queue.index(run["id"]) if run["id"] in self.queue else 0
        return out

    # ------------------------------------------------------------------ the worker loop
    def _loop(self) -> None:
        while True:
            with self.lock:
                if not self.queue:
                    self.thread = None
                    return
                rid = self.queue[0]
                run = self.runs.get(rid)
            try:
                if run is not None and run["status"] == "queued":
                    self._execute(run)
            except Exception as e:
                with self.lock:
                    run["status"], run["error"] = "failed", f"{type(e).__name__}: {e}"
                    self._save(run)
            with self.lock:
                if self.queue and self.queue[0] == rid:
                    self.queue.pop(0)

    def _execute(self, run: dict) -> None:
        rid = run["id"]
        with self.lock:
            run["status"] = "running"
            for a in run["arms"]:
                hit = self._arm_path(a["spec"])
                if hit.exists():
                    try:
                        a["metrics"], a["status"], a["day"] = json.loads(hit.read_text()), "cached", a["days"]
                    except Exception:
                        pass
            self.procs[rid] = {}
            self._save(run)
        tmp = self.root / "tmp"
        env = {**os.environ, "TMS_AUTOSTART": "0", "DATABASE_URL": "sqlite://", "PYTHONPATH": os.pathsep.join([str(API_DIR)] + sys.path)}
        failed = ""
        started: dict[str, float] = {}
        while True:
            with self.lock:
                if run["status"] != "running":
                    break
                procs = self.procs[rid]
                for a in run["arms"]:
                    out = tmp / f"{rid}-{a['key']}.json"
                    if a["status"] == "running":
                        try:
                            a["day"] = json.loads(Path(str(out) + ".progress").read_text())["day"]
                        except Exception:
                            pass
                        if procs[a["key"]].poll() is not None:
                            try:
                                res = json.loads(out.read_text())
                            except Exception:
                                res = {"ok": False, "error": "The run stopped without a result (it may have run out of memory)."}
                            a["seconds"], a["cpu_seconds"], a["solver"] = res.get("seconds"), res.get("cpu_seconds"), res.get("solver")
                            if res.get("ok"):
                                a["metrics"], a["status"], a["day"] = res["metrics"], "done", a["days"]
                                self._arm_path(a["spec"]).write_text(json.dumps(res["metrics"]))
                            else:
                                a["status"] = "failed"
                                failed = failed or res.get("error", "A run failed.")
                            del procs[a["key"]]
                            for f in (out, Path(str(out) + ".progress")):
                                f.unlink(missing_ok=True)
                    if a["status"] == "running" and time.time() - started.get(a["key"], time.time()) > run.get("arm_limit_s", 7200.0):
                        procs[a["key"]].kill()
                        failed = failed or "A run took far longer than expected and was stopped. Try a shorter run or fewer planners."
                    if a["status"] == "queued" and len(procs) < max(1, min(self.workers, run.get("at_once") or self.workers)) and not failed:
                        spec_path = tmp / f"{rid}-{a['key']}.spec.json"
                        full = dict(a["spec"])
                        if full.get("dataset"):
                            full["dataset_path"] = str(self.root / "datasets" / f"{full['dataset']}.json")
                        spec_path.write_text(json.dumps(full))
                        started[a["key"]] = time.time()
                        procs[a["key"]] = subprocess.Popen(worker_command(spec_path, out), cwd=str(API_DIR), env=env, stdin=subprocess.DEVNULL,
                                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
                        a["status"] = "running"
                if failed:
                    for p in procs.values():
                        p.kill()
                if failed and not procs:
                    run["status"], run["error"] = "failed", failed
                elif not failed and all(a["status"] in ("done", "cached") for a in run["arms"]):
                    run["summary"] = summarize(run)
                    run["status"] = "done"
                if run["status"] != "running":
                    self._save(run)
                    break
            time.sleep(0.4)
        with self.lock:
            for p in self.procs.pop(rid, {}).values():
                p.kill()
            for f in tmp.glob(f"{rid}-*"):
                f.unlink(missing_ok=True)

    # ------------------------------------------------------------------ shipped examples
    def load_examples(self, folder: Path) -> None:
        """Results saved with the code, so the screen has something to show before the first run."""
        self._load()
        for p in sorted(folder.glob("*.json")):
            try:
                run = json.loads(p.read_text())
            except Exception:
                continue
            run["example"] = True
            with self.lock:
                self.runs.setdefault(run["id"], run)


lab = Lab()
