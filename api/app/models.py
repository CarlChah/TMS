"""Tables. Every record carries ``company_id`` so accounts for many companies fit later without rework.

All times are naive datetimes in *network time* (US Eastern), the clock the
carrier's dispatch office runs on.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, Owned


def _id() -> Mapped[int]:
    return mapped_column(Integer, primary_key=True, autoincrement=True)


def _co() -> Mapped[int]:
    return mapped_column(Integer, ForeignKey("company.id"), index=True)


class Company(Base):
    __tablename__ = "company"
    id: Mapped[int] = _id()
    name: Mapped[str] = mapped_column(String(120))
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    public_id: Mapped[str] = mapped_column(String(24), unique=True, index=True)  # safe to put in a link; the numeric id is not shown
    account_name: Mapped[str] = mapped_column(String(120), default="")  # what the people who signed up call their company
    kind: Mapped[str] = mapped_column(String(12), default="account")  # account | guest (a temporary try-out, removed when idle)
    created: Mapped[datetime] = mapped_column(DateTime)  # real time, UTC
    last_seen: Mapped[datetime] = mapped_column(DateTime)  # real time, UTC


class User(Owned, Base):
    """Someone who can sign in. Staff run the carrier; a driver or a customer sees only their own work."""

    __tablename__ = "user"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    email: Mapped[str | None] = mapped_column(String(254), unique=True, index=True, nullable=True)  # lower case; none for link-only access
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(12), default="dispatcher")  # owner | dispatcher | driver | customer
    # Which home screen a staff member opens on (see home.DESKS). It grants nothing: access comes from ``role``.
    desk: Mapped[str | None] = mapped_column(String(16), nullable=True)
    driver_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    customer_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[datetime] = mapped_column(DateTime)
    last_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuthSession(Base):
    """A signed-in browser. Only a hash of the token is kept, so a copy of the database cannot be used to sign in."""

    __tablename__ = "auth_session"
    id: Mapped[int] = _id()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    label: Mapped[str] = mapped_column(String(80), default="")
    created: Mapped[datetime] = mapped_column(DateTime)
    expires: Mapped[datetime] = mapped_column(DateTime)


class Invite(Owned, Base):
    """A link that lets one person join a company in a given role."""

    __tablename__ = "invite"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(12))
    desk: Mapped[str | None] = mapped_column(String(16), nullable=True)  # the home screen a staff invite starts on
    driver_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    customer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    label: Mapped[str] = mapped_column(String(120), default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime)
    expires: Mapped[datetime] = mapped_column(DateTime)
    used_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Terminal(Owned, Base):
    __tablename__ = "terminal"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    code: Mapped[str] = mapped_column(String(8), index=True)
    name: Mapped[str] = mapped_column(String(80))
    city: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(4))
    lon: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    kind: Mapped[str] = mapped_column(String(16))  # hub | terminal | market
    ltl: Mapped[bool] = mapped_column(Boolean, default=False)
    doors: Mapped[int] = mapped_column(Integer, default=0)


class Customer(Owned, Base):
    __tablename__ = "customer"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    code: Mapped[str] = mapped_column(String(12), index=True)
    name: Mapped[str] = mapped_column(String(120))
    industry: Mapped[str] = mapped_column(String(60), default="")
    priority: Mapped[int] = mapped_column(Integer, default=1)  # 1 standard, 2 preferred, 3 key account
    terms_days: Mapped[int] = mapped_column(Integer, default=30)


class Location(Owned, Base):
    __tablename__ = "location"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customer.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(4))
    lon: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    kind: Mapped[str] = mapped_column(String(16), default="both")  # shipper | receiver | both
    open_hour: Mapped[float] = mapped_column(Float, default=7.0)
    close_hour: Mapped[float] = mapped_column(Float, default=17.0)
    dwell_min: Mapped[float] = mapped_column(Float, default=60.0)
    residential: Mapped[bool] = mapped_column(Boolean, default=False)
    liftgate: Mapped[bool] = mapped_column(Boolean, default=False)
    terminal_id: Mapped[int | None] = mapped_column(ForeignKey("terminal.id"), nullable=True)  # nearest LTL terminal


class Tractor(Owned, Base):
    __tablename__ = "tractor"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    unit: Mapped[str] = mapped_column(String(12), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # sleeper | daycab
    role: Mapped[str] = mapped_column(String(12))  # otr | city | linehaul
    make: Mapped[str] = mapped_column(String(40), default="")
    year: Mapped[int] = mapped_column(Integer, default=2023)
    home_terminal_id: Mapped[int] = mapped_column(ForeignKey("terminal.id"))
    terminal_id: Mapped[int | None] = mapped_column(ForeignKey("terminal.id"), nullable=True)  # where it is parked, if at one
    mpg_factor: Mapped[float] = mapped_column(Float, default=1.0)
    status: Mapped[str] = mapped_column(String(16), default="available")  # available | on_trip | maintenance | down
    lon: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    heading: Mapped[float] = mapped_column(Float, default=0.0)
    odometer: Mapped[float] = mapped_column(Float, default=0.0)
    next_pm_miles: Mapped[float] = mapped_column(Float, default=0.0)  # odometer at next preventive maintenance
    down_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    driver_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # seated driver
    trailer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    loaded_miles: Mapped[float] = mapped_column(Float, default=0.0)
    empty_miles: Mapped[float] = mapped_column(Float, default=0.0)
    busy_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    gallons: Mapped[float] = mapped_column(Float, default=0.0)


class Trailer(Owned, Base):
    __tablename__ = "trailer"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    unit: Mapped[str] = mapped_column(String(12), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # dryvan | reefer | pup
    status: Mapped[str] = mapped_column(String(16), default="available")
    terminal_id: Mapped[int | None] = mapped_column(ForeignKey("terminal.id"), nullable=True)
    cap_weight: Mapped[float] = mapped_column(Float, default=44000.0)
    cap_pallets: Mapped[float] = mapped_column(Float, default=26.0)
    year: Mapped[int] = mapped_column(Integer, default=2021)


class Driver(Owned, Base):
    __tablename__ = "driver"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    code: Mapped[str] = mapped_column(String(12), index=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(12))  # otr | city | linehaul
    home_terminal_id: Mapped[int] = mapped_column(ForeignKey("terminal.id"))
    license: Mapped[str] = mapped_column(String(24), default="CDL-A")
    endorsements: Mapped[str] = mapped_column(String(40), default="")
    pay_type: Mapped[str] = mapped_column(String(8), default="mile")  # mile | hour
    pay_rate: Mapped[float] = mapped_column(Float, default=0.62)
    status: Mapped[str] = mapped_column(String(16), default="off")  # off | driving | on_duty | resting | waiting
    hos: Mapped[dict] = mapped_column(JSON, default=dict)
    off_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tractor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spare: Mapped[bool] = mapped_column(Boolean, default=False)
    left_home: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    miles: Mapped[float] = mapped_column(Float, default=0.0)
    earnings: Mapped[float] = mapped_column(Float, default=0.0)
    # phone access: a PIN the dispatcher issues, and whether the driver confirms stops by hand
    pin_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    pin_set: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # real time, UTC
    phone_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # real time, UTC
    hands_on: Mapped[bool] = mapped_column(Boolean, default=False)


class Order(Owned, Base):
    __tablename__ = "orders"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    number: Mapped[str] = mapped_column(String(16), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"), index=True)
    mode: Mapped[str] = mapped_column(String(4), index=True)  # FTL | LTL
    origin_id: Mapped[int] = mapped_column(ForeignKey("location.id"))
    dest_id: Mapped[int] = mapped_column(ForeignKey("location.id"))
    pickup_open: Mapped[datetime] = mapped_column(DateTime, index=True)
    pickup_close: Mapped[datetime] = mapped_column(DateTime)
    delivery_open: Mapped[datetime] = mapped_column(DateTime)
    delivery_close: Mapped[datetime] = mapped_column(DateTime)
    weight: Mapped[float] = mapped_column(Float)
    pallets: Mapped[float] = mapped_column(Float)
    freight_class: Mapped[float] = mapped_column(Float, default=70.0)
    equipment: Mapped[str] = mapped_column(String(12), default="dryvan")
    commodity: Mapped[str] = mapped_column(String(60), default="")
    service: Mapped[str] = mapped_column(String(12), default="standard")  # standard | expedited
    accessorials: Mapped[list] = mapped_column(JSON, default=list)
    miles: Mapped[float] = mapped_column(Float, default=0.0)
    # status: forecast (not yet called in) | booked | planned | dispatched | picked_up | in_transit | delivered | invoiced | cancelled | declined | expired (spot offer not taken)
    #         | brokered (a partner carrier is hauling it for us)
    status: Mapped[str] = mapped_column(String(16), index=True, default="booked")
    stage: Mapped[str] = mapped_column(String(24), default="")  # LTL leg: at_origin_terminal, linehaul, at_dest_terminal, out_for_delivery ...
    origin_terminal_id: Mapped[int | None] = mapped_column(ForeignKey("terminal.id"), nullable=True)
    dest_terminal_id: Mapped[int | None] = mapped_column(ForeignKey("terminal.id"), nullable=True)
    at_terminal_id: Mapped[int | None] = mapped_column(ForeignKey("terminal.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    pickup_late_min: Mapped[float] = mapped_column(Float, default=0.0)
    delivery_late_min: Mapped[float] = mapped_column(Float, default=0.0)
    late_cause: Mapped[str] = mapped_column(String(40), default="")
    rate: Mapped[dict] = mapped_column(JSON, default=dict)  # priced lines
    revenue: Mapped[float] = mapped_column(Float, default=0.0)
    cost: Mapped[float] = mapped_column(Float, default=0.0)  # allocated operating cost
    co2_kg: Mapped[float] = mapped_column(Float, default=0.0)
    detention_min: Mapped[float] = mapped_column(Float, default=0.0)
    notes: Mapped[str] = mapped_column(Text, default="")
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    # contract: a customer's tendered load. spot: an offer from the load board, free to leave.
    source: Mapped[str] = mapped_column(String(10), default="contract", index=True)
    carrier: Mapped[str] = mapped_column(String(40), default="")  # partner carrier's name when the load was brokered out

    customer: Mapped[Customer] = relationship(lazy="joined")
    origin: Mapped[Location] = relationship(foreign_keys=[origin_id], lazy="joined")
    dest: Mapped[Location] = relationship(foreign_keys=[dest_id], lazy="joined")


class Trip(Owned, Base):
    __tablename__ = "trip"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    number: Mapped[str] = mapped_column(String(16), index=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)  # ftl | pnd | linehaul | reposition
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("driver.id"), nullable=True, index=True)
    tractor_id: Mapped[int | None] = mapped_column(ForeignKey("tractor.id"), nullable=True, index=True)
    trailer_id: Mapped[int | None] = mapped_column(ForeignKey("trailer.id"), nullable=True)
    terminal_id: Mapped[int | None] = mapped_column(ForeignKey("terminal.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), index=True, default="planned")  # planned | dispatched | in_progress | completed | cancelled
    planned_start: Mapped[datetime] = mapped_column(DateTime, index=True)
    planned_end: Mapped[datetime] = mapped_column(DateTime)
    actual_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    actual_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    planned_loaded_mi: Mapped[float] = mapped_column(Float, default=0.0)
    planned_empty_mi: Mapped[float] = mapped_column(Float, default=0.0)
    loaded_mi: Mapped[float] = mapped_column(Float, default=0.0)
    empty_mi: Mapped[float] = mapped_column(Float, default=0.0)
    gallons: Mapped[float] = mapped_column(Float, default=0.0)
    co2_kg: Mapped[float] = mapped_column(Float, default=0.0)
    drive_min: Mapped[float] = mapped_column(Float, default=0.0)
    duty_min: Mapped[float] = mapped_column(Float, default=0.0)
    revenue: Mapped[float] = mapped_column(Float, default=0.0)
    cost: Mapped[dict] = mapped_column(JSON, default=dict)
    plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    state: Mapped[dict] = mapped_column(JSON, default=dict)  # live state while in progress
    risk: Mapped[str] = mapped_column(String(8), default="ok")  # ok | amber | red
    weight: Mapped[float] = mapped_column(Float, default=0.0)  # weight on board now
    note: Mapped[str] = mapped_column(String(200), default="")

    stops: Mapped[list["Stop"]] = relationship(back_populates="trip", order_by="Stop.seq", cascade="all, delete-orphan", lazy="selectin")


class Stop(Owned, Base):
    __tablename__ = "stop"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    trip_id: Mapped[int] = mapped_column(ForeignKey("trip.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(12))  # pickup | delivery | terminal | relocate
    name: Mapped[str] = mapped_column(String(120))
    lon: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    location_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    terminal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    order_ids: Mapped[list] = mapped_column(JSON, default=list)  # orders handled here
    drop_ids: Mapped[list] = mapped_column(JSON, default=list)  # orders unloaded here (terminal stops)
    window_open: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    window_close: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    planned_arrive: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    planned_depart: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    eta: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # the arrival time shown everywhere
    eta_base: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # the plain estimate, before anything learned from past trips
    eta_lo: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # likely range (8 arrivals in 10 fall inside), once there is history
    eta_hi: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    actual_arrive: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    actual_depart: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dwell_min: Mapped[float] = mapped_column(Float, default=30.0)
    miles: Mapped[float] = mapped_column(Float, default=0.0)  # planned miles from the previous stop
    loaded: Mapped[bool] = mapped_column(Boolean, default=False)  # is the leg into this stop loaded
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | arrived | done | skipped
    late_min: Mapped[float] = mapped_column(Float, default=0.0)
    detention_min: Mapped[float] = mapped_column(Float, default=0.0)
    pod: Mapped[dict] = mapped_column(JSON, default=dict)
    rescheduled: Mapped[bool] = mapped_column(Boolean, default=False)

    trip: Mapped[Trip] = relationship(back_populates="stops")


class Event(Owned, Base):
    """The audit trail: every status change, plan change and manual override."""

    __tablename__ = "event"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)  # simulation time
    kind: Mapped[str] = mapped_column(String(32), index=True)
    entity: Mapped[str] = mapped_column(String(16), default="")
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(24), default="system")  # system | dispatcher | autopilot | driver | signal
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)


Index("ix_event_entity", Event.entity, Event.entity_id)


class Signal(Owned, Base):
    """An outside condition: traffic, weather, a closure, a breakdown, a dock delay."""

    __tablename__ = "signal"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    kind: Mapped[str] = mapped_column(String(16), index=True)  # traffic | accident | weather | closure | breakdown | dock_delay
    label: Mapped[str] = mapped_column(String(160))
    start: Mapped[datetime] = mapped_column(DateTime, index=True)
    end: Mapped[datetime] = mapped_column(DateTime, index=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    radius_mi: Mapped[float] = mapped_column(Float, default=0.0)
    factor: Mapped[float] = mapped_column(Float, default=1.0)  # speed multiplier inside the area (0 = closed)
    edges: Mapped[list] = mapped_column(JSON, default=list)  # road graph edges affected
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(16), default="simulator")  # simulator | manual | provider
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Alert(Owned, Base):
    __tablename__ = "alert"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    kind: Mapped[str] = mapped_column(String(24))  # late_risk | hos_risk | breakdown | unassigned | closure
    severity: Mapped[str] = mapped_column(String(8), default="amber")
    trip_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON, default=list)  # suggested fixes
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)  # open | applied | dismissed | cleared
    resolution: Mapped[str] = mapped_column(String(200), default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Plan(Owned, Base):
    """One optimizer run, kept so plans can be compared side by side."""

    __tablename__ = "plan"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(16), default="ftl")  # ftl | linehaul | pnd
    created: Mapped[datetime] = mapped_column(DateTime)  # simulation time
    objective: Mapped[dict] = mapped_column(JSON, default=dict)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    kpis: Mapped[dict] = mapped_column(JSON, default=dict)
    baseline: Mapped[dict] = mapped_column(JSON, default=dict)
    solution: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | committed | superseded
    actor: Mapped[str] = mapped_column(String(24), default="dispatcher")


class Invoice(Owned, Base):
    __tablename__ = "invoice"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    number: Mapped[str] = mapped_column(String(16), index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"), index=True)
    issued: Mapped[datetime] = mapped_column(DateTime)
    due: Mapped[datetime] = mapped_column(DateTime)
    lines: Mapped[list] = mapped_column(JSON, default=list)
    total: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(12), default="issued")  # issued | paid


class Settlement(Owned, Base):
    """Driver pay for one trip."""

    __tablename__ = "settlement"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    driver_id: Mapped[int] = mapped_column(ForeignKey("driver.id"), index=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("trip.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime)
    miles: Mapped[float] = mapped_column(Float, default=0.0)
    hours: Mapped[float] = mapped_column(Float, default=0.0)
    lines: Mapped[list] = mapped_column(JSON, default=list)
    amount: Mapped[float] = mapped_column(Float, default=0.0)


class Message(Owned, Base):
    """One line of the conversation between a driver and the dispatch office."""

    __tablename__ = "message"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    driver_id: Mapped[int] = mapped_column(ForeignKey("driver.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)  # simulation time
    sender: Mapped[str] = mapped_column(String(10))  # driver | dispatch
    kind: Mapped[str] = mapped_column(String(12), default="chat")  # chat | report
    body: Mapped[str] = mapped_column(Text)
    trip_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)  # seen by the other side
    uid: Mapped[str] = mapped_column(String(40), default="", index=True)  # set by the phone, so a resend is not stored twice


class Document(Owned, Base):
    """A picture a driver captured: a signature, freight on the dock, a bill of lading, damage."""

    __tablename__ = "document"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("driver.id"), nullable=True, index=True)
    trip_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    stop_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    order_ids: Mapped[list] = mapped_column(JSON, default=list)
    kind: Mapped[str] = mapped_column(String(16))  # signature | photo
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column(Integer, default=0)
    ts: Mapped[datetime] = mapped_column(DateTime)  # simulation time
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class SimState(Owned, Base):
    __tablename__ = "sim_state"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    now: Mapped[datetime] = mapped_column(DateTime)
    start: Mapped[datetime] = mapped_column(DateTime)
    speed: Mapped[float] = mapped_column(Float, default=60.0)
    running: Mapped[bool] = mapped_column(Boolean, default=False)
    seed: Mapped[int] = mapped_column(Integer, default=7)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)  # autopilot, objective, random signals ...
    counters: Mapped[dict] = mapped_column(JSON, default=dict)  # numbering and scheduler marks


class StoredDataset(Owned, Base):
    """A carrier's uploaded data, kept whole so a restart can load it again. One row per company."""

    __tablename__ = "dataset"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    name: Mapped[str] = mapped_column(String(120))  # the carrier's name in the file
    filename: Mapped[str] = mapped_column(String(200), default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)  # the dataset dictionary, dates as text
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created: Mapped[datetime] = mapped_column(DateTime)
class LocationAddress(Owned, Base):
    """The street address and ZIP code of a place a customer added. Kept beside ``location`` so that table is unchanged."""

    __tablename__ = "location_address"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    location_id: Mapped[int] = mapped_column(ForeignKey("location.id"), index=True)
    street: Mapped[str] = mapped_column(String(120), default="")
    zip: Mapped[str] = mapped_column(String(10), default="", index=True)


