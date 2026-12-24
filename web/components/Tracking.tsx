"use client";
import dynamic from "next/dynamic";
import { fmtRange, fmtT, hrs, num } from "@/lib/api";
import type { Truck } from "@/lib/live";
import { MODE_NAME, phaseTone } from "@/lib/portal";

const LiveMap = dynamic(() => import("./LiveMap"), { ssr: false, loading: () => <div className="mapwrap" style={{ height: 340 }} /> });

const RESTING: Record<string, string> = {
  rest: "Right now the driver is on the 10-hour rest the law requires after a day's driving.",
  restart: "Right now the driver is on a required 34-hour weekly rest.",
  break: "Right now the driver is on a required 30-minute break.",
  dwell: "Right now it is at a dock, loading or unloading.",
  waiting: "Right now it is waiting for a dock to open.",
  breakdown: "The truck has broken down. The carrier is sending help and will update the arrival time.",
};
const CAUSE: Record<string, string> = { weather: "bad weather", traffic: "heavy traffic", accident: "an accident on the road", closure: "a road closure", dock: "a slow dock", dock_delay: "a slow dock", breakdown: "a breakdown", hos: "a required driver rest" };

/** One plain sentence on what is happening to the freight right now. */
export function whereLine(s: any): string {
  const l = s.live;
  if (s.phase === "delivered") return `Delivered ${fmtT(s.delivered_at, "full")}${s.pod?.signed_by ? `, signed for by ${s.pod.signed_by}` : ""}.`;
  if (s.phase === "cancelled") return "This shipment was cancelled.";
  if (s.phase === "declined") return "The carrier could not take this shipment. Nothing will be charged.";
  if (s.phase === "partner") return `${s.carrier || "A partner carrier"} is hauling this shipment for us and will pick it up as scheduled.`;
  if (s.carrier && s.phase === "in_transit") return `On the road with ${s.carrier}, a partner carrier hauling this shipment for us.`;
  if (l?.terminal) return `Your freight is at our ${l.terminal.name} in ${l.terminal.city}, ${l.terminal.state}, waiting for its next truck.`;
  if (l?.truck) {
    const who = `Truck ${l.truck.unit}${l.driver ? ` (driver ${l.driver})` : ""}`;
    const before = l.stops_before > 0 ? ` It has ${l.stops_before} stop${l.stops_before > 1 ? "s" : ""} before yours.` : "";
    const pause = RESTING[l.truck.phase] ? " " + RESTING[l.truck.phase] : "";
    if (l.heading_to === "pickup") return `${who} is on its way to pick up your freight.${before}${pause}`;
    if (l.heading_to === "delivery") return `${who} has your freight on board and is heading to the delivery.${before}${pause}`;
    return `${who} is carrying your freight to our next terminal.${pause}`;
  }
  if (s.phase === "scheduled") return `A truck is assigned. Pickup is planned for ${fmtT(l?.next_stop?.eta || s.pickup_open, "full")}.`;
  if (s.phase === "booked") return "Booked. The carrier is assigning a truck.";
  return "On its way.";
}

export function EtaLine({ s }: { s: any }) {
  if (s.phase === "delivered") return <span className={"chip " + (s.on_time ? "good" : "warn")}>{s.on_time ? "On time" : `${hrs(s.late_min)} late`}</span>;
  if (!s.active) return null;
  if (s.eta) return (
    <>
      <span>Estimated delivery <b>{fmtT(s.eta, "full")}</b>{fmtRange(s.eta_lo, s.eta_hi) && <span className="muted">, likely between {fmtRange(s.eta_lo, s.eta_hi).replace(" to ", " and ")}</span>}</span>{" "}
      <span className={"chip " + (s.eta_late_min > 15 ? "warn" : "good")}>{s.eta_late_min > 15 ? `About ${hrs(s.eta_late_min)} behind` : "On schedule"}</span>
    </>
  );
  return <span>Due by <b>{fmtT(s.delivery_close, "full")}</b></span>;
}

