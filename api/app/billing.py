"""Billing and pay: the invoice when a load delivers, and what the trip cost."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as M
from . import services as S
from .rating import detention_charge


def charge_line(c: M.OrderCharge) -> dict:
    return {"code": c.code, "label": c.label, "amount": round(c.amount, 2), "charge_id": c.id}


def _total(lines: list) -> float:
    return round(sum(l["amount"] for l in lines), 2)


def _new_invoice(db: Session, o: M.Order, lines: list) -> M.Invoice:
    now = S.now(db)
    inv = M.Invoice(number=S.next_number(db, "invoice", "INV"), order_id=o.id, customer_id=o.customer_id, issued=now,
                    due=now + timedelta(days=o.customer.terms_days), lines=lines, total=_total(lines))
    db.add(inv)
    db.flush()
    return inv


def invoice_order(db: Session, o: M.Order, actor: str = "system") -> M.Invoice | None:
    if o.status != "delivered":
        return None
    lines = [dict(l) for l in (o.rate or {}).get("lines", [])]
    extras = db.scalars(select(M.OrderCharge).where(M.OrderCharge.order_id == o.id, M.OrderCharge.status == "approved").order_by(M.OrderCharge.id)).all()
    det = detention_charge(o.detention_min, S.rates(db))
    # Detention is worked out from the dock times. A detention charge someone entered by hand replaces that figure, so it is not billed twice.
    if det > 0 and not any(c.code == "detention" for c in extras):
        lines.append({"code": "detention", "label": f"Detention, {o.detention_min / 60:.1f} h at the dock", "amount": det})
    lines += [charge_line(c) for c in extras]
    inv = _new_invoice(db, o, lines)
    for c in extras:
        c.status, c.invoice_id = "invoiced", inv.id
    total = inv.total
    o.revenue = total
    o.status = "invoiced"
    S.log(db, "invoiced", f"{o.number} invoiced to {o.customer.name}: ${total:,.2f}, due in {o.customer.terms_days} days.", "order", o.id, actor,
          {"invoice": inv.number, "total": total})
    return inv


def bill_charge(db: Session, c: M.OrderCharge, o: M.Order) -> str:
    """Put an approved extra charge in front of the customer. Returns what happened, in words.

    Before the order's invoice exists the charge simply waits and goes on it. After that it is added to the
    invoice if that is still unpaid; a paid invoice is never changed, so the charge gets an invoice of its own.
    A cancelled order has no invoice coming, so its charge (a cancellation fee, say) is invoiced straight away.
    """
    line = charge_line(c)
    if o.status == "invoiced":
        inv = db.scalars(select(M.Invoice).where(M.Invoice.order_id == o.id, M.Invoice.status == "issued").order_by(M.Invoice.id.desc())).first()
        if inv is not None:
            inv.lines = [*inv.lines, line]
            inv.total = _total(inv.lines)
            said = f"added to invoice {inv.number}, now ${inv.total:,.2f}"
        else:
            inv = _new_invoice(db, o, [line])
            said = f"billed on a new invoice {inv.number}, because the first one is already paid"
        o.revenue = round(o.revenue + c.amount, 2)
    elif o.status == "cancelled":
        inv = _new_invoice(db, o, [line])
        said = f"billed on invoice {inv.number}"
    else:
        return "it will go on the invoice when the order is billed"
    c.status, c.invoice_id = "invoiced", inv.id
    return said


def unbill_charge(db: Session, c: M.OrderCharge, o: M.Order) -> None:
    """Take a withdrawn charge off its invoice. Raises ValueError if that invoice is already paid."""
    if c.status != "invoiced" or c.invoice_id is None:
        return
    inv = db.get(M.Invoice, c.invoice_id)
    if inv is None:
        return
    if inv.status == "paid":
        raise ValueError(f"Invoice {inv.number} is already paid, so this charge cannot be withdrawn. Add a credit instead.")
    inv.lines = [l for l in inv.lines if l.get("charge_id") != c.id]
    inv.total = _total(inv.lines)
    if not inv.lines:
        db.delete(inv)
    if o.status == "invoiced":
        o.revenue = round(o.revenue - c.amount, 2)
    c.invoice_id = None


def invoice_due(db: Session, after_hours: float = 2.0) -> int:
    now = S.now(db)
    n = 0
    for o in db.scalars(select(M.Order).where(M.Order.status == "delivered", M.Order.delivered_at <= now - timedelta(hours=after_hours))):
        if invoice_order(db, o):
            n += 1
    return n


def settle_trip(db: Session, trip: M.Trip, driver: M.Driver, c: dict) -> dict:
    """Cost a finished trip and pay its driver."""
    miles = trip.loaded_mi + trip.empty_mi
    hours = trip.duty_min / 60.0
    if driver.pay_type == "hour":
        pay = hours * driver.pay_rate
        pay_lines = [{"label": f"{hours:.1f} h at ${driver.pay_rate:.2f}/h", "amount": round(pay, 2)}]
    else:
        pay = miles * driver.pay_rate
        pay_lines = [{"label": f"{miles:,.0f} mi at ${driver.pay_rate:.2f}/mi", "amount": round(pay, 2)}]
    det_min = sum(s.detention_min for s in trip.stops)
    if det_min > 0 and driver.pay_type == "mile":
        dp = det_min / 60.0 * 20.0
        pay += dp
        pay_lines.append({"label": f"Detention pay, {det_min / 60:.1f} h", "amount": round(dp, 2)})
    cost = {"fuel": round(trip.gallons * c["fuel_price"], 2), "driver": round(pay, 2), "equipment": round(miles * c["equipment_per_mile"], 2),
            "tolls": round(miles * c["toll_per_mile"], 2)}
    cost["total"] = round(sum(cost.values()), 2)
    trip.cost = cost
    trip.co2_kg = round(trip.gallons * c["co2_per_gallon"], 2)
    db.add(M.Settlement(driver_id=driver.id, trip_id=trip.id, ts=S.now(db), miles=round(miles, 1), hours=round(hours, 2), lines=pay_lines, amount=round(pay, 2)))
    driver.earnings += pay
    return cost