class PortalAccess(Owned, Base):
    """A link the carrier has handed out: a customer's way into the portal, or a share link to one shipment.

    Only a hash of the key is kept, so a copy of the database does not open anybody's freight.
    """

    __tablename__ = "portal_access"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True, index=True)  # set: the link shows this one shipment
    kind: Mapped[str] = mapped_column(String(12), default="customer")  # customer | shipment
    token_hash: Mapped[str] = mapped_column(String(64), index=True, default="")  # shipment links: SHA-256 of the code
    session_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # customer links: the sign-in session to revoke
    label: Mapped[str] = mapped_column(String(80), default="")
    created: Mapped[datetime] = mapped_column(DateTime)  # real time, UTC
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class Quote(Owned, Base):
    """A price a customer asked for. It holds for a while and can be booked as it stands."""

    __tablename__ = "quote"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"), index=True)
    number: Mapped[str] = mapped_column(String(16), index=True)
    created: Mapped[datetime] = mapped_column(DateTime, index=True)  # network time
    expires: Mapped[datetime] = mapped_column(DateTime)
    inputs: Mapped[dict] = mapped_column(JSON, default=dict)
    options: Mapped[list] = mapped_column(JSON, default=list)  # one priced option per mode and service level
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)  # open | booked
    chosen: Mapped[str] = mapped_column(String(24), default="")
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True, index=True)
    reference: Mapped[str] = mapped_column(String(40), default="")  # the customer's own PO or reference number


