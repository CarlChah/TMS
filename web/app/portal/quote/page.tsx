"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useMe } from "@/components/PortalShell";
import { fmtT, money, num } from "@/lib/api";
import { MODE_HELP, MODE_NAME, papi, usePortal } from "@/lib/portal";

function AddAddress({ cities, onAdded, onCancel }: { cities: string[]; onAdded: (l: any) => void; onCancel: () => void }) {
  const [f, setF] = useState<any>({ name: "", city: "", open_hour: 8, close_hour: 17, liftgate: false, residential: false });
  const [err, setErr] = useState("");
  const set = (k: string, v: any) => setF((o: any) => ({ ...o, [k]: v }));
  const save = async () => {
    try {
      onAdded(await papi("/api/portal/locations", { body: f }));
    } catch (e: any) { setErr(e.message); }
  };
  return (
    <div className="panel flat" style={{ gridColumn: "1/-1" }}>
      <div className="pb">
        <div className="grid g2 stack">
          <label className="field"><span>Name of the place</span><input type="text" value={f.name} maxLength={80} placeholder="Riverside Warehouse" onChange={(e) => set("name", e.target.value)} /></label>
          <label className="field"><span>Town</span><select value={f.city} onChange={(e) => set("city", e.target.value)}><option value="">Choose a town we serve</option>{cities.map((c) => <option key={c}>{c}</option>)}</select></label>
          <label className="field"><span>Receiving opens, hour</span><input type="number" min={0} max={22} value={f.open_hour} onChange={(e) => set("open_hour", +e.target.value)} /></label>
          <label className="field"><span>Receiving closes, hour</span><input type="number" min={2} max={24} value={f.close_hour} onChange={(e) => set("close_hour", +e.target.value)} /></label>
        </div>
        <div className="row wrap" style={{ marginTop: 10 }}>
          <label className="row small" style={{ gap: 6 }}><input type="checkbox" checked={f.liftgate} onChange={(e) => set("liftgate", e.target.checked)} /> No loading dock (needs a liftgate)</label>
          <label className="row small" style={{ gap: 6 }}><input type="checkbox" checked={f.residential} onChange={(e) => set("residential", e.target.checked)} /> Residential street</label>
        </div>
        {err && <div className="note bad" style={{ marginTop: 10 }}>{err}</div>}
        <div className="row" style={{ marginTop: 12 }}><button className="btn primary" onClick={save}>Save address</button><button className="btn" onClick={onCancel}>Cancel</button></div>
      </div>
    </div>
  );
}

function Options({ q, onBooked }: { q: any; onBooked: (r: any) => void }) {
  const [pick, setPick] = useState<string>(q.options[0]?.key || "");
  const [ref, setRef] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setPick(q.options[0]?.key || ""); setErr(""); }, [q.id]); // eslint-disable-line
  const open = q.status === "open";
  const fastest = [...q.options].sort((a, b) => (a.delivery_close < b.delivery_close ? -1 : 1))[0]?.key;
  const greenest = [...q.options].sort((a, b) => a.co2_kg - b.co2_kg)[0]?.key;
  const book = async () => {
    setBusy(true);
    try {
      onBooked(await papi(`/api/portal/quotes/${q.id}/book`, { body: { option: pick, reference: ref } }));
    } catch (e: any) { setErr(e.message); }
    setBusy(false);
  };
  return (
    <div className="panel" id="prices">
      <div className="ph"><h3>Quote {q.number}</h3><span className={"chip " + (open ? "good" : q.status === "booked" ? "acc" : "bad")}>{open ? `Held until ${fmtT(q.expires)}` : q.status === "booked" ? "Booked" : "Expired"}</span></div>
      <div className="pb">
        <p className="ink2">{q.origin?.name}, {q.origin?.city} to {q.dest?.name}, {q.dest?.city} · {num(q.inputs.miles)} mi · {num(q.inputs.weight)} lb on {q.inputs.pallets} pallet{q.inputs.pallets === 1 ? "" : "s"} · pickup {fmtT(q.inputs.pickup_open, "full")}</p>
        <div className="grid g2 stack">
          {q.options.map((o: any, i: number) => (
            <label key={o.key} className={"popt" + (pick === o.key ? " sel" : "")} style={{ cursor: open ? "pointer" : "default" }}>
              <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
                {open && <input type="radio" name="opt" checked={pick === o.key} onChange={() => setPick(o.key)} style={{ marginTop: 6 }} />}
                <div className="grow">
                  <div className="row wrap" style={{ gap: 6 }}>
                    <b title={MODE_HELP[o.mode]}>{MODE_NAME[o.mode]}</b><span className="muted">{o.service === "expedited" ? "expedited" : "standard"}</span>
                    {i === 0 && <span className="chip good">Lowest price</span>}{o.key === fastest && i !== 0 && <span className="chip acc">Fastest</span>}{o.key === greenest && i !== 0 && o.key !== fastest && <span className="chip">Least CO2</span>}
                  </div>
                  <div className="price" style={{ margin: "8px 0 4px" }}>{money(o.total, 2)}</div>
                  <div className="small ink2">Delivered by <b>{fmtT(o.delivery_close, "full")}</b> · {o.transit_days === 0 ? "same day" : `${o.transit_days} day${o.transit_days > 1 ? "s" : ""}`}</div>
                  <div className="small muted">About {num(o.co2_kg)} kg of CO2</div>
                  <details style={{ marginTop: 8 }}>
                    <summary className="small muted" style={{ cursor: "pointer" }}>How this price is built</summary>
                    <table style={{ marginTop: 6 }}><tbody>{o.lines.map((l: any, j: number) => <tr key={j}><td>{l.label}</td><td className="num">{money(l.amount, 2)}</td></tr>)}</tbody></table>
                  </details>
                </div>
              </div>
            </label>
          ))}
        </div>
        {q.inputs.not_offered?.LTL && <div className="note" style={{ marginTop: 12 }}>Shared-truck (LTL) service is not offered for this shipment: {q.inputs.not_offered.LTL}</div>}
        {open && (
          <div className="row wrap" style={{ marginTop: 14, alignItems: "flex-end" }}>
            <label className="field" style={{ maxWidth: 260 }}><span>Your reference or PO number, optional</span><input type="text" value={ref} maxLength={40} onChange={(e) => setRef(e.target.value)} /></label>
            <button className="btn primary" disabled={!pick || busy} onClick={book}>Book at this price</button>
          </div>
        )}
        {err && <div className="note bad" style={{ marginTop: 12 }}>{err}</div>}
      </div>
    </div>
  );
}

