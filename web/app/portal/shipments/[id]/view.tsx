"use client";
import Link from "next/link";
import { useState } from "react";
import { BillOfLading, InvoiceSheet, Paper, ProofOfDelivery } from "@/components/Paper";
import { ShipmentDocuments } from "@/components/Paperwork";
import { useMe } from "@/components/PortalShell";
import Tracking from "@/components/Tracking";
import { LOCAL_LINK_NOTE, fmtT, money, num } from "@/lib/api";
import { copyText, papi, usePortal } from "@/lib/portal";
import { useLastSegment } from "@/lib/route";

export default function Shipment() {
  const id = useLastSegment();
  const me = useMe();
  const { data: s, error, reload } = usePortal<any>(id ? `/api/portal/shipments/${id}` : null, 4000);
  const [doc, setDoc] = useState<"" | "bol" | "pod" | "inv">("");
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null);
  if (!s) return error ? <><Link href="/portal" className="small">Back to shipments</Link><div className="note bad" style={{ marginTop: 12 }}>{error}</div></> : <div className="empty">Loading</div>;
  const share = async () => {
    try {
      const r = await papi(`/api/portal/shipments/${id}/share`, { body: {} });
      await copyText(window.location.origin + r.path);
      setMsg({ text: "Tracking link copied. Anyone with it can follow this one shipment, without prices." + LOCAL_LINK_NOTE });
    } catch (e: any) { setMsg({ text: e.message, bad: true }); }
  };
  const cancel = async () => {
    if (!window.confirm(`Cancel ${s.number}? This cannot be undone.`)) return;
    try {
      await papi(`/api/portal/shipments/${id}/cancel`, { body: {} });
      setMsg({ text: `${s.number} is cancelled.` });
      reload();
    } catch (e: any) { setMsg({ text: e.message, bad: true }); }
  };
  const lines = s.invoice?.lines || s.lines || [];
  return (
    <>
      <div className="pagehead">
        <div className="grow">
          <Link href="/portal" className="small muted">All shipments</Link>
          <h1 style={{ marginTop: 4 }}>Shipment {s.number}</h1>
          {s.reference && <p>Your reference: <span className="mono">{s.reference}</span></p>}
        </div>
        <div className="row wrap">
          <button className="btn" onClick={share}>Share tracking link</button>
          {s.can_cancel && <button className="btn" onClick={cancel}>Cancel shipment</button>}
        </div>
      </div>
      {msg && <div className={"note " + (msg.bad ? "bad" : "good")} style={{ marginBottom: 12 }} role="status">{msg.text}</div>}
      <Tracking s={s} />
      <div className="grid g2 stack" style={{ marginTop: 14 }}>
        <div className="panel">
          <div className="ph"><h3>{s.invoice ? `Invoice ${s.invoice.number}` : "Price"}</h3>{s.invoice && <span className={"chip " + (s.invoice.status === "paid" ? "good" : "warn")}>{s.invoice.status === "paid" ? "Paid" : `Due ${fmtT(s.invoice.due, "day")}`}</span>}</div>
          <div className="pb tight">
            <table><tbody>
              {lines.map((l: any, i: number) => <tr key={i}><td>{l.label}</td><td className="num">{money(l.amount, 2)}</td></tr>)}
              <tr><td><b>Total</b></td><td className="num"><b>{money(s.invoice?.total ?? s.price, 2)}</b></td></tr>
              {s.co2_kg != null && <tr><td className="muted">CO2 from moving this shipment</td><td className="num">{num(s.co2_kg)} kg</td></tr>}
            </tbody></table>
          </div>
        </div>
        <div className="panel">
          <div className="ph"><h3>Documents</h3></div>
          <div className="pb">
            <div className="row wrap">
              <button className="btn" onClick={() => setDoc("bol")} title="The receipt and contract for the freight, handed to the driver at pickup">Bill of lading</button>
              <button className="btn" disabled={s.phase !== "delivered"} onClick={() => setDoc("pod")} title="The signed record that the receiver got the freight">Proof of delivery</button>
              <button className="btn" disabled={!s.invoice} onClick={() => setDoc("inv")}>Invoice</button>
            </div>
            <p className="small muted" style={{ margin: "10px 0 0" }}>
              {s.phase !== "delivered" ? "Proof of delivery appears once the receiver has signed. " : ""}{!s.invoice ? "The invoice follows a couple of hours after delivery." : ""}
            </p>
          </div>
        </div>
      </div>
      <ShipmentDocuments shipmentId={id} onChange={reload} />
      {doc === "bol" && <Paper title={`Bill of lading ${s.number}`} onClose={() => setDoc("")}><BillOfLading s={s} carrier={me?.carrier || ""} customer={me?.customer.name || ""} /></Paper>}
      {doc === "pod" && <Paper title={`Proof of delivery ${s.number}`} onClose={() => setDoc("")}><ProofOfDelivery s={s} carrier={me?.carrier || ""} /></Paper>}
      {doc === "inv" && s.invoice && <Paper title={`Invoice ${s.invoice.number}`} onClose={() => setDoc("")}><InvoiceSheet inv={{ ...s.invoice, order: s.number, lane: `${s.origin.city}, ${s.origin.state} to ${s.dest.city}, ${s.dest.state}` }} carrier={me?.carrier || ""} customer={me?.customer.name || ""} terms={me?.customer.terms_days} /></Paper>}
    </>
  );
}
