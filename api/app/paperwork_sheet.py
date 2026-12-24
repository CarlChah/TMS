"""Paperwork details and extra charges for many orders at once, from a spreadsheet.

A billing clerk usually has this as a list already: yesterday's delivery
receipts keyed in, or a sheet of lumper and detention charges from the drivers'
paperwork. The workbook has two sheets, ``paperwork`` and ``charges``, and each
row names an order by its number. Either sheet can be left out. A ``.csv`` file
is read as one sheet; its columns decide which.

Like the company data upload, the file is checked in full first and every
problem is reported with its sheet, row and column. Nothing is saved unless the
whole file is clean.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as M
from . import paperwork as P
from . import services as S
from .workbook import Report, _blank, _datetime, _key, _open, _text

MAX_ROWS = 5000

# column name -> the names people actually use for it
PAPER_ALIASES = {
    "bol_number": ("bol", "bol_no", "bill_of_lading", "bill_of_lading_number", "bl_number"),
    "po_number": ("po", "po_no", "purchase_order", "customer_po", "customer_po_number"),
    "pro_number": ("pro", "pro_no", "tracking_number"),
    "seal_number": ("seal", "seal_no"),
    "pieces_shipped": ("pieces", "pieces_loaded", "piece_count", "shipped"),
    "pieces_received": ("received", "pieces_delivered", "pieces_signed_for"),
    "scale_weight": ("weight", "actual_weight", "scale_weight_lb", "weight_lb"),
    "declared_value": ("value", "declared"),
    "received_by": ("signed_by", "receiver", "signature", "pod_name"),
    "received_at": ("signed_at", "delivered_at", "pod_time", "pod_date"),
    "exceptions": ("exception", "osd", "damage", "exceptions_noted"),
    "notes": ("note", "comments", "comment"),
}
CHARGE_COLS = {
    "order": ("order_number", "order_no", "shipment", "load", "load_number"),
    "charge": ("code", "charge_code", "charge_type", "type", "kind", "accessorial"),
    "quantity": ("qty", "hours", "days", "units"),
    "rate": ("unit_rate", "price"),
    "amount": ("total", "charge_amount", "amt"),
    "note": ("notes", "description", "reason", "comment"),
    "approved": ("approve", "ok_to_bill", "bill"),
}
CHARGE_WORDS = {
    "detention": ("wait_time", "waiting", "waiting_time", "det"), "layover": ("lay_over", "overnight"), "lumper": ("lumper_fee", "unloading", "unload"),
    "driver_assist": ("driver_unload", "driver_load", "assist"), "redelivery": ("re_delivery", "redeliver", "second_attempt"),
    "reconsignment": ("reconsign", "diversion"), "stop_off": ("extra_stop", "stop", "stopoff", "stop_charge"), "reweigh": ("reweigh_and_reclass", "reclass", "re_weigh"),
    "storage": ("storage_fee",), "tolls": ("toll",), "liftgate": ("lift_gate",), "residential": ("residential_delivery",), "inside": ("inside_delivery",),
    "fuel_adjustment": ("fuel_surcharge_adjustment", "fuel", "fsc", "fuel_surcharge"), "tonu": ("truck_ordered_not_used", "cancellation", "cancel_fee"),
    "credit": ("discount", "refund", "allowance"), "other": ("misc", "miscellaneous", "other_charge"),
}


def _charge_code(v) -> str | None:
    k = _key(v)
    for code, (label, *_rest) in P.CHARGE_TYPES.items():
        if k in (code, _key(label), *CHARGE_WORDS.get(code, ())):
            return code
    return None


def _rows_xlsx(data: bytes, rep: Report) -> dict[str, list[list]] | None:
    wb = _open(data, rep)
    if wb is None:
        return None
    out: dict[str, list[list]] = {}
    try:
        for ws in wb.worksheets:
            name = _key(ws.title)
            name = {"paperwork": "paperwork", "paperwork_details": "paperwork", "details": "paperwork", "pod": "paperwork", "charges": "charges",
                    "extra_charges": "charges", "accessorials": "charges"}.get(name)
            if name is None or name in out:
                continue
            rows = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i > MAX_ROWS + 50:
                    rep.err(name, None, None, f"The sheet has more than {MAX_ROWS:,} rows, the most one upload can hold.")
                    break
                rows.append(list(row))
            out[name] = rows
    except Exception:
        rep.err("file", None, None, "The workbook could not be read. Check it for merged cells or damaged rows.")
        return None
    finally:
        wb.close()
    if not out:
        rep.err("file", None, None, "The workbook has no sheet named paperwork or charges. Download the template to see the layout.")
        return None
    return out


def _rows_csv(data: bytes, rep: Report) -> dict[str, list[list]] | None:
    if len(data) > P.MAX_FILE_BYTES:
        rep.err("file", None, None, "The file is too large.")
        return None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    rows = [r for r in csv.reader(io.StringIO(text))]
    if len(rows) > MAX_ROWS + 50:
        rep.err("file", None, None, f"The file has more than {MAX_ROWS:,} rows, the most one upload can hold.")
        return None
    head = {_key(c) for c in (rows[0] if rows else [])}
    is_charges = bool(head & {"charge", "amount", *CHARGE_COLS["charge"], *CHARGE_COLS["amount"]})
    return {"charges" if is_charges else "paperwork": rows}


def _table(rows: list[list], sheet: str, columns: dict[str, tuple], rep: Report) -> list[dict]:
    """Rows as dictionaries keyed by our column names. The first row that has anything in it is the header."""
    start = next((i for i, r in enumerate(rows) if any(not _blank(c) for c in r)), None)
    if start is None:
        return []
    lookup = {}
    for name, aliases in columns.items():
        for a in (name, *aliases):
            lookup.setdefault(a, name)
    cols: dict[int, str] = {}
    for j, c in enumerate(rows[start]):
        k = _key(c)
        if not k:
            continue
        if k in lookup:
            if lookup[k] in cols.values():
                rep.err(sheet, start + 1, str(c), f"Two columns both mean {lookup[k]}. Keep one.")
            cols[j] = lookup[k]
        else:
            rep.warn(sheet, start + 1, str(c), f"Column {c} is not one this sheet uses, so it is ignored.")
    if "order" not in cols.values():
        rep.err(sheet, start + 1, "order", "The sheet needs a column named order, holding the order number each row belongs to.")
        return []
    out = []
    for i in range(start + 1, len(rows)):
        r = rows[i]
        d = {cols[j]: r[j] for j in cols if j < len(r) and not _blank(r[j])}
        if d:
            d["_row"] = i + 1
            out.append(d)
    return out


def read(db: Session, data: bytes, filename: str = "") -> tuple[dict | None, dict]:
    """Parse and check an upload. Returns (what to save, or None if anything is wrong; the report)."""
    rep = Report()
    if not data:
        rep.err("file", None, None, "The file is empty.")
        return None, rep.as_dict()
    sheets = _rows_csv(data, rep) if filename.lower().endswith(".csv") else _rows_xlsx(data, rep)
    if sheets is None:
        return None, rep.as_dict()
    orders = {o.number.upper(): o for o in db.scalars(select(M.Order).where(M.Order.status != "forecast"))}

    def order_of(d: dict, sheet: str) -> M.Order | None:
        num = _text(d.get("order", "")).upper()
        if not num:
            rep.err(sheet, d["_row"], "order", "This row has no order number.")
            return None
        o = orders.get(num)
        if o is None:
            rep.err(sheet, d["_row"], "order", f"There is no order numbered {num}. Check it against the Orders screen.")
        return o

    plan: dict = {"paperwork": [], "charges": []}
    # paperwork details
    seen: dict[int, int] = {}
    paper_cols = {"order": CHARGE_COLS["order"], **PAPER_ALIASES}
    for d in _table(sheets.get("paperwork", []), "paperwork", paper_cols, rep):
        o = order_of(d, "paperwork")
        fields, ok = {}, o is not None
        for k, v in d.items():
            if k in ("order", "_row"):
                continue
            try:
                if P.PAPER_FIELDS[k][1] == "datetime":
                    try:
                        v = _datetime(v)
                    except ValueError:
                        raise HTTPException(400, f"{P.PAPER_FIELDS[k][0]} must be a date and time, like 2027-01-12 14:30.") from None
                elif P.PAPER_FIELDS[k][1] != "number":
                    v = _text(v)
                fields.update(P.clean_paper({k: v}))
            except HTTPException as e:
                rep.err("paperwork", d["_row"], k, str(e.detail))
                ok = False
        if not ok:
            continue
        if not fields:
            rep.warn("paperwork", d["_row"], None, f"The row for {o.number} has no details in it, so it is skipped.")
            continue
        if o.id in seen:
            rep.err("paperwork", d["_row"], "order", f"{o.number} is on two rows (also row {seen[o.id]}). Put each order on one row.")
            continue
        seen[o.id] = d["_row"]
        s, r = fields.get("pieces_shipped"), fields.get("pieces_received")
        if s is not None and r is not None and r > s:
            rep.warn("paperwork", d["_row"], "pieces_received", f"{o.number}: more pieces received ({r}) than shipped ({s}).")
        plan["paperwork"].append((o, fields))
    # extra charges
    existing = {(c.order_id, c.code, round(c.amount, 2), c.note) for c in db.scalars(select(M.OrderCharge).where(M.OrderCharge.status != "void"))}
    in_file: dict[tuple, int] = {}
    rates = S.rates(db)
    for d in _table(sheets.get("charges", []), "charges", CHARGE_COLS, rep):
        o = order_of(d, "charges")
        code = _charge_code(d.get("charge")) if "charge" in d else None
        if "charge" not in d:
            rep.err("charges", d["_row"], "charge", "This row does not say what kind of charge it is.")
        elif code is None:
            rep.err("charges", d["_row"], "charge", f"{_text(d['charge'])} is not a kind of charge. The kinds are: " + ", ".join(P.CHARGE_TYPES) + ".")
        if o is None or code is None:
            continue
        try:
            priced = P.price_charge({"code": code, "quantity": d.get("quantity"), "rate": d.get("rate"), "amount": d.get("amount"),
                                     "note": _text(d["note"]) if "note" in d else ""}, rates)
        except ValueError as e:
            rep.err("charges", d["_row"], None, f"{o.number}: {e}")
            continue
        if o.status not in P.CHARGEABLE:
            rep.err("charges", d["_row"], "order", f"{o.number} is {o.status}, so it cannot take charges.")
            continue
        key = (o.id, priced["code"], priced["amount"], priced["note"])
        if key in existing:
            rep.warn("charges", d["_row"], None, f"{o.number} already has this exact charge ({priced['label']}, ${priced['amount']:,.2f}), so the row is skipped.")
            continue
        if key in in_file:
            rep.warn("charges", d["_row"], None, f"This row is the same as row {in_file[key]}, so it is skipped. If {o.number} really has two such charges, "
                                                 "give each a different note.")
            continue
        in_file[key] = d["_row"]
        approve = "approved" in d and P._flag(_text(d["approved"]))
        plan["charges"].append((o, priced, approve))
    total = round(sum(p["amount"] for _, p, _ in plan["charges"]), 2)
    summary = {"paperwork_rows": len(plan["paperwork"]), "charge_rows": len(plan["charges"]), "charge_total": total,
               "approved_rows": sum(1 for *_, a in plan["charges"] if a), "orders": len({o.id for o, *_ in plan["paperwork"] + plan["charges"]})}
    if rep.n_errors == 0 and not plan["paperwork"] and not plan["charges"]:
        if rep.n_warnings:
            rep.note("Every row was skipped, so there is nothing new to save.")
        else:
            rep.err("file", None, None, "The file has no rows to load.")
    out = rep.as_dict(summary)
    return (plan if out["ok"] else None), out


def apply(db: Session, plan: dict) -> dict:
    """Save a checked upload. The caller holds the engine lock and commits."""
    n_paper = n_charge = n_approved = 0
    for o, fields in plan["paperwork"]:
        row = P.paper_row(db, o.id)
        P.save_paper(db, o, {**(row.data if row else {}), **fields}, " from an uploaded sheet")
        n_paper += 1
    for o, priced, approve in plan["charges"]:
        P.add_charge(db, o, priced, "upload", None, approve)
        n_charge += 1
        n_approved += 1 if approve else 0
    return {"paperwork": n_paper, "charges": n_charge, "approved": n_approved}


def template_bytes(db: Session) -> bytes:
    """The layout, with example rows that use this company's own order numbers so the file loads as it is."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    done = db.scalars(select(M.Order).where(M.Order.status.in_(("delivered", "invoiced"))).order_by(M.Order.id.desc()).limit(3)).all()
    if len(done) < 3:
        done += db.scalars(select(M.Order).where(M.Order.status.in_(("booked", "planned", "dispatched", "picked_up", "in_transit")))
                           .order_by(M.Order.pickup_open).limit(3 - len(done))).all()
    nums = [o.number for o in done] or ["ORD100001"]
    now = S.now(db).replace(second=0, microsecond=0)
    wb = Workbook()
    ws = wb.active
    ws.title = "Instructions"
    lines = [
        ("Paperwork details and extra charges", True),
        ("Fill in the paperwork sheet, the charges sheet, or both, then upload this file on the Paperwork screen of the TMS.", False),
        ("Every row names an order by its number, as shown on the Orders screen. Keep the column names in the first row. Leave a cell blank if you have nothing for it.", False),
        ("paperwork: one row per order, with what the paper says. Filling it in again later updates the same order; blank cells leave what is already saved.", False),
        ("charges: one row per extra charge. Give the kind of charge and either an amount, or a quantity (hours, days) and the usual rate is used. "
         "The charge kinds sheet lists every kind with its usual rate.", False),
        ("A charge waits for approval on the Paperwork screen unless its approved column says yes. Approved charges go on the customer's invoice.", False),
        ("Uploading the same charge twice does not bill it twice: a row identical to a charge already on the order is skipped.", False),
        ("Nothing is saved until the whole file passes its checks. Each problem is listed with its sheet, row and column.", False),
        ("The example rows use real order numbers from your TMS, so this file loads as it is. Replace them with your own.", False),
    ]
    for r, (text, head) in enumerate(lines, start=1):
        c = ws.cell(row=r, column=1, value=text)
        c.font = Font(bold=True, size=14) if head else Font()
        c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 120
    head_font, need, opt = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2F6FD0"), PatternFill("solid", fgColor="5B6470")

    def sheet(title: str, cols: list[tuple[str, bool, int]], rows: list[list]):
        s = wb.create_sheet(title)
        for j, (name, required, width) in enumerate(cols, start=1):
            c = s.cell(row=1, column=j, value=name)
            c.font, c.fill = head_font, need if required else opt
            s.column_dimensions[get_column_letter(j)].width = width
        for r in rows:
            s.append(r)
        s.freeze_panes = "A2"

    sheet("paperwork", [("order", True, 14), ("bol_number", False, 16), ("po_number", False, 16), ("pro_number", False, 16), ("seal_number", False, 14),
                        ("pieces_shipped", False, 15), ("pieces_received", False, 16), ("scale_weight", False, 13), ("declared_value", False, 15),
                        ("received_by", False, 18), ("received_at", False, 18), ("exceptions", False, 40), ("notes", False, 30)],
          [[nums[0], "BOL-48213", "PO-77120", None, "S-0091827", 22, 22, 31850, 48000, "M. Alvarez", now, None, None],
           [nums[1 % len(nums)], "BOL-48214", "PO-77133", None, None, 6, 5, 2210, None, "T. Okafor", now, "1 carton short, noted on receipt", None]][: max(1, min(2, len(nums)))])
    sheet("charges", [("order", True, 14), ("charge", True, 20), ("quantity", False, 10), ("rate", False, 10), ("amount", False, 12), ("note", False, 44),
                      ("approved", False, 10)],
          [[nums[0], "detention", 2.5, None, None, "Held at the receiver's dock, in 09:10 out 13:40", "no"],
           [nums[0], "lumper", None, None, 185, "Receipt 20417 from the receiver's unloading crew", "yes"],
           [nums[-1], "redelivery", None, None, None, "Receiver closed on first attempt", "no"]])
    s = wb.create_sheet("charge kinds")
    for j, (name, width) in enumerate((("charge", 20), ("name", 28), ("billed per", 12), ("usual rate", 12), ("what it is", 110)), start=1):
        c = s.cell(row=1, column=j, value=name)
        c.font, c.fill = head_font, opt
        s.column_dimensions[get_column_letter(j)].width = width
    for code, (label, unit, rate, what) in P.CHARGE_TYPES.items():
        s.append([code, label, unit, rate or "from the receipt", what])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