export default function QuotePage() {
  const me = useMe();
  const { data: locs, reload: reloadLocs } = usePortal<any>("/api/portal/locations");
  const { data: history, reload: reloadHistory } = usePortal<any[]>("/api/portal/quotes", 30000);
  const [f, setF] = useState<any>({ weight: 1800, pallets: 3, freight_class: 70, equipment: "dryvan", accessorials: [] as string[], commodity: "" });
  const [adding, setAdding] = useState<"" | "origin_id" | "dest_id">("");
  const [quote, setQuote] = useState<any>(null);
  const [booked, setBooked] = useState<any>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: any) => setF((o: any) => ({ ...o, [k]: v }));
  useEffect(() => {
    if (me && !f.pickup_open) {
      const d = new Date(Date.parse(me.now + "Z") + 20 * 3600e3);
      d.setUTCHours(9, 0, 0, 0);
      if (d.getTime() < Date.parse(me.now + "Z") + 3 * 3600e3) d.setUTCDate(d.getUTCDate() + 1);
      set("pickup_open", d.toISOString().slice(0, 16));
    }
  }, [me]); // eslint-disable-line
  useEffect(() => {
    const own = (locs?.locations || []).filter((l: any) => l.own && l.kind !== "receiver");
    if (own.length && !f.origin_id) set("origin_id", own[0].id);
  }, [locs]); // eslint-disable-line
  const all: any[] = locs?.locations || [];
  const ask = async () => {
    setBusy(true);
    setBooked(null);
    try {
      const q = await papi("/api/portal/quotes", { body: f });
      setQuote(q);
      setErr("");
      reloadHistory();
      setTimeout(() => document.getElementById("prices")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
    } catch (e: any) { setErr(e.message); setQuote(null); }
    setBusy(false);
  };
  const opt = (l: any) => <option key={l.id} value={l.id}>{l.name} · {l.city}, {l.state}</option>;
  return (
    <>
      <div className="pagehead"><div className="grow"><h1>Get a price</h1><p>Tell us what is moving and when. You get a firm price for every way we can carry it, held for {me?.quote_valid_hours} hours, and you can book it on the spot.</p></div></div>
      {booked && <div className="note good" style={{ marginBottom: 14 }} role="status">Booked. Your shipment is <Link href={`/portal/shipments/${booked.shipment.id}`}><b>{booked.shipment.number}</b></Link> for {money(booked.shipment.price, 2)}. <Link href={`/portal/shipments/${booked.shipment.id}`}>Follow it here.</Link></div>}
      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="pb">
          <div className="grid g2 stack">
            <label className="field"><span>Pick up at</span>
              <select value={f.origin_id || ""} onChange={(e) => (e.target.value === "new" ? setAdding("origin_id") : set("origin_id", +e.target.value))}><option value="">Choose an address</option>{all.map(opt)}<option value="new">+ Add a new address</option></select></label>
            <label className="field"><span>Deliver to</span>
              <select value={f.dest_id || ""} onChange={(e) => (e.target.value === "new" ? setAdding("dest_id") : set("dest_id", +e.target.value))}><option value="">Choose an address</option>{all.map(opt)}<option value="new">+ Add a new address</option></select></label>
            {adding && <AddAddress cities={locs?.cities || []} onCancel={() => setAdding("")} onAdded={(l) => { reloadLocs(); set(adding, l.id); setAdding(""); }} />}
            <label className="field"><span>Total weight, lb</span><input type="number" value={f.weight} min={1} max={45000} onChange={(e) => set("weight", +e.target.value)} /></label>
            <label className="field"><span>Pallets</span><input type="number" value={f.pallets} min={1} max={26} onChange={(e) => set("pallets", +e.target.value)} /></label>
            <label className="field"><span>Ready for pickup from (Eastern time)</span><input type="datetime-local" value={f.pickup_open || ""} onChange={(e) => set("pickup_open", e.target.value)} /></label>
            <label className="field"><span>What is it</span><input type="text" value={f.commodity} maxLength={60} placeholder="Boxed hardware" onChange={(e) => set("commodity", e.target.value)} /></label>
            <label className="field"><span>Freight class</span>
              <select value={f.freight_class} onChange={(e) => set("freight_class", +e.target.value)}>{(me?.freight_classes || [70]).map((c) => <option key={c}>{c}</option>)}</select>
              <i className="hint">A number that prices shared-truck freight by how dense it is. Dense and sturdy is 50 to 70; light and bulky is 100 and up. If unsure, leave 70.</i></label>
            <label className="field"><span>Trailer for a full truckload</span>
              <select value={f.equipment} onChange={(e) => set("equipment", e.target.value)}><option value="dryvan">Dry van (ordinary enclosed trailer)</option><option value="reefer">Refrigerated</option></select></label>
          </div>
          <div className="eyebrow" style={{ margin: "14px 0 6px" }}>Extras at pickup or delivery</div>
          <div className="row wrap">
            {(me?.accessorials || []).map((a) => (
              <label key={a.code} className="row small" style={{ gap: 6 }}>
                <input type="checkbox" checked={f.accessorials.includes(a.code)} onChange={(e) => set("accessorials", e.target.checked ? [...f.accessorials, a.code] : f.accessorials.filter((x: string) => x !== a.code))} />
                {a.label} ({money(a.amount)})
              </label>
            ))}
          </div>
          {err && <div className="note bad" style={{ marginTop: 14 }}>{err}</div>}
          <div className="row" style={{ marginTop: 16 }}><button className="btn primary" disabled={busy || !f.origin_id || !f.dest_id} onClick={ask}>{busy ? "Pricing" : "Show prices"}</button></div>
        </div>
      </div>
      {quote && <Options q={quote} onBooked={(r) => { setBooked(r); setQuote(null); reloadHistory(); window.scrollTo({ top: 0, behavior: "smooth" }); }} />}
      <div className="panel scroll" style={{ marginTop: 14 }}>
        <div className="ph"><h3>Your recent quotes</h3></div>
        {!history ? <div className="empty">Loading</div> : history.length === 0 ? <div className="empty">No quotes yet.</div> : (
          <table>
            <thead><tr><th>Quote</th><th>Lane</th><th>Asked</th><th>Status</th><th className="num">From</th><th /></tr></thead>
            <tbody>
              {history.map((q) => (
                <tr key={q.id}>
                  <td className="mono nowrap">{q.number}</td><td className="nowrap">{q.origin?.city}, {q.origin?.state} to {q.dest?.city}, {q.dest?.state}</td><td className="mono nowrap">{fmtT(q.created)}</td>
                  <td><span className={"chip " + (q.status === "open" ? "good" : q.status === "booked" ? "acc" : "")}>{q.status === "open" ? "Held" : q.status === "booked" ? "Booked" : "Expired"}</span></td>
                  <td className="num">{money(Math.min(...q.options.map((o: any) => o.total)), 2)}</td>
                  <td className="right nowrap">{q.status === "open" ? <button className="btn sm" onClick={() => { setQuote(q); setBooked(null); setTimeout(() => document.getElementById("prices")?.scrollIntoView({ behavior: "smooth" }), 50); }}>Open</button> : q.order_id ? <Link href={`/portal/shipments/${q.order_id}`}>Shipment</Link> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
