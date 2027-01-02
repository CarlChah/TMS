"""The whole TMS as one program on a person's own computer: the server inside the desktop app.

The desktop app (the ``desktop/`` folder) is a window plus this program, packaged so the computer needs no
Python, Node or Docker. It can also be run by hand, which is the quickest way to try a change to it:

    cd web && npm run build:desktop          # the screens, as plain files in web/out
    cd api && python -m app.desktop          # then open http://127.0.0.1:47815

What is different from the online version:

* One program serves the screens and the API at one address (see ``app/webapp.py``).
* Everything is kept in one folder on the computer, in a SQLite file: accounts, carriers, uploads, what-if results.
* Only this computer can reach it. It listens on 127.0.0.1 and refuses a request that a web page elsewhere
  tries to send it through the person's browser.
* A sign-in lasts: there is no email to reset a password with, and a demo nobody signed up for has no password at all.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path

APP_NAME = "GehirnTruckOp"
DEFAULT_PORT = 47815
ALREADY_RUNNING = 3  # exit code: another copy has this data folder open
LONG_DAYS = 3650


def default_data_dir() -> Path:
    """Where a desktop program keeps its data on this kind of computer, when the app does not say."""
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / APP_NAME / "data"
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / APP_NAME / "data"
    return Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / APP_NAME / "data"


def default_web_dir() -> Path:
    """The built screens: beside the packaged program, or ``web/out`` when run from the source folder."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.parent / "web"
    return Path(__file__).resolve().parents[2] / "web" / "out"


def sqlite_url(path: Path) -> str:
    return "sqlite:///" + path.resolve().as_posix()


def configure(data: Path, web: Path, port: int) -> None:
    """Point the TMS at this computer. Must run before anything from ``app`` is imported, because the settings
    are read from the environment once, at import."""
    data.mkdir(parents=True, exist_ok=True)
    os.environ.update({
        "TMS_DESKTOP": "1",
        "DATABASE_URL": sqlite_url(data / "tms.db"),
        "TMS_WEB_DIR": str(web),
        "TMS_LAB_DIR": str(data / "lab"),
        "TMS_CACHE_DIR": str(data / "cache"),
        "TMS_CORS": f"http://127.0.0.1:{port}",
        "TMS_SESSION_DAYS": str(LONG_DAYS),
        "TMS_GUEST_DAYS": str(LONG_DAYS),
        "TMS_GUEST_IDLE_HOURS": str(LONG_DAYS * 24),
    })


