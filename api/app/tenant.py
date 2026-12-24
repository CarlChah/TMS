"""Which company a piece of work belongs to.

PLACEHOLDER: the accounts work replaces this file. Today one carrier is loaded at a time, so both
context managers do nothing; the calls are already in place where a company has to be chosen by hand
(public tracking links, which arrive with no sign-in).
"""
from __future__ import annotations

from contextlib import contextmanager


@contextmanager
def system():
    """Look across all companies, to resolve an unguessable code to its company."""
    yield


@contextmanager
def use(company_id: int):
    """Run what follows as this company."""
    yield
