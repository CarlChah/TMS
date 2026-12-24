"""Which company the running code is working for.

Many companies share one database. Every request, and every turn of the
background clock, runs *for* one company; the database session then only sees
that company's rows (see ``db.py``). Code that has no company yet, such as
checking a password, says so explicitly with ``system()``. Code that says
neither is stopped, so a forgotten filter cannot leak another company's data.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

UNSET = "unset"
SYSTEM = "system"

_current: ContextVar[int | str] = ContextVar("tms_company", default=UNSET)


def state() -> int | str:
    """The company id, or ``SYSTEM``, or ``UNSET``."""
    return _current.get()


def current() -> int:
    """The id of the company this code is working for."""
    v = _current.get()
    if not isinstance(v, int):
        raise RuntimeError("No company is selected for this work.")
    return v


def company_id() -> int | None:
    v = _current.get()
    return v if isinstance(v, int) else None


def set_for_request(value: int | str) -> None:
    """Set for the rest of the current request. Each request runs in its own context, so this does not leak."""
    _current.set(value)


@contextmanager
def use(cid: int):
    """Work for one company."""
    tok = _current.set(int(cid))
    try:
        yield
    finally:
        _current.reset(tok)


@contextmanager
def system():
    """Work across companies: sign-in, start-up and clean-up only."""
    tok = _current.set(SYSTEM)
    try:
        yield
    finally:
        _current.reset(tok)


# -- write intent ------------------------------------------------------------------------------
# SQLite lets one connection write at a time, and refuses a writer whose earlier read has gone
# stale. Work that is going to write says so, and takes the write lock when its transaction opens
# (see db.py). PostgreSQL ignores this.
_writing: ContextVar[bool] = ContextVar("tms_writing", default=False)


def is_writing() -> bool:
    return _writing.get()


def set_writing_for_request(value: bool) -> None:
    _writing.set(value)


@contextmanager
def writing():
    tok = _writing.set(True)
    try:
        yield
    finally:
        _writing.reset(tok)
