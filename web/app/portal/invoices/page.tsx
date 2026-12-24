"use client";
import Link from "next/link";
import { useState } from "react";
import { InvoiceSheet, Paper } from "@/components/Paper";
import { useMe } from "@/components/PortalShell";
import { fmtT, money } from "@/lib/api";
import { usePortal } from "@/lib/portal";

export default function Invoices() {
  const me = useMe();
  const { data, error } = usePortal<any[]>("/api/portal/invoices", 15000);
  const [open, setOpen] = useState<any>(null);
  const unpaid = (data || []).filter((i) => i.status !== "paid");
  const overdue = unpaid.filter((i) => me && i.due < me.now);
  return (
    <>
      <div className="pagehead"><div className="grow"><h1>Invoices</h1><p>One invoice per delivered shipment, raised a couple of hours after the receiver signs. Payment terms are net {me?.customer.terms_days} days.</p></div></div>
      {data && (
        <div className="grid g3" style={{ marginBottom: 16 }}>
          <div className="tile"><div className="eyebrow">Open balance</div><div className="v">{money(unpaid.reduce((a, i) => a + i.total, 0), 2)}</div><div className="s">{unpaid.length} unpaid</div></div>
          <div className="tile"><div className="eyebrow">Past due</div><div className="v">{money(overdue.reduce((a, i) => a + i.total, 0), 2)}</div><div className="s">{overdue.length} invoice{overdue.length === 1 ? "" : "s"}</div></div>
          <div className="tile"><div className="eyebrow">Billed in total</div><div className="v">{money(data.reduce((a, i) => a + i.total, 0))}</div><div className="s">{data.length} invoices</div></div>
        </div>
      )}
      <div className="panel scroll">
        {!data ? (error ? <div className="note bad" style={{ margin: 12 }}>{error}</div> : <div className="empty">Loading</div>) : data.length === 0 ? <div className="empty">No invoices yet. The first one arrives after your first delivery.</div> : (
          <table>
            <thead><tr><th>Invoice</th><th>Shipment</th><th>Lane</th><th>Issued</th><th>Due</th><th>Status</th><th className="num">Total</th></tr></thead>
            <tbody>
              {data.map((i) => (
                <tr key={i.id} className="click" onClick={() => setOpen(i)}>
                  <td className="mono nowrap">{i.number}</td>
                  <td className="mono nowrap"><Link href={`/portal/shipments/${i.order_id}`} onClick={(e) => e.stopPropagation()}>{i.order}</Link></td>
                  <td>{i.lane}</td><td className="mono nowrap">{fmtT(i.issued, "day")}</td><td className="mono nowrap">{fmtT(i.due, "day")}</td>
                  <td><span className={"chip " + (i.status === "paid" ? "good" : me && i.due < me.now ? "bad" : "warn")}>{i.status === "paid" ? "Paid" : me && i.due < me.now ? "Past due" : "Open"}</span></td>
                  <td className="num">{money(i.total, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {open && <Paper title={`Invoice ${open.number}`} onClose={() => setOpen(null)}><InvoiceSheet inv={open} carrier={me?.carrier || ""} customer={me?.customer.name || ""} terms={me?.customer.terms_days} /></Paper>}
    </>
  );
}
