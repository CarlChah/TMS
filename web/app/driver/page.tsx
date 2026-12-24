"use client";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fmtRange, fmtT, money, num, parseT } from "@/lib/api";
import { Offline, SignedOut, dapi, flush, picture, previewId, queued, sendOrQueue, signIn, signOut, signedIn, uid } from "@/lib/driver";
import { ConfirmSheet, InspectSheet, ReportSheet } from "./sheets";

const LiveMap = dynamic(() => import("@/components/LiveMap"), { ssr: false, loading: () => <div className="empty">Loading the map</div> });

type Tab = "trip" | "map" | "hours" | "messages" | "me";
const KIND: Record<string, string> = { pickup: "Pick up", delivery: "Deliver", terminal: "Terminal", relocate: "Reposition" };
const TRIP_KIND: Record<string, string> = { ftl: "Truckload", pnd: "City route", linehaul: "Linehaul", reposition: "Empty move" };
const TRIP_HINT: Record<string, string> = {
  ftl: "One customer's freight fills the trailer, dock to dock.",
  pnd: "A local route: several small pickups and deliveries from the terminal.",
  linehaul: "A run between two terminals, carrying many customers' freight overnight.",
  reposition: "Moving the empty truck to where the next load is.",
};
const WHY: Record<string, string> = {
  rest: "The law requires 10 hours off after 11 hours of driving or 14 hours on duty.",
  restart: "34 hours off resets the 70-hour weekly limit.",
  break: "The law requires a 30-minute break after 8 hours of driving.",
  breakdown: "Dispatch has been told and is arranging a repair or a rescue truck.",
  waiting: "You arrived before the appointment. The dock takes the truck when it opens.",
};
const dur = (min?: number | null) => {
  if (min == null) return "";
  const m = Math.max(0, Math.round(min));
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min` : `${m} min`;
};
const mapsLink = (s: any) => `https://www.google.com/maps/dir/?api=1&destination=${s.lat},${s.lon}&travelmode=driving`;

function Icon({ d }: { d: string }) {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>;
}
const ICONS: Record<Tab, string> = {
  trip: "M3 7h11v9H3zM14 10h4l3 3v3h-7zM7 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM17 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  map: "M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14",
  hours: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  messages: "M4 5h16v11H9l-5 4z",
  me: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c1.5-4 4.5-6 8-6s6.500 2 8 6",
};

export default function DriverApp() {
  const [mode, setMode] = useState<"loading" | "signin" | "app">("loading");
  const [home, setHome] = useState<any>(null);
  const [offline, setOffline] = useState(false);
  const [tab, setTab] = useState<Tab>("trip");
  const [sheet, setSheet] = useState<any>(null);
  const [toast, setToast] = useState<{ msg: string; bad: boolean } | null>(null);
  const [waiting, setWaiting] = useState(0);
  const [fatal, setFatal] = useState("");
  const preview = useRef<number | null>(null);

  const say = useCallback((msg: string, bad = false) => {
    setToast({ msg, bad });
    setTimeout(() => setToast((t) => (t && t.msg === msg ? null : t)), bad ? 7000 : 4500);
  }, []);

  const load = useCallback(async () => {
    try {
      const h = await dapi("/api/driver/home");
      setHome(h);
      setOffline(false);
      setFatal("");
      setMode("app");
    } catch (e: any) {
      if (e instanceof SignedOut) { setHome(null); setMode("signin"); }
      else if (e instanceof Offline) { setOffline(true); setMode((m) => (m === "loading" ? "app" : m)); }
      else { setFatal(e.message); setMode((m) => (m === "loading" ? "signin" : m)); }
    }
    setWaiting(queued().length);
  }, []);

  // first load: a sign-in link carries the driver code and PIN; otherwise use the saved sign-in, or a dispatcher's preview
  useEffect(() => {
    preview.current = previewId();
    const q = new URLSearchParams(window.location.search);
    const h = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const code = q.get("code"), pin = h.get("pin");
    (async () => {
      if (code && pin) {
        try {
          await signIn(q.get("c") || "", code, pin);
          window.history.replaceState(null, "", "/driver");
        } catch (e: any) {
          setFatal(e.message);
          setMode("signin");
          return;
        }
      }
      if (signedIn() || preview.current != null) load();
      else setMode("signin");
    })();
  }, [load]);

  useEffect(() => {
    if (mode !== "app") return;
    const tick = setInterval(() => document.visibilityState === "visible" && load(), 3000);
    const push = async () => {
      if (!queued().length) return;
      const r = await flush();
      setWaiting(r.left);
      if (r.sent) say(`${r.sent} saved ${r.sent === 1 ? "item" : "items"} sent now that you are back in coverage.`);
      r.refused.forEach((m) => say(m, true));
      if (r.sent) load();
    };
    const q = setInterval(push, 8000);
    window.addEventListener("online", push);
    return () => { clearInterval(tick); clearInterval(q); window.removeEventListener("online", push); };
  }, [mode, load, say]);

  if (mode === "loading") return <div className="dv"><div className="empty" style={{ marginTop: "30vh" }}>Loading your trip</div></div>;
  if (mode === "signin") return <SignIn error={fatal} onDone={() => { setFatal(""); setMode("loading"); load(); }} />;
  if (!home) return <div className="dv"><div className="dv-body"><div className="note warn">No connection. Your trip will appear as soon as the phone is back in coverage.</div></div></div>;

  const d = home.driver;
  const cur = home.current;
  const done = (msg: string, bad?: boolean) => { say(msg, bad); load(); };
  return (
    <div className="dv">
      <header className="dv-top">
        <div style={{ flex: "1 1 auto", minWidth: 0 }}>
          <small>{home.company} · {home.truck ? home.truck.unit : "no truck assigned"}</small>
          <b>{d.name}</b>
        </div>
        <div style={{ textAlign: "right" }}>
          <small>{offline ? "No signal" : home.clock.running ? "Network time" : "Clock paused"}</small>
          <b className="mono" style={{ fontFamily: "var(--mono)", fontSize: 15, fontWeight: 500 }}>{fmtT(home.clock.now)}</b>
        </div>
      </header>
      {preview.current != null && !signedIn() && <div className="dv-banner">Preview of this driver&apos;s phone, opened from the dispatch office.</div>}
      {offline && <div className="dv-banner warn" role="status">No connection. Showing what was last received.</div>}
      {waiting > 0 && <div className="dv-banner warn" role="status">{waiting} {waiting === 1 ? "item is" : "items are"} saved on this phone and will send when there is signal.</div>}

      <main className="dv-body">
        {tab === "trip" && <TripTab home={home} open={setSheet} done={done} />}
        {tab === "map" && <MapTab home={home} />}
        {tab === "hours" && <HoursTab hos={home.hos} status={d.status} />}
        {tab === "messages" && <MessagesTab say={say} onRead={load} />}
        {tab === "me" && <MeTab home={home} done={done} open={setSheet} onSignOut={() => { signOut(); setHome(null); setMode("signin"); }} isPreview={preview.current != null && !signedIn()} />}
      </main>

      <nav className="dv-tabs" aria-label="Sections">
        <div role="tablist">
          {(["trip", "map", "hours", "messages", "me"] as Tab[]).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => { setTab(t); window.scrollTo(0, 0); }}>
              <Icon d={ICONS[t]} />
              {{ trip: "Trip", map: "Map", hours: "Hours", messages: "Messages", me: "Me" }[t]}
              {t === "messages" && home.unread > 0 && tab !== "messages" && <span className="badge">{home.unread}</span>}
            </button>
          ))}
        </div>
      </nav>

      {sheet?.type === "confirm" && <ConfirmSheet stop={sheet.stop} onClose={() => setSheet(null)} done={done} />}
      {sheet?.type === "report" && <ReportSheet onTrip={!!cur} onClose={() => setSheet(null)} done={done} />}
      {sheet?.type === "inspect" && <InspectSheet trip={sheet.trip} items={home.inspection_items} unit={home.truck?.unit || "the truck"} onClose={() => setSheet(null)} done={done} />}
      {toast && <div className={"dv-toast" + (toast.bad ? " bad" : "")} role="status">{toast.msg}</div>}
    </div>
  );
}

