"use client";
import { useState } from "react";
import { LOCAL_LINK_NOTE, STAGE_LABEL, api, fmtRange, fmtT, hrs, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import { copyText } from "@/lib/portal";
import { DocThumbs } from "./DriverPhone";
import { OrderPaperwork } from "./Paperwork";
import { Chip, Drawer, Loading, Risk, Term } from "./ui";

const PHASE: Record<string, string> = { driving: "Driving", dwell: "At the dock", waiting: "Waiting for the dock to open", rest: "10-hour rest", restart: "34-hour restart", break: "30-minute break", breakdown: "Broken down" };

export function AlertCard({ a, onDone }: { a: any; onDone?: () => void }) {
  const { toast, refresh } = useLive();
  const [busy, setBusy] = useState(false);
  const act = async (path: string, body?: any) => {
    setBusy(true);
    try {
      const r = await api(path, { body: body ?? {} });
      toast(r.result || "Done.");
      refresh();
      onDone?.();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  return (
    <div className={"alert " + a.severity}>
      <div className="row between">
        <span className={"chip " + (a.severity === "red" ? "bad" : "warn")}>{a.kind === "breakdown" ? "▲ Breakdown" : a.kind === "freight_exception" ? "◆ Freight problem" : a.kind === "defect" ? "◆ Truck defect" : a.kind === "driver_report" ? "◆ From a driver" : a.severity === "red" ? "▲ Late" : "◆ At risk"}</span>
        <span className="tiny muted mono">{fmtT(a.ts)}</span>
      </div>
      <div className="msg">{a.message}</div>
      {a.status === "open" ? (
        <div className="row wrap" style={{ gap: 6 }}>
          {(a.options || []).map((o: any, i: number) => (
            <button key={i} className="btn sm wrap" disabled={busy} title={o.detail} onClick={() => act(`/api/alerts/${a.id}/apply`, { option: i })}>
              {o.label}{o.cost > 0 ? ` · ${money(o.cost)}` : ""}
            </button>
          ))}
          <button className="btn sm" disabled={busy} onClick={() => act(`/api/alerts/${a.id}/dismiss`)}>Dismiss</button>
        </div>
      ) : (
        <div className="tiny muted">{a.status === "applied" ? "Fix applied: " : ""}{a.resolution}</div>
      )}
    </div>
  );
}

export function StopList({ stops, orders }: { stops: any[]; orders?: Record<number, any> }) {
  return (
    <ul className="timeline">
      {stops.map((s) => {
        const cls = s.status === "done" ? (s.late_min > 1 ? "late" : "done") : s.status === "arrived" ? "now" : "";
        const what = s.kind === "pickup" ? "Pick up" : s.kind === "delivery" ? "Deliver" : s.kind === "terminal" ? "Terminal" : "Reposition";
        const ids = s.order_ids?.length ? s.order_ids : s.drop_ids || [];
        return (
          <li key={s.id} className={cls}>
            <div className="row between">
              <b>{what}: {s.name}</b>
              <span className="mono tiny muted">{num(s.miles)} mi {s.loaded ? "loaded" : "empty"}</span>
            </div>
            <div className="small ink2">
              {s.window_open && <>Window {fmtT(s.window_open)} to {fmtT(s.window_close, "time")} · </>}
              {s.actual_arrive ? <>arrived {fmtT(s.actual_arrive)}{s.actual_depart ? <>, left {fmtT(s.actual_depart, "time")}</> : ""}</> : s.eta ? <>ETA {fmtT(s.eta)}{fmtRange(s.eta_lo, s.eta_hi) && <span className="muted" title="8 arrivals in 10 have fallen inside this range, judged from this carrier's own past trips"> (likely {fmtRange(s.eta_lo, s.eta_hi)})</span>}</> : <>planned {fmtT(s.planned_arrive)}</>}
              {s.late_min > 1 && <span style={{ color: "var(--bad2)" }}> · {hrs(s.late_min)} late</span>}
              {s.detention_min > 0 && <span style={{ color: "var(--warn2)" }}> · {hrs(s.detention_min)} detention</span>}
              {s.rescheduled && <span className="muted"> · appointment moved</span>}
            </div>
            {ids.length > 0 && <div className="tiny muted">{ids.length === 1 && orders?.[ids[0]] ? orders[ids[0]].number : `${ids.length} shipments`}{s.pod?.signed_by ? ` · signed by ${s.pod.signed_by}` : ""}{s.pod?.by === "driver" ? " · captured on the driver's phone" : ""}</div>}
            {s.pod?.exceptions && s.pod.exceptions !== "none" && <div className="tiny" style={{ color: "var(--warn2)" }}>◆ {s.pod.exceptions}</div>}
            <DocThumbs docs={s.pod?.docs} />
          </li>
        );
      })}
    </ul>
  );
}

export function TripDrawer({ id, onClose, onOrder }: { id: number; onClose: () => void; onOrder?: (id: number) => void }) {
  const { data: t, error, reload } = useApi<any>(`/api/trips/${id}`, 4000);
  const { toast, refresh } = useLive();
  const act = async (path: string, body?: any) => {
    try {
      await api(path, { body: body ?? {} });
      reload();
      refresh();
    } catch (e: any) {
      toast(e.message, true);
    }
  };
  if (!t) return <Drawer title="Trip" onClose={onClose}><Loading error={error} /></Drawer>;
  const omap: Record<number, any> = Object.fromEntries((t.orders || []).map((o: any) => [o.id, o]));
  const kind = { ftl: "Full truckload", pnd: "Local pickup and delivery route", linehaul: "Linehaul between terminals", reposition: "Empty reposition" }[t.kind as string];
  const delay = Object.entries(t.delay || {}).filter(([, v]: any) => v > 5);
  return (
    <Drawer title={<>{t.number} <Chip s={t.status} /></>} onClose={onClose}>
      <dl className="kv">
        <dt>Kind</dt><dd>{kind}</dd>
        <dt>Driver and truck</dt><dd>{t.driver || "Unassigned"} · {t.tractor}</dd>
        {t.status === "in_progress" && <><dt>Right now</dt><dd>{PHASE[t.phase] || "On the road"} <Risk risk={t.risk} /></dd></>}
        <dt>Planned</dt><dd>{fmtT(t.planned_start)} to {fmtT(t.planned_end)}</dd>
        {t.actual_start && <><dt>Actual</dt><dd>{fmtT(t.actual_start)}{t.actual_end ? ` to ${fmtT(t.actual_end)}` : ", still out"}</dd></>}
        <dt>Miles</dt><dd className="mono">{num(t.loaded_mi || t.planned_loaded_mi)} loaded · {num(t.empty_mi || t.planned_empty_mi)} <Term t="Deadhead">empty</Term></dd>
        {t.hos && t.status !== "completed" && <><dt><Term t="Hours of service" /></dt><dd className="mono">{t.hos.drive_left_h} h driving · {t.hos.window_left_h} h on duty · {t.hos.cycle_left_h} h of 70 left</dd></>}
        {t.revenue > 0 && <><dt>Revenue</dt><dd className="mono">{money(t.revenue)}</dd></>}
        {t.cost?.total != null && <><dt>Cost</dt><dd className="mono">{money(t.cost.total)} <span className="muted">(fuel {money(t.cost.fuel)}, driver {money(t.cost.driver)}, equipment {money(t.cost.equipment)}, tolls {money(t.cost.tolls)})</span></dd></>}
        {t.gallons > 0 && <><dt>Fuel and CO2</dt><dd className="mono">{num(t.gallons)} gal · {num(t.gallons * 10.18)} kg</dd></>}
        {delay.length > 0 && <><dt>Time lost</dt><dd>{delay.map(([k, v]: any) => `${k} ${hrs(v)}`).join(", ")}</dd></>}
        {t.note && <><dt>Note</dt><dd>{t.note}</dd></>}
      </dl>
      <div className="row wrap" style={{ margin: "14px 0" }}>
        {t.status === "planned" && <button className="btn sm primary" onClick={() => act(`/api/trips/${id}/dispatch`)}>Dispatch to driver</button>}
        {["planned", "dispatched"].includes(t.status) && <button className="btn sm" onClick={() => act(`/api/trips/${id}/lock`, { locked: !t.locked })}>{t.locked ? "Unlock: let the optimizer re-plan it" : "Lock: plan around it"}</button>}
        {["planned", "dispatched"].includes(t.status) && <button className="btn sm" onClick={() => act(`/api/trips/${id}/cancel`)}>Withdraw trip</button>}
      </div>
      {(t.alerts || []).filter((a: any) => a.status === "open").map((a: any) => <div key={a.id} className="panel flat" style={{ marginBottom: 10 }}><AlertCard a={a} onDone={reload} /></div>)}
      <h3 style={{ margin: "8px 0 10px" }}>Stops</h3>
      <StopList stops={t.stops} orders={omap} />
      {t.orders?.length > 0 && (
        <>
          <h3 style={{ margin: "8px 0 8px" }}>Freight on this trip</h3>
          <div className="panel flat scroll" style={{ maxHeight: 220 }}>
            <table><tbody>
              {t.orders.map((o: any) => (
                <tr key={o.id} className="click" onClick={() => onOrder?.(o.id)}>
                  <td className="mono">{o.number}</td><td>{o.customer}</td><td>{o.dest.city}, {o.dest.state}</td><td className="num">{num(o.weight)} lb</td><td><Chip s={o.status} /></td>
                </tr>
              ))}
            </tbody></table>
          </div>
        </>
      )}
      <h3 style={{ margin: "16px 0 8px" }}>History</h3>
      <ul className="timeline">{(t.events || []).map((e: any, i: number) => <li key={i} className="done"><span className="mono tiny muted">{fmtT(e.ts)} · {e.actor}</span><br />{e.message}</li>)}</ul>
    </Drawer>
  );
}

export function OrderDrawer({ id, onClose, onTrip }: { id: number; onClose: () => void; onTrip?: (id: number) => void }) {
  const { data: o, error, reload } = useApi<any>(`/api/orders/${id}`, 5000);
  const { toast, refresh } = useLive();
  const act = async (path: string, body?: any) => {
    try {
      await api(path, { body: body ?? {} });
      reload();
      refresh();
    } catch (e: any) {
      toast(e.message, true);
    }
  };
  if (!o) return <Drawer title="Order" onClose={onClose}><Loading error={error} /></Drawer>;
  const lines = o.invoice?.lines || o.rate?.lines || [];
  return (
    <Drawer title={<>{o.number} <Chip s={o.status} /></>} onClose={onClose}>
      <dl className="kv">
        <dt>Customer</dt><dd>{o.customer} <span className="chip">{["", "Standard", "Preferred", "Key account"][o.priority]}</span></dd>
        <dt>Mode</dt><dd><Term t={o.mode} /> · {o.equipment === "reefer" ? <Term t="Reefer">refrigerated</Term> : <Term t="Dry van">dry van</Term>} · {o.service}</dd>
        <dt>From</dt><dd>{o.origin.name}, {o.origin.city}, {o.origin.state}</dd>
        <dt>To</dt><dd>{o.dest.name}, {o.dest.city}, {o.dest.state}</dd>
        <dt>Pickup window</dt><dd>{fmtT(o.pickup_open)} to {fmtT(o.pickup_close, "time")}{o.picked_up_at && <> · picked up {fmtT(o.picked_up_at)}{o.pickup_late_min > 1 ? `, ${hrs(o.pickup_late_min)} late` : ""}</>}</dd>
        <dt>Delivery window</dt><dd>{fmtT(o.delivery_open)} to {fmtT(o.delivery_close)}{o.delivered_at && <> · delivered {fmtT(o.delivered_at)}{o.delivery_late_min > 1 ? <span style={{ color: "var(--bad2)" }}>, {hrs(o.delivery_late_min)} late ({o.late_cause})</span> : ", on time"}</>}</dd>
        <dt>Freight</dt><dd>{num(o.weight)} lb · {o.pallets} pallets · {o.commodity} · <Term t="Freight class">class</Term> {o.freight_class}</dd>
        <dt>Distance</dt><dd className="mono">{num(o.miles)} mi</dd>
        {o.mode === "LTL" && <><dt>Path</dt><dd>{o.origin_terminal} to {o.dest_terminal}{o.stage ? ` · ${STAGE_LABEL[o.stage] || o.stage}${o.at_terminal ? " (" + o.at_terminal + ")" : ""}` : ""}</dd></>}
        {o.carrier && <><dt><Term t="Brokering a load">Hauled by</Term></dt><dd>{o.carrier}{o.rate?.broker && <> · they charge <span className="mono">{money(o.rate.broker.buy)}</span>, we {o.rate.broker.margin >= 0 ? "keep" : "lose"} <span className="mono" style={o.rate.broker.margin < 0 ? { color: "var(--bad2)" } : undefined}>{money(Math.abs(o.rate.broker.margin))}</span></>}</dd></>}
        {o.notes && !o.carrier && <><dt>Notes</dt><dd>{o.notes}</dd></>}
      </dl>
      <div className="row wrap" style={{ margin: "14px 0" }}>
        {["booked", "planned", "dispatched"].includes(o.status) && <button className="btn sm" onClick={() => window.confirm(`Cancel ${o.number}?`) && act(`/api/orders/${id}/cancel`)}>Cancel order</button>}
        {o.status === "planned" && o.mode === "FTL" && <button className="btn sm" onClick={() => act(`/api/orders/${id}/unassign`)}>Take off its truck</button>}
        {o.mode === "FTL" && o.source !== "spot" && ["booked", "planned"].includes(o.status) && <button className="btn sm" title="A partner carrier hauls it; we keep the customer and the invoice" onClick={async () => {
          try {
            const q = await api<any>(`/api/orders/${id}/broker-quote`);
            if (window.confirm(`${q.carrier} will haul ${o.number} for ${money(q.buy)}. The customer pays ${money(o.revenue)}, so we ${q.margin >= 0 ? "keep" : "lose"} ${money(Math.abs(q.margin))}. Hand it over?`)) act(`/api/orders/${id}/broker`);
          } catch (e: any) { toast(e.message, true); }
        }}>Hand to a partner carrier</button>}
        {o.status === "delivered" && <button className="btn sm primary" onClick={() => act(`/api/orders/${id}/invoice`)}>Invoice now</button>}
        <button className="btn sm" title="A link that follows this one shipment on a map, with no prices. Send it to the customer or the receiver." onClick={async () => {
          try {
            const r = await api<any>("/api/portal-admin/track-links", { body: { order_id: id } });
            await copyText(window.location.origin + r.path);
            toast("Tracking link copied." + LOCAL_LINK_NOTE);
          } catch (e: any) { toast(e.message, true); }
        }}>Copy tracking link</button>
      </div>
      <h3 style={{ margin: "6px 0 8px" }}>{o.invoice ? `Invoice ${o.invoice.number}` : "Price"}</h3>
      <div className="panel flat">
        <table><tbody>
          {lines.map((l: any, i: number) => <tr key={i}><td>{l.label}</td><td className="num">{money(l.amount, 2)}</td></tr>)}
          <tr><td><b>Total</b></td><td className="num"><b>{money(o.invoice?.total ?? o.rate?.total, 2)}</b></td></tr>
          {o.cost > 0 && <tr><td className="muted">Cost to haul it · <Term t="Margin">margin</Term></td><td className="num">{money(o.cost)} · {money(o.margin)}</td></tr>}
          {o.co2_kg > 0 && <tr><td className="muted"><Term t="CO2" /> attributed</td><td className="num">{num(o.co2_kg)} kg</td></tr>}
        </tbody></table>
      </div>
      {o.invoice && <div className="tiny muted" style={{ marginTop: 6 }}>Issued {fmtT(o.invoice.issued, "day")}, due {fmtT(o.invoice.due, "day")} · {o.invoice.status}</div>}
      <OrderPaperwork orderId={id} onChange={reload} stamp={`${o.status}:${o.invoice?.total ?? ""}`} />
      {o.trips?.length > 0 && (
        <>
          <h3 style={{ margin: "16px 0 8px" }}>Trips</h3>
          {o.trips.map((t: any) => (
            <button key={t.id} className="btn sm" style={{ marginRight: 6, marginBottom: 6 }} onClick={() => onTrip?.(t.id)}>{t.number} · {t.tractor} · {t.kind}</button>
          ))}
        </>
      )}
      <h3 style={{ margin: "16px 0 8px" }}>History</h3>
      <ul className="timeline">{o.history.map((e: any, i: number) => <li key={i} className="done"><span className="mono tiny muted">{fmtT(e.ts)} · {e.actor}</span><br />{e.message}</li>)}</ul>
    </Drawer>
  );
}

/** One place for the two drawers so any screen can open either and hop between them. */
export function useDetail() {
  const [sel, setSel] = useState<{ kind: "trip" | "order"; id: number } | null>(null);
  const node = sel == null ? null : sel.kind === "trip"
    ? <TripDrawer id={sel.id} onClose={() => setSel(null)} onOrder={(id) => setSel({ kind: "order", id })} />
    : <OrderDrawer id={sel.id} onClose={() => setSel(null)} onTrip={(id) => setSel({ kind: "trip", id })} />;
  return { node, openTrip: (id: number) => setSel({ kind: "trip", id }), openOrder: (id: number) => setSel({ kind: "order", id }), sel };
}
