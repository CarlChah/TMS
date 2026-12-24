"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Paper, QuoteSheet } from "@/components/Paper";
import { useMe } from "@/components/PortalShell";
import { fmtT, money, num } from "@/lib/api";
import { MODE_HELP, MODE_NAME, papi, usePortal } from "@/lib/portal";

type NewPlace = { zip: string; name: string; street: string };

/** One end of the trip: a saved address, or a new one given by its ZIP code. */
function EndPicker({ label, what, value, onChange, all, place, setPlace, miss }: { label: string; what: string; value: number | "new" | ""; onChange: (v: number | "new" | "") => void; all: any[]; place: NewPlace; setPlace: (p: NewPlace) => void; miss: boolean }) {
  const [found, setFound] = useState<{ text: string; bad?: boolean } | null>(null);
  const zip = place.zip.trim();
  useEffect(() => {
    if (value !== "new" || zip.length < 5) { setFound(null); return; }
    let live = true;
    const id = setTimeout(() => papi(`/api/portal/zip/${encodeURIComponent(zip)}`)
      .then((z) => live && setFound({ text: `${z.city}, ${z.state}${z.ltl ? "" : " · outside our shared-truck area, so full truckload only"}` }))
      .catch((e) => live && setFound({ text: e.message, bad: true })), 250);
    return () => { live = false; clearTimeout(id); };
  }, [zip, value]);
  return (
    <>
      <label className={"field" + (miss && value === "" ? " miss" : "")} style={{ gridColumn: "1/-1" }}><span>{label}</span>
        <select value={value} onChange={(e) => onChange(e.target.value === "new" ? "new" : e.target.value === "" ? "" : +e.target.value)}>
          <option value="new">A new address: enter its ZIP code below</option>
          {all.length > 0 && <option value="" disabled>Saved addresses</option>}
          {all.map((l) => <option key={l.id} value={l.id}>{l.name} · {l.city}, {l.state}{l.zip ? " " + l.zip : ""}</option>)}
        </select></label>
      {value === "new" && (
        <div className="pnew">
          <label className={"field" + (miss && zip.length < 5 ? " miss" : "")}><span>ZIP code</span><input type="text" inputMode="numeric" autoComplete="postal-code" maxLength={10} placeholder="02134" value={place.zip} onChange={(e) => setPlace({ ...place, zip: e.target.value })} aria-label={`${what} ZIP code`} /></label>
          <label className="field"><span>Name of the place, optional</span><input type="text" maxLength={80} placeholder="Riverside Warehouse" value={place.name} onChange={(e) => setPlace({ ...place, name: e.target.value })} /></label>
          <label className="field"><span>Street address, optional</span><input type="text" maxLength={120} placeholder="12 Main St" value={place.street} onChange={(e) => setPlace({ ...place, street: e.target.value })} /></label>
          <div className={"small " + (found?.bad ? "" : "muted")} style={{ gridColumn: "1/-1", color: found?.bad ? "var(--bad2)" : undefined }} role="status">
            {found ? found.text : "Any ZIP code in the lower 48 states. The price is worked out from the road distance to that ZIP area; the street goes on the paperwork for the driver."}
          </div>
        </div>
      )}
    </>
  );
}

function Options({ q, onBooked, onPrint }: { q: any; onBooked: (r: any) => void; onPrint: () => void }) {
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
        <div className="row wrap" style={{ marginTop: 12 }}>
          <button className="btn sm" onClick={onPrint} title="A one-page quote to print, save as a PDF or send on">Print or save this quote</button>
        </div>
        {err && <div className="note bad" style={{ marginTop: 12 }}>{err}</div>}
      </div>
    </div>
  );
}

