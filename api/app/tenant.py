"""Which company a piece of work belongs to.

Placeholder until accounts land (thread "Add accounts and online hosting"): today the database
holds one company, so these do nothing. The accounts work replaces this file.
"""
from __future__ import annotations

from contextlib import contextmanager


@contextmanager
def system():
    """Work that belongs to no company, such as finding a company from a sign-in link."""
    yield


@contextmanager
def use(company_id: int):
    """Work on behalf of one company."""
    yield
