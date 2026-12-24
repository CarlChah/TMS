"""Paperwork, extra charges and stored files for an order.

Four things hang off an order here:

* **Files**: any document someone wants kept with the shipment. A signed bill of
  lading, the delivery receipt, a photo of a crushed pallet, a lumper receipt.
  Carrier staff and the order's customer can both add them.
* **Paperwork details**: what the paper says, as data: the bill of lading and PO
  numbers, the seal, how many pieces were signed for and by whom.
* **Extra charges**: costs that come up after the price was quoted (waiting time,
  a second delivery attempt, paid unloading). Staff record them, someone approves
  them, and approved charges go on the customer's invoice.
* **Claims**: a customer's request to be paid for damaged or missing freight.

Details and charges can be typed in one at a time or uploaded for many orders at
once in a spreadsheet (see paperwork_sheet.py).

Who sees what: staff see everything their company holds. A customer sees a file
only on its own orders, and only if it uploaded the file or staff marked it as
shared. Public tracking links see none of this.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import auth, billing, portal, storage
from . import db as dbm
from . import models as M
from . import services as S
from .carrier import utcnow
from .db import get_db
from .sim.engine import LOCK

router = APIRouter(tags=["paperwork"])  # carrier staff
customer = APIRouter(prefix="/api/portal", tags=["paperwork"])  # the order's customer

MAX_FILE_BYTES = int(os.environ.get("TMS_MAX_FILE_MB", "10")) * 1024 * 1024
MAX_FILES_PER_ORDER = int(os.environ.get("TMS_MAX_FILES_PER_ORDER", "40"))
MAX_COMPANY_BYTES = int(os.environ.get("TMS_MAX_STORAGE_MB", "300")) * 1024 * 1024
MAX_GUEST_BYTES = int(os.environ.get("TMS_MAX_GUEST_STORAGE_MB", "40")) * 1024 * 1024

FILE_KINDS = {
    "bol": ("Bill of lading", "The receipt and contract for the freight, signed at pickup."),
    "pod": ("Proof of delivery", "The delivery receipt the receiver signed."),
    "rate_confirmation": ("Rate confirmation", "The agreed price for the load, in writing."),
    "receipt": ("Receipt", "Proof of something paid on the road: a lumper, a scale, a toll."),
    "photo": ("Photo", "A picture of the freight, the seal or the dock."),
    "claim": ("Claim paperwork", "Anything that supports a damage or shortage claim."),
    "packing_list": ("Packing list", "What is on each pallet."),
    "purchase_order": ("Purchase order", "The customer's own order for the goods."),
    "invoice": ("Invoice", "A bill for the shipment."),
    "other": ("Other", "Anything else worth keeping with the shipment."),
}

# What may be stored: documents, pictures and spreadsheets. Web pages and programs are refused, because a
# stored file is opened later by somebody else.
FILE_TYPES = {
    "pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
    "heic": "image/heic", "heif": "image/heif", "tif": "image/tiff", "tiff": "image/tiff", "txt": "text/plain", "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

# code: (label, billed per, usual rate, what it is in plain words). A rate of 0 means "whatever the receipt says".
CHARGE_TYPES = {
    "detention": ("Detention", "hour", 75.0, "A dock kept the truck waiting past the free time. Billed per hour of waiting."),
    "layover": ("Layover", "day", 350.0, "The truck and driver were held overnight because the dock could not load or unload them."),
    "lumper": ("Lumper fee", "flat", 0.0, "The receiver's hired crew unloaded the trailer and the driver paid them. Passed on at cost, with the receipt."),
    "driver_assist": ("Driver assist", "flat", 75.0, "The driver helped load or unload, which is not part of the haul."),
    "redelivery": ("Redelivery", "flat", 150.0, "The first delivery attempt failed (nobody there, dock refused), so the truck came back."),
    "reconsignment": ("Reconsignment", "flat", 100.0, "The customer changed the delivery address after pickup."),
    "stop_off": ("Extra stop", "each", 100.0, "An added pickup or delivery stop on the way."),
    "reweigh": ("Reweigh and reclass", "flat", 35.0, "LTL freight weighed or measured more than the paperwork said, so its price was corrected."),
    "storage": ("Storage", "day", 50.0, "Freight held at the terminal because it could not be delivered."),
    "tolls": ("Tolls", "flat", 0.0, "Road tolls the price did not include."),
    "liftgate": ("Liftgate", "flat", 85.0, "The delivery needed the truck's lift because there was no dock."),
    "residential": ("Residential delivery", "flat", 110.0, "Delivery to a home rather than a business."),
    "inside": ("Inside delivery", "flat", 95.0, "The freight was carried inside rather than left at the door."),
    "fuel_adjustment": ("Fuel surcharge adjustment", "flat", 0.0, "A correction to the fuel surcharge, for a longer route or a fuel price change."),
    "tonu": ("Truck ordered, not used", "flat", 250.0, "The customer cancelled after the truck was already sent."),
    "credit": ("Credit", "flat", 0.0, "Money given back to the customer: a goodwill gesture or a correction. Entered as a positive number and taken off the bill."),
    "other": ("Other charge", "flat", 0.0, "Anything else. Say what it is in the note."),
}
MAX_CHARGE = 50_000.0
CHARGEABLE = ("booked", "planned", "dispatched", "picked_up", "in_transit", "brokered", "delivered", "invoiced", "cancelled")

# name: (label, kind, help). kind is text | number | datetime | long.
PAPER_FIELDS = {
    "bol_number": ("Bill of lading number", "text", "The number printed on the bill of lading."),
    "po_number": ("Customer PO number", "text", "The customer's purchase order number for these goods."),
    "pro_number": ("PRO number", "text", "The carrier's tracking number for an LTL shipment, on the sticker put on the freight."),
    "seal_number": ("Seal number", "text", "The numbered seal put on the trailer doors at pickup. An unbroken seal shows nobody opened it."),
    "pieces_shipped": ("Pieces shipped", "number", "How many pieces the shipper loaded."),
    "pieces_received": ("Pieces received", "number", "How many pieces the receiver signed for."),
    "scale_weight": ("Scale weight, lb", "number", "What the freight actually weighed."),
    "declared_value": ("Declared value, $", "number", "What the shipper says the goods are worth. It caps what a claim can pay."),
    "received_by": ("Received by", "text", "Who signed the delivery receipt."),
    "received_at": ("Signed at", "datetime", "When they signed."),
    "exceptions": ("Exceptions noted", "long", "What the receiver wrote on the receipt: damage, shortage, refused pieces. Blank means clean."),
    "notes": ("Notes", "long", "Anything else read off the paperwork."),
}
CLAIM_KINDS = {"damage": "Damage", "shortage": "Shortage", "loss": "Loss", "delay": "Late delivery"}


def bad(msg: str, code: int = 400):
    raise HTTPException(code, msg)


def iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


# ----------------------------------------------------------------------------- serializers
def file_dict(f: M.OrderFile, for_customer: bool = False) -> dict:
    d = {"id": f.id, "order_id": f.order_id, "kind": f.kind, "kind_label": FILE_KINDS.get(f.kind, FILE_KINDS["other"])[0], "filename": f.filename,
         "content_type": f.content_type, "size": f.size, "note": f.note, "ts": iso(f.ts), "uploaded_role": f.uploaded_role}
    if for_customer:
        me = auth.principal()
        d["mine"] = f.uploaded_role == "customer"
        d["uploaded_by"] = "You" if f.uploaded_role == "customer" and f.user_id == me.user_id else ("Your company" if f.uploaded_role == "customer" else "The carrier")
        d["can_delete"] = f.uploaded_role == "customer"
    else:
        d.update(uploaded_by=f.uploaded_by, customer_visible=f.customer_visible)
    return d


def charge_dict(c: M.OrderCharge, order_number: str | None = None, customer_name: str | None = None) -> dict:
    d = {"id": c.id, "order_id": c.order_id, "code": c.code, "label": c.label, "quantity": c.quantity, "unit": c.unit, "rate": c.rate,
         "amount": round(c.amount, 2), "status": c.status, "source": c.source, "note": c.note, "file_id": c.file_id, "invoice_id": c.invoice_id,
         "created_by": c.created_by, "decided_by": c.decided_by, "ts": iso(c.ts)}
    if order_number is not None:
        d["order"] = order_number
    if customer_name is not None:
        d["customer"] = customer_name
    return d


def claim_dict(c: M.Claim, order_number: str | None = None, customer_name: str | None = None, for_customer: bool = False) -> dict:
    d = {"id": c.id, "order_id": c.order_id, "number": c.number, "kind": c.kind, "kind_label": CLAIM_KINDS.get(c.kind, c.kind), "description": c.description,
         "amount_claimed": round(c.amount_claimed, 2), "amount_settled": round(c.amount_settled, 2), "status": c.status, "resolution": c.resolution,
         "ts": iso(c.ts), "closed": iso(c.closed)}
    if not for_customer:
        d.update(filed_by=c.filed_by, filed_role=c.filed_role)
    if order_number is not None:
        d["order"] = order_number
    if customer_name is not None:
        d["customer"] = customer_name
    return d


def options() -> dict:
    return {
        "file_kinds": [{"code": k, "label": v[0], "help": v[1]} for k, v in FILE_KINDS.items()],
        "file_types": sorted(FILE_TYPES),
        "charge_types": [{"code": k, "label": v[0], "unit": v[1], "rate": v[2], "help": v[3]} for k, v in CHARGE_TYPES.items()],
        "paper_fields": [{"name": k, "label": v[0], "kind": v[1], "help": v[2]} for k, v in PAPER_FIELDS.items()],
        "claim_kinds": [{"code": k, "label": v} for k, v in CLAIM_KINDS.items()],
        "limits": {"file_mb": MAX_FILE_BYTES // (1024 * 1024), "files_per_order": MAX_FILES_PER_ORDER, "storage": storage.store.name},
    }


# ----------------------------------------------------------------------------- files
async def read_body(request: Request, limit: int = MAX_FILE_BYTES) -> bytes:
    """The request body, refused as soon as it passes ``limit`` rather than after it has all arrived."""
    mb = limit // (1024 * 1024)
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > limit:
        bad(f"The file is larger than {mb} MB, the most one file can be.", 413)
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            bad(f"The file is larger than {mb} MB, the most one file can be.", 413)
        chunks.append(chunk)
    return b"".join(chunks)


def clean_filename(name: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).replace("\\", "/").split("/")[-1].strip().strip(".")
    name = re.sub(r"\s+", " ", name)
    if len(name) > 150:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:140] + dot + ext[:8]) if dot else name[:150]
    return name


def _looks_like(ext: str, data: bytes) -> bool:
    """Does the content match what the name claims? Stops a web page or a program renamed to .pdf."""
    h = data[:16]
    if ext == "pdf":
        return b"%PDF-" in data[:1024]
    if ext == "png":
        return h.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in ("jpg", "jpeg"):
        return h.startswith(b"\xff\xd8\xff")
    if ext == "gif":
        return h[:6] in (b"GIF87a", b"GIF89a")
    if ext == "webp":
        return h[:4] == b"RIFF" and h[8:12] == b"WEBP"
    if ext in ("heic", "heif"):
        return h[4:8] == b"ftyp"
    if ext in ("tif", "tiff"):
        return h[:4] in (b"II*\x00", b"MM\x00*")
    if ext in ("xlsx", "docx"):
        return h[:4] == b"PK\x03\x04"
    if ext in ("txt", "csv"):
        if b"\x00" in data[:4096]:
            return False
        try:
            data[:4096].decode("utf-8", errors="strict")
        except UnicodeDecodeError as e:
            if e.start < len(data[:4096]) - 4:  # a multi-byte character cut off at the end of the sample is fine
                try:
                    data[:4096].decode("cp1252")
                except UnicodeDecodeError:
                    return False
        return True
    return False


def check_file(filename: str, data: bytes) -> tuple[str, str]:
    """Returns (clean filename, content type), or refuses the file with a reason someone can act on."""
    name = clean_filename(filename)
    if not name:
        bad("The file needs a name.")
    ext = name.rpartition(".")[2].lower() if "." in name else ""
    kinds = ", ".join(sorted(FILE_TYPES))
    if ext not in FILE_TYPES:
        bad(f"{name} is not a kind of file that can be stored. Files that can: {kinds}.", 415)
    if not data:
        bad(f"{name} is empty.")
    if not _looks_like(ext, data):
        bad(f"{name} does not look like a real .{ext} file. Save or export it again and try once more.", 415)
    return name, FILE_TYPES[ext]


def usage(db: Session) -> dict:
    used = int(db.scalar(select(func.coalesce(func.sum(M.OrderFile.size), 0))) or 0)
    co = S.company(db)
    cap = MAX_GUEST_BYTES if co is not None and co.kind == "guest" else MAX_COMPANY_BYTES
    return {"used_bytes": used, "limit_bytes": cap, "files": int(db.scalar(select(func.count()).select_from(M.OrderFile)) or 0)}


def add_file(db: Session, o: M.Order, filename: str, data: bytes, kind: str, note: str, role: str, customer_visible: bool) -> M.OrderFile:
    name, ctype = check_file(filename, data)
    if kind not in FILE_KINDS:
        bad("kind is one of: " + ", ".join(FILE_KINDS) + ".")
    n = db.scalar(select(func.count()).select_from(M.OrderFile).where(M.OrderFile.order_id == o.id)) or 0
    if n >= MAX_FILES_PER_ORDER:
        bad(f"{o.number} already holds {n} files, the most one order can. Remove one first.")
    u = usage(db)
    if u["used_bytes"] + len(data) > u["limit_bytes"]:
        bad(f"Your company's file storage is full ({u['limit_bytes'] // (1024 * 1024)} MB). Remove files you no longer need.", 413)
    digest = hashlib.sha256(data).hexdigest()
    twin = db.scalars(select(M.OrderFile).where(M.OrderFile.order_id == o.id, M.OrderFile.sha256 == digest)).first()
    if twin is not None and (role != "customer" or twin.customer_visible or twin.uploaded_role == "customer"):
        bad(f"This file is already stored with {o.number}, as {twin.filename}.", 409)
    p = auth.principal()
    key = storage.new_key()
    storage.store.put(db, key, data)
    f = M.OrderFile(order_id=o.id, kind=kind, filename=name, content_type=ctype, size=len(data), sha256=digest, blob_key=key, note=str(note or "").strip()[:300],
                    uploaded_by=p.name or p.role, uploaded_role=role, user_id=p.user_id, customer_visible=customer_visible, ts=S.now(db), created=utcnow())
    db.add(f)
    db.flush()
    who = "the customer" if role == "customer" else (p.name or "staff")
    S.log(db, "file_added", f"{FILE_KINDS[kind][0]} {name} stored with {o.number} by {who}.", "order", o.id, "customer" if role == "customer" else auth.actor(),
          {"file_id": f.id, "kind": kind})
    return f


def send_file(db: Session, f: M.OrderFile) -> Response:
    data = storage.store.get(db, f.blob_key)
    if data is None:
        bad("This file's contents are missing from storage.", 410)
    # Always handed over as a download with its type fixed, so a browser never runs or guesses at stored content.
    return Response(content=data, media_type=f.content_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.filename)}", "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


def remove_file(db: Session, f: M.OrderFile, o: M.Order, actor: str) -> None:
    storage.store.delete(db, f.blob_key)
    for c in db.scalars(select(M.OrderCharge).where(M.OrderCharge.file_id == f.id)):
        c.file_id = None
    S.log(db, "file_removed", f"{f.filename} removed from {o.number}.", "order", o.id, actor, {"file_id": f.id})
    db.delete(f)


def _staff_order(db: Session, oid: int) -> M.Order:
    o = db.get(M.Order, oid)
    if o is None or o.status == "forecast":
        bad("Order not found.", 404)
    return o


def _staff_file(db: Session, fid: int) -> M.OrderFile:
    f = db.get(M.OrderFile, fid)
    if f is None:
        bad("File not found.", 404)
    return f


def _flag(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "y", "on")


# ----------------------------------------------------------------------------- paperwork details
def clean_paper(body: dict, into: dict | None = None) -> dict:
    """Check typed-in paperwork details. Unknown keys are refused; a blank value clears the field."""
    out = dict(into or {})
    for k, v in (body or {}).items():
        if k not in PAPER_FIELDS:
            bad(f"{k} is not a paperwork field. The fields are: " + ", ".join(PAPER_FIELDS) + ".")
        label, kind, _ = PAPER_FIELDS[k]
        if v is None or (isinstance(v, str) and not v.strip()):
            out.pop(k, None)
            continue
        if kind == "number":
            try:
                if isinstance(v, bool):
                    raise ValueError
                x = float(str(v).replace(",", "").replace("$", "").strip())
            except ValueError:
                bad(f"{label} must be a number.")
            if not 0 <= x <= 10_000_000:
                bad(f"{label} must be between 0 and 10,000,000.")
            out[k] = int(x) if k.startswith("pieces") else round(x, 2)
        elif kind == "datetime":
            try:
                out[k] = (v if isinstance(v, datetime) else datetime.fromisoformat(str(v).strip().replace("Z", ""))).replace(tzinfo=None, microsecond=0).isoformat()
            except ValueError:
                bad(f"{label} must be a date and time, like 2027-01-12 14:30.")
        else:
            out[k] = str(v).strip()[: 1000 if kind == "long" else 60]
    return out


def paper_row(db: Session, oid: int) -> M.Paperwork | None:
    return db.scalars(select(M.Paperwork).where(M.Paperwork.order_id == oid)).first()


def save_paper(db: Session, o: M.Order, data: dict, how: str = "") -> M.Paperwork:
    row = paper_row(db, o.id)
    if row is None:
        row = M.Paperwork(order_id=o.id, data={}, ts=S.now(db))
        db.add(row)
    before = dict(row.data or {})
    row.data, row.updated_by, row.ts = data, auth.actor(), S.now(db)
    changed = [PAPER_FIELDS[k][0] for k in PAPER_FIELDS if before.get(k) != data.get(k)]
    if changed:
        S.log(db, "paperwork_updated", f"Paperwork details for {o.number} updated{how}: {', '.join(changed).lower()}.", "order", o.id, auth.actor())
        short = data.get("pieces_shipped") is not None and data.get("pieces_received") is not None and data["pieces_received"] < data["pieces_shipped"]
        if short and (before.get("pieces_received") != data.get("pieces_received") or before.get("pieces_shipped") != data.get("pieces_shipped")):
            S.log(db, "paperwork_short", f"{o.number}: the receiver signed for {data['pieces_received']} of {data['pieces_shipped']} pieces. "
                                          "A shortage claim may follow.", "order", o.id, "system")
    return row


def paper_dict(row: M.Paperwork | None) -> dict:
    return {"data": dict(row.data or {}) if row else {}, "updated_by": row.updated_by if row else "", "ts": iso(row.ts) if row else None}


# ----------------------------------------------------------------------------- extra charges
def price_charge(body: dict, rates: dict | None = None) -> dict:
    """Work out a charge from what was entered. Raises ValueError with a reason in plain words.

    An amount, if given, is the amount. Otherwise it is quantity times rate, with the usual rate for that
    kind of charge when none is given. A credit is entered as a positive number and stored negative.
    """
    code = str(body.get("code") or "").strip().lower()
    if code not in CHARGE_TYPES:
        raise ValueError("The kind of charge is one of: " + ", ".join(CHARGE_TYPES) + ".")
    label, unit, usual, _ = CHARGE_TYPES[code]
    if code == "detention" and rates:
        usual = float((rates.get("detention") or {}).get("per_hour", usual))

    def number(key: str, what: str) -> float | None:
        v = body.get(key)
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, bool):
            raise ValueError(f"{what} must be a number.")
        try:
            x = float(str(v).replace(",", "").replace("$", "").strip())
        except ValueError:
            raise ValueError(f"{what} must be a number.") from None
        if x != x or x in (float("inf"), float("-inf")):
            raise ValueError(f"{what} must be a number.")
        return x

    qty, rate, amount = number("quantity", "Quantity"), number("rate", "Rate"), number("amount", "Amount")
    if qty is not None and not 0 < qty <= 1000:
        raise ValueError("Quantity must be more than 0 and no more than 1,000.")
    if rate is not None and rate < 0:
        raise ValueError("Rate cannot be negative. To give money back, use the charge kind credit.")
    if amount is None:
        if rate is None:
            rate = usual
        if qty is None:
            if unit != "flat":
                raise ValueError(f"{label} is billed per {unit}: give a quantity, or the amount.")
            qty = 1.0
        if rate <= 0:
            raise ValueError(f"{label} has no usual rate: give the amount.")
        amount = qty * rate
    else:
        if qty is None:
            qty = 1.0
        if rate is None:
            rate = abs(amount) / qty
    amount = round(abs(amount) if code == "credit" else amount, 2)
    if code != "credit" and amount <= 0:
        raise ValueError("Amount must be more than 0. To give money back, use the charge kind credit.")
    if amount > MAX_CHARGE:
        raise ValueError(f"Amount is over ${MAX_CHARGE:,.0f}, the most one charge can be. Check the number.")
    if code == "credit":
        amount = -amount
    note = str(body.get("note") or "").strip()[:300]
    if code == "other" and not note:
        raise ValueError("Say what the charge is for in the note.")
    if unit == "flat" or abs(qty * rate - abs(amount)) > 0.011:
        text = label
    else:
        per = {"hour": "h", "day": "days", "each": ""}[unit]
        text = f"{label}, {qty:g} {per} at ${rate:,.2f}".replace("  ", " ")
    if note and code in ("other", "credit"):
        text = f"{label}: {note}"[:160]
    return {"code": code, "label": text, "quantity": round(qty, 3), "unit": unit, "rate": round(rate, 2), "amount": amount, "note": note}


def add_charge(db: Session, o: M.Order, priced: dict, source: str = "manual", file_id: int | None = None, approve: bool = False) -> tuple[M.OrderCharge, str]:
    if o.status not in CHARGEABLE:
        raise ValueError(f"{o.number} is {o.status}, so it cannot take charges.")
    if priced["code"] == "credit":
        owed = (o.rate or {}).get("total", o.revenue) or 0.0
        if -priced["amount"] > max(owed, o.revenue):
            raise ValueError(f"A credit of ${-priced['amount']:,.2f} is more than {o.number} is billed for.")
    c = M.OrderCharge(order_id=o.id, status="pending", source=source, file_id=file_id, created_by=auth.actor(), ts=S.now(db), **priced)
    db.add(c)
    db.flush()
    S.log(db, "charge_added", f"{c.label} of ${c.amount:,.2f} recorded on {o.number}, waiting for approval.", "order", o.id, auth.actor(), {"charge_id": c.id})
    said = "waiting for approval"
    if approve:
        said = approve_charge(db, c, o)
    return c, said


def approve_charge(db: Session, c: M.OrderCharge, o: M.Order) -> str:
    if c.status != "pending":
        raise ValueError(f"This charge is already {c.status}.")
    c.status, c.decided_by = "approved", auth.actor()
    said = billing.bill_charge(db, c, o)
    S.log(db, "charge_approved", f"{c.label} of ${c.amount:,.2f} on {o.number} approved: {said}.", "order", o.id, auth.actor(), {"charge_id": c.id})
    return said


def void_charge(db: Session, c: M.OrderCharge, o: M.Order, reason: str = "") -> None:
    if c.status == "void":
        raise ValueError("This charge is already withdrawn.")
    billing.unbill_charge(db, c, o)
    c.status, c.decided_by = "void", auth.actor()
    S.log(db, "charge_void", f"{c.label} of ${c.amount:,.2f} on {o.number} withdrawn{': ' + reason if reason else ''}.", "order", o.id, auth.actor(), {"charge_id": c.id})


# ----------------------------------------------------------------------------- claims
def file_claim(db: Session, o: M.Order, body: dict, role: str) -> M.Claim:
    kind = str(body.get("kind") or "").strip().lower()
    if kind not in CLAIM_KINDS:
        bad("The kind of claim is one of: " + ", ".join(CLAIM_KINDS) + ".")
    desc = str(body.get("description") or "").strip()[:2000]
    if len(desc) < 5:
        bad("Describe what happened to the freight.")
    try:
        amount = round(float(str(body.get("amount_claimed", "")).replace(",", "").replace("$", "")), 2)
    except ValueError:
        bad("Give the amount claimed as a number.")
    if not 0 < amount <= 5_000_000:
        bad("The amount claimed must be more than 0.")
    if o.status not in ("picked_up", "in_transit", "brokered", "delivered", "invoiced"):
        bad(f"{o.number} has not been picked up yet, so there is nothing to claim for.")
    n = db.scalar(select(func.count()).select_from(M.Claim).where(M.Claim.order_id == o.id, M.Claim.status == "open")) or 0
    if n >= 5:
        bad(f"{o.number} already has {n} open claims.")
    p = auth.principal()
    c = M.Claim(order_id=o.id, customer_id=o.customer_id, number=S.next_number(db, "claim", "CLM"), kind=kind, description=desc, amount_claimed=amount,
                filed_by=p.name or p.role, filed_role=role, ts=S.now(db))
    db.add(c)
    db.flush()
    S.log(db, "claim_filed", f"{CLAIM_KINDS[kind]} claim {c.number} for ${amount:,.2f} filed on {o.number} by {'the customer' if role == 'customer' else auth.actor()}.",
          "order", o.id, "customer" if role == "customer" else auth.actor(), {"claim_id": c.id})
    return c


# ----------------------------------------------------------------------------- staff routes
def _bundle(db: Session, o: M.Order) -> dict:
    files = db.scalars(select(M.OrderFile).where(M.OrderFile.order_id == o.id).order_by(M.OrderFile.id.desc())).all()
    charges = db.scalars(select(M.OrderCharge).where(M.OrderCharge.order_id == o.id).order_by(M.OrderCharge.id)).all()
    claims = db.scalars(select(M.Claim).where(M.Claim.order_id == o.id).order_by(M.Claim.id)).all()
    invs = db.scalars(select(M.Invoice).where(M.Invoice.order_id == o.id).order_by(M.Invoice.id)).all()
    return {"order": {"id": o.id, "number": o.number, "status": o.status, "customer": o.customer.name, "can_charge": o.status in CHARGEABLE},
            "files": [file_dict(f) for f in files], "charges": [charge_dict(c) for c in charges], "claims": [claim_dict(c) for c in claims],
            "paperwork": paper_dict(paper_row(db, o.id)),
            "invoices": [{"id": i.id, "number": i.number, "total": i.total, "status": i.status, "lines": i.lines} for i in invs],
            "pending_total": round(sum(c.amount for c in charges if c.status == "pending"), 2),
            "approved_total": round(sum(c.amount for c in charges if c.status in ("approved", "invoiced")), 2)}


@router.get("/api/paperwork/options")
def get_options(db: Session = Depends(get_db)):
    """The kinds of file, charge and paperwork field, and the limits."""
    return {**options(), "usage": usage(db)}


@router.get("/api/paperwork/overview")
def overview(db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=500)):
    """What is waiting across all orders: charges to approve, open claims, and the latest files."""
    onum = dict(db.execute(select(M.Order.id, M.Order.number)).all())
    ocust = dict(db.execute(select(M.Order.id, M.Customer.name).join(M.Customer, M.Order.customer_id == M.Customer.id)).all())
    pending = db.scalars(select(M.OrderCharge).where(M.OrderCharge.status == "pending").order_by(M.OrderCharge.id.desc()).limit(limit)).all()
    recent = db.scalars(select(M.OrderCharge).where(M.OrderCharge.status != "pending").order_by(M.OrderCharge.id.desc()).limit(30)).all()
    claims = db.scalars(select(M.Claim).order_by(M.Claim.status != "open", M.Claim.id.desc()).limit(limit)).all()
    files = db.scalars(select(M.OrderFile).order_by(M.OrderFile.id.desc()).limit(30)).all()
    by_status = dict(db.execute(select(M.OrderCharge.status, func.coalesce(func.sum(M.OrderCharge.amount), 0)).group_by(M.OrderCharge.status)).all())
    counts = dict(db.execute(select(M.OrderCharge.status, func.count()).group_by(M.OrderCharge.status)).all())
    return {
        "pending": [charge_dict(c, onum.get(c.order_id), ocust.get(c.order_id)) for c in pending],
        "decided": [charge_dict(c, onum.get(c.order_id), ocust.get(c.order_id)) for c in recent],
        "claims": [claim_dict(c, onum.get(c.order_id), ocust.get(c.order_id)) for c in claims],
        "files": [{**file_dict(f), "order": onum.get(f.order_id), "customer": ocust.get(f.order_id)} for f in files],
        "totals": {"pending": round(by_status.get("pending", 0), 2), "approved": round(by_status.get("approved", 0), 2), "invoiced": round(by_status.get("invoiced", 0), 2),
                   "pending_count": counts.get("pending", 0), "open_claims": sum(1 for c in claims if c.status == "open"),
                   "claimed_open": round(sum(c.amount_claimed for c in claims if c.status == "open"), 2)},
        "usage": usage(db),
    }


@router.get("/api/orders/{oid}/paperwork")
def order_paperwork(oid: int, db: Session = Depends(get_db)):
    """Everything kept with one order: files, paperwork details, extra charges and claims."""
    return _bundle(db, _staff_order(db, oid))


@router.put("/api/orders/{oid}/paperwork")
def put_paperwork(oid: int, body: dict = Body(...)):
    """Save paperwork details. Send only the fields to change; an empty value clears one."""
    with LOCK, dbm.session_scope() as db:
        o = _staff_order(db, oid)
        row = paper_row(db, oid)
        save_paper(db, o, clean_paper(body, row.data if row else None))
        db.flush()
        return paper_dict(paper_row(db, oid))


@router.post("/api/orders/{oid}/files")
async def upload_file(oid: int, request: Request, filename: str = Query(..., max_length=300), kind: str = "other", note: str = Query("", max_length=300),
                      customer_visible: str = "0"):
    """Store a file with an order. Send the file itself as the request body."""
    data = await read_body(request)
    with LOCK, dbm.session_scope() as db:
        f = add_file(db, _staff_order(db, oid), filename, data, kind, note, "staff", _flag(customer_visible))
        return file_dict(f)


@router.get("/api/files/{fid}")
def download_file(fid: int, db: Session = Depends(get_db)):
    return send_file(db, _staff_file(db, fid))


@router.patch("/api/files/{fid}")
def edit_file(fid: int, body: dict = Body(...)):
    """Change a file's kind or note, or whether the customer may see it."""
    with LOCK, dbm.session_scope() as db:
        f = _staff_file(db, fid)
        if "kind" in body:
            if body["kind"] not in FILE_KINDS:
                bad("kind is one of: " + ", ".join(FILE_KINDS) + ".")
            f.kind = body["kind"]
        if "note" in body:
            f.note = str(body["note"] or "").strip()[:300]
        if "customer_visible" in body:
            want = bool(body["customer_visible"])
            if f.uploaded_role == "customer" and not want:
                bad("The customer uploaded this file, so they can always see it.")
            if want != f.customer_visible:
                f.customer_visible = want
                o = db.get(M.Order, f.order_id)
                S.log(db, "file_shared" if want else "file_unshared", f"{f.filename} on {o.number} {'shared with' if want else 'hidden from'} the customer.",
                      "order", o.id, auth.actor(), {"file_id": f.id})
        return file_dict(f)


