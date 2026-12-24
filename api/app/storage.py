"""Where the bytes of uploaded files live.

Files are small (a scan, a photo, a receipt) and there are not many per order,
so by default they are kept in the database next to everything else: one thing
to back up, nothing extra to set up, and it works the same on a laptop and on
a host. Set ``TMS_FILE_DIR`` to keep them in a folder instead, for a host with
a disk and a small database.

Anything with ``put``, ``get`` and ``delete`` can take this module's place, so
moving to object storage (S3 and the like) later is one more class here.
Callers hold a key, never a path.
"""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import models as M
from . import tenant

FILE_DIR = os.environ.get("TMS_FILE_DIR", "").strip()
_KEY = re.compile(r"^[A-Za-z0-9_-]{16,80}$")


def new_key() -> str:
    return secrets.token_urlsafe(24)


class DatabaseStore:
    name = "database"

    def put(self, db: Session, key: str, data: bytes) -> None:
        db.add(M.FileBlob(key=key, data=data))

    def get(self, db: Session, key: str) -> bytes | None:
        row = db.scalars(select(M.FileBlob).where(M.FileBlob.key == key)).first()
        return None if row is None else bytes(row.data)

    def delete(self, db: Session, key: str) -> None:
        db.execute(delete(M.FileBlob).where(M.FileBlob.key == key))


class FolderStore:
    """One folder per company under ``root``. The database still holds the list of files. Restarting a
    carrier's data removes that list but leaves the files in the folder; nothing can reach them after that."""

    name = "folder"

    def __init__(self, root: str) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        if not _KEY.match(key):
            raise ValueError("Bad file key.")
        d = self.root / str(tenant.current())
        d.mkdir(parents=True, exist_ok=True)
        return d / key

    def put(self, db: Session, key: str, data: bytes) -> None:
        p = self._path(key)
        tmp = p.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(p)

    def get(self, db: Session, key: str) -> bytes | None:
        p = self._path(key)
        return p.read_bytes() if p.exists() else None

    def delete(self, db: Session, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


store = FolderStore(FILE_DIR) if FILE_DIR else DatabaseStore()
