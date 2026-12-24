"use client";
import Link from "next/link";
import { useState } from "react";
import { fmtT, hrs, money, num } from "@/lib/api";
import { phaseTone, usePortal } from "@/lib/portal";

const STEPS = ["booked", "scheduled", "picked_up", "in_transit", "delivered"];
const STEP_OF: Record<string, number> = { booked: 0, scheduled: 1, to_pickup: 1, partner: 1, picked_up: 2, at_origin_terminal: 2, linehaul: 3, at_hub: 3, in_transit: 3, at_dest_terminal: 3, out_for_delivery: 3, delivered: 5 };

function Card({ s }: { s: any }) {
  const at = STEP_OF[s.phase] ?? 0;
  return (
    <Link href={`/portal/shipments/${s.id}`} className="pcard">
      <div className="row" style={{ gap: 8 }}>
        <span className="mono small">{s.number}</span><span className="chip">{s.mode}</span><span className="grow" />
        <span className={"chip " + phaseTone(s.phase)}>{s.phase_label}</span>
      </div>
      <div className="lane">{s.origin.city}, {s.origin.state} to {s.dest.city}, {s.dest.state}</div>
      <div className="small ink2">
        {s.phase === "delivered" ? <>Delivered {fmtT(s.delivered_at, "full")} · {s.on_time ? "on time" : `${hrs(s.late_min)} late`}</>
          : s.active ? <>{s.picked_up_at ? "Due by" : `Pickup ${fmtT(s.pickup_open)} · due by`} {fmtT(s.delivery_close, "full")}</> : <>Booked {fmtT(s.created_at, "day")}</>}
      </div>
      <div className="small muted">{num(s.weight)} lb · {s.pallets} pallet{s.pallets === 1 ? "" : "s"}{s.reference ? ` · ref ${s.reference}` : ""}</div>
      {s.active && <div className="pbar" aria-hidden="true">{STEPS.map((k, i) => <i key={k} className={i < at ? "done" : i === at ? "now" : ""} />)}</div>}
    </Link>
  );
}

export default function PortalHome() {
  const [show, setShow] = useState("active");
  const [q, setQ] = useState("");
  const qs = new URLSearchParams({ show, limit: "90" });
  if (q) qs.set("q", q);
  const { data, error } = usePortal<any>(`/api/portal/shipments?${qs}`, 8000);
  const { data: sum } = usePortal<any>("/api/portal/summary", 15000);
  return (
    <>
      <div className="pagehead">
        <div className="grow"><h1>Your shipments</h1><p>Follow your freight from booking to the signed delivery. Tap a shipment to see where it is.</p></div>
        <Link href="/portal/quote" className="btn primary" style={{ textDecoration: "none" }}>Get a price</Link>
      </div>
      {sum && (
        <div className="grid g4" style={{ marginBottom: 16 }}>
          <div className="tile"><div className="eyebrow">In progress</div><div className="v">{sum.active}<small>{sum.moving} on the road</small></div><div className="s">{sum.due_today} due today</div></div>
          <div className="tile"><div className="eyebrow">Delivered on time</div><div className="v">{sum.on_time_pct == null ? "–" : sum.on_time_pct.toFixed(0)}<small>%</small></div><div className="s">of {num(sum.delivered)} delivered</div></div>
          <div className="tile"><div className="eyebrow">Open invoices</div><div className="v">{money(sum.open_balance)}</div><div className="s">{sum.open_invoices} unpaid · <Link href="/portal/invoices">see invoices</Link></div></div>
          <div className="tile"><div className="eyebrow" title="Carbon dioxide from the fuel burned moving your delivered freight">CO2 from your freight</div><div className="v">{num(sum.co2_kg / 1000, 1)}<small>tonnes</small></div><div className="s">delivered shipments so far</div></div>
        </div>
      )}
      <div className="row wrap" style={{ marginBottom: 12 }}>
        <div className="seg">{[["active", "In progress"], ["delivered", "Delivered"], ["closed", "Cancelled"], ["all", "All"]].map(([v, l]) => <button key={v} className={show === v ? "on" : ""} onClick={() => setShow(v)}>{l}</button>)}</div>
        <input type="search" placeholder="Shipment number or your reference" value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 300 }} aria-label="Search shipments" />
        <span className="grow" /><span className="small muted">{data ? `${num(data.total)} shipment${data.total === 1 ? "" : "s"}` : ""}</span>
      </div>
      {!data ? (error ? <div className="note bad">{error}</div> : <div className="empty">Loading</div>) : data.shipments.length === 0 ? (
        <div className="panel"><div className="empty">{q ? "Nothing matches that search." : show === "active" ? "Nothing in progress right now. Get a price to book your next shipment." : "Nothing here yet."}</div></div>
      ) : <div className="pcards">{data.shipments.map((s: any) => <Card key={s.id} s={s} />)}</div>}
    </>
  );
}