@router.delete("/api/files/{fid}")
def delete_file(fid: int):
    with LOCK, dbm.session_scope() as db:
        f = _staff_file(db, fid)
        remove_file(db, f, db.get(M.Order, f.order_id), auth.actor())
        return {"removed": fid}


@router.get("/api/charges")
def list_charges(db: Session = Depends(get_db), status: str | None = None, limit: int = Query(200, ge=1, le=1000)):
    qy = select(M.OrderCharge).order_by(M.OrderCharge.id.desc())
    if status:
        qy = qy.where(M.OrderCharge.status.in_(status.split(",")))
    onum = dict(db.execute(select(M.Order.id, M.Order.number)).all())
    return [charge_dict(c, onum.get(c.order_id)) for c in db.scalars(qy.limit(limit))]


@router.post("/api/orders/{oid}/charges")
def new_charge(oid: int, body: dict = Body(...)):
    """Record an extra charge. ``approve: true`` approves it in the same step."""
    with LOCK, dbm.session_scope() as db:
        o = _staff_order(db, oid)
        fid = body.get("file_id")
        if fid is not None:
            f = db.get(M.OrderFile, int(fid))
            if f is None or f.order_id != o.id:
                bad("That file is not stored with this order.")
        try:
            c, said = add_charge(db, o, price_charge(body, S.rates(db)), "manual", int(fid) if fid is not None else None, bool(body.get("approve")))
        except ValueError as e:
            bad(str(e))
        return {**charge_dict(c), "result": said}