class OrderFile(Owned, Base):
    """A document kept with an order: a signed bill of lading, a delivery receipt, a photo, a lumper receipt.

    This row is the label on the folder. The bytes are held by ``storage`` under ``blob_key``.
    """

    __tablename__ = "order_file"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="other")  # see paperwork.FILE_KINDS
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    blob_key: Mapped[str] = mapped_column(String(80), index=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    uploaded_by: Mapped[str] = mapped_column(String(120), default="")  # a name, for the list
    uploaded_role: Mapped[str] = mapped_column(String(12), default="staff")  # staff | customer | driver
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    customer_visible: Mapped[bool] = mapped_column(Boolean, default=False)  # may the order's customer open it
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)  # network time, like the rest of the order's history
    created: Mapped[datetime] = mapped_column(DateTime)  # real time, UTC


class FileBlob(Owned, Base):
    """The bytes of a stored file, when files are kept in the database (see storage.py)."""

    __tablename__ = "file_blob"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class OrderCharge(Owned, Base):
    """An extra charge on an order, beyond the quoted price: detention, a lumper fee, a redelivery.

    pending: recorded, waiting for someone to approve it. approved: will go on the invoice.
    invoiced: on an invoice (``invoice_id``). void: withdrawn.
    """

    __tablename__ = "order_charge"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    code: Mapped[str] = mapped_column(String(24))  # see paperwork.CHARGE_TYPES
    label: Mapped[str] = mapped_column(String(160))
    quantity: Mapped[float] = mapped_column(Float, default=1.0)
    unit: Mapped[str] = mapped_column(String(12), default="flat")  # flat | hour | day | each
    rate: Mapped[float] = mapped_column(Float, default=0.0)
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    source: Mapped[str] = mapped_column(String(12), default="manual")  # manual | upload
    note: Mapped[str] = mapped_column(String(300), default="")
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the receipt that backs it, if one was attached
    invoice_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    created_by: Mapped[str] = mapped_column(String(120), default="")
    decided_by: Mapped[str] = mapped_column(String(120), default="")
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)  # network time


