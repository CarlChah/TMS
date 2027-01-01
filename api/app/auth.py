"""Accounts: who is calling, which company they belong to, and what they may do.

* Passwords are stored as scrypt hashes; sign-in tokens are random and only their SHA-256 is stored.
* A browser sends its token as ``Authorization: Bearer <token>``.
* One gate (``gate`` below, attached to the whole app) checks the token, selects the caller's
  company for the request and checks the caller's role against the route:

  ==========================  =====================================================
  ``/api/auth/*``             open (sign up, sign in, try the demo)
  ``/api/public/*``           open (for example a shipment tracking link)
  ``/api/driver/*``           drivers, and carrier staff previewing the driver view
  ``/api/portal/*``           customers, and carrier staff previewing the portal
  every other ``/api/*``      carrier staff (owner or dispatcher)
  ==========================  =====================================================

Roles: ``owner`` and ``dispatcher`` are carrier staff; ``driver`` and ``customer`` see only their own work.
"""
from __future__ import annotations

import functools
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection

from . import carrier, config, tenant
from . import db as dbm
from . import models as M
from .carrier import utcnow
from .sim.engine import LOCK

STAFF = ("owner", "dispatcher")
ROLES = ("owner", "dispatcher", "driver", "customer")
OPEN_PREFIXES = ("/api/auth/", "/api/public/")
OPEN_PATHS = {"/api/health", "/api/glossary", "/api/planning/models", "/api/driver/login", "/docs", "/openapi.json", "/redoc"}
# A desk is the job a staff member does, and it only picks the home screen they open on. Access comes from the role.
DESKS = ("manager", "dispatch", "planning", "service", "billing", "fleet")
SESSION_DAYS = 30
GUEST_DAYS = 7


@dataclass(frozen=True)
class Principal:
    user_id: int
    company_id: int
    role: str
    name: str = ""
    email: str | None = None
    driver_id: int | None = None
    customer_id: int | None = None
    session_id: int | None = None
    guest: bool = False
    desk: str | None = None

    @property
    def staff(self) -> bool:
        return self.role in STAFF


def default_desk(role: str) -> str:
    """The home screen of a staff member nobody has given a desk yet."""
    return "manager" if role == "owner" else "dispatch"


def desk_of(role: str, desk: str | None) -> str | None:
    if role not in STAFF:
        return None
    return desk if desk in DESKS else default_desk(role)


def _clean_desk(v) -> str:
    d = str(v or "").strip().lower()
    if d not in DESKS:
        raise HTTPException(400, "Choose one of these desks: " + ", ".join(DESKS) + ".")
    return d


_principal: ContextVar[Principal | None] = ContextVar("tms_principal", default=None)


def principal() -> Principal:
    """The signed-in caller of the current request."""
    p = _principal.get()
    if p is None:
        raise HTTPException(401, "Sign in to continue.")
    return p


def actor() -> str:
    """A name for the audit trail."""
    p = _principal.get()
    return (p.name or p.role) if p else "system"


# ----------------------------------------------------------------------------- secrets
_N, _R, _P = 2 ** 15, 8, 1  # scrypt work factors; about 50 MB and a tenth of a second per check