@router.post("/api/charges/{cid}/approve")
def approve(cid: int):
    with LOCK, dbm.session_scope() as db:
        c = db.get(M.OrderCharge, cid)
        if c is None:
            bad("Charge not found.", 404)
        try:
            said = approve_charge(db, c, db.get(M.Order, c.order_id))
        except ValueError as e:
            bad(str(e))
        return {**charge_dict(c), "result": said}


@router.post("/api/charges/approve-all")
def approve_all():
    """Approve every charge that is waiting."""
    with LOCK, dbm.session_scope() as db:
        n, total = 0, 0.0
        for c in db.scalars(select(M.OrderCharge).where(M.OrderCharge.status == "pending").order_by(M.OrderCharge.id)).all():
            approve_charge(db, c, db.get(M.Order, c.order_id))
            n, total = n + 1, total + c.amount
        return {"approved": n, "total": round(total, 2)}


@router.post("/api/charges/{cid}/void")
def void(cid: int, body: dict = Body(default={})):
    """Withdraw a charge. If it is on an unpaid invoice it comes off; a paid invoice is not changed."""
    with LOCK, dbm.session_scope() as db:
        c = db.get(M.OrderCharge, cid)
        if c is None:
            bad("Charge not found.", 404)
        try:
            void_charge(db, c, db.get(M.Order, c.order_id), str(body.get("reason") or "").strip()[:200])
        except ValueError as e:
            bad(str(e))
        return charge_dict(c)