class Paperwork(Owned, Base):
    """What the paper says about an order, typed in or uploaded: the reference numbers and what the receiver signed for."""

    __tablename__ = "paperwork"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # see paperwork.PAPER_FIELDS
    updated_by: Mapped[str] = mapped_column(String(120), default="")
    ts: Mapped[datetime] = mapped_column(DateTime)  # network time of the last change


class Claim(Owned, Base):
    """A customer's request to be paid for freight that arrived damaged, short or not at all."""

    __tablename__ = "claim"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"), index=True)
    number: Mapped[str] = mapped_column(String(16), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # damage | shortage | loss | delay
    description: Mapped[str] = mapped_column(Text, default="")
    amount_claimed: Mapped[float] = mapped_column(Float, default=0.0)
    amount_settled: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)  # open | approved | denied | paid
    resolution: Mapped[str] = mapped_column(String(300), default="")
    filed_by: Mapped[str] = mapped_column(String(120), default="")
    filed_role: Mapped[str] = mapped_column(String(12), default="staff")
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)  # network time filed
    closed: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EtaLeg(Owned, Base):
    """What the carrier saw on one finished leg and dock visit: the raw history arrival times are learned from.

    Only things a real carrier records: where and when the truck left and arrived, the driving minutes its
    logging device counted, what the plan said the leg would take, and how long the stop took.
    """

    __tablename__ = "eta_leg"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    trip_kind: Mapped[str] = mapped_column(String(12))
    stop_kind: Mapped[str] = mapped_column(String(12))
    place: Mapped[int] = mapped_column(Integer, default=0)  # location id, or minus the terminal id
    lon: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    miles: Mapped[float] = mapped_column(Float, default=0.0)
    depart: Mapped[datetime] = mapped_column(DateTime)  # when the leg began
    arrive: Mapped[datetime] = mapped_column(DateTime, index=True)
    leave: Mapped[datetime] = mapped_column(DateTime)
    drive_min: Mapped[float] = mapped_column(Float, default=0.0)  # driving minutes on the leg, rests and repairs excluded
    plan_min: Mapped[float] = mapped_column(Float, default=0.0)  # what the planning speed said the leg would take
    dwell_plan: Mapped[float] = mapped_column(Float, default=0.0)
    early_min: Mapped[float] = mapped_column(Float, default=0.0)  # arrived this long before the appointment opened
    stay_min: Mapped[float] = mapped_column(Float, default=0.0)  # arrival to departure


class EtaCheck(Owned, Base):
    """One arrival time as it was shown, kept so it can be marked against what happened.

    Written before the truck arrives and never changed except to fill in ``actual``, so every row is a forecast
    of a trip the method had not seen.
    """

    __tablename__ = "eta_check"
    id: Mapped[int] = _id()
    company_id: Mapped[int] = _co()
    stop_id: Mapped[int] = mapped_column(Integer, index=True)
    trip_kind: Mapped[str] = mapped_column(String(12))
    made: Mapped[datetime] = mapped_column(DateTime)
    bucket: Mapped[int] = mapped_column(Integer)  # how far ahead the forecast looked (see eta.BUCKETS)
    base: Mapped[datetime] = mapped_column(DateTime)  # the plain estimate
    learned: Mapped[datetime] = mapped_column(DateTime)  # the estimate after learning (equal to base while there is no history)
    lo: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    hi: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    history: Mapped[int] = mapped_column(Integer, default=0)  # finished legs the method had learned from when it made this forecast
    actual: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
