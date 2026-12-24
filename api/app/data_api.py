"""The Data screen's endpoints: download the template, check a workbook, load it, and switch back to the sample."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import carrier, config, rules, seed, workbook
from . import models as M
from . import services as S
from .db import get_db
from .sim.engine import LOCK

router = APIRouter(prefix="/api/data", tags=["data"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(data: bytes, name: str) -> Response:
    return Response(content=data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


def _state(db: Session) -> dict:
    co, st = S.company(db), S.sim(db)

    def count(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(model.company_id == co.id, *where)) or 0

    row = carrier.stored(db)
    return {
        "source": carrier.source(db), "company": co.name, "sample_company": config.DEMO_COMPANY,
        "loaded": {"terminals": count(M.Terminal), "customers": count(M.Customer), "locations": count(M.Location), "tractors": count(M.Tractor),
                   "trailers": count(M.Trailer), "drivers": count(M.Driver), "orders_ftl": count(M.Order, M.Order.mode == "FTL"),
                   "orders_ltl": count(M.Order, M.Order.mode == "LTL"), "start": st.start.isoformat(), "days": int(st.counters.get("days", 14))},
        "upload": None if row is None else {"company": row.name, "filename": row.filename, "saved": row.created.isoformat(), "summary": row.summary},
        "limits": {**workbook.LIMITS, "days": workbook.MAX_DAYS, "megabytes": workbook.MAX_BYTES // (1024 * 1024)},
    }


@router.get("")
def data_state(db: Session = Depends(get_db)):
    """What is loaded now, and whether an upload is saved."""
    return _state(db)


@router.get("/format")
def data_format():
    """Every sheet and column the workbook can have."""
    return workbook.spec()


@router.get("/rules")
def data_rules():
    """Every business rule the rules sheet can set, with its standard value."""
    return rules.spec()


@router.get("/template.xlsx")
def template():
    """The blank format, filled with a small example carrier that loads as it is."""
    return _xlsx(workbook.template_bytes(), "tms-data-template.xlsx")


@router.get("/sample.xlsx")
def sample_workbook():
    """The sample carrier in the upload format: a full-size example to copy from."""
    ds = seed.generate()
    intro = (f"This is the sample carrier, {config.DEMO_COMPANY}, written in the upload format. Use it as a full-size example. Uploading it gives a "
             "close copy of the sample; spot loads are priced at a flat share of the contract rate.")
    return _xlsx(workbook.write_workbook(ds, intro), "gehirntruckop-sample-data.xlsx")


async def _body(request: Request) -> bytes:
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > workbook.MAX_BYTES:
        raise HTTPException(413, f"The file is larger than {workbook.MAX_BYTES // (1024 * 1024)} MB, the most one upload can be.")
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > workbook.MAX_BYTES:
            raise HTTPException(413, f"The file is larger than {workbook.MAX_BYTES // (1024 * 1024)} MB, the most one upload can be.")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/check")
async def check(request: Request, filename: str = Query("", max_length=200)):
    """Read a workbook and report every problem. Nothing is saved. Send the .xlsx file as the request body."""
    _, report = workbook.read_workbook(await _body(request), filename)
    return report


@router.post("/upload")
async def upload(request: Request, filename: str = Query("", max_length=200), db: Session = Depends(get_db)):
    """Check a workbook and, if it is clean, save it and load it in place of the current carrier."""
    ds, report = workbook.read_workbook(await _body(request), filename)
    if ds is None:
        return {**report, "loaded": False}
    with LOCK:
        try:
            carrier.replace_carrier(db, ds, "upload")
            carrier.save_upload(db, ds, filename, report["summary"])
            S.sim(db).running = False
            db.commit()
        except ValueError as e:
            db.rollback()
            report["errors"].append({"sheet": "file", "row": None, "column": None, "message": str(e)[:400]})
            return {**report, "ok": False, "error_count": report["error_count"] + 1, "loaded": False}
        except Exception:
            db.rollback()
            raise
        return {**report, "loaded": True, "state": _state(db)}


@router.post("/activate")
def activate(body: dict = Body(...), db: Session = Depends(get_db)):
    """Switch between the sample carrier and the saved upload. Either one starts again from its first morning."""
    want = body.get("source")
    if want not in ("sample", "upload"):
        raise HTTPException(400, "source is sample or upload.")
    with LOCK:
        try:
            carrier.restart(db, want=want)
            S.sim(db).running = False
            db.commit()
        except LookupError as e:
            db.rollback()
            raise HTTPException(404, str(e)) from None
        except Exception:
            db.rollback()
            raise
        return _state(db)


@router.delete("/upload")
def forget_upload(db: Session = Depends(get_db)):
    """Delete the saved upload. If it is the loaded carrier, the sample takes its place."""
    with LOCK:
        row = carrier.stored(db)
        if row is None:
            raise HTTPException(404, "No uploaded data is saved.")
        try:
            if carrier.source(db) == "upload":
                carrier.restart(db, want="sample")
                S.sim(db).running = False
            db.delete(row)
            db.commit()
        except Exception:
            db.rollback()
            raise
        return _state(db)
