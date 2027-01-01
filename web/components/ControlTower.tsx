"use client";
import { useMemo, useState } from "react";
import { AlertCard, useDetail } from "@/components/details";
import LiveMap from "@/components/LiveMap";
import { Loading, Term, Tile } from "@/components/ui";
import { api, fmtRange, fmtT, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import WorkQueue from "./WorkQueue";

const KIND_ICON: Record<string, string> = { weather: "Weather", traffic: "Traffic", accident: "Accident", closure: "Closure", breakdown: "Breakdown", dock_delay: "Dock delay" };

// Real-world times are shown in the viewer's own time zone; the run's clock is network time.
function realT(iso?: string | null): string {
  const d = iso ? new Date(iso) : null;
  return d && !isNaN(+d) ? d.toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) : "";
}

function hash(s: string): string {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return String(h >>> 0);
}

/** The live map, alerts, signals and event feed. `head` replaces the usual page heading, for a desk that opens on this screen. */
export default function ControlTower({ head }: { head?: React.ReactNode }) {
  const { trucks, signals, events, sim, meta, toast, refresh, setSetting } = useLive();
  const { data: k, error } = useApi<any>("/api/analytics/overview", 4000);
  const { data: alerts, reload: reloadAlerts } = useApi<any[]>("/api/alerts?status=open", 4000);
  const realOn = !!sim?.settings?.real_weather;
  const { data: wx, reload: reloadWx } = useApi<any>(realOn ? "/api/weather?outlines=false" : null, 10000);
  // the outlines are large, so they are fetched again only when the set of real alerts changes
  const realIds = signals.filter((s) => s.source === "nws").map((s) => s.id).join(".");
  const { data: wxShapes } = useApi<any>(realOn && realIds ? `/api/weather?outlines=true&n=${wx?.outlines_loading || 0}&k=${hash(realIds)}` : null);
  const detail = useDetail();
  const [selTruck, setSelTruck] = useState<number | null>(null);
  const [showRush, setShowRush] = useState(false);
  const tripId = trucks.find((t) => t.id === selTruck)?.trip_id ?? null;
  const { data: trip } = useApi<any>(tripId ? `/api/trips/${tripId}` : null, 6000);
  const shown = useMemo(() => signals.filter((s) => showRush || !s.label.includes("rush hour"))
    // simulated and injected first, then real alerts with the hardest slowdowns on top
    .sort((a, b) => Number(a.source === "nws") - Number(b.source === "nws") || (a.source === "nws" ? a.factor - b.factor : 0)), [signals, showRush]);
  const inject = async (name: string) => {
    try {
      const r = await api("/api/signals/scenario", { body: { name } });
      toast(r.signal ? `Injected: ${r.signal.label}` : r.order ? `Done: ${r.order.number}` : "Done.");
      refresh();
    } catch (e: any) {
      toast(e.message, true);
    }
  };
  const applyWeather = async () => {
    try {
      await api("/api/weather/refresh", { body: {} });
      toast("Asked the weather service again. Alerts in effect now will appear within a minute.");
      setTimeout(reloadWx, 4000);
    } catch (e: any) {
      toast(e.message, true);
    }
  };
  const realCount = signals.filter((s) => s.source === "nws").length;
  const tickMs = sim?.running ? 500 : 300;
  return (
    <div className="page">
      {head || (
        <div className="pagehead">
          <div className="grow">
            <h1>Control tower</h1>
            <p>Every truck, live. Blue arrows are hauling freight, hollow ones are running empty. Click a truck to see its driver, load and route.</p>
          </div>
        </div>
      )}
      <WorkQueue overview={k} />
      {!k ? <Loading error={error} /> : (
        <div className="grid g6" style={{ marginBottom: 14 }}>
          <Tile label="Trucks rolling" value={k.trucks_rolling} unit={`of ${k.trucks_total}`} sub={`${k.trucks_down} out of service`} />
          <Tile label="On time" term="On time" value={k.on_time_pct.toFixed(1)} unit="%" sub={`${k.delivered} delivered, ${k.delivered_today} today`} />
          <Tile label="Empty miles" term="Empty miles" value={k.empty_pct.toFixed(1)} unit="%" sub={`${num(k.empty_mi)} of ${num(k.empty_mi + k.loaded_mi)} mi`} />
          <Tile label="Revenue delivered" value={money(k.revenue)} sub={`${money(k.revenue_per_mile, 2)} per mile driven`} />
          <Tile label="Open orders" value={k.open_orders} sub={`${k.unassigned} truckloads unassigned, ${k.spot_offers ?? 0} spot offers`} />
          <Tile label="CO2" term="CO2" value={num(k.co2_t, 1)} unit="t" sub={`${num(k.gallons)} gal of diesel`} />
        </div>
      )}
      <div className="grid split">
        <div className="grid">
          <LiveMap trucks={trucks} signals={shown} realWeather={realOn ? wxShapes?.outlines : undefined} terminals={meta?.terminals || []} selected={selTruck} onSelect={(t) => setSelTruck(t?.id ?? null)}
            route={selTruck && trip?.route?.length ? trip.route : undefined} height="min(64vh, 640px)" tickMs={tickMs} />
          {selTruck != null && (() => {
            const t = trucks.find((x) => x.id === selTruck);
            if (!t) return null;
            return (
              <div className="panel">
                <div className="ph">
                  <h3>{t.unit}{trip ? ` · ${trip.driver}` : ""}</h3>
                  {trip && <button className="btn sm" onClick={() => detail.openTrip(trip.id)}>Open trip {trip.number}</button>}
                  <button className="pill sm" onClick={() => setSelTruck(null)}>Clear</button>
                </div>
                <div className="pb small">
                  {trip ? (
                    <div className="row wrap" style={{ gap: "6px 22px" }}>
                      <span><span className="muted">Next stop</span> {t.next?.name || "none"}</span>
                      <span><span className="muted"><Term t="ETA">ETA</Term></span> <span className="mono">{fmtT(t.next?.eta)}</span>{fmtRange(t.next?.eta_lo, t.next?.eta_hi) && <span className="muted" title="8 arrivals in 10 have fallen inside this range, judged from this carrier's own past trips"> · likely {fmtRange(t.next?.eta_lo, t.next?.eta_hi)}</span>}</span>
                      <span><span className="muted"><Term t="HOS">Hours left</Term></span> <span className="mono">{trip.hos?.drive_left_h} h driving</span></span>
                      <span><span className="muted">Miles so far</span> <span className="mono">{num(trip.loaded_mi)} loaded, {num(trip.empty_mi)} empty</span></span>
                      {trip.revenue > 0 && <span><span className="muted">Revenue</span> <span className="mono">{money(trip.revenue)}</span></span>}
                    </div>
                  ) : <span className="muted">{t.status === "available" ? "Parked and available. No trip assigned." : t.status === "maintenance" ? "In the shop for maintenance." : "Out of service."}</span>}
                </div>
              </div>
            );
          })()}
          <div className="panel">
            <div className="ph"><h3>Make something happen</h3><span className="small muted">Inject a <Term t="Signal">signal</Term> and watch the system react</span></div>
            <div className="pb row wrap">
              {(meta?.scenarios || []).map((s: any) => <button key={s.id} className="btn sm" title={s.plain} onClick={() => inject(s.id)}>{s.label}</button>)}
            </div>
          </div>
        </div>
        <div className="grid">
          <div className="panel" id="alerts">
            <div className="ph"><h3>Alerts</h3><span className="chip warn">{alerts?.length ?? 0} open</span></div>
            <div className="scroll" style={{ maxHeight: 300 }}>
              {alerts?.length ? alerts.map((a) => <AlertCard key={a.id} a={a} onDone={reloadAlerts} />) : <div className="empty">No open alerts. Every load is on schedule.</div>}
            </div>
          </div>
          <div className="panel">
            <div className="ph">
              <h3>Active signals</h3>
              <label className="row tiny muted" style={{ gap: 5 }}><input type="checkbox" checked={showRush} onChange={(e) => setShowRush(e.target.checked)} />rush hours</label>
            </div>
            <div className="scroll" style={{ maxHeight: 200 }}>
              {shown.length ? shown.map((s) => (
                <div key={s.id} className="alert">
                  <div className="row between">
                    <span className="row" style={{ gap: 5 }}>
                      <span className="chip">{KIND_ICON[s.kind] || s.kind}</span>
                      {s.source === "nws" ? <span className="chip acc" title="A real alert in effect now, from the National Weather Service">Real</span>
                        : <span className="chip" title={s.source === "manual" ? "You injected this one" : "Invented by the simulator"}>{s.source === "manual" ? "Injected" : "Simulated"}</span>}
                    </span>
                    <span className="tiny muted mono" title="On this run's clock">until {fmtT(s.end)}</span>
                  </div>
                  <div className="msg" style={{ marginBottom: 0 }}>{s.label}{["weather", "traffic", "accident"].includes(s.kind) ? ` · speeds at ${Math.round(s.factor * 100)}%` : ""}</div>
                  {s.real?.ends && <div className="tiny muted">In the real world until {realT(s.real.ends)} your time · {s.real.sender}</div>}
                </div>
              )) : <div className="empty">Roads are clear.</div>}
            </div>
          </div>
          <div className="panel">
            <div className="ph">
              <h3>Real weather</h3>
              <span className={"chip " + (realOn ? (wx?.error ? "warn" : "acc") : "")}>{realOn ? (wx?.error ? "Not reachable" : "On") : "Off"}</span>
            </div>
            <div className="pb small">
              {!realOn ? (
                <>
                  <p className="muted" style={{ margin: "0 0 10px" }}>Every signal on this run is simulated. Switch this on to also apply the weather alerts in effect across the network right now, from the National Weather Service.</p>
                  <button className="btn sm" onClick={() => setSetting({ real_weather: true })}>Use real weather</button>
                </>
              ) : (
                <>
                  <p style={{ margin: "0 0 8px" }}>
                    {wx?.error ? wx.error : !wx?.fetched_at ? "Asking the weather service what is in effect now." : `${realCount} real ${realCount === 1 ? "alert is" : "alerts are"} slowing roads on this run. The weather service has ${wx.alerts_relevant} in effect that matter to trucks on this network.`}
                    {wx?.outlines_loading > 0 ? ` Still loading ${wx.outlines_loading} area outlines.` : ""}
                  </p>
                  <p className="muted tiny" style={{ margin: "0 0 10px" }}>
                    This run&apos;s clock is simulated, so a real alert starts when it is picked up and lasts as long as it has left in the real world. Once it has run out here it is not applied again unless you ask.
                    {wx?.fetched_at ? ` Last checked ${realT(wx.fetched_at)}.` : ""}
                  </p>
                  <div className="row wrap">
                    <button className="btn sm" onClick={applyWeather} title="Ask the weather service again and apply everything in effect now, including alerts this run already used up">Apply today&apos;s weather again</button>
                    <button className="pill sm" onClick={() => setSetting({ real_weather: false })}>Switch off</button>
                  </div>
                </>
              )}
            </div>
          </div>
          <div className="panel">
            <div className="ph"><h3>Event feed</h3></div>
            <ul className="feed scroll" style={{ maxHeight: 380 }}>
              {events.slice(0, 60).map((e, i) => (
                <li key={i} style={{ cursor: e.entity_id ? "pointer" : undefined }} onClick={() => e.entity_id && (e.entity === "trip" ? detail.openTrip(e.entity_id) : e.entity === "order" ? detail.openOrder(e.entity_id) : null)}>
                  <time>{fmtT(e.ts)}</time><span>{e.message}</span>
                </li>
              ))}
              {!events.length && <li><time /> <span className="muted">Press Run to start the day.</span></li>}
            </ul>
          </div>
        </div>
      </div>
      {detail.node}
    </div>
  );
}