function SignIn({ error, onDone }: { error: string; onDone: () => void }) {
  const [code, setCode] = useState("");
  const [pin, setPin] = useState("");
  const [err, setErr] = useState(error);
  const [busy, setBusy] = useState(false);
  const c = useRef("");
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    c.current = q.get("c") || "";
    if (q.get("code")) setCode(q.get("code")!.toUpperCase());
  }, []);
  const go = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      await signIn(c.current, code.trim(), pin.trim());
      window.history.replaceState(null, "", "/driver");
      onDone();
    } catch (x: any) {
      setErr(x instanceof Offline ? "No connection. Check your signal and try again." : x.message);
    }
    setBusy(false);
  };
  return (
    <form className="dv-signin" onSubmit={go}>
      <div>
        <div className="eyebrow">GehirnTruckOp TMS</div>
        <h1 style={{ fontSize: 38, marginTop: 4 }}>Driver sign-in</h1>
        <p className="muted" style={{ marginTop: 8 }}>Your trip, stops, driving hours and messages, on your phone. Dispatch gives you a driver code and a six-digit PIN, or a link that fills them in.</p>
      </div>
      <label className="dv-field"><span>Driver code</span><input type="text" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} autoCapitalize="characters" autoCorrect="off" maxLength={12} placeholder="D009" required /></label>
      <label className="dv-field"><span>PIN</span><input type="tel" inputMode="numeric" value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} maxLength={6} placeholder="6 digits" autoComplete="one-time-code" required /></label>
      {err && <div className="note bad" role="alert">{err}</div>}
      <button className="dv-btn primary full" disabled={busy || !code || pin.length < 6}>{busy ? "Signing in" : "Sign in"}</button>
      <p className="small muted" style={{ margin: 0 }}>No code yet? In the dispatch office, open Fleet and drivers, pick a driver and choose Phone.</p>
    </form>
  );
}