class LocalOnly:
    """Refuses anything that is not this computer's own app talking to its own server.

    Listening on 127.0.0.1 already keeps other computers out. What is left is a web page, open in the person's
    browser, that tries to reach the server through that browser. Such a request names the page's site in its
    ``Origin`` header, or reaches us under a made-up host name, and both are turned away here.
    """

    def __init__(self, app, port: int) -> None:
        self.app = app
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {"http://" + h for h in self.hosts}

    def allowed(self, scope) -> bool:
        headers = {k: v for k, v in scope.get("headers") or []}
        host = headers.get(b"host", b"").decode("latin-1").strip().lower()
        origin = headers.get(b"origin", b"").decode("latin-1").strip().lower()
        return host in self.hosts and (not origin or origin in self.origins)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and not self.allowed(scope):
            body = b'{"detail":"This TMS runs on one computer and only answers its own app."}'
            await send({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        if scope["type"] == "websocket" and not self.allowed(scope):
            await send({"type": "websocket.close", "code": 1008})
            return
        await self.app(scope, receive, send)


def hold_lock(data: Path):
    """Take the data folder for this process, or return None when another copy already has it. Two servers on one
    SQLite file would each move the same carrier's clock. The returned file must be kept open."""
    f = open(data / "tms.lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def stop_when_parent_goes(server) -> None:
    """The app holds our standard input open for as long as it lives. When it closes, by quitting or by crashing,
    stop. Otherwise a server would stay behind with the data folder locked."""
    def watch() -> None:
        try:
            while sys.stdin.buffer.read(1024):
                pass
        except Exception:
            pass
        server.should_exit = True

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def lab_worker(args: list[str]) -> int:
    """One what-if run, as its own process (see ``app/lab/jobs.py``): the packaged program starting itself again."""
    os.environ["TMS_AUTOSTART"] = "0"
    os.environ["DATABASE_URL"] = "sqlite://"
    os.environ.pop("TMS_WEB_DIR", None)
    from .lab import worker
    return worker.main(["lab-worker", *args])


def check() -> int:
    """Load everything the TMS needs and say what was found. The build runs this on the packaged program before
    it goes into an installer: a compiled library left out of the package shows up here, in seconds, by name."""
    os.environ["TMS_AUTOSTART"] = "0"
    os.environ["DATABASE_URL"] = "sqlite://"
    os.environ.pop("TMS_WEB_DIR", None)
    import importlib

    found = []
    for name in ("numpy", "highspy", "ortools", "ortools.constraint_solver.pywrapcp", "zipcodes", "openpyxl", "sqlalchemy", "uvicorn", "websockets", "tms_optimizer", "app.main", "app.lab.worker"):
        module = importlib.import_module(name)
        version = getattr(module, "__version__", "")
        found.append(name + (" " + str(version) if version else ""))
    print("ok: " + ", ".join(found), flush=True)
    print(f"text encoding: {sys.getdefaultencoding()} / files {sys.getfilesystemencoding()} / utf8 mode {sys.flags.utf8_mode}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--lab-worker"]:
        return lab_worker(argv[1:])
    if argv[:1] == ["--check"]:
        return check()
    if argv[:1] == ["--lab-benchmark"]:
        os.environ["TMS_AUTOSTART"] = "0"
        os.environ["DATABASE_URL"] = "sqlite://"
        os.environ.pop("TMS_WEB_DIR", None)
        from .lab import worker
        return worker.benchmark(int(argv[1]) if len(argv) > 1 else 1, profile="--plain" not in argv)
    ap = argparse.ArgumentParser(prog="tms-desktop", description="GehirnTruckOp TMS on this computer: screens, API and data in one program.")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port on 127.0.0.1 (default {DEFAULT_PORT})")
    ap.add_argument("--data-dir", default="", help="folder for the database and saved results (default: this computer's usual place for app data)")
    ap.add_argument("--web-dir", default="", help="folder of built screens (default: the packaged ones, or web/out)")
    ap.add_argument("--exit-with-parent", action="store_true", help="stop when standard input closes; the desktop app starts the server this way")
    a = ap.parse_args(argv)

    data = Path(a.data_dir).expanduser().resolve() if a.data_dir else default_data_dir()
    web = Path(a.web_dir).expanduser().resolve() if a.web_dir else default_web_dir()
    if not (web / "index.html").is_file():
        print(f"No built screens in {web}. Build them first: cd web && npm run build:desktop", file=sys.stderr, flush=True)
        return 2
    configure(data, web, a.port)
    lock = hold_lock(data)
    if lock is None:
        print(f"GehirnTruckOp TMS is already running with the data in {data}.", file=sys.stderr, flush=True)
        return ALREADY_RUNNING

    import uvicorn

    from .main import app

    print(f"GehirnTruckOp TMS: http://127.0.0.1:{a.port}  data in {data}", file=sys.stderr, flush=True)
    server = uvicorn.Server(uvicorn.Config(LocalOnly(app, a.port), host="127.0.0.1", port=a.port, workers=1, access_log=False, log_level="info"))
    if a.exit_with_parent:
        stop_when_parent_goes(server)
    try:
        server.run()
    finally:
        # what-if runs still going are processes of their own; do not leave them behind
        try:
            from .lab.jobs import lab
            for procs in list(lab.procs.values()):
                for p in list(procs.values()):
                    p.kill()
        except Exception:
            pass
        lock.close()
    return 0 if server.started else 1


if __name__ == "__main__":
    sys.exit(main())