@router.get("/api/claims")
def list_claims(db: Session = Depends(get_db), status: str | None = None, limit: int = Query(200, ge=1, le=1000)):
    qy = select(M.Claim).order_by(M.Claim.id.desc())
    if status:
        qy = qy.where(M.Claim.status.in_(status.split(",")))
    onum = dict(db.execute(select(M.Order.id, M.Order.number)).all())
    return [claim_dict(c, onum.get(c.order_id)) for c in db.scalars(qy.limit(limit))]


@router.post("/api/orders/{oid}/claims")
def new_claim(oid: int, body: dict = Body(...)):
    with LOCK, dbm.session_scope() as db:
        return claim_dict(file_claim(db, _staff_order(db, oid), body, "staff"))


@router.post("/api/claims/{cid}/decide")
def decide_claim(cid: int, body: dict = Body(...)):
    """Move a claim on: ``approve`` (with ``amount_settled``), ``deny``, or ``pay`` once approved."""
    with LOCK, dbm.session_scope() as db:
        c = db.get(M.Claim, cid)
        if c is None:
            bad("Claim not found.", 404)
        o = db.get(M.Order, c.order_id)
        action = body.get("action")
        why = str(body.get("resolution") or "").strip()[:300]
        if action == "approve" and c.status == "open":
            try:
                amt = round(float(str(body.get("amount_settled", c.amount_claimed)).replace(",", "").replace("$", "")), 2)
            except ValueError:
                bad("Give the amount to pay as a number.")
            if not 0 < amt <= c.amount_claimed:
                bad(f"The amount to pay must be more than 0 and no more than the ${c.amount_claimed:,.2f} claimed.")
            c.status, c.amount_settled, c.resolution = "approved", amt, why
            msg = f"Claim {c.number} on {o.number} approved for ${amt:,.2f} of ${c.amount_claimed:,.2f} claimed."
        elif action == "deny" and c.status == "open":
            if not why:
                bad("Say why the claim is denied. The customer sees the reason.")
            c.status, c.resolution, c.closed = "denied", why, S.now(db)
            msg = f"Claim {c.number} on {o.number} denied: {why}"
        elif action == "pay" and c.status == "approved":
            c.status, c.closed = "paid", S.now(db)
            o.cost = round(o.cost + c.amount_settled, 2)  # a paid claim is a cost of hauling that load
            msg = f"Claim {c.number} on {o.number} paid: ${c.amount_settled:,.2f}, added to the cost of the load."
        else:
            bad(f"A claim that is {c.status} cannot be changed that way. Open claims are approved or denied; approved claims are paid.")
        S.log(db, "claim_" + c.status, msg, "order", o.id, auth.actor(), {"claim_id": c.id})
        return claim_dict(c)


