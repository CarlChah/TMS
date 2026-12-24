"use client";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, apiBase, getToken } from "./api";

export type Truck = {
  id: number; unit: string; lon: number; lat: number; heading: number; status: string; role: string; phase: string | null;
  trip_id: number | null; trip: string | null; kind: string | null; risk: string; loaded: boolean;
  next: { name: string; eta: string | null; eta_lo?: string | null; eta_hi?: string | null; kind: string; lon: number; lat: number } | null;
};
export type Sig = { id: number; kind: string; label: string; lon: number | null; lat: number | null; radius_mi: number; factor: number; start: string; end: string; edges: number[]; source: string;
  real?: { event: string; severity: string; area: string; headline: string; sender: string; ends: string; url: string } | null };
export type Sim = { now: string; start: string; speed: number; running: boolean; seed: number; settings: any; day: number; days: number; error: string; network?: string };
export type Ev = { ts: string; kind: string; entity: string; entity_id: number | null; actor: string; message: string };
type Live = {
  sim: Sim | null; trucks: Truck[]; signals: Sig[]; openAlerts: number; events: Ev[]; connected: boolean; tickAt: number; meta: any;
  control: (b: { running?: boolean; speed?: number }) => Promise<void>; setSetting: (b: any) => Promise<void>; refresh: () => void;
  toast: (msg: string, bad?: boolean) => void; tip: (term: string) => string;
};
// Outside the carrier's screens (sign-in, driver and customer pages) there is no live feed; these are harmless stand-ins.
const NONE: Live = {
  sim: null, trucks: [], signals: [], openAlerts: 0, events: [], connected: false, tickAt: 0, meta: null,
  control: async () => {}, setSetting: async () => {}, refresh: () => {}, toast: () => {}, tip: () => "",
};
const Ctx = createContext<Live>(NONE);
export const useLive = () => useContext(Ctx);

export function LiveProvider({ children }: { children: React.ReactNode }) {
  const [sim, setSim] = useState<Sim | null>(null);
  const [trucks, setTrucks] = useState<Truck[]>([]);
  const [signals, setSignals] = useState<Sig[]>([]);
  const [openAlerts, setOpenAlerts] = useState(0);
  const [events, setEvents] = useState<Ev[]>([]);
  const [connected, setConnected] = useState(false);
  const [meta, setMeta] = useState<any>(null);
  const [toastMsg, setToast] = useState<{ msg: string; bad: boolean } | null>(null);
  const tickAt = useRef(0);
  const [, force] = useState(0);

  const apply = useCallback((p: any) => {
    if (!p || p.type !== "tick") return;
    tickAt.current = performance.now();
    setSim(p.sim);
    setTrucks(p.trucks);
    setSignals(p.signals);
    setOpenAlerts(p.open_alerts);
    if (p.events?.length) setEvents((old) => [...p.events.reverse(), ...old].slice(0, 120));
    force((n) => n + 1);
  }, []);

  const refresh = useCallback(() => {
    api("/api/live").then(apply).catch(() => setConnected(false));
  }, [apply]);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let stop = false;
    let retry: any;
    let poll: any;
    api("/api/meta").then(setMeta).catch(() => {});
    api("/api/events?limit=60").then((ev: Ev[]) => setEvents(ev)).catch(() => {});
    const open = () => {
      if (stop) return;
      try {
        ws = new WebSocket(apiBase().replace(/^http/, "ws") + "/ws");
      } catch {
        retry = setTimeout(open, 3000);
        return;
      }
      ws.onopen = () => {
        ws?.send(JSON.stringify({ token: getToken() }));
        setConnected(true);
        refresh();
        api("/api/meta").then(setMeta).catch(() => {});
      };
      ws.onmessage = (m) => {
        try {
          apply(JSON.parse(m.data));
        } catch {}
      };
      ws.onclose = () => {
        setConnected(false);
        if (!stop) retry = setTimeout(open, 2500);
      };
      ws.onerror = () => ws?.close();
    };
    open();
    refresh();
    // fallback when a proxy blocks websockets
    poll = setInterval(() => {
      if (!ws || ws.readyState !== WebSocket.OPEN) refresh();
    }, 3000);
    return () => {
      stop = true;
      clearTimeout(retry);
      clearInterval(poll);
      ws?.close();
    };
  }, [apply, refresh]);

  const toast = useCallback((msg: string, bad = false) => {
    setToast({ msg, bad });
    setTimeout(() => setToast((t) => (t && t.msg === msg ? null : t)), bad ? 6000 : 3500);
  }, []);
  const control = useCallback(async (b: any) => {
    try {
      setSim(await api("/api/sim/control", { body: b }));
    } catch (e: any) {
      toast(e.message, true);
    }
  }, [toast]);
  const setSetting = useCallback(async (b: any) => {
    try {
      setSim(await api("/api/sim/settings", { method: "PATCH", body: b }));
    } catch (e: any) {
      toast(e.message, true);
    }
  }, [toast]);
  const tip = useCallback((term: string) => meta?.glossary?.[term] || "", [meta]);

  return (
    <Ctx.Provider value={{ sim, trucks, signals, openAlerts, events, connected, tickAt: tickAt.current, meta, control, setSetting, refresh, toast, tip }}>
      {children}
      {toastMsg && <div className={"toast" + (toastMsg.bad ? " bad" : "")} role="status">{toastMsg.msg}</div>}
    </Ctx.Provider>
  );
}
