"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { BarList, Columns, Legend, LineChart, StackBar } from "@/components/charts";
import { useDetail } from "@/components/details";
import { Loading, Tabs, Term, Tile } from "@/components/ui";
import { api, fmtT, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

function MarginTable({ rows, name }: { rows: any[]; name: string }) {
  if (!rows.length) return <div className="empty">Nothing delivered yet.</div>;
  return (
    <table>
      <thead><tr><th>{name}</th><th className="num">Orders</th><th className="num">Revenue</th><th className="num">Direct cost</th><th className="num">Margin</th><th className="num">Margin %</th><th className="num">$ / mile</th><th className="num">g CO2 / ton-mile</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.key}><td>{r.key}</td><td className="num">{r.orders}</td><td className="num">{money(r.revenue)}</td><td className="num">{money(r.cost)}</td><td className="num" style={r.margin < 0 ? { color: "var(--bad2)" } : undefined}>{money(r.margin)}</td><td className="num">{num(r.margin_pct, 1)}</td><td className="num">{money(r.rev_per_mile, 2)}</td><td className="num">{num(r.co2_g_per_ton_mile, 0)}</td></tr>)}</tbody>
    </table>
  );
}

const TABS = ["overview", "margin", "invoices", "pay"];

function Finance() {
  const { data, error } = useApi<any>("/api/analytics/finance", 8000);
  const daily = useApi<any[]>("/api/analytics/daily", 8000);
  const inv = useApi<any[]>("/api/invoices?limit=300", 8000);
  const pay = useApi<any[]>("/api/settlements?limit=300", 8000);
  // A link such as /finance?tab=invoices (from a home screen) opens on that tab.
  const want = useSearchParams().get("tab") || "";
  const [tab, setTab] = useState(TABS.includes(want) ? want : "overview");
  useEffect(() => { if (TABS.includes(want)) setTab(want); }, [want]);
  const [open, setOpen] = useState<number | null>(null);
  const { toast } = useLive();
  const detail = useDetail();
  if (!data) return <div className="page"><Loading error={error} /></div>;
  const b = data.backhaul;
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow"><h1>Finance and emissions</h1><p>What the freight earned, what it cost to haul, and what it burned. Revenue counts when an order is delivered. Direct cost is fuel, driver pay, equipment and tolls for the miles driven, plus what partner carriers charged for loads handed to them.</p></div>
        <Tabs tabs={[["overview", "Overview"], ["margin", "Margin by customer and lane"], ["invoices", "Invoices"], ["pay", "Driver pay"]]} value={tab} onChange={setTab} />
      </div>
      {tab === "overview" && (
        <>
          <div className="grid g6" style={{ marginBottom: 14 }}>
            <Tile label="Revenue" value={money(data.revenue)} sub={`${money(data.revenue_per_mile, 2)} per mile driven`} />
            <Tile label="Direct cost" value={money(data.cost.total)} sub={`plus ${money(data.overhead)} fixed overhead`} />
            <Tile label="Operating margin" term="Margin" value={money(data.margin)} sub={data.revenue ? `${num(data.margin_pct, 1)}% of revenue` : "no deliveries yet"} />
            <Tile label="Operating ratio" term="Operating ratio" value={data.revenue ? num(data.operating_ratio, 1) : "n/a"} unit={data.revenue ? "%" : ""} sub="cost as a share of revenue; under 100 is profit" />
            <Tile label="Emissions" value={num(data.co2_t, 1)} unit="t CO2" sub={data.co2_g_per_ton_mile ? `${num(data.co2_g_per_ton_mile, 0)} g per ton-mile` : `${num(data.gallons)} gal of diesel`} />
            <Tile label="Fuel economy" value={num(data.mpg, 2)} unit="mpg" sub={`${num(data.gallons)} gallons`} />
          </div>
          <div className="grid g2">
            <div className="panel"><div className="ph"><h3>Revenue and direct cost by day</h3><Legend items={[{ label: "Revenue", color: "var(--s1)" }, { label: "Direct cost", color: "var(--s2)" }]} /></div><div className="pb"><LineChart data={(daily.data || []).map((d) => ({ label: d.label, values: [d.revenue, d.cost] }))} series={["Revenue", "Direct cost"]} fmt={(v) => money(v)} /></div></div>
            <div className="panel"><div className="ph"><h3>Where the money goes</h3></div><div className="pb"><StackBar parts={[{ label: "Driver pay", value: data.cost.driver }, { label: "Fuel", value: data.cost.fuel }, { label: "Equipment", value: data.cost.equipment }, { label: "Tolls", value: data.cost.tolls }, ...(data.cost.purchased ? [{ label: "Partner carriers", value: data.cost.purchased, color: "var(--s5)" }] : []), { label: "Overhead", value: data.overhead, color: "#8e8d89" }]} fmt={(v) => money(v)} />
              <p className="small muted" style={{ marginBottom: 0 }}>All-in cost per mile driven: <b className="mono">{money(data.cost_per_mile, 2)}</b>.</p></div></div>
            <div className="panel">
              <div className="ph"><h3><Term t="Backhaul">What backhauls saved</Term></h3></div>
              <div className="pb">
                <div className="grid g3">
                  <Tile label="Truckload empty miles" value={num(b.empty_pct, 1)} unit="%" sub={`${num(b.out_and_back_empty_pct, 0)}% if every truck drove home empty`} />
                  <Tile label="Empty miles avoided" value={num(b.miles_saved)} unit="mi" />
                  <Tile label="Saved" value={money(b.dollars_saved)} sub={`${num(b.co2_t_saved, 1)} t CO2 not emitted`} />
                </div>
                <p className="small muted" style={{ marginBottom: 0 }}>Without chaining, a truck that hauls 900 miles out drives 900 miles back with nothing in the trailer. Each loaded mile that was not matched by an empty one is counted as saved.</p>
              </div>
            </div>
            <div className="panel"><div className="ph"><h3>Emissions by day</h3></div><div className="pb"><Columns data={(daily.data || []).map((d) => ({ label: d.label, value: d.co2_kg / 1000 }))} name="t CO2" fmt={(v) => num(v, 1) + " t"} color="var(--s3)" /></div></div>
            <div className="panel"><div className="ph"><h3>Revenue by mode</h3></div><div className="pb"><BarList rows={data.by_mode.map((r: any) => ({ label: r.key, value: r.revenue, note: `${r.orders} orders` }))} fmt={(v) => money(v)} /></div></div>
            <div className="panel"><div className="ph"><h3>Receivables, brokered and lost revenue</h3></div><div className="pb">
              <div className="grid g2">
                <Tile label="Invoiced" value={money(data.invoices.total)} sub={`${data.invoices.count} invoices`} />
                <Tile label="Open" term="AR" value={money(data.invoices.open)} sub={`${money(data.invoices.paid)} paid`} />
                <Tile label="Turned down" value={money(data.lost.declined_revenue)} sub={`${data.lost.declined} loads declined`} />
                <Tile label="Brokered out" term="Brokering a load" value={money(data.brokered.revenue)} sub={`${data.brokered.loads} loads delivered by partners, ${data.brokered.margin >= 0 ? "kept" : "lost"} ${money(Math.abs(data.brokered.margin))}`} />
              </div></div></div>
          </div>
        </>
      )}
      {tab === "margin" && (
        <div style={{ display: "grid", gap: 14 }}>
          <div className="panel"><div className="ph"><h3>By customer</h3></div><div className="scroll" style={{ maxHeight: 440 }}><MarginTable rows={data.by_customer} name="Customer" /></div></div>
          <div className="panel"><div className="ph"><h3>By lane</h3></div><div className="scroll" style={{ maxHeight: 440 }}><MarginTable rows={data.by_lane} name="Lane" /></div></div>
        </div>
      )}
      {tab === "invoices" && (
        <div className="panel scroll" style={{ maxHeight: "calc(100vh - 250px)" }}>
          {!inv.data ? <Loading error={inv.error} /> : inv.data.length === 0 ? <div className="empty">No invoices yet. An invoice is raised a few hours after delivery, once the proof of delivery is in.</div> : (
            <table>
              <thead><tr><th>Invoice</th><th>Order</th><th>Customer</th><th>Issued</th><th>Due</th><th className="num">Total</th><th>Status</th><th></th></tr></thead>
              <tbody>{inv.data.map((i) => (
                <tr key={i.id}>
                  <td className="mono"><button className="pill sm" onClick={() => setOpen(open === i.id ? null : i.id)}>{i.number}</button>
                    {open === i.id && <div style={{ marginTop: 6 }}>{i.lines.map((l: any, k: number) => <div key={k} className="tiny row between" style={{ minWidth: 240 }}><span>{l.label}</span><span className="mono">{money(l.amount, 2)}</span></div>)}</div>}</td>
                  <td className="mono"><a onClick={() => detail.openOrder(i.order_id)} style={{ cursor: "pointer" }}>{i.order}</a></td><td>{i.customer}</td><td className="mono nowrap">{fmtT(i.issued)}</td><td className="mono nowrap">{fmtT(i.due, "day")}</td>
                  <td className="num">{money(i.total, 2)}</td><td><span className={"chip " + (i.status === "paid" ? "good" : "")}>{i.status}</span></td>
                  <td>{i.status !== "paid" && <button className="pill sm" onClick={() => api(`/api/invoices/${i.id}/pay`, { body: {} }).then(() => { toast(`${i.number} marked paid.`); inv.reload(); }).catch((e) => toast(e.message, true))}>Mark paid</button>}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </div>
      )}
      {tab === "pay" && (
        <>
          <div className="grid g3" style={{ marginBottom: 14 }}>
            <Tile label="Driver pay settled" term="Settlement" value={money(data.driver_pay.total)} sub={`${data.driver_pay.settlements} trip settlements`} />
            <Tile label="Paid miles" value={num(data.driver_pay.miles)} />
            <Tile label="Average pay per mile" value={data.driver_pay.miles ? money(data.driver_pay.total / data.driver_pay.miles, 2) : "n/a"} />
          </div>
          <div className="panel scroll" style={{ maxHeight: "calc(100vh - 360px)" }}>
            {!pay.data ? <Loading error={pay.error} /> : pay.data.length === 0 ? <div className="empty">No trips have finished yet.</div> : (
              <table>
                <thead><tr><th>Driver</th><th>Trip</th><th>Closed</th><th className="num">Miles</th><th className="num">Hours</th><th>Pay lines</th><th className="num">Amount</th></tr></thead>
                <tbody>{pay.data.map((s) => <tr key={s.id}><td>{s.driver}</td><td className="mono">{s.trip}</td><td className="mono nowrap">{fmtT(s.ts)}</td><td className="num">{num(s.miles)}</td><td className="num">{num(s.hours, 1)}</td><td className="small">{s.lines.map((l: any) => l.label).join("; ")}</td><td className="num">{money(s.amount, 2)}</td></tr>)}</tbody>
              </table>
            )}
          </div>
        </>
      )}
      {detail.node}
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<div className="gatewait">Loading</div>}><Finance /></Suspense>;
}