# ----------------------------------------------------------------------------- many orders at once, from a spreadsheet
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/api/paperwork/template.xlsx")
def sheet_template(db: Session = Depends(get_db)):
    """The spreadsheet layout for paperwork details and extra charges, with example rows for this company's orders."""
    from . import paperwork_sheet
    return Response(content=paperwork_sheet.template_bytes(db), media_type=XLSX,
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''paperwork-and-charges.xlsx"})


@router.post("/api/paperwork/check")
async def sheet_check(request: Request, filename: str = Query("", max_length=300), db: Session = Depends(get_db)):
    """Read a paperwork and charges sheet and report every problem. Nothing is saved. Send the file as the request body."""
    from . import paperwork_sheet
    return paperwork_sheet.read(db, await read_body(request), filename)[1]


@router.post("/api/paperwork/upload")
async def sheet_upload(request: Request, filename: str = Query("", max_length=300)):
    """Check a paperwork and charges sheet and, if it is clean, save all of it."""
    from . import paperwork_sheet
    data = await read_body(request)
    with LOCK, dbm.session_scope() as db:
        plan, report = paperwork_sheet.read(db, data, filename)
        if plan is None:
            return {**report, "loaded": False}
        saved = paperwork_sheet.apply(db, plan)
        S.log(db, "paperwork_upload", f"Uploaded sheet {clean_filename(filename) or 'file'}: paperwork details for {saved['paperwork']} orders and "
                                      f"{saved['charges']} extra charges ({saved['approved']} approved).", actor=auth.actor())
        return {**report, "loaded": True, "saved": saved}


# ----------------------------------------------------------------------------- customer routes
def _customer_file(db: Session, cid: int, fid: int) -> tuple[M.OrderFile, M.Order]:
    """A file this customer may open: on one of its own orders, and either shared by the carrier or uploaded by the customer."""
    f = db.scalars(select(M.OrderFile).where(M.OrderFile.id == fid)).first()
    o = None if f is None else db.scalars(select(M.Order).where(M.Order.id == f.order_id, *portal._visible(cid))).first()
    if f is None or o is None or not (f.customer_visible or f.uploaded_role == "customer"):
        bad("File not found.", 404)  # the same answer whether it does not exist, is someone else's or is not shared
    return f, o


def _customer_files(db: Session, oid: int) -> list[M.OrderFile]:
    return [f for f in db.scalars(select(M.OrderFile).where(M.OrderFile.order_id == oid).order_by(M.OrderFile.id.desc()))
            if f.customer_visible or f.uploaded_role == "customer"]


@customer.get("/shipments/{oid}/paperwork")
def customer_paperwork(oid: int, cid: int = Depends(portal.customer_id), db: Session = Depends(get_db)):
    """The documents, paperwork details, extra charges and claims a customer may see for one of its shipments."""
    o = portal._order(db, cid, oid)
    charges = db.scalars(select(M.OrderCharge).where(M.OrderCharge.order_id == oid, M.OrderCharge.status.in_(("approved", "invoiced"))).order_by(M.OrderCharge.id)).all()
    claims = db.scalars(select(M.Claim).where(M.Claim.order_id == oid).order_by(M.Claim.id)).all()
    opts = options()
    data = dict((paper_row(db, oid).data if paper_row(db, oid) else {}) or {})
    data.pop("notes", None)  # the carrier's own notes stay with the carrier
    return {"files": [file_dict(f, True) for f in _customer_files(db, oid)],
            "paperwork": [{"label": PAPER_FIELDS[k][0], "value": data[k], "kind": PAPER_FIELDS[k][1], "help": PAPER_FIELDS[k][2]} for k in PAPER_FIELDS if k in data],
            "charges": [{"label": c.label, "amount": round(c.amount, 2), "billed": c.status == "invoiced", "help": CHARGE_TYPES.get(c.code, ("", "", 0, ""))[3]} for c in charges],
            "claims": [claim_dict(c, for_customer=True) for c in claims],
            "can_claim": o.status in ("picked_up", "in_transit", "brokered", "delivered", "invoiced"),
            "file_kinds": opts["file_kinds"], "file_types": opts["file_types"], "claim_kinds": opts["claim_kinds"], "limits": opts["limits"]}


@customer.post("/shipments/{oid}/files")
async def customer_upload(oid: int, request: Request, filename: str = Query(..., max_length=300), kind: str = "other", note: str = Query("", max_length=300),
                          cid: int = Depends(portal.customer_id)):
    """A customer stores a file with one of its own shipments. Send the file itself as the request body."""
    data = await read_body(request)
    with LOCK, dbm.session_scope() as db:
        o = portal._order(db, cid, oid)
        mine = db.scalar(select(func.count()).select_from(M.OrderFile).where(M.OrderFile.order_id == oid, M.OrderFile.uploaded_role == "customer")) or 0
        if mine >= MAX_FILES_PER_ORDER // 2:
            bad(f"You have already added {mine} files to this shipment, the most a customer can. Remove one first.")
        role = "customer" if auth.principal().role == "customer" else "staff"  # staff previewing the portal upload as staff
        f = add_file(db, o, filename, data, kind, note, role, True)
        return file_dict(f, True)


@customer.get("/files/{fid}")
def customer_download(fid: int, cid: int = Depends(portal.customer_id), db: Session = Depends(get_db)):
    return send_file(db, _customer_file(db, cid, fid)[0])


@customer.delete("/files/{fid}")
def customer_delete(fid: int, cid: int = Depends(portal.customer_id)):
    """A customer removes a file it uploaded itself."""
    with LOCK, dbm.session_scope() as db:
        f, o = _customer_file(db, cid, fid)
        if f.uploaded_role != "customer":
            bad("Only the carrier can remove a file the carrier added.", 403)
        remove_file(db, f, o, "customer")
        return {"removed": fid}


@customer.post("/shipments/{oid}/claims")
def customer_claim(oid: int, body: dict = Body(...), cid: int = Depends(portal.customer_id)):
    """A customer files a claim for damaged, short or lost freight."""
    with LOCK, dbm.session_scope() as db:
        role = "customer" if auth.principal().role == "customer" else "staff"
        return claim_dict(file_claim(db, portal._order(db, cid, oid), body, role), for_customer=True)