// --------------------------------------------------------------------------- trip
function TripTab({ home, open, done }: { home: any; open: (s: any) => void; done: (m: string, bad?: boolean) => void }) {
  const cur = home.current;
  const next = home.upcoming[0];
  const ack = async (t: any) => {
    try {
      const r = await sendOrQueue(`/api/driver/trips/${t.id}/ack`, {}, `Acknowledge ${t.number}`);
      done(r.state === "sent" ? `Dispatch can see you have accepted ${t.number}.` : "No signal. Saved and will send by itself.");
    } catch (e: any) { done(e.message, true); }
  };
  return (
    <>
      {cur ? <Hero trip={cur} open={open} paused={!home.clock.running} /> : (
        <div className="dv-card dv-hero">
          <div className="eyebrow">{home.driver.status === "off" || home.driver.status === "resting" ? "Off duty" : "Standing by"}</div>
          <h1>No trip in progress</h1>
          <p>{next ? `Your next trip starts ${fmtT(next.planned_start)}.` : "Dispatch has nothing planned for you yet. A new trip appears here as soon as it is assigned."}</p>
        </div>
      )}
      {cur && (
        <>
          <TripActions trip={cur} open={open} ack={ack} started />
          <div className="dv-sec">Stops on {cur.number}</div>
          <div className="dv-stops">{cur.stops.map((s: any, i: number) => <StopCard key={s.id} s={s} now={cur.leg === i} open={open} />)}</div>
        </>
      )}
      {next && (
        <>
          <div className="dv-sec">{cur ? "After this" : "Next trip"}</div>
          <div className="dv-card">
            <div className="row between"><span className="chip acc">{TRIP_KIND[next.kind] || next.kind}</span><span className="mono small muted">{next.number}</span></div>
            <div className="dv-h" style={{ marginTop: 8 }}>{next.first} to {next.last}</div>
            <div className="small ink2" style={{ marginTop: 2 }}>Starts {fmtT(next.planned_start)} · about {num(next.miles)} mi · {next.stops_total} stops</div>
            <div className="small muted" style={{ marginTop: 4 }}>{TRIP_HINT[next.kind]}{next.status === "planned" ? " Still a plan: dispatch may change it before it is released." : ""}</div>
            <TripActions trip={next} open={open} ack={ack} />
          </div>
          {!cur && next.stops && <div className="dv-stops" style={{ marginTop: 4 }}>{next.stops.map((s: any) => <StopCard key={s.id} s={s} now={false} open={open} />)}</div>}
          {home.upcoming.slice(1).map((t: any) => (
            <div className="dv-card flat" key={t.id}>
              <div className="row between"><b>{t.first} to {t.last}</b><span className="mono tiny muted">{t.number}</span></div>
              <div className="small muted">{TRIP_KIND[t.kind] || t.kind} · starts {fmtT(t.planned_start)} · {num(t.miles)} mi</div>
            </div>
          ))}
        </>
      )}
      <button className="dv-btn danger" onClick={() => open({ type: "report" })}>Report a problem</button>
    </>
  );
}

