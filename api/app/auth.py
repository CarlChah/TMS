"""Who is calling.

PLACEHOLDER: the accounts work replaces this file with real sign-in (users, roles, sessions). This
version carries just enough for the customer portal to be safe on its own: a customer key is a random
value, kept only as a hash, and ``principal()`` says which customer the key belongs to.

The names here (``principal``, ``ensure_customer_user``, ``issue_token``, ``revoke_token_id``) are the
ones agreed with the accounts work, so the portal does not change when the real thing lands.
"""
from __future__ import annotations

import hashlib
import secrets
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import db as dbm


@dataclass
class Principal:
    user_id: int | None
    company_id: int
    role: str  # owner | dispatcher | driver | customer
    customer_id: int | None = None
    driver_id: int | None = None
    name: str = ""


class _Session(dbm.Base):
    __tablename__ = "portal_stub_session"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(Integer, ForeignKey("company.id"), index=True, default=1)
    customer_id: Mapped[int] = mapped_column(Integer, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires: Mapped[datetime] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


_current: ContextVar[Principal | None] = ContextVar("tms_principal", default=None)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def principal() -> Principal:
    p = _current.get()
    if p is None:
        raise HTTPException(401, "Sign in to see this.")
    return p


def ensure_customer_user(db: Session, customer):
    """The user that stands for a customer. Here the customer record itself plays that part."""
    return customer


def issue_token(db: Session, user, days: int = 90) -> str:
    key = "hl_" + secrets.token_urlsafe(24)
    db.add(_Session(company_id=user.company_id, customer_id=user.id, token_hash=digest(key), expires=_utcnow() + timedelta(days=days)))
    db.flush()
    return key


def token_id(db: Session, key: str) -> int | None:
    row = db.scalars(select(_Session).where(_Session.token_hash == digest(key))).first()
    return row.id if row else None


def revoke_token_id(db: Session, session_id: int) -> None:
    row = db.scalars(select(_Session).where(_Session.id == session_id)).first()
    if row is not None:
        row.revoked = True


def _lookup(key: str) -> Principal | None:
    with dbm.session_scope() as db:
        row = db.scalars(select(_Session).where(_Session.token_hash == digest(key))).first()
        if row is None or row.revoked or row.expires < _utcnow():
            return None
        return Principal(user_id=None, company_id=row.company_id, role="customer", customer_id=row.customer_id)


async def gate(authorization: str | None = Header(default=None)) -> None:
    """Every /api/portal route passes through here: no valid key, no answer."""
    key = (authorization or "").removeprefix("Bearer ").strip()
    p = await run_in_threadpool(_lookup, key) if key else None
    if p is None:
        raise HTTPException(401, "This link is not valid any more. Ask your carrier for a new one.")
    _current.set(p)
