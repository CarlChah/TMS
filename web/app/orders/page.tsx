"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useDetail } from "@/components/details";
import { Chip, Drawer, Loading, Term } from "@/components/ui";
import { STAGE_LABEL, api, fmtT, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

const STATUSES = ["booked", "planned", "dispatched", "picked_up", "in_transit", "brokered", "delivered", "invoiced", "declined", "cancelled", "expired"];

function NewOrder({ onClose, onMade }: { onClose: () => void; onMade: (id: number) => void }) {
  const { meta, sim, toast } = useLive();
  const { data: locs } = useApi<any[]>("/api/locations");
  const [f, setF] = useState<any>({ mode: "FTL", weight: 32000, pallets: 22, freight_class: 70, equipment: "dryvan", service: "standard", accessorials: [] as string[] });
  const [quote, setQuote] = useState<any>(null);
  const [err, setErr] = useState("");
  const set = (k: string, v: any) => setF((o: any) => ({ ...o, [k]: v }));
  const shippers = (locs || []).filter((l) => l.kind === "shipper");
  const receivers = (locs || []).filter((l) => l.kind === "receiver");
  useEffect(() => {
    if (f.mode === "LTL" && f.weight > 12000) setF((o: any) => ({ ...o, weight: 1800, pallets: 3 }));
    if (f.mode === "FTL" && f.weight < 5000) setF((o: any) => ({ ...o, weight: 32000, pallets: 22 }));
  }, [f.mode]); // eslint-disable-line
  useEffect(() => {
    if (!f.origin_id || !f.dest_id) return;
    const id = setTimeout(() => api("/api/orders/quote", { body: f }).then((q) => { setQuote(q); setErr(""); }).catch((e) => { setQuote(null); setErr(e.message); }), 250);
    return () => clearTimeout(id);
  }, [f]);
  useEffect(() => {
    if (sim && !f.pickup_open) {
      const d = new Date(Date.parse(sim.now + "Z") + 6 * 3600e3);
      d.setUTCMinutes(0, 0, 0);
      set("pickup_open", d.toISOString().slice(0, 16));
    }
  }, [sim]); // eslint-disable-line
  const submit = async () => {
    try {
      const o = await api("/api/orders", { body: { ...f, customer_id: (locs || []).find((l) => l.id === +f.origin_id)?.customer_id } });
      toast(`${o.number} booked for ${money(o.revenue)}.`);
      onMade(o.id);
    } catch (e: any) {
      setErr(e.message);
    }
  };
  const acc = meta?.rates?.accessorials || {};
  return (
    <Drawer title="New order" onClose={onClose}>
      <div className="grid g2">
        <label className="field"><span>Mode</span>
          <select value={f.mode} onChange={(e) => set("mode", e.target.value)}><option value="FTL">Full truckload (FTL)</option><option value="LTL">Less than truckload (LTL)</option></select></label>
        <label className="field"><span>Service</span>
          <select value={f.service} onChange={(e) => set("service", e.target.value)}><option value="standard">Standard</option><option value="expedited">Expedited</option></select></label>
        <label className="field" style={{ gridColumn: "1/-1" }}><span>Pick up at</span>
          <select value={f.origin_id || ""} onChange={(e) => set("origin_id", +e.target.value)}><option value="">Choose a shipper</option>{shippers.map((l) => <option key={l.id} value={l.id}>{l.name} · {l.city}, {l.state}</option>)}</select></label>
        <label className="field" style={{ gridColumn: "1/-1" }}><span>Deliver to</span>
          <select value={f.dest_id || ""} onChange={(e) => set("dest_id", +e.target.value)}><option value="">Choose a receiver</option>{receivers.map((l) => <option key={l.id} value={l.id}>{l.name} · {l.city}, {l.state}</option>)}</select></label>
        <label className="field"><span>Weight, lb</span><input type="number" value={f.weight} min={1} max={45000} onChange={(e) => set("weight", +e.target.value)} /></label>
        <label className="field"><span>Pallets</span><input type="number" value={f.pallets} min={1} max={26} onChange={(e) => set("pallets", +e.target.value)} /></label>
        <label className="field"><span>Trailer</span>
          <select value={f.equipment} onChange={(e) => set("equipment", e.target.value)} disabled={f.mode === "LTL"}><option value="dryvan">Dry van</option><option value="reefer">Refrigerated</option></select></label>
        <label className="field"><span>Freight class</span>
          <select value={f.freight_class} onChange={(e) => set("freight_class", +e.target.value)}>{[50, 55, 60, 65, 70, 77.5, 85, 92.5, 100, 110, 125, 150, 175, 200, 250, 300].map((c) => <option key={c}>{c}</option>)}</select></label>
        <label className="field" style={{ gridColumn: "1/-1" }}><span>Pickup window opens (network time)</span><input type="datetime-local" value={f.pickup_open || ""} onChange={(e) => set("pickup_open", e.target.value)} /></label>
      </div>
      <div className="eyebrow" style={{ margin: "14px 0 6px" }}><Term t="Accessorial">Accessorials</Term></div>
      <div className="row wrap">
        {Object.entries(acc).map(([k, v]: any) => (
          <label key={k} className="row small" style={{ gap: 5 }}>
            <input type="checkbox" checked={f.accessorials.includes(k)} onChange={(e) => set("accessorials", e.target.checked ? [...f.accessorials, k] : f.accessorials.filter((x: string) => x !== k))} />
            {v.label} ({money(v.amount)})
          </label>
        ))}
      </div>
      {err && <div className="note bad" style={{ marginTop: 14 }}>{err}</div>}
      {quote && (
        <div className="panel flat" style={{ marginTop: 14 }}>
          <table><tbody>
            {quote.lines.map((l: any, i: number) => <tr key={i}><td>{l.label}</td><td className="num">{money(l.amount, 2)}</td></tr>)}
            <tr><td><b>Quote</b> <span className="muted">· {num(quote.miles)} mi</span></td><td className="num"><b>{money(quote.total, 2)}</b></td></tr>
          </tbody></table>
        </div>
      )}
      <div className="row" style={{ marginTop: 16 }}>
        <button className="btn primary" disabled={!quote} onClick={submit}>Book the order</button>
        <span className="small muted">The delivery window is promised from the distance and the receiver&apos;s dock hours.</span>
      </div>
    </Drawer>
  );
}

function Orders() {
  // A link such as /orders?status=booked&mode=FTL (from a home screen) opens with that filter on.
  // Two filters only come from such a link, and show as a chip that clears them: source=spot and due=today.
  const sp = useSearchParams();
  const wantStatus = sp.get("status") || "", wantMode = sp.get("mode") || "";
  const wantSource = sp.get("source") === "spot" ? "spot" : "", wantDue = sp.get("due") === "today" ? "today" : "";
  const [status, setStatus] = useState(wantStatus);
  const [mode, setMode] = useState(wantMode);
  const [source, setSource] = useState(wantSource);
  const [due, setDue] = useState(wantDue);
  const [q, setQ] = useState("");
  const [sort, setSort] = useState(wantDue ? "delivery" : "pickup");
  useEffect(() => { setStatus(wantStatus); setMode(wantMode); setSource(wantSource); setDue(wantDue); if (wantDue) setSort("delivery"); }, [wantStatus, wantMode, wantSource, wantDue]);
  const [page, setPage] = useState(0);
  const [adding, setAdding] = useState(false);
  const detail = useDetail();
  const qs = new URLSearchParams({ limit: "60", offset: String(page * 60), sort });
  if (status) qs.set("status", status);
  if (mode) qs.set("mode", mode);
  if (q) qs.set("q", q);
  if (source) qs.set("source", source);
  if (due) qs.set("due", due);
  const { data, error, reload } = useApi<any>(`/api/orders?${qs}`, 5000);
  useEffect(() => setPage(0), [status, mode, q, sort, source, due]);
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow"><h1>Orders</h1><p>Every load from booking to invoice. Click a row for its price, its trips and its full history.</p></div>
        <button className="btn primary" onClick={() => setAdding(true)}>New order</button>
      </div>
      <div className="row wrap" style={{ marginBottom: 12 }}>
        <button className={"pill sm" + (status === "" ? " on" : "")} onClick={() => setStatus("")}>All</button>
        {STATUSES.map((s) => <button key={s} className={"pill sm" + (status === s ? " on" : "")} onClick={() => setStatus(s)}><Chip s={s} /> <span className="mono">{data?.counts?.[s] ?? 0}</span></button>)}
      </div>
      <div className="row wrap" style={{ marginBottom: 12 }}>
        <div className="seg">{[["", "All modes"], ["FTL", "FTL"], ["LTL", "LTL"]].map(([v, l]) => <button key={v} className={mode === v ? "on" : ""} onClick={() => setMode(v)}>{l}</button>)}</div>
        <input type="search" placeholder="Order number or customer" value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 260 }} aria-label="Search orders" />
        <select value={sort} onChange={(e) => setSort(e.target.value)} style={{ maxWidth: 200 }} aria-label="Sort"><option value="pickup">Soonest pickup</option><option value="newest">Newest booking</option><option value="revenue">Highest revenue</option><option value="delivery">Soonest delivery</option></select>
        <span className="grow" /><span className="small muted">{data ? `${num(data.total)} orders` : ""}</span>
      </div>
      {(source || due) && (
        <div className="row wrap" style={{ marginBottom: 12 }}>
          <span className="small muted">Also showing only</span>
          {source && <button className="pill sm on" onClick={() => setSource("")} title="Show contract orders too">spot offers from the load board ×</button>}
          {due && <button className="pill sm on" onClick={() => setDue("")} title="Show every order">promised by the end of today, not delivered yet ×</button>}
        </div>
      )}
      <div className="panel scroll" style={{ maxHeight: "calc(100vh - 330px)" }}>
        {!data ? <Loading error={error} /> : data.orders.length === 0 ? <div className="empty">No orders match.</div> : (
          <table>
            <thead><tr><th>Order</th><th>Status</th><th>Customer</th><th>From</th><th>To</th><th>Pickup</th><th>Deliver by</th><th className="num">Miles</th><th className="num">Weight</th><th className="num">Revenue</th><th className="num"><Term t="Margin" /></th></tr></thead>
            <tbody>
              {data.orders.map((o: any) => (
                <tr key={o.id} className="click" onClick={() => detail.openOrder(o.id)}>
                  <td className="mono nowrap">{o.number} <span className="chip">{o.mode}</span>{o.source === "spot" && <span className="chip warn" style={{ marginLeft: 4 }} title="An offer from the load board, not a contract customer's order">spot</span>}</td>
                  <td className="nowrap"><Chip s={o.status} />{o.stage && <div className="tiny muted">{STAGE_LABEL[o.stage]}</div>}{o.delivery_late_min > 1 && <div className="tiny" style={{ color: "var(--bad2)" }}>late</div>}</td>
                  <td>{o.customer}</td><td>{o.origin.city}, {o.origin.state}</td><td>{o.dest.city}, {o.dest.state}</td>
                  <td className="mono nowrap">{fmtT(o.pickup_open)}</td><td className="mono nowrap">{fmtT(o.delivery_close)}</td>
                  <td className="num">{num(o.miles)}</td><td className="num">{num(o.weight)}</td><td className="num">{money(o.revenue)}</td>
                  <td className="num">{o.cost > 0 ? money(o.margin) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {data && data.total > 60 && (
        <div className="row" style={{ marginTop: 10 }}>
          <button className="btn sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
          <span className="small muted">Page {page + 1} of {Math.ceil(data.total / 60)}</span>
          <button className="btn sm" disabled={(page + 1) * 60 >= data.total} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      )}
      {adding && <NewOrder onClose={() => setAdding(false)} onMade={(id) => { setAdding(false); reload(); detail.openOrder(id); }} />}
      {detail.node}
    </div>
  );
}

export default function OrdersPage() {
  return <Suspense fallback={<div className="gatewait">Loading</div>}><Orders /></Suspense>;
}
