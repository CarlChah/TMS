"""Which carrier is loaded: the sample or a company's uploaded data.

``replace_carrier`` is the one place that swaps the loaded carrier. Upload,
switching back to the sample and "Restart" all go through it. It keeps the
company row (and the stored upload that points at it) and replaces everything
else that company owns.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import config, importer, seed, workbook
from . import db as dbm
from . import models as M
from . import services as S
from .geo import graph


def stored(db: Session) -> M.StoredDataset | None:
    """The company's saved upload, if it has one."""
    co = S.company(db)
    if co is None:
        return None
    return db.scalars(select(M.StoredDataset).where(M.StoredDataset.company_id == co.id).order_by(M.StoredDataset.id.desc())).first()


def source(db: Session) -> str:
    """"sample" or "upload": what the loaded carrier came from."""
    co = S.company(db)
    return ((co.settings or {}).get("source") if co else None) or "sample"


def _clear(db: Session, company_id: int) -> None:
    """Delete everything the company owns except the company row and its stored upload."""
    keep = {M.Company.__table__, M.StoredDataset.__table__}
    by_table = {m.local_table: m.class_ for m in dbm.Base.registry.mappers}
    for table in reversed(dbm.Base.metadata.sorted_tables):  # children before the rows they point to
        if table in keep or table not in by_table:
            continue
        model = by_table[table]
        db.execute(delete(model).where(model.company_id == company_id))
    db.flush()
    db.expire_all()


def replace_carrier(db: Session, ds: dict, source: str = "sample") -> M.Company:
    """Swap the loaded carrier for ``ds``. The caller holds the engine lock and commits."""
    from .sim.engine import engine

    problems = importer.validate(ds)
    if problems:  # checked before anything is deleted
        raise ValueError("; ".join(problems))
    co = S.company(db)
    if co is not None:
        _clear(db, co.id)
    co = importer.load_dataset(db, {**ds, "source": source}, company=co)
    st = S.sim(db)
    if source == "upload":
        S.log(db, "data_loaded", f"{co.name} loaded from an uploaded workbook: {len(ds['tractors'])} tractors and {len(ds['orders'])} orders "
                                 f"over {ds.get('days', 0)} days.", actor="dispatcher")
    else:
        S.log(db, "demo_loaded", f"Sample carrier {config.DEMO_COMPANY} loaded: seed {st.seed}.", actor="system")
    engine.reset_cache()
    graph().set_closed(set())
    return co


def restart(db: Session, seed_value: int | None = None, want: str | None = None) -> M.Company:
    """Put the loaded carrier back to its first morning, or switch to ``want`` ("sample" or "upload")."""
    which = want or source(db)
    if which == "upload":
        row = stored(db)
        if row is None:
            raise LookupError("No uploaded data is saved. Upload a workbook first.")
        return replace_carrier(db, workbook.from_json(row.payload), "upload")
    return replace_carrier(db, seed.generate(seed_value), "sample")


def save_upload(db: Session, ds: dict, filename: str, summary: dict) -> M.StoredDataset:
    """Keep the parsed workbook so the carrier can be restarted from it. One per company: a new upload replaces the last."""
    co = S.company(db)
    row = stored(db)
    if row is None:
        row = M.StoredDataset(company_id=co.id, created=datetime.now(timezone.utc).replace(tzinfo=None), name="")
        db.add(row)
    row.name, row.filename, row.payload, row.summary, row.created = ds["company"]["name"], filename[:200], workbook.to_json(ds), summary, datetime.now(timezone.utc).replace(tzinfo=None)
    db.flush()
    return row
