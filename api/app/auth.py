"""Who is calling.

Placeholder until accounts land (thread "Add accounts and online hosting"), which replaces this
file and keeps these names. Here a driver's phone gets a random token, remembered in memory only,
so it has to sign in again after the server restarts. A caller with no token counts as carrier
staff, because before accounts the whole app is open.
"""
from __future__ import annotations

import contextvars
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from . import models as M
from . import services as S


@dataclass
class Principal:
    user_id: int | None
    company_id: int | None
    role: str  # owner | dispatcher | driver | customer
    driver_id: int | None = None
    customer_id: int | None = None
    name: str = ""


_current: contextvars.ContextVar[Principal | None] = contextvars.ContextVar("principal", default=None)
_tokens: dict[str, Principal] = {}  # sha256(token) -> who
_tries: dict[str, list[float]] = {}
MAX_TRIES, TRY_WINDOW_S = 6, 600.0


def principal() -> Principal:
    p = _current.get()
    if p is None:
        raise HTTPException(401, "Sign in first.")
    return p


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def gate(request: Request):
    """Placeholder for the app-wide gate: reads the bearer token and sets the caller for this request."""
    head = request.headers.get("authorization", "")
    if head.lower().startswith("bearer ") and head[7:].strip():
        p = _tokens.get(_digest(head[7:].strip()))
        if p is None:
            raise HTTPException(401, "This sign-in has ended. Sign in again.")
    else:
        p = Principal(user_id=None, company_id=None, role="dispatcher", name="Dispatcher")
    _current.set(p)  # each request runs in its own context, so this does not leak into the next one


def hash_secret(secret: str) -> str:
    salt = secrets.token_bytes(16)
    return "scrypt$" + salt.hex() + "$" + hashlib.scrypt(secret.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


def verify_secret(secret: str, stored: str | None) -> bool:
    try:
        _, salt, want = (stored or "").split("$")
        got = hashlib.scrypt(secret.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()
    except ValueError:
        return False
    return hmac.compare_digest(got, want)


def throttle(key: str) -> None:
    """Refuse a secret that is being guessed: at most a few tries per key in ten minutes."""
    now = time.monotonic()
    tries = [t for t in _tries.get(key, []) if now - t < TRY_WINDOW_S]
    if len(tries) >= MAX_TRIES:
        raise HTTPException(429, "Too many tries. Wait ten minutes, or ask dispatch for a new PIN.")
    tries.append(now)
    _tries[key] = tries


def unthrottle(key: str) -> None:
    """Forget earlier wrong tries, for when a new secret has just been issued."""
    _tries.pop(key, None)


def company_by_public_id(db: Session, public_id: str | None) -> M.Company | None:
    return S.company(db)


def ensure_driver_user(db: Session, driver: M.Driver) -> Principal:
    return Principal(user_id=None, company_id=driver.company_id, role="driver", driver_id=driver.id, name=driver.name)


def issue_token(db: Session, user: Principal) -> str:
    token = secrets.token_urlsafe(32)
    _tokens[_digest(token)] = user
    return token


def revoke_driver(db: Session, driver: M.Driver) -> None:
    """End every phone sign-in of one driver."""
    for k in [k for k, p in _tokens.items() if p.role == "driver" and p.driver_id == driver.id and p.company_id == driver.company_id]:
        del _tokens[k]
