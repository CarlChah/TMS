"""Database engine and session. PostgreSQL in Docker; SQLite for a no-install quick start and tests."""
from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import ForeignKey, Integer, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, declared_attr, mapped_column, sessionmaker, with_loader_criteria
from sqlalchemy.pool import StaticPool

from . import config, tenant


class Base(DeclarativeBase):
    pass


class Owned:
    """A table whose rows belong to one company. Every such table must inherit this, so its rows are filtered."""

    @declared_attr
    def company_id(cls) -> Mapped[int]:
        return mapped_column(Integer, ForeignKey("company.id"), index=True)


NOT_OWNED = {"company", "auth_session"}  # tables with a company link that are deliberately read across companies


def check_owned(base=None) -> None:
    """Refuse to start if a table carries ``company_id`` but would not be filtered by company."""
    base = base or Base
    base.registry.configure()
    for m in base.registry.mappers:
        if "company_id" in m.local_table.c and m.local_table.name not in NOT_OWNED and not issubclass(m.class_, Owned):
            raise RuntimeError(f"Table {m.local_table.name} has company_id but its model does not inherit db.Owned, "
                               "so one company could read another's rows. Declare it as class X(Owned, Base).")


def _default_sql(col, dialect) -> str | None:
    """The column's default written as SQL, for rows that exist before the column does. None when it has none."""
    import json

    from sqlalchemy import JSON, literal
    d = col.default
    if d is None or getattr(d, "is_sequence", False) or getattr(d, "is_clause_element", False):
        return None
    try:
        value = d.arg(None) if d.is_callable else d.arg
        if isinstance(col.type, JSON):
            value, kind = json.dumps(value), None
        else:
            kind = col.type
        lit = literal(value, kind) if kind is not None else literal(value)
        return str(lit.compile(dialect=dialect, compile_kwargs={"literal_binds": True}))
    except Exception:
        return None


def add_missing_columns(eng=None, base=None) -> list[str]:
    """Bring an older database up to the current models without losing what is saved in it.

    ``create_all`` makes new tables but never touches an existing one, so a column added to a model would be
    missing from a database that already holds companies and accounts. This adds each missing column, filling
    existing rows with the column's default. It only ever adds: a renamed, retyped or removed column needs its
    own written step, and until then the old column is simply left in place.
    """
    from sqlalchemy import inspect
    eng = eng or engine
    base = base or Base
    insp = inspect(eng)
    prep = eng.dialect.identifier_preparer
    added: list[str] = []
    with eng.begin() as conn:
        for table in base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                sql = f"ALTER TABLE {prep.quote(table.name)} ADD COLUMN {prep.quote(col.name)} {col.type.compile(dialect=eng.dialect)}"
                default = _default_sql(col, eng.dialect)
                if default is not None:
                    sql += f" DEFAULT {default}"
                    if not col.nullable:
                        sql += " NOT NULL"
                # A required column with no default is added as optional: existing rows have nothing to put there.
                conn.exec_driver_sql(sql)
                added.append(f"{table.name}.{col.name}")
    return added


def make_engine(url: str | None = None):
    url = url or config.DATABASE_URL
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    if url.startswith("sqlite"):
        kw = {"connect_args": {"check_same_thread": False, "timeout": 30}}
        if ":memory:" in url or url.endswith("://"):
            kw["poolclass"] = StaticPool
        eng = create_engine(url, **kw)
        on_disk = "poolclass" not in kw

        if on_disk:
            @event.listens_for(eng, "begin")
            def _begin(conn):
                # Take the write lock up front for work that will write, and wait for it, rather than
                # fail later when a read turns into a write.
                conn.exec_driver_sql("BEGIN IMMEDIATE" if tenant.is_writing() else "BEGIN")

        @event.listens_for(eng, "connect")
        def _pragma(dbapi, _):
            if on_disk:
                dbapi.isolation_level = None  # the driver stops opening transactions itself; _begin does it
            cur = dbapi.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        return eng
    return create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def _company_class():
    from .models import Company
    return Company


@event.listens_for(SessionLocal, "do_orm_execute")
def _only_this_company(state) -> None:
    """Limit every ORM read, update and delete to the company the code is working for."""
    if not (state.is_select or state.is_update or state.is_delete) or state.is_column_load or state.is_relationship_load:
        return
    who = tenant.state()
    if who == tenant.SYSTEM:
        return
    if who == tenant.UNSET:
        raise RuntimeError("A database query ran with no company selected. Wrap it in tenant.use(company_id) or tenant.system().")
    cid = int(who)
    Company = _company_class()
    state.statement = state.statement.options(
        with_loader_criteria(Owned, lambda cls: cls.company_id == cid, include_aliases=True),
        with_loader_criteria(Company, lambda cls: cls.id == cid, include_aliases=True),
    )


@event.listens_for(SessionLocal, "transient_to_pending")
def _stamp_on_add(_session, obj) -> None:
    """A new row belongs to the company the code was working for when it was added."""
    who = tenant.state()
    if isinstance(obj, Owned) and isinstance(who, int) and obj.company_id is None:
        obj.company_id = who


@event.listens_for(SessionLocal, "before_flush")
def _stamp_company(session, _ctx, _instances) -> None:
    """New rows get the current company; a row for another company is refused."""
    who = tenant.state()
    for obj in session.new:
        if not isinstance(obj, Owned):
            continue
        if isinstance(who, int):
            if obj.company_id is None:
                obj.company_id = who
            elif obj.company_id != who:
                raise RuntimeError("Tried to save a record for a different company.")
        elif obj.company_id is None:
            raise RuntimeError("A record was saved with no company selected.")
    if isinstance(who, int):
        for obj in session.dirty:
            if isinstance(obj, Owned) and obj.company_id != who:
                raise RuntimeError("Tried to change a record of a different company.")


def rebind(url: str) -> None:
    """Point the app at another database (used by tests)."""
    global engine
    engine = make_engine(url)
    SessionLocal.configure(bind=engine)


@contextmanager
def session_scope():
    s: Session = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_db():
    s: Session = SessionLocal()
    try:
        yield s
    finally:
        s.close()