export default function Tracking({ s }: { s: any }) {
  const l = s.live;
  const trucks: Truck[] = l?.truck ? [{ id: 1, unit: l.truck.unit, lon: l.truck.lon, lat: l.truck.lat, heading: l.truck.heading, status: "on_trip", role: "otr", phase: l.truck.phase, trip_id: null, trip: null, kind: null, risk: s.eta_late_min > 15 ? "amber" : "ok", loaded: !!l.truck.on_board, next: null }] : [];
  const markers = [
    { lon: s.origin.lon, lat: s.origin.lat, label: `Pickup · ${s.origin.city}`, tone: s.picked_up_at ? "good" : undefined },
    { lon: s.dest.lon, lat: s.dest.lat, label: `Delivery · ${s.dest.city}`, tone: s.phase === "delivered" ? "good" : undefined },
  ];
  if (l?.terminal) markers.push({ lon: l.terminal.lon, lat: l.terminal.lat, label: `Your freight · ${l.terminal.city}`, tone: undefined });
  return (
    <div className="grid ptrack">
      <div className="panel">
        <div className="pb">
          <div className="row wrap" style={{ gap: 8 }}>
            <span className={"chip " + phaseTone(s.phase)}>{s.phase_label}</span>
            <span className="chip" title={MODE_NAME[s.mode]}>{s.mode}</span>
            {s.service === "expedited" && <span className="chip warn">Expedited</span>}
          </div>
          <h2 style={{ margin: "10px 0 6px" }}>{s.origin.city}, {s.origin.state} to {s.dest.city}, {s.dest.state}</h2>
          <p className="ink2" style={{ marginBottom: 8 }}>{whereLine(s)}</p>
          <div><EtaLine s={s} /></div>
          {l?.delay && s.active && <div className="note warn" style={{ marginTop: 10 }}>Slowed by {CAUSE[l.delay.cause] || l.delay.cause}: about {hrs(l.delay.minutes)} so far.</div>}
        </div>
        <LiveMap trucks={trucks} route={l?.route} markers={markers} fit={[[s.origin.lon, s.origin.lat], [s.dest.lon, s.dest.lat]]} height={340} tickMs={4000} legend={false} />
      </div>
      <div className="panel">
        <div className="ph"><h3>Progress</h3></div>
        <div className="pb">
          <ul className="timeline">
            {s.milestones.map((m: any) => (
              <li key={m.key} className={m.state === "todo" ? "" : m.state}>
                <b style={{ fontWeight: m.state === "now" ? 600 : 500, color: m.state === "todo" ? "var(--muted)" : undefined }}>{m.label}</b>
                {m.at ? <div className="mono tiny muted">{fmtT(m.at, "full")}</div> : m.planned ? <div className="mono tiny muted">planned {fmtT(m.planned, "full")}</div> : null}
              </li>
            ))}
          </ul>
          <dl className="kv" style={{ marginTop: 6 }}>
            <dt>Shipment</dt><dd className="mono">{s.number}</dd>
            <dt>From</dt><dd>{s.origin.name}, {s.origin.city}, {s.origin.state}</dd>
            <dt>To</dt><dd>{s.dest.name}, {s.dest.city}, {s.dest.state}</dd>
            <dt>Pickup window</dt><dd>{fmtT(s.pickup_open, "full")} to {fmtT(s.pickup_close, "time")}</dd>
            <dt>Delivery window</dt><dd>{fmtT(s.delivery_open, "full")} to {fmtT(s.delivery_close, s.delivery_open?.slice(0, 10) === s.delivery_close?.slice(0, 10) ? "time" : "full")}</dd>
            <dt>Freight</dt><dd>{num(s.weight)} lb · {s.pallets} pallet{s.pallets === 1 ? "" : "s"} · {s.equipment === "reefer" ? "refrigerated" : "dry van"}</dd>
            <dt>Distance</dt><dd className="mono">{num(s.miles)} mi</dd>
          </dl>
          <p className="tiny muted" style={{ margin: "10px 0 0" }}>Times are the carrier&apos;s network time, US Eastern. This page updates by itself.</p>
        </div>
      </div>
    </div>
  );
}