function Hero({ trip, open, paused }: { trip: any; open: (s: any) => void; paused: boolean }) {
  const s = trip.stops[trip.leg ?? 0];
  const ph = trip.phase || "driving";
  let title = "", sub = "", tone = "now";
  if (trip.awaiting_you) {
    title = "Confirm this stop to roll";
    sub = `The truck stays on the dock at ${s.name} until you ${s.kind === "delivery" ? "capture the proof of delivery" : "confirm the pickup"}.`;
    tone = "wait";
  } else if (ph === "driving") {
    title = `Driving to ${s.name}`;
    sub = `${num(trip.leg_miles_left)} mi to go${s.eta ? ` · arriving about ${fmtT(s.eta)}${fmtRange(s.eta_lo, s.eta_hi) ? ` (likely ${fmtRange(s.eta_lo, s.eta_hi)})` : ""}` : ""}${s.loaded ? " · loaded" : " · empty"}`;
  } else if (ph === "dwell") {
    title = `At the dock: ${s.name}`;
    sub = s.pod?.confirmed && !(trip.remaining_min > 0) ? "Confirmed. Rolling as soon as the clock moves." : trip.remaining_min > 0 ? `${s.kind === "delivery" ? "Unloading" : s.kind === "pickup" ? "Loading" : "Working the freight"}, about ${dur(trip.remaining_min)} left.` : "Finishing up.";
  } else if (ph === "waiting") {
    title = "Waiting for the dock to open";
    sub = `${s.name} opens ${fmtT(s.window_open)}. ${WHY.waiting}`;
  } else {
    title = trip.phase_label || "On the trip";
    sub = `${trip.remaining_min != null ? dur(trip.remaining_min) + " left. " : ""}${WHY[ph] || ""}`;
    tone = ph === "breakdown" ? "bad" : "";
  }
  return (
    <div className={"dv-card dv-hero " + tone}>
      <div className="row between">
        <span className="eyebrow">{TRIP_KIND[trip.kind] || trip.kind} · {trip.number}</span>
        {trip.risk === "red" ? <span className="chip bad">▲ Running late</span> : trip.risk === "amber" ? <span className="chip warn">◆ Tight</span> : <span className="chip good">● On time</span>}
      </div>
      <h1>{title}</h1>
      <p>{sub}</p>
      {paused && <p className="small" style={{ color: "var(--warn2)", marginTop: 6 }}>The demo clock is paused, so nothing moves until the office presses Run.</p>}
      <div className="dv-acts">
        {s.can_confirm && !s.pod?.confirmed && <button className="dv-btn acc" onClick={() => open({ type: "confirm", stop: s })}>{s.kind === "delivery" ? "Capture proof of delivery" : "Confirm pickup"}</button>}
        {(ph === "driving" || !s.can_confirm) && <a className="dv-btn" href={mapsLink(s)} target="_blank" rel="noopener noreferrer">Navigate</a>}
      </div>
    </div>
  );
}

function TripActions({ trip, open, ack, started }: { trip: any; open: (s: any) => void; ack: (t: any) => void; started?: boolean }) {
  if (!trip.stops) return null;
  return (
    <div className="dv-acts" style={started ? { marginTop: 0 } : undefined}>
      {!started && (trip.acknowledged ? <span className="chip good" style={{ flex: "0 0 auto", height: 40 }}>● Accepted</span> : <button className="dv-btn sm primary" onClick={() => ack(trip)}>Accept trip</button>)}
      {trip.inspection
        ? <span className={"chip " + (trip.inspection.defects ? "warn" : "good")} style={{ flex: "1 1 auto", height: "auto", minHeight: 40, whiteSpace: "normal", padding: "4px 12px" }}>{trip.inspection.defects ? `◆ Inspected, defect: ${trip.inspection.defects}` : `● Inspected ${fmtT(trip.inspection.ts)}, no defects`}</span>
        : <button className="dv-btn sm" onClick={() => open({ type: "inspect", trip })}>Pre-trip inspection</button>}
    </div>
  );
}

