"use client";
import { DocThumbs } from "./DriverPhone";
import { useEffect } from "react";
import { fmtT, money, num } from "@/lib/api";

/** A document on a white sheet that prints cleanly: bill of lading, proof of delivery, invoice. */
export function Paper({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <div className="paperwrap" role="dialog" aria-modal="true" aria-label={title}>
      <div className="paperbar noprint">
        <b className="grow">{title}</b>
        <button className="btn sm primary" onClick={() => window.print()}>Print or save as PDF</button>
        <button className="btn sm" onClick={onClose}>Close</button>
      </div>
      <div className="paper">{children}</div>
    </div>
  );
}

const addr = (p: any) => <>{p.name}{p.street && p.street !== p.name ? <><br />{p.street}</> : null}<br />{p.city}, {p.state}{p.zip ? " " + p.zip : ""}</>;

export function BillOfLading({ s, carrier, customer }: { s: any; carrier: string; customer: string }) {
  return (
    <>
      <div className="phead"><div><h1>Bill of lading</h1><div>Straight, not negotiable</div></div><div className="r"><b>{carrier}</b><br />BOL no. {s.number}<br />{fmtT(s.created_at, "day")}</div></div>
      <div className="pcols">
        <div><h4>Shipper</h4>{customer}<br />{addr(s.origin)}</div>
        <div><h4>Consignee</h4>{addr(s.dest)}</div>
        <div><h4>Service</h4>{s.mode === "FTL" ? "Full truckload" : "Less than truckload"}, {s.service}<br />{s.equipment === "reefer" ? "Refrigerated trailer" : "Dry van"}{s.reference && <><br />Your reference: {s.reference}</>}</div>
      </div>
      <table>
        <thead><tr><th>Pallets</th><th>Description</th><th>Weight, lb</th><th>Class</th></tr></thead>
        <tbody><tr><td>{s.pallets}</td><td>{s.commodity || "General freight"}</td><td>{num(s.weight)}</td><td>{s.freight_class}</td></tr></tbody>
      </table>
      <div className="pcols">
        <div><h4>Pickup window</h4>{fmtT(s.pickup_open, "full")} to {fmtT(s.pickup_close, "time")}</div>
        <div><h4>Delivery window</h4>{fmtT(s.delivery_open, "full")} to {fmtT(s.delivery_close, s.delivery_open?.slice(0, 10) === s.delivery_close?.slice(0, 10) ? "time" : "full")}</div>
        <div><h4>Extras</h4>{(s.accessorials || []).length ? s.accessorials.join(", ") : "None"}</div>
      </div>
      <div className="psign"><div>Shipper signature and date</div><div>Driver signature and date</div><div>Receiver signature and date</div></div>
      <p className="pfoot">A bill of lading is the receipt and contract for the freight: the shipper hands it to the driver at pickup, and the receiver signs it at delivery. Sample document from a demonstration system.</p>
    </>
  );
}

export function ProofOfDelivery({ s, carrier }: { s: any; carrier: string }) {
  return (
    <>
      <div className="phead"><div><h1>Proof of delivery</h1><div>Shipment {s.number}</div></div><div className="r"><b>{carrier}</b></div></div>
      <div className="pcols">
        <div><h4>Delivered to</h4>{addr(s.dest)}</div>
        <div><h4>Delivered</h4>{fmtT(s.delivered_at, "full")}<br />{s.on_time ? "On time" : `${Math.round(s.late_min)} minutes after the window`}</div>
        <div><h4>Signed for by</h4>{s.pod?.signed_by || "Recorded by the partner carrier"}</div>
      </div>
      <table>
        <thead><tr><th>Pallets received</th><th>Weight, lb</th><th>Exceptions</th></tr></thead>
        <tbody><tr><td>{s.pod?.pieces ?? s.pallets}</td><td>{num(s.weight)}</td><td>{s.pod?.exceptions || "none"}</td></tr></tbody>
      </table>
      {s.pod?.docs?.length > 0 && <div style={{ margin: "10px 0" }}><h4>Signature and photos from the driver</h4><DocThumbs docs={s.pod.docs} base={`/api/portal/shipments/${s.id}/pictures`} /></div>}
      <p className="pfoot">Proof of delivery is the signed record that the receiver got the freight, and in what condition. Sample document from a demonstration system.</p>
    </>
  );
}

export function InvoiceSheet({ inv, carrier, customer, terms }: { inv: any; carrier: string; customer: string; terms?: number }) {
  return (
    <>
      <div className="phead"><div><h1>Invoice</h1><div>{inv.number}</div></div><div className="r"><b>{carrier}</b><br />Issued {fmtT(inv.issued, "day")}<br />Due {fmtT(inv.due, "day")}</div></div>
      <div className="pcols">
        <div><h4>Bill to</h4>{customer}</div>
        <div><h4>Shipment</h4>{inv.order}<br />{inv.lane}</div>
        <div><h4>Status</h4>{inv.status === "paid" ? "Paid" : "Open"}{terms ? <><br />Terms: net {terms} days</> : null}</div>
      </div>
      <table>
        <thead><tr><th>Charge</th><th className="r">Amount</th></tr></thead>
        <tbody>
          {inv.lines.map((l: any, i: number) => <tr key={i}><td>{l.label}</td><td className="r">{money(l.amount, 2)}</td></tr>)}
          <tr><td><b>Total</b></td><td className="r"><b>{money(inv.total, 2)}</b></td></tr>
        </tbody>
      </table>
      <p className="pfoot">Sample document from a demonstration system.</p>
    </>
  );
}

export function QuoteSheet({ q, carrier, customer }: { q: any; carrier: string; customer: string }) {
  return (
    <>
      <div className="phead"><div><h1>Quote</h1><div>{q.number}</div></div><div className="r"><b>{carrier}</b><br />Issued {fmtT(q.created, "full")}<br />Prices held until {fmtT(q.expires, "full")}</div></div>
      <div className="pcols">
        <div><h4>Prepared for</h4>{customer}</div>
        <div><h4>Pick up at</h4>{q.origin ? addr(q.origin) : ""}</div>
        <div><h4>Deliver to</h4>{q.dest ? addr(q.dest) : ""}</div>
      </div>
      <div className="pcols">
        <div><h4>Freight</h4>{num(q.inputs.weight)} lb on {q.inputs.pallets} pallet{q.inputs.pallets === 1 ? "" : "s"}{q.inputs.commodity ? <><br />{q.inputs.commodity}</> : null}<br />Class {q.inputs.freight_class}</div>
        <div><h4>Ready for pickup</h4>{fmtT(q.inputs.pickup_open, "full")}</div>
        <div><h4>Distance</h4>{num(q.inputs.miles)} miles by road</div>
      </div>
      {q.options.map((o: any) => (
        <table key={o.key} style={{ marginTop: 14 }}>
          <thead><tr><th>{o.mode === "FTL" ? "Full truckload" : "Shared truck (LTL)"}, {o.service} · delivered by {fmtT(o.delivery_close, "full")}</th><th className="r">Amount</th></tr></thead>
          <tbody>
            {o.lines.map((l: any, i: number) => <tr key={i}><td>{l.label}</td><td className="r">{money(l.amount, 2)}</td></tr>)}
            <tr><td><b>Total</b></td><td className="r"><b>{money(o.total, 2)}</b></td></tr>
          </tbody>
        </table>
      ))}
      <p className="pfoot">Times are US Eastern. Prices cover the freight as described; a wait of more than two hours at a dock, or a change in weight or pallets, changes the price. Sample document from a demonstration system.</p>
    </>
  );
}
