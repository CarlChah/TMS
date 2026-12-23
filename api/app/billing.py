"""Billing and pay: the invoice when a load delivers, and what the trip cost."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as M
from . import services as S
from .rating import detention_charge


def invoice_order(db: Session, o: M.Order, actor: str = "system") -> M.Invoice | None:
    if o.status != "delivered":
        return None
    now = S.now(db)
    lines = [dict(l) for l in (o.rate or {}).get("lines", [])]
    det = detention_charge(o.detention_min, S.rates(db))
    if det > 0:
        lines.append({"code": "detention", "label": f"Detention, {o.detention_min / 60:.1f} h at the dock", "amount": det})
    total = round(sum(l["amount"] for l in lines), 2)
    inv = M.Invoice(number=S.next_number(db, "invoice", "INV"), order_id=o.id, customer_id=o.customer_id, issued=now,
                    due=now + timedelta(days=o.customer.terms_days), lines=lines, total=total)
    db.add(inv)
    o.revenue = total
    o.status = "invoiced"
    S.log(db, "invoiced", f"{o.number} invoiced to {o.customer.name}: ${total:,.2f}, due in {o.customer.terms_days} days.", "order", o.id, actor,
          {"invoice": inv.number, "total": total})
    return inv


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