export default function QuotePage() {
  const me = useMe();
  const { data: locs, reload: reloadLocs } = usePortal<any>("/api/portal/locations");
  const { data: history, reload: reloadHistory } = usePortal<any[]>("/api/portal/quotes", 30000);
  const [f, setF] = useState<any>({ origin: "", dest: "new", weight: 1800, pallets: 3, freight_class: 70, equipment: "dryvan", accessorials: [] as string[], commodity: "" });
  const [newO, setNewO] = useState<NewPlace>({ zip: "", name: "", street: "" });
  const [newD, setNewD] = useState<NewPlace>({ zip: "", name: "", street: "" });
  const [quote, setQuote] = useState<any>(null);
  const [sheet, setSheet] = useState<any>(null);
  const [booked, setBooked] = useState<any>(null);
  const [err, setErr] = useState("");
  const [miss, setMiss] = useState(false);
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: any) => setF((o: any) => ({ ...o, [k]: v }));
  const defaultPickup = () => {
    if (!me) return "";
    const d = new Date(Date.parse(me.now + "Z") + 20 * 3600e3);
    d.setUTCHours(9, 0, 0, 0);
    if (d.getTime() < Date.parse(me.now + "Z") + 3 * 3600e3) d.setUTCDate(d.getUTCDate() + 1);
    return d.toISOString().slice(0, 16);
  };
  useEffect(() => {
    if (me && !f.pickup_open) set("pickup_open", defaultPickup());
  }, [me]); // eslint-disable-line
  const all: any[] = locs?.locations || [];
  useEffect(() => {
    if (!locs || f.origin !== "") return;
    const own = all.filter((l: any) => l.own && l.kind !== "receiver");
    set("origin", own.length ? own[0].id : "new");
  }, [locs]); // eslint-disable-line
  const show = (q: any) => {
    setQuote(q);
    setBooked(null);
    setTimeout(() => document.getElementById("prices")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  };
  const ask = async () => {
    // say exactly what is still missing, instead of a button that does nothing
    const need: string[] = [];
    if (f.origin === "") need.push("where to pick up");
    if (f.origin === "new" && newO.zip.trim().length < 5) need.push("the pickup ZIP code");
    if (f.dest === "") need.push("where to deliver");
    if (f.dest === "new" && newD.zip.trim().length < 5) need.push("the delivery ZIP code");
    if (!(f.weight > 0)) need.push("the total weight");
    if (!(f.pallets > 0)) need.push("the number of pallets");
    if (!f.pickup_open) need.push("when it is ready for pickup");
    if (need.length) {
      setMiss(true);
      setErr("To show prices we still need " + (need.length > 1 ? need.slice(0, -1).join(", ") + " and " + need[need.length - 1] : need[0]) + ".");
      return;
    }
    setBusy(true);
    setBooked(null);
    try {
      const body: any = { weight: f.weight, pallets: f.pallets, freight_class: f.freight_class, equipment: f.equipment, accessorials: f.accessorials, commodity: f.commodity, pickup_open: f.pickup_open };
      if (f.origin === "new") body.origin_new = newO; else body.origin_id = f.origin;
      if (f.dest === "new") body.dest_new = newD; else body.dest_id = f.dest;
      const q = await papi("/api/portal/quotes", { body });
      setErr("");
      setMiss(false);
      // a new address is now a saved one: point the form at it
      setF((o: any) => ({ ...o, origin: q.inputs.origin_id, dest: q.inputs.dest_id }));
      reloadLocs();
      reloadHistory();
      show(q);
    } catch (e: any) { setErr(e.message); setQuote(null); }
    setBusy(false);
  };
  const again = (q: any) => {
    const x = q.inputs;
    setF((o: any) => ({ ...o, origin: x.origin_id, dest: x.dest_id, weight: x.weight, pallets: x.pallets, freight_class: x.freight_class, equipment: x.equipment, accessorials: x.accessorials || [], commodity: x.commodity || "", pickup_open: me && x.pickup_open > me.now ? x.pickup_open.slice(0, 16) : defaultPickup() }));
    setQuote(null);
    setErr("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  const num0 = (v: string) => (v === "" ? "" : +v);
  return (
    <>
      <div className="pagehead"><div className="grow"><h1>Get a price</h1><p>{me?.staff ? `Price a job for ${me.customer.name}. ` : ""}Tell us what is moving and when. You get a firm price for every way we can carry it, held for {me?.quote_valid_hours} hours, and you can book it on the spot.</p></div></div>
      {booked && <div className="note good" style={{ marginBottom: 14 }} role="status">Booked. {me?.staff ? `${me.customer.name}'s` : "Your"} shipment is <Link href={`/portal/shipments/${booked.shipment.id}`}><b>{booked.shipment.number}</b></Link> for {money(booked.shipment.price, 2)}. <Link href={`/portal/shipments/${booked.shipment.id}`}>Follow it here.</Link>{me?.staff ? " It is on your Orders screen too." : ""}</div>}
      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="pb">
          <div className="grid g2 stack">
            <EndPicker label="Pick up at" what="Pickup" value={f.origin} onChange={(v) => set("origin", v)} all={all} place={newO} setPlace={setNewO} miss={miss} />
            <EndPicker label="Deliver to" what="Delivery" value={f.dest} onChange={(v) => set("dest", v)} all={all} place={newD} setPlace={setNewD} miss={miss} />
            <label className={"field" + (miss && !(f.weight > 0) ? " miss" : "")}><span>Total weight, lb</span><input type="number" value={f.weight} min={1} max={45000} onChange={(e) => set("weight", num0(e.target.value))} /></label>
            <label className={"field" + (miss && !(f.pallets > 0) ? " miss" : "")}><span>Pallets</span><input type="number" value={f.pallets} min={1} max={26} onChange={(e) => set("pallets", num0(e.target.value))} /></label>
            <label className={"field" + (miss && !f.pickup_open ? " miss" : "")}><span>Ready for pickup from (Eastern time)</span><input type="datetime-local" value={f.pickup_open || ""} onChange={(e) => set("pickup_open", e.target.value)} /></label>
            <label className="field"><span>What is it, optional</span><input type="text" value={f.commodity} maxLength={60} placeholder="Boxed hardware" onChange={(e) => set("commodity", e.target.value)} /></label>
            <label className="field"><span>Freight class</span>
              <select value={f.freight_class} onChange={(e) => set("freight_class", +e.target.value)}>{(me?.freight_classes || [70]).map((c) => <option key={c}>{c}</option>)}</select>
              <i className="hint">A number that prices shared-truck freight by how dense it is. Dense and sturdy is 50 to 70; light and bulky is 100 and up. If unsure, leave 70.</i></label>
            <label className="field"><span>Trailer for a full truckload</span>
              <select value={f.equipment} onChange={(e) => set("equipment", e.target.value)}><option value="dryvan">Dry van (ordinary enclosed trailer)</option><option value="reefer">Refrigerated</option></select></label>
          </div>
          <div className="eyebrow" style={{ margin: "14px 0 6px" }}>Extras at pickup or delivery, optional</div>
          <div className="row wrap">
            {(me?.accessorials || []).map((a) => (
              <label key={a.code} className="row small" style={{ gap: 6 }}>
                <input type="checkbox" checked={f.accessorials.includes(a.code)} onChange={(e) => set("accessorials", e.target.checked ? [...f.accessorials, a.code] : f.accessorials.filter((x: string) => x !== a.code))} />
                {a.label} ({money(a.amount)})
              </label>
            ))}
          </div>
          {err && <div className="note bad" style={{ marginTop: 14 }} role="alert">{err}</div>}
          <div className="row" style={{ marginTop: 16 }}><button className="btn primary" disabled={busy} onClick={ask}>{busy ? "Pricing" : "Show prices"}</button></div>
        </div>
      </div>
      {quote && <Options q={quote} onPrint={() => setSheet(quote)} onBooked={(r) => { setBooked(r); setQuote(null); reloadHistory(); window.scrollTo({ top: 0, behavior: "smooth" }); }} />}
      <div className="panel scroll" style={{ marginTop: 14 }}>
        <div className="ph"><h3>{me?.staff ? `Recent quotes for ${me.customer.name}` : "Your recent quotes"}</h3></div>
        {!history ? <div className="empty">Loading</div> : history.length === 0 ? <div className="empty">No quotes yet.</div> : (
          <table>
            <thead><tr><th>Quote</th><th>Lane</th><th>Asked</th><th>Status</th><th className="num">From</th><th /></tr></thead>
            <tbody>
              {history.map((q) => (
                <tr key={q.id}>
                  <td className="mono nowrap">{q.number}</td><td className="nowrap">{q.origin?.city}, {q.origin?.state} to {q.dest?.city}, {q.dest?.state}</td><td className="mono nowrap">{fmtT(q.created)}</td>
                  <td><span className={"chip " + (q.status === "open" ? "good" : q.status === "booked" ? "acc" : "")}>{q.status === "open" ? "Held" : q.status === "booked" ? "Booked" : "Expired"}</span></td>
                  <td className="num">{money(Math.min(...q.options.map((o: any) => o.total)), 2)}</td>
                  <td className="right nowrap">
                    {q.status === "open" ? <button className="btn sm" onClick={() => show(q)}>Open</button> : <>{q.order_id ? <Link href={`/portal/shipments/${q.order_id}`}>Shipment</Link> : null} <button className="btn sm" onClick={() => again(q)}>Price again</button></>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {sheet && <Paper title={`Quote ${sheet.number}`} onClose={() => setSheet(null)}><QuoteSheet q={sheet} carrier={me?.carrier || ""} customer={me?.customer.name || ""} /></Paper>}
    </>
  );
}
