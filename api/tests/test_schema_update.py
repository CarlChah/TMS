"""An update must not lose saved data: a database made by an older version gains the new columns in place."""
from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app import db as dbm


def test_new_columns_are_added_and_rows_kept(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path}/old.db")

    class Old(DeclarativeBase):
        pass

    class ThingV1(Old):
        __tablename__ = "thing"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)
        name: Mapped[str] = mapped_column(String(40))

    Old.metadata.create_all(eng)
    with eng.begin() as c:
        c.execute(text("INSERT INTO thing (id, name) VALUES (1, 'kept')"))

    class New(DeclarativeBase):
        pass

    class ThingV2(New):
        __tablename__ = "thing"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)
        name: Mapped[str] = mapped_column(String(40))
        score: Mapped[float] = mapped_column(Float, default=1.5)
        active: Mapped[bool] = mapped_column(Boolean, default=True)
        label: Mapped[str] = mapped_column(String(20), default="it's new")
        extra: Mapped[dict] = mapped_column(JSON, default=dict)
        seen: Mapped[object] = mapped_column(DateTime, nullable=True)
        required: Mapped[int] = mapped_column(Integer)

    class Other(New):
        __tablename__ = "other"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)

    New.metadata.create_all(eng)
    added = dbm.add_missing_columns(eng, New)
    assert set(added) == {"thing.score", "thing.active", "thing.label", "thing.extra", "thing.seen", "thing.required"}
    assert inspect(eng).has_table("other")

    from sqlalchemy.orm import Session
    with Session(eng) as s:
        t = s.get(ThingV2, 1)
        assert (t.name, t.score, t.active, t.label, t.extra, t.seen) == ("kept", 1.5, True, "it's new", {}, None)
    assert dbm.add_missing_columns(eng, New) == []  # running it again changes nothing


def test_restart_keeps_accounts(anon):
    """Starting the API again on the same database (what a redeploy does) keeps companies and sign-ins."""
    from app import main

    r = anon.post("/api/auth/signup", json={"company": "Keepers", "name": "Kim", "email": "kim@example.com", "password": "correct horse 1"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    main.init_db()
    me = anon.get("/api/auth/me", headers={"Authorization": "Bearer " + token})
    assert me.status_code == 200 and me.json()["company"]["name"] == "Keepers"