def hash_secret(secret: str) -> str:
    """A slow, salted hash of a password or PIN."""
    salt = os.urandom(16)
    dk = hashlib.scrypt(secret.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=128 * 1024 * 1024, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${dk.hex()}"


def verify_secret(secret: str, stored: str | None) -> bool:
    try:
        kind, n, r, p, salt, dk = (stored or "").split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(secret.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), maxmem=128 * 1024 * 1024, dklen=len(dk) // 2)
        return hmac.compare_digest(got.hex(), dk)
    except (ValueError, TypeError):
        return False


_DUMMY = hash_secret("not a real password")


def digest(token: str) -> str:
    """SHA-256 of a token or link code, which is what gets stored."""
    return hashlib.sha256(token.encode()).hexdigest()


_digest = digest


# ----------------------------------------------------------------------------- throttling
_hits: dict[str, deque] = {}
_hits_lock = threading.Lock()


def throttle(key: str, limit: int = 8, per_seconds: float = 300.0) -> None:
    """Refuse the caller after ``limit`` tries on ``key`` inside the time window. Slows down password and PIN guessing."""
    if not config.THROTTLE:
        return
    now = time.monotonic()
    with _hits_lock:
        if len(_hits) > 20000:
            _hits.clear()
        q = _hits.setdefault(key, deque())
        while q and now - q[0] > per_seconds:
            q.popleft()
        if len(q) >= limit:
            wait = int(per_seconds - (now - q[0])) + 1
            raise HTTPException(429, f"Too many tries. Wait {max(1, wait // 60)} minute(s) and try again.")
        q.append(now)


def unthrottle(key: str) -> None:
    """Forget the tries counted against ``key``, for example when a new PIN is issued."""
    with _hits_lock:
        _hits.pop(key, None)


def _client(conn: HTTPConnection) -> str:
    fwd = conn.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (conn.client.host if conn.client else "unknown")


# ----------------------------------------------------------------------------- tokens
_cache: dict[str, tuple[float, Principal, datetime]] = {}  # token hash -> (checked at, who, expires)
_CACHE_SECONDS = 30.0


def issue_token(db: Session, user: M.User, days: float = SESSION_DAYS, label: str = "") -> str:
    """Create a sign-in token for a user. The token itself is returned once and never stored."""
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.add(M.AuthSession(token_hash=_digest(token), user_id=user.id, company_id=user.company_id, label=label[:80], created=now,
                         expires=now + timedelta(days=days)))
    db.flush()
    return token


def token_id(db: Session, token: str) -> int | None:
    with tenant.system():
        return db.scalar(select(M.AuthSession.id).where(M.AuthSession.token_hash == _digest(token)))


def revoke_token_id(db: Session, session_id: int) -> None:
    """End one sign-in. Only a sign-in of the current company can be ended."""
    cid = tenant.current()
    with tenant.system():
        s = db.get(M.AuthSession, session_id)
        if s is not None and s.company_id == cid:
            db.delete(s)
            db.flush()
    _cache.clear()


def revoke_user(db: Session, user_id: int) -> None:
    with tenant.system():
        db.execute(delete(M.AuthSession).where(M.AuthSession.user_id == user_id))
    _cache.clear()


def revoke_driver(db: Session, driver: M.Driver) -> None:
    """End every sign-in of a driver's link-only user (a reissued or removed PIN). Call inside the driver's company."""
    for u in db.scalars(select(M.User).where(M.User.role == "driver", M.User.driver_id == driver.id, M.User.email.is_(None))):
        revoke_user(db, u.id)


def _lookup(token: str) -> Principal | None:
    h = _digest(token)
    hit = _cache.get(h)
    now = utcnow()
    if hit and time.monotonic() - hit[0] < _CACHE_SECONDS and hit[2] > now:
        return hit[1]
    with tenant.system(), dbm.session_scope() as db:
        s = db.scalars(select(M.AuthSession).where(M.AuthSession.token_hash == h)).first()
        if s is None or s.expires <= now:
            _cache.pop(h, None)
            return None
        u = db.get(M.User, s.user_id)
        co = db.get(M.Company, s.company_id)
        if u is None or co is None or not u.active:
            return None
        stale = (now - co.last_seen).total_seconds() > 300
        p = Principal(user_id=u.id, company_id=u.company_id, role=u.role, name=u.name, email=u.email, driver_id=u.driver_id,
                      customer_id=u.customer_id, session_id=s.id, guest=co.kind == "guest", desk=u.desk)
        if len(_cache) > 5000:
            _cache.clear()
        _cache[h] = (time.monotonic(), p, s.expires)
    if stale:  # note that the company is in use, which keeps a guest demo from being cleaned up
        with LOCK, tenant.system(), tenant.writing(), dbm.session_scope() as db:
            co = db.get(M.Company, p.company_id)
            if co is not None:
                co.last_seen = now
    return p


def from_token(token: str | None) -> Principal | None:
    return _lookup(token) if token else None


def _bearer(conn: HTTPConnection) -> str | None:
    h = conn.headers.get("authorization", "")
    return h[7:].strip() if h[:7].lower() == "bearer " else None


def allowed(p: Principal, path: str) -> bool:
    if path.startswith("/api/driver/"):
        return p.role == "driver" or p.staff
    if path.startswith("/api/portal/"):
        return p.role == "customer" or p.staff
    return p.staff


async def gate(conn: HTTPConnection) -> None:
    """Runs before every request: who is calling, for which company, and may they call this route."""
    _principal.set(None)
    tenant.set_for_request(tenant.UNSET)
    tenant.set_writing_for_request(False)
    if conn.scope["type"] != "http":
        return  # the websocket signs in with its first message
    path = conn.url.path
    is_open = path in OPEN_PATHS or path.startswith(OPEN_PREFIXES) or not path.startswith("/api/")
    token = _bearer(conn)
    p = await run_in_threadpool(_lookup, token) if token else None
    if p is None:
        if is_open:
            tenant.set_writing_for_request(conn.scope.get("method") not in ("GET", "HEAD", "OPTIONS"))
            return
        raise HTTPException(401, "Sign in to continue." if not token else "Your sign-in has ended. Sign in again.")
    _principal.set(p)
    tenant.set_writing_for_request(conn.scope.get("method") not in ("GET", "HEAD", "OPTIONS"))
    if is_open and not path.startswith("/api/auth/"):
        return  # open routes pick their own company
    if not is_open and not allowed(p, path):
        raise HTTPException(403, "Your account does not have access to this.")
    tenant.set_for_request(p.company_id)


# ----------------------------------------------------------------------------- users
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_email(v) -> str:
    e = str(v or "").strip().lower()
    if not EMAIL.match(e) or len(e) > 254:
        raise HTTPException(400, "Enter a valid email address.")
    return e


def _clean_password(v) -> str:
    pw = str(v or "")
    if len(pw) < 10:
        raise HTTPException(400, "Use a password of at least 10 characters.")
    if len(pw) > 200:
        raise HTTPException(400, "That password is too long.")
    return pw


def _clean_name(v, what: str, required: bool = True) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()[:120]
    if required and not s:
        raise HTTPException(400, f"Enter {what}.")
    return s


def company_by_public_id(db: Session, public_id: str) -> M.Company | None:
    with tenant.system():
        return db.scalars(select(M.Company).where(M.Company.public_id == str(public_id))).first()


def _link_user(db: Session, role: str, field: str, ref_id: int, name: str) -> M.User:
    col = getattr(M.User, field)
    u = db.scalars(select(M.User).where(M.User.role == role, col == ref_id, M.User.email.is_(None))).first()
    if u is None:
        u = M.User(role=role, name=name, created=utcnow(), **{field: ref_id})
        db.add(u)
        db.flush()
    return u


def ensure_driver_user(db: Session, driver: M.Driver) -> M.User:
    """The link-only user that stands for a driver (no email or password). Call inside the driver's company."""
    return _link_user(db, "driver", "driver_id", driver.id, driver.name)


def ensure_customer_user(db: Session, customer: M.Customer) -> M.User:
    """The link-only user that stands for a customer. Call inside the customer's company."""
    return _link_user(db, "customer", "customer_id", customer.id, customer.name)


def user_dict(u: M.User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "desk": desk_of(u.role, u.desk), "driver_id": u.driver_id, "customer_id": u.customer_id,
            "active": u.active, "created": u.created.isoformat(), "last_login": u.last_login.isoformat() if u.last_login else None}


def _me(db: Session, p: Principal) -> dict:
    with tenant.system():
        co = db.get(M.Company, p.company_id)
    return {"user": {"id": p.user_id, "name": p.name, "email": p.email, "role": p.role, "driver_id": p.driver_id, "customer_id": p.customer_id,
                     "staff": p.staff, "desk": desk_of(p.role, p.desk)},
            "company": {"name": co.account_name or co.name, "carrier": co.name, "public_id": co.public_id, "guest": co.kind == "guest",
                        "source": (co.settings or {}).get("source", "sample")}}


def _session_reply(db: Session, user: M.User, days: float = SESSION_DAYS) -> dict:
    token = issue_token(db, user, days=days, label="browser")
    user.last_login = utcnow()
    db.flush()
    with tenant.system():
        co = db.get(M.Company, user.company_id)
    p = Principal(user_id=user.id, company_id=user.company_id, role=user.role, name=user.name, email=user.email, driver_id=user.driver_id,
                  customer_id=user.customer_id, guest=co.kind == "guest", desk=user.desk)
    return {"token": token, **_me(db, p)}


# ----------------------------------------------------------------------------- routes
router = APIRouter()


def writes(fn):
    """Routes that change account data take the engine lock first, so they never collide with the clock's writes
    (SQLite allows one writer at a time and refuses a second one outright)."""
    @functools.wraps(fn)
    def inner(*a, **kw):
        with LOCK:
            return fn(*a, **kw)
    return inner


@router.post("/api/auth/signup")
@writes
def signup(conn: HTTPConnection, body: dict = Body(...), db: Session = Depends(dbm.get_db)):
    """Create an account. With an invite code the person joins that company; signed in as a guest they keep
    the guest company and everything done in it; otherwise a new company starts with its own sample carrier."""
    throttle("signup:" + _client(conn), limit=10, per_seconds=3600)
    email, password = _clean_email(body.get("email")), _clean_password(body.get("password"))
    name = _clean_name(body.get("name"), "your name")
    with tenant.system():
        if db.scalar(select(func.count()).select_from(M.User).where(M.User.email == email)):
            raise HTTPException(409, "An account with that email already exists. Sign in instead.")
        now = utcnow()
        invite = None
        if body.get("invite"):
            invite = db.scalars(select(M.Invite).where(M.Invite.code_hash == _digest(str(body["invite"])))).first()
            if invite is None or invite.used_by is not None or invite.expires <= now:
                raise HTTPException(400, "That invite link is no longer valid. Ask for a new one.")
        me = _principal.get()
        if invite is not None:
            user = M.User(company_id=invite.company_id, email=email, name=name, password_hash=hash_secret(password), role=invite.role,
                          desk=invite.desk if invite.role in STAFF else None, driver_id=invite.driver_id, customer_id=invite.customer_id, created=now)
            db.add(user)
            db.flush()
            invite.used_by = user.id
        elif me is not None and me.guest and me.role == "owner":
            co = db.get(M.Company, me.company_id)
            user = db.get(M.User, me.user_id)
            co.kind, co.account_name = "account", _clean_name(body.get("company"), "your company's name")
            user.email, user.name, user.password_hash = email, name, hash_secret(password)
            db.flush()
            _cache.clear()
        else:
            account = _clean_name(body.get("company"), "your company's name")
            pw_hash = hash_secret(password)
            co = carrier.create_company(db, account_name=account)
            user = M.User(company_id=co.id, email=email, name=name, password_hash=pw_hash, role="owner", created=now)
            db.add(user)
            db.flush()
        out = _session_reply(db, user)
    db.commit()
    return out


@router.post("/api/auth/login")
@writes
def login(conn: HTTPConnection, body: dict = Body(...), db: Session = Depends(dbm.get_db)):
    email = str(body.get("email") or "").strip().lower()
    throttle("login:" + _client(conn), limit=30)
    throttle("login:" + email, limit=8)
    with tenant.system():
        user = db.scalars(select(M.User).where(M.User.email == email)).first() if email else None
        ok = verify_secret(str(body.get("password") or ""), user.password_hash if user and user.password_hash else _DUMMY)
        if user is None or not ok or not user.active or not user.password_hash:
            raise HTTPException(401, "That email and password do not match an account.")
        out = _session_reply(db, user)
    db.commit()
    return out


@router.post("/api/auth/guest")
@writes
def guest(conn: HTTPConnection, db: Session = Depends(dbm.get_db)):
    """Try the TMS without an account: a private, temporary copy of the sample carrier."""
    throttle("guest:" + _client(conn), limit=6, per_seconds=3600)
    with tenant.system():
        n = db.scalar(select(func.count()).select_from(M.Company).where(M.Company.kind == "guest")) or 0
        if n >= config.MAX_GUESTS:
            raise HTTPException(503, "The demo is full right now. Create a free account, or try again in a little while.")
        co = carrier.create_company(db, kind="guest")
        user = M.User(company_id=co.id, name="Guest", role="owner", created=utcnow())
        db.add(user)
        db.flush()
        out = _session_reply(db, user, days=GUEST_DAYS)
    db.commit()
    return out


@router.get("/api/auth/me")
def me(db: Session = Depends(dbm.get_db)):
    return _me(db, principal())


@router.post("/api/auth/logout")
@writes
def logout(db: Session = Depends(dbm.get_db)):
    p = _principal.get()
    if p is not None and p.session_id is not None:
        revoke_token_id(db, p.session_id)
        db.commit()
    return {"ok": True}


@router.post("/api/auth/password")
@writes
def change_password(body: dict = Body(...), db: Session = Depends(dbm.get_db)):
    p = principal()
    throttle(f"password:{p.user_id}", limit=8)
    user = db.get(M.User, p.user_id)
    if not user.password_hash or not verify_secret(str(body.get("current") or ""), user.password_hash):
        raise HTTPException(400, "The current password is not right.")
    user.password_hash = hash_secret(_clean_password(body.get("new")))
    with tenant.system():  # sign out everywhere else
        db.execute(delete(M.AuthSession).where(M.AuthSession.user_id == user.id, M.AuthSession.id != p.session_id))
    db.commit()
    _cache.clear()
    return {"ok": True}


@router.post("/api/auth/desk")
@writes
def set_my_desk(body: dict = Body(...), db: Session = Depends(dbm.get_db)):
    """A staff member chooses the home screen they open on. It changes nothing about what they may do."""
    p = principal()
    if not p.staff:
        raise HTTPException(403, "Home screens by desk are for carrier staff.")
    desk = _clean_desk(body.get("desk"))
    db.get(M.User, p.user_id).desk = desk
    db.commit()
    _cache.clear()  # the sign-in cache holds each person's desk
    return {"desk": desk}


@router.get("/api/auth/invite/{code}")
def invite_info(code: str, db: Session = Depends(dbm.get_db)):
    """What an invite link is for, shown on the join page before the person fills it in."""
    with tenant.system():
        inv = db.scalars(select(M.Invite).where(M.Invite.code_hash == _digest(code))).first()
        if inv is None or inv.used_by is not None or inv.expires <= utcnow():
            raise HTTPException(404, "That invite link is no longer valid. Ask for a new one.")
        co = db.get(M.Company, inv.company_id)
        return {"company": co.account_name or co.name, "role": inv.role, "desk": desk_of(inv.role, inv.desk), "label": inv.label}


# -- team: staff manage who can sign in ---------------------------------------------------------
def _owner() -> Principal:
    p = principal()
    if p.role != "owner":
        raise HTTPException(403, "Only the account owner can manage the team.")
    if p.guest:
        raise HTTPException(403, "Create an account first; a guest demo cannot invite people.")
    return p


def _link_target(db: Session, role: str, body: dict) -> tuple[int | None, int | None, str]:
    """Check the driver or customer a link is for. Returns (driver_id, customer_id, their name)."""
    if role == "driver":
        d = db.get(M.Driver, int(body.get("driver_id") or 0))
        if d is None:
            raise HTTPException(400, "Choose which driver this is for.")
        return d.id, None, d.name
    if role == "customer":
        c = db.get(M.Customer, int(body.get("customer_id") or 0))
        if c is None:
            raise HTTPException(400, "Choose which customer this is for.")
        return None, c.id, c.name
    return None, None, ""


@router.get("/api/team")
def team(db: Session = Depends(dbm.get_db)):
    p = principal()
    now = utcnow()
    invites = db.scalars(select(M.Invite).where(M.Invite.used_by.is_(None), M.Invite.expires > now).order_by(M.Invite.id.desc())).all()
    return {"you": p.user_id, "can_manage": p.role == "owner" and not p.guest,
            "users": [user_dict(u) for u in db.scalars(select(M.User).where(M.User.email.is_not(None)).order_by(M.User.id))],
            "invites": [{"id": i.id, "role": i.role, "desk": desk_of(i.role, i.desk), "label": i.label, "expires": i.expires.isoformat()} for i in invites]}


@router.post("/api/team/invites")
@writes
def create_invite(body: dict = Body(...), db: Session = Depends(dbm.get_db)):
    """A one-time link that lets someone join this company. The code is shown once."""
    p = _owner()
    role = str(body.get("role") or "dispatcher")
    if role not in ("dispatcher", "driver", "customer"):
        raise HTTPException(400, "An invite is for a dispatcher, a driver or a customer.")
    driver_id, customer_id, who = _link_target(db, role, body)
    desk = _clean_desk(body["desk"]) if role == "dispatcher" and body.get("desk") else None
    code = secrets.token_urlsafe(18)
    now = utcnow()
    inv = M.Invite(code_hash=_digest(code), role=role, desk=desk, driver_id=driver_id, customer_id=customer_id,
                   label=_clean_name(body.get("label"), "", required=False) or who, created_by=p.user_id, created=now, expires=now + timedelta(days=14))
    db.add(inv)
    db.commit()
    return {"id": inv.id, "code": code, "path": f"/join?code={code}", "role": role, "desk": desk_of(role, desk), "label": inv.label, "expires": inv.expires.isoformat()}


@router.delete("/api/team/invites/{iid}")
@writes
def cancel_invite(iid: int, db: Session = Depends(dbm.get_db)):
    _owner()
    inv = db.get(M.Invite, iid)
    if inv is None:
        raise HTTPException(404, "No such invite.")
    db.delete(inv)
    db.commit()
    return {"ok": True}


@router.patch("/api/team/users/{uid}")
@writes
def update_user(uid: int, body: dict = Body(...), db: Session = Depends(dbm.get_db)):
    p = _owner()
    u = db.get(M.User, uid)
    if u is None:
        raise HTTPException(404, "No such person.")
    access = "role" in body or "active" in body
    if access and u.id == p.user_id:
        raise HTTPException(400, "You cannot change your own access. Ask another owner.")
    if "desk" in body:  # only the home screen: nobody is signed out for it
        if u.role not in STAFF:
            raise HTTPException(400, "A desk is for office staff. Drivers and customers open on their own pages.")
        u.desk = _clean_desk(body["desk"])
    if "role" in body:
        if u.role not in STAFF or body["role"] not in STAFF:
            raise HTTPException(400, "Staff can be an owner or a dispatcher.")
        u.role = body["role"]
    if "active" in body:
        u.active = bool(body["active"])
    if access:
        revoke_user(db, u.id)
    db.commit()
    _cache.clear()
    return user_dict(u)


@router.post("/api/team/preview")
@writes
def preview(body: dict = Body(...), db: Session = Depends(dbm.get_db)):
    """A 24-hour link that opens the driver view or the customer portal as one driver or customer, with no password."""
    principal()
    role = str(body.get("role") or "")
    if role not in ("driver", "customer"):
        raise HTTPException(400, "A preview link is for a driver or a customer.")
    driver_id, customer_id, _who = _link_target(db, role, body)
    user = ensure_driver_user(db, db.get(M.Driver, driver_id)) if role == "driver" else ensure_customer_user(db, db.get(M.Customer, customer_id))
    token = issue_token(db, user, days=1, label="preview link")
    db.commit()
    return {"token": token, "path": f"/enter?token={token}&to={'/driver' if role == 'driver' else '/portal'}", "role": role, "name": user.name}


# ----------------------------------------------------------------------------- clean-up
def sweep(db: Session) -> dict:
    """Remove expired sign-ins and guest companies nobody has opened for a while."""
    now = utcnow()
    with tenant.system():
        gone = db.execute(delete(M.AuthSession).where(M.AuthSession.expires <= now)).rowcount or 0
        stale = list(db.scalars(select(M.Company.id).where(M.Company.kind == "guest",
                                                          M.Company.last_seen < now - timedelta(hours=config.GUEST_IDLE_HOURS))))
    for cid in stale:
        carrier.delete_company(db, cid)
    if stale or gone:
        _cache.clear()
    return {"sessions": gone, "guests": len(stale)}