function PodPictures({ docs }: { docs: { id: number; kind: string }[] }) {
  const [urls, setUrls] = useState<Record<number, string>>({});
  const key = docs.map((d) => d.id).join(",");
  useEffect(() => {
    let live = true;
    const made: string[] = [];
    docs.forEach((d) => picture(d.id).then((u) => { made.push(u); if (live) setUrls((old) => ({ ...old, [d.id]: u })); }).catch(() => {}));
    return () => { live = false; made.forEach((u) => URL.revokeObjectURL(u)); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return <div className="dv-pod">{docs.map((d) => urls[d.id] ? <a key={d.id} href={urls[d.id]} target="_blank" rel="noopener noreferrer"><img src={urls[d.id]} alt={d.kind === "signature" ? "Signature" : "Photo"} /></a> : null)}</div>;
}

function StopCard({ s, now, open }: { s: any; now: boolean; open: (x: any) => void }) {
  const [show, setShow] = useState(false);
  const cls = s.status === "done" ? (s.late_min > 1 ? "late" : "done") : now || s.status === "arrived" ? "now" : "";
  const pod = s.pod;
  const when = s.actual_arrive ? `Arrived ${fmtT(s.actual_arrive)}${s.actual_depart ? `, left ${fmtT(s.actual_depart, "time")}` : ""}` : s.eta ? `Arriving about ${fmtT(s.eta)}${s.status === "pending" && fmtRange(s.eta_lo, s.eta_hi) ? `, likely ${fmtRange(s.eta_lo, s.eta_hi)}` : ""}` : `Planned ${fmtT(s.planned_arrive)}`;
  return (
    <div className={"dv-stop " + cls}>
      <div className="row between" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
        <div style={{ minWidth: 0 }}>
          <div className="eyebrow">{KIND[s.kind] || s.kind}{s.city ? ` · ${s.city}` : ""}</div>
          <div className="dv-h" style={{ overflowWrap: "anywhere" }}>{s.name}</div>
        </div>
        <span className="mono tiny muted nowrap" style={{ paddingTop: 3 }}>{num(s.miles)} mi</span>
      </div>
      <div className="small ink2" style={{ marginTop: 3 }}>
        {s.window_open && <>Appointment {fmtT(s.window_open)} to {fmtT(s.window_close, "time")}{s.rescheduled ? " (moved)" : ""}<br /></>}
        {when}
        {s.late_min > 1 && <span style={{ color: "var(--bad2)" }}> · {dur(s.late_min)} late</span>}
        {s.detention_min > 0 && <span style={{ color: "var(--warn2)" }}> · {dur(s.detention_min)} of paid waiting</span>}
      </div>
      {s.orders.length > 0 && (
        <div className="dv-freight">
          {(show ? s.orders : s.orders.slice(0, 2)).map((o: any) => (
            <div key={o.id}>
              <div className="row between" style={{ flexWrap: "nowrap" }}><b>{o.number}</b><span className="mono tiny">{o.pallets} plt · {num(o.weight)} lb</span></div>
              <div className="small muted">{o.customer}{o.commodity ? ` · ${o.commodity}` : ""}{o.equipment === "reefer" ? " · refrigerated" : ""}{o.service === "expedited" ? " · expedited" : ""}</div>
              {(o.accessorials?.length > 0 || o.notes) && <div className="small" style={{ color: "var(--warn2)" }}>{[...(o.accessorials || []).map((a: string) => a.replace(/_/g, " ")), o.notes].filter(Boolean).join(" · ")}</div>}
            </div>
          ))}
          {s.orders.length > 2 && <button className="dv-btn sm" onClick={() => setShow(!show)}>{show ? "Show fewer" : `Show all ${s.orders.length} shipments`}</button>}
        </div>
      )}
      {s.kind === "terminal" && s.drops > 0 && <div className="small muted" style={{ marginTop: 6 }}>Unload {s.drops} {s.drops === 1 ? "shipment" : "shipments"} at the terminal.</div>}
      {s.notes.length > 0 && s.status !== "done" && <div className="tiny muted" style={{ marginTop: 6 }}>{s.notes.join(" · ")}</div>}
      {pod?.confirmed && (
        <div className="small" style={{ marginTop: 8, color: "var(--good)" }}>
          ● {s.kind === "delivery" ? `Signed by ${pod.signed_by}` : "Pickup confirmed"} · {pod.pieces} pallets{pod.seal ? ` · seal ${pod.seal}` : ""}
          {pod.exceptions && pod.exceptions !== "none" && <div style={{ color: "var(--warn2)" }}>◆ {pod.exceptions}</div>}
          {pod.docs?.length > 0 && <PodPictures docs={pod.docs} />}
        </div>
      )}
      {(s.can_confirm || s.status !== "done") && (
        <div className="dv-acts">
          {s.can_confirm && <button className={"dv-btn sm " + (s.status === "arrived" ? "acc" : "")} onClick={() => open({ type: "confirm", stop: s })}>{s.status === "done" ? "Add the signed paperwork" : pod?.confirmed ? "Redo" : s.kind === "delivery" ? "Capture proof of delivery" : "Confirm pickup"}</button>}
          {s.status !== "done" && <a className="dv-btn sm" href={mapsLink(s)} target="_blank" rel="noopener noreferrer">Navigate</a>}
        </div>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- map
function MapTab({ home }: { home: any }) {
  const [route, setRoute] = useState<any>(null);
  const cur = home.current;
  const key = `${cur?.id || 0}:${cur?.leg ?? ""}:${home.upcoming[0]?.id || 0}`;
  useEffect(() => {
    let live = true;
    const get = () => dapi("/api/driver/route").then((r) => live && setRoute(r)).catch(() => {});
    get();
    const id = setInterval(get, 20000);
    return () => { live = false; clearInterval(id); };
  }, [key]);
  const t = home.truck;
  const trucks = useMemo(() => t ? [{ id: 1, unit: t.unit, lon: t.lon, lat: t.lat, heading: t.heading, status: t.status, role: home.driver.kind, phase: cur?.phase || null, trip_id: cur?.id || null, trip: cur?.number || null, kind: cur?.kind || null, risk: cur?.risk || "ok", loaded: !!(cur && cur.stops[cur.leg ?? 0]?.loaded), next: null }] : [],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [t?.lon, t?.lat, t?.status, cur?.phase, cur?.risk, cur?.leg]);
  const stops = (route?.stops || []).filter((s: any) => s.status !== "done");
  const markers = stops.map((s: any, i: number) => ({ lon: s.lon, lat: s.lat, label: `${i + 1} ${s.name.length > 22 ? s.name.slice(0, 21) + "…" : s.name}`, tone: s.kind === "delivery" ? "good" : undefined }));
  const fit = useMemo(() => (t ? [[t.lon, t.lat], ...stops.map((s: any) => [s.lon, s.lat])] : undefined),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [route?.trip_id, stops.length]);
  if (!t) return <div className="dv-card"><p style={{ margin: 0 }}>No truck is assigned to you yet, so there is nothing to show on the map.</p></div>;
  return (
    <div className="dv-map">
      <div className="dv-maptag">
        {stops.length ? <><b>{stops.length} {stops.length === 1 ? "stop" : "stops"} ahead</b> · next: {stops[0].name}</> : <><b>{t.unit}</b> is parked. No trip to draw.</>}
      </div>
      <LiveMap trucks={trucks as any} route={route?.points || []} markers={markers} fit={fit} height="100%" legend={false} tickMs={3000} />
    </div>
  );
}

// --------------------------------------------------------------------------- hours
function Gauge({ label, left, limit, children, warnAt, badAt }: { label: string; left: number; limit: number; children: React.ReactNode; warnAt: number; badAt: number }) {
  const tone = left <= badAt ? "bad" : left <= warnAt ? "warn" : "";
  return (
    <div className="dv-card dv-gauge">
      <div className="top"><span className="eyebrow">{label}</span><span className="v" style={tone === "bad" ? { color: "var(--bad2)" } : tone === "warn" ? { color: "var(--warn2)" } : undefined}>{dur(left)}</span></div>
      <div className={"meter " + tone}><i style={{ width: Math.max(0, Math.min(100, (100 * left) / limit)) + "%" }} /></div>
      <p>{children}</p>
    </div>
  );
}
function HoursTab({ hos, status }: { hos: any; status: string }) {
  const max = Math.max(14, ...hos.log.map((d: any) => d.hours));
  return (
    <>
      <div className="dv-card dv-hero">
        <div className="eyebrow">You can drive for</div>
        <h1 style={{ fontSize: 44 }}>{dur(hos.can_drive_min)}</h1>
        <p>{hos.can_drive_min <= 0 ? "You are out of hours. Rest before driving again." : status === "resting" || status === "off" ? "You are resting now; the clocks refill as you rest." : "Before the next required break or rest. The planner never gives you a trip that needs more than this."}</p>
      </div>
      <Gauge label="Driving today" left={hos.drive_left_min} limit={hos.limits.drive} warnAt={120} badAt={30}>At most 11 hours of driving after 10 hours off.</Gauge>
      <Gauge label="14-hour window" left={hos.window_left_min} limit={hos.limits.window} warnAt={120} badAt={30}>Once you start work, all driving must fit inside 14 hours, including time at docks.</Gauge>
      <Gauge label="Break due in" left={hos.break_in_min} limit={hos.limits.break} warnAt={60} badAt={15}>A 30-minute break is required after 8 hours of driving.</Gauge>
      <Gauge label="70-hour week" left={hos.cycle_left_min} limit={hos.limits.cycle} warnAt={660} badAt={120}>At most 70 hours on duty in any 8 days. 34 hours off resets it.</Gauge>
      <div className="dv-card">
        <div className="dv-h">On duty, last 8 days</div>
        <div className="barlist" style={{ marginTop: 10, gridTemplateColumns: "76px 1fr auto" }}>
          {hos.log.map((d: any) => (
            <div key={d.day} style={{ display: "contents" }}>
              <span>{fmtT(d.day + "T00:00", "day").replace(/ \w+$/, "")}</span>
              <span className="track"><span className="fill" style={{ width: (100 * d.hours) / max + "%" }} /></span>
              <span className="mono">{d.hours.toFixed(1)} h</span>
            </div>
          ))}
        </div>
        <p className="tiny muted" style={{ margin: "10px 0 0" }}>These are the federal hours-of-service rules for truck drivers. This log is kept automatically from the truck&apos;s movements.</p>
      </div>
    </>
  );
}

// --------------------------------------------------------------------------- messages
function MessagesTab({ say, onRead }: { say: (m: string, bad?: boolean) => void; onRead: () => void }) {
  const [rows, setRows] = useState<any[] | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const count = useRef(0);
  const load = useCallback(() => dapi("/api/driver/messages").then((r) => { setRows(r); }).catch(() => {}), []);
  useEffect(() => {
    load().then(onRead);
    const id = setInterval(() => document.visibilityState === "visible" && load(), 4000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);
  useEffect(() => {
    if (rows && rows.length !== count.current) { count.current = rows.length; end.current?.scrollIntoView({ block: "end" }); }
  }, [rows]);
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    const body = text.trim();
    if (!body) return;
    setBusy(true);
    try {
      const r = await sendOrQueue("/api/driver/messages", { body, uid: uid() }, "Message to dispatch");
      setText("");
      if (r.state === "queued") say("No signal. The message is saved and will send by itself.");
      else load();
    } catch (x: any) { say(x.message, true); }
    setBusy(false);
  };
  return (
    <>
      <div className="dv-msgs">
        {rows === null ? <div className="empty">Loading messages</div> : rows.length === 0 ? <div className="empty">No messages yet. Write to the dispatch office here; they see it on the Fleet screen.</div> : rows.map((m) => (
          <div key={m.id} className={"dv-msg " + (m.sender === "driver" ? "me" : "them") + (m.kind === "report" ? " report" : "")}>
            {m.kind === "report" && <span className="eyebrow" style={{ display: "block" }}>Report</span>}
            {m.body}
            <time>{m.sender === "driver" ? "You" : "Dispatch"} · {fmtT(m.ts)}</time>
          </div>
        ))}
        <div ref={end} />
      </div>
      <form className="dv-compose" onSubmit={send}>
        <input type="text" value={text} maxLength={600} onChange={(e) => setText(e.target.value)} placeholder="Message dispatch" aria-label="Message dispatch" enterKeyHint="send" />
        <button className="dv-btn primary" disabled={busy || !text.trim()}>Send</button>
      </form>
    </>
  );
}

// --------------------------------------------------------------------------- me
function MeTab({ home, done, open, onSignOut, isPreview }: { home: any; done: (m: string, bad?: boolean) => void; open: (s: any) => void; onSignOut: () => void; isPreview: boolean }) {
  const [pay, setPay] = useState<any>(null);
  const d = home.driver;
  useEffect(() => { dapi("/api/driver/pay").then(setPay).catch(() => {}); }, [home.recent.length]);
  const toggle = async (on: boolean) => {
    try {
      await dapi("/api/driver/hands-on", { body: { on } });
      done(on ? "On. The truck now waits at each pickup and delivery until you confirm it here." : "Off. Stops close on their own again.");
    } catch (e: any) { done(e.message, true); }
  };
  const days = pay?.settlements?.length ? Math.max(1, Math.round(((parseT(home.clock.now)?.getTime() || 0) - (parseT(pay.settlements[pay.settlements.length - 1].ts)?.getTime() || 0)) / 864e5) + 1) : 0;
  return (
    <>
      <div className="dv-card">
        <div className="dv-h">{d.name}</div>
        <dl className="dv-kv" style={{ marginTop: 8 }}>
          <dt>Driver code</dt><dd className="mono">{d.code}</dd>
          <dt>Work</dt><dd>{{ otr: "Long haul", city: "City routes", linehaul: "Linehaul" }[d.kind as string] || d.kind}</dd>
          <dt>Home terminal</dt><dd>{d.home}</dd>
          <dt>Licence</dt><dd>{d.license}{d.endorsements ? ` · ${d.endorsements}` : ""}</dd>
          <dt>Truck</dt><dd>{home.truck ? `${home.truck.unit}${home.truck.trailer ? ` + trailer ${home.truck.trailer}` : ""}` : "none"}</dd>
          {home.truck && <><dt>Odometer</dt><dd className="mono">{num(home.truck.odometer)} mi</dd></>}
        </dl>
      </div>
      <div className="dv-card">
        <label className="dv-switch">
          <input type="checkbox" checked={d.hands_on} onChange={(e) => toggle(e.target.checked)} aria-describedby="hands-on-help" />
          <span><b>Confirm stops myself</b><span id="hands-on-help" className="small muted" style={{ display: "block", marginTop: 2 }}>When on, your truck waits on the dock until you confirm the pickup or capture the proof of delivery on this phone. When off, the simulation closes each stop for you. If nobody confirms for 4 hours of network time, the stop closes on its own.</span></span>
        </label>
      </div>
      <div className="dv-sec">Pay</div>
      <div className="dv-card">
        <div className="row between" style={{ alignItems: "baseline" }}><span className="eyebrow">Earned{days ? ` in ${days} ${days === 1 ? "day" : "days"}` : ""}</span><span style={{ font: "600 30px/1 var(--display)" }}>{money(pay?.total ?? 0, 2)}</span></div>
        <div className="small muted" style={{ marginTop: 4 }}>{d.pay} · {num(pay?.miles ?? 0)} mi driven. Pay is settled when each trip ends.</div>
        {pay?.settlements?.slice(0, 8).map((s: any) => (
          <div key={s.id} className="dv-freight">
            <div className="row between" style={{ flexWrap: "nowrap" }}><b>{s.trip}</b><span className="mono">{money(s.amount, 2)}</span></div>
            <div className="small muted">{fmtT(s.ts)} · {s.lines.map((l: any) => l.label).join(" + ")}</div>
          </div>
        ))}
        {pay && !pay.settlements.length && <div className="small muted" style={{ marginTop: 8 }}>No finished trips yet.</div>}
      </div>
      {home.recent.length > 0 && <div className="dv-sec">Finished trips</div>}
      {home.recent.map((t: any) => (
        <details className="dv-card flat" key={t.id}>
          <summary style={{ cursor: "pointer" }}><b>{t.first} to {t.last}</b><div className="small muted">{t.number} · ended {fmtT(t.actual_end)} · {num(t.driven)} mi</div></summary>
          <div className="dv-stops" style={{ marginTop: 12 }}>{t.stops.map((s: any) => <StopCard key={s.id} s={s} now={false} open={open} />)}</div>
        </details>
      ))}
      <div className="dv-card flat small muted">To keep this on your home screen, open the browser menu and choose Add to Home Screen. It then opens full screen like an app.</div>
      {!isPreview && <button className="dv-btn" onClick={onSignOut}>Sign out</button>}
    </>
  );
}
