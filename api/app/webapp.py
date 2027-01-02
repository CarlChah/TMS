"""Hand out the screens from the API itself, so one program is the whole TMS.

The online version and Docker run two programs: this API, and a small Node server for the screens. The desktop
app runs only this one. ``npm run build:desktop`` in ``web/`` writes the screens as plain files (``web/out``),
``TMS_WEB_DIR`` names that folder, and everything that is not an API address is answered from it. With
``TMS_WEB_DIR`` unset nothing here is used.

Two things a plain file server would get wrong, and this does not:

* A page address has no ending: ``/orders`` is the file ``orders.html``.
* Two pages have a changing last part, ``/track/<code>`` and ``/portal/shipments/<id>``. One page is prepared
  for all of them, under the stand-in name ``_`` (see ``web/lib/route.ts``). Any address whose folder holds a
  ``_`` page gets that page, and the page reads the real code from the address.
"""
from __future__ import annotations

from pathlib import Path

from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount
from starlette.types import Receive, Scope, Send

from . import config

PLACEHOLDER = "_"
# Spelled out rather than asked of the operating system: Windows keeps these in its registry, where other
# software can set ".js" to plain text, and a browser refuses to run a script served that way.
TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".map": "application/json", ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
    ".wasm": "application/wasm", ".xml": "application/xml",
}
# Addresses that belong to the API. A miss there must say so in the API's own way, not with a page.
API_PREFIXES = ("/api/", "/ws", "/docs", "/redoc", "/openapi.json")


class WebFiles:
    """Answers with the file for an address, from a folder made by ``npm run build:desktop``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def find(self, path: str) -> Path | None:
        """The file to send for ``path``, or None. Never a file outside the folder."""
        rel = path.strip("/")
        if "\\" in rel or "\x00" in rel or any(part in ("..", ".") for part in rel.split("/")):
            return None
        base = self.root / rel if rel else self.root
        tries = [base, base.with_name(base.name + ".html"), base / "index.html"] if rel else [self.root / "index.html"]
        if rel:
            # a page with a changing last part: /track/ABC is track/_.html, and its data file /track/ABC.txt is track/_.txt
            name = base.name
            stand_in = PLACEHOLDER + ".txt" if name.endswith(".txt") else PLACEHOLDER + ".html"
            if "." not in name or name.endswith(".txt"):
                tries.append(base.with_name(stand_in))
        for f in tries:
            try:
                if f.is_file() and f.resolve().is_relative_to(self.root):
                    return f
            except OSError:
                continue
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        path = scope.get("path") or "/"
        if path == "/ws" or path.startswith(API_PREFIXES):
            await JSONResponse({"detail": "Not found"}, status_code=404)(scope, receive, send)
            return
        if scope["method"] not in ("GET", "HEAD"):
            await PlainTextResponse("Method not allowed", status_code=405, headers={"Allow": "GET, HEAD"})(scope, receive, send)
            return
        f = self.find(path)
        status = 200
        if f is None:
            f, status = self.root / "404.html", 404
            if not f.is_file():
                await PlainTextResponse("Not found", status_code=404)(scope, receive, send)
                return
        # Files under _next/static carry a fingerprint in their name and never change; pages must be asked for again,
        # or the app would keep showing the old version after an update.
        fresh = "public, max-age=31536000, immutable" if "/_next/static/" in path and status == 200 else "no-cache"
        resp = FileResponse(f, status_code=status, media_type=TYPES.get(f.suffix.lower(), "application/octet-stream"), headers={"Cache-Control": fresh})
        await resp(scope, receive, send)


def attach(app, web_dir: str | Path | None = None) -> bool:
    """Serve the screens from ``web_dir`` (``TMS_WEB_DIR`` when not given). Call it after every API route is in place:
    it is added last so the API is always matched first. Returns whether anything was attached."""
    folder = str(web_dir or config.WEB_DIR or "").strip()
    if not folder:
        return False
    root = Path(folder)
    if not (root / "index.html").is_file():
        raise RuntimeError(f"TMS_WEB_DIR is {folder}, which has no index.html. Build the screens first: cd web && npm run build:desktop")
    if any(getattr(r, "name", "") == "web-files" for r in app.router.routes):
        return True
    app.router.routes.append(Mount("/", app=WebFiles(root), name="web-files"))
    return True
