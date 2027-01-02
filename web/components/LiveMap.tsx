"use client";
import maplibregl from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { useLive, type Sig, type Truck } from "@/lib/live";

type Terminal = { code: string; name: string; lon: number; lat: number; kind: string };
export type Overlay = { points: number[][]; color?: string; dashed?: boolean; width?: number };
type Props = {
  trucks?: Truck[]; signals?: Sig[]; terminals?: Terminal[]; route?: number[][]; overlays?: Overlay[]; markers?: { lon: number; lat: number; label: string; tone?: string }[];
  realWeather?: any;
  selected?: number | null; onSelect?: (t: Truck | null) => void; height?: number | string; focus?: "network" | "northeast"; tickMs?: number; legend?: boolean;
  /** Points the view should frame, such as one trip's road ahead. Re-framed when the set changes. */
  fit?: number[][];
};

const COLORS: Record<string, string> = { loaded: "#4b92f1", empty: "#ecebe8", amber: "#fab219", red: "#f29a9a", rest: "#8e8d89", idle: "#5a5a57", down: "#f29a9a" };

function arrow(color: string, hollow: boolean, cross = false): ImageData {
  const s = 44;
  const c = document.createElement("canvas");
  c.width = c.height = s;
  const g = c.getContext("2d")!;
  g.translate(s / 2, s / 2);
  g.beginPath();
  g.moveTo(0, -15);
  g.lineTo(11, 12);
  g.lineTo(0, 6);
  g.lineTo(-11, 12);
  g.closePath();
  g.lineJoin = "round";
  g.lineWidth = 5;
  g.strokeStyle = "#0c0d0f";
  g.stroke();
  if (hollow) {
    g.fillStyle = "#0c0d0f";
    g.fill();
    g.lineWidth = 2.5;
    g.strokeStyle = color;
    g.stroke();
  } else {
    g.fillStyle = color;
    g.fill();
  }
  if (cross) {
    g.strokeStyle = "#0c0d0f";
    g.lineWidth = 3;
    g.beginPath();
    g.moveTo(-5, -3); g.lineTo(5, 7); g.moveTo(5, -3); g.lineTo(-5, 7);
    g.stroke();
  }
  return g.getImageData(0, 0, s, s);
}
function dotImg(color: string): ImageData {
  const s = 28;
  const c = document.createElement("canvas");
  c.width = c.height = s;
  const g = c.getContext("2d")!;
  g.beginPath();
  g.arc(s / 2, s / 2, 7, 0, Math.PI * 2);
  g.fillStyle = color;
  g.fill();
  g.lineWidth = 3;
  g.strokeStyle = "#0c0d0f";
  g.stroke();
  return g.getImageData(0, 0, s, s);
}

function truckIcon(t: Truck): string {
  if (t.status === "down" || t.phase === "breakdown") return "t-down";
  if (t.status !== "on_trip") return t.status === "maintenance" ? "t-down" : "t-idle";
  if (t.phase === "rest" || t.phase === "restart" || t.phase === "break") return "t-rest";
  if (t.phase === "dwell" || t.phase === "waiting") return t.risk === "red" ? "d-red" : t.risk === "amber" ? "d-amber" : "d-dock";
  if (t.risk === "red") return "t-red";
  if (t.risk === "amber") return "t-amber";
  return t.loaded ? "t-loaded" : "t-empty";
}

function circle(lon: number, lat: number, miles: number): number[][] {
  const pts: number[][] = [];
  for (let i = 0; i <= 48; i++) {
    const a = (i / 48) * 2 * Math.PI;
    pts.push([lon + (miles * Math.cos(a)) / (69.17 * Math.cos((lat * Math.PI) / 180)), lat + (miles * Math.sin(a)) / 69.05]);
  }
  return pts;
}
const fc = (features: any[]) => ({ type: "FeatureCollection", features }) as any;

const SOFT_REDRAW_MS = 2000;

/** Whether the map is being drawn by the processor rather than a graphics card (a virtual machine, a remote
 *  desktop, a blocked driver). The browser names its renderer; the software ones are well known. */
function drawnBySoftware(m: maplibregl.Map): boolean {
  try {
    const canvas = m.getCanvas();
    const gl = ((m as any).painter?.context?.gl || canvas.getContext("webgl2") || canvas.getContext("webgl")) as WebGLRenderingContext | null;
    if (!gl) return false;
    const info = gl.getExtension("WEBGL_debug_renderer_info");
    const name = String(info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER));
    return /swiftshader|llvmpipe|softpipe|software|basic render/i.test(name);
  } catch {
    return false;
  }
}

export default function LiveMap({ trucks = [], signals = [], terminals = [], route, overlays, markers, realWeather, selected, onSelect, height = 520, focus = "network", tickMs = 500, legend = true, fit }: Props) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const ready = useRef(false);
  const [noMap, setNoMap] = useState(false);
  const soft = useRef(false); // no graphics card is drawing the map: see drawnBySoftware
  const held = useRef<{ last: number; timer: ReturnType<typeof setTimeout> | null; list: Truck[] | null }>({ last: 0, timer: null, list: null });
  const anim = useRef<{ from: Map<number, [number, number]>; to: Truck[]; t0: number; raf: number }>({ from: new Map(), to: [], t0: 0, raf: 0 });
  const cur = useRef<Map<number, [number, number]>>(new Map());
  const props = useRef({ trucks, signals, route, overlays, realWeather, selected, onSelect, tickMs });
  props.current = { trucks, signals, route, overlays, realWeather, selected, onSelect, tickMs };
  const wide = focus === "network" && terminals.some((t: any) => t.lon < -100);
  useEffect(() => {
    // the national network reaches the Pacific: widen the view once its yards are known
    if (wide && map.current) map.current.fitBounds([[-124.5, 25.0], [-67.0, 49.0]], { padding: 24, duration: 0 });
  }, [wide]);
  const tmarkers = useRef<maplibregl.Marker[]>([]);
  const xmarkers = useRef<maplibregl.Marker[]>([]);

  useEffect(() => {
    if (!el.current) return;
    let m: maplibregl.Map;
    try {
      m = new maplibregl.Map({
        container: el.current,
        style: { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#0a0b0d" } }] },
        bounds: focus === "northeast" ? [[-78.6, 39.2], [-69.2, 44.9]] : [[-99.5, 28.2], [-67.5, 46.2]],
        fitBoundsOptions: { padding: 24 },
        attributionControl: false, dragRotate: false, pitchWithRotate: false, maxZoom: 11, minZoom: 2.5, renderWorldCopies: false,
      });
    } catch {
      // The map is drawn by the graphics card (WebGL). Where that is switched off (some remote desktops, virtual
      // machines and old drivers) say so in the map's place, and leave the rest of the screen working.
      setNoMap(true);
      return;
    }
    map.current = m;
    soft.current = drawnBySoftware(m);
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    m.addControl(new maplibregl.AttributionControl({ compact: true, customAttribution: "Map data: Natural Earth" }), "bottom-right");
    m.on("load", () => {
      m.addSource("states", { type: "geojson", data: "/geo/states.json" });
      m.addSource("roads", { type: "geojson", data: "/geo/roads.json", promoteId: "id" });
      m.addSource("areas", { type: "geojson", data: fc([]) });
      m.addSource("real", { type: "geojson", data: fc([]) });
      m.addSource("route", { type: "geojson", data: fc([]) });
      m.addSource("overlays", { type: "geojson", data: fc([]) });
      m.addSource("trucks", { type: "geojson", data: fc([]) });
      m.addLayer({ id: "states-fill", type: "fill", source: "states", paint: { "fill-color": "#121316" } });
      m.addLayer({ id: "states-line", type: "line", source: "states", paint: { "line-color": "rgba(255,255,255,0.13)", "line-width": 0.8 } });
      m.addLayer({ id: "roads-minor", type: "line", source: "roads", filter: ["==", ["get", "c"], 0], minzoom: 4.6, paint: { "line-color": "rgba(255,255,255,0.055)", "line-width": 0.6 } });
      m.addLayer({ id: "roads-major", type: "line", source: "roads", filter: ["==", ["get", "c"], 1], paint: { "line-color": "rgba(255,255,255,0.1)", "line-width": 0.8 } });
      m.addLayer({ id: "roads", type: "line", source: "roads", filter: ["==", ["get", "c"], 2], layout: { "line-cap": "round" }, paint: { "line-color": "rgba(255,255,255,0.2)", "line-width": ["interpolate", ["linear"], ["zoom"], 3, 0.8, 8, 2.2] } });
      m.addLayer({ id: "area-fill", type: "fill", source: "areas", paint: { "fill-color": ["match", ["get", "kind"], "weather", "#c4c3bf", "traffic", "#fab219", "#f29a9a"], "fill-opacity": ["match", ["get", "kind"], "weather", 0.1, 0.09] } });
      m.addLayer({ id: "area-line", type: "line", source: "areas", paint: { "line-color": ["match", ["get", "kind"], "weather", "#c4c3bf", "traffic", "#fab219", "#f29a9a"], "line-opacity": 0.5, "line-width": 1, "line-dasharray": [3, 3] } });
      // real alerts keep their true outline and a solid edge; simulated areas are dashed circles
      m.addLayer({ id: "real-fill", type: "fill", source: "real", paint: { "fill-color": "#4b92f1", "fill-opacity": ["interpolate", ["linear"], ["get", "factor"], 0.35, 0.34, 0.95, 0.12] } });
      m.addLayer({ id: "real-line", type: "line", source: "real", paint: { "line-color": "#4b92f1", "line-opacity": 0.4, "line-width": 0.7 } });
      m.addLayer({ id: "roads-slow", type: "line", source: "roads", filter: ["in", ["get", "id"], ["literal", []]], layout: { "line-cap": "round" }, paint: { "line-color": "#fab219", "line-width": 4, "line-opacity": 0.85 } });
      m.addLayer({ id: "roads-closed", type: "line", source: "roads", filter: ["in", ["get", "id"], ["literal", []]], layout: { "line-cap": "round" }, paint: { "line-color": "#f29a9a", "line-width": 4.5, "line-dasharray": [1, 1.4] } });
      m.addLayer({ id: "overlays", type: "line", source: "overlays", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": ["get", "width"], "line-opacity": 0.85 } });
      m.addLayer({ id: "route", type: "line", source: "route", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#4b92f1", "line-width": 3.5, "line-opacity": 0.9 } });
      const imgs: Record<string, ImageData> = {
        "t-loaded": arrow(COLORS.loaded, false), "t-empty": arrow(COLORS.empty, true), "t-amber": arrow(COLORS.amber, false), "t-red": arrow(COLORS.red, false),
        "t-rest": dotImg(COLORS.rest), "t-idle": dotImg(COLORS.idle), "t-down": arrow(COLORS.down, false, true), "d-dock": dotImg(COLORS.loaded),
        "d-amber": dotImg(COLORS.amber), "d-red": dotImg(COLORS.red),
      };
      for (const [k, v] of Object.entries(imgs)) m.addImage(k, v, { pixelRatio: 2 });
      m.addLayer({ id: "trucks", type: "symbol", source: "trucks", layout: { "icon-image": ["get", "icon"], "icon-rotate": ["get", "heading"], "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true, "icon-size": ["interpolate", ["linear"], ["zoom"], 3, 0.8, 7, 1.15], "symbol-sort-key": ["get", "z"] } });
      m.addLayer({ id: "truck-sel", type: "circle", source: "trucks", filter: ["==", ["get", "sel"], 1], paint: { "circle-radius": 15, "circle-color": "rgba(75,146,241,0.12)", "circle-stroke-color": "#4b92f1", "circle-stroke-width": 1.5 } });
      const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 12 });
      m.on("mousemove", "trucks", (e) => {
        m.getCanvas().style.cursor = "pointer";
        const f = e.features?.[0];
        if (!f) return;
        const p: any = f.properties;
        pop.setLngLat((f.geometry as any).coordinates).setHTML(`<b>${p.unit}</b> · ${p.state}${p.next ? `<br><span style="color:#c4c3bf">Next: ${p.next}</span>` : ""}`).addTo(m);
      });
      m.on("mouseleave", "trucks", () => { m.getCanvas().style.cursor = ""; pop.remove(); });
      m.on("click", (e) => {
        const fs = m.queryRenderedFeatures([[e.point.x - 8, e.point.y - 8], [e.point.x + 8, e.point.y + 8]], { layers: ["trucks"] });
        const id = fs[0]?.properties?.id;
        props.current.onSelect?.(id != null ? props.current.trucks.find((t) => t.id === id) || null : null);
      });
      m.on("mousemove", "area-fill", (e) => {
        if (m.queryRenderedFeatures(e.point, { layers: ["trucks"] }).length) return;
        const p: any = e.features?.[0]?.properties;
        if (p) pop.setLngLat(e.lngLat).setHTML(`<b>${p.label}</b><br><span style="color:#c4c3bf">Trucks inside run at ${Math.round(p.factor * 100)}% of normal speed</span>`).addTo(m);
      });
      m.on("mouseleave", "area-fill", () => pop.remove());
      m.on("mousemove", "real-fill", (e) => {
        if (m.queryRenderedFeatures(e.point, { layers: ["trucks"] }).length) return;
        const p: any = e.features?.[0]?.properties;
        if (!p) return;
        const box = document.createElement("div");
        const b = document.createElement("b");
        b.textContent = p.label;
        const l = document.createElement("span");
        l.style.color = "#c4c3bf";
        const ends = p.ends ? new Date(p.ends) : null;
        l.textContent = `Real alert, National Weather Service${ends && !isNaN(+ends) ? `, in effect until ${ends.toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })} your time` : ""}. Trucks inside run at ${Math.round(p.factor * 100)}% of normal speed.`;
        box.append(b, document.createElement("br"), l);
        pop.setLngLat(e.lngLat).setDOMContent(box).addTo(m);
      });
      m.on("mouseleave", "real-fill", () => pop.remove());
      ready.current = true;
      syncStatic();
      target(props.current.trucks, true);
    });
    const ro = new ResizeObserver(() => m.resize());
    ro.observe(el.current);
    return () => { ro.disconnect(); cancelAnimationFrame(anim.current.raf); if (held.current.timer) clearTimeout(held.current.timer); held.current = { last: 0, timer: null, list: null }; ready.current = false; m.remove(); map.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function draw(pos: Map<number, [number, number]>) {
    const m = map.current;
    if (!m || !ready.current) return;
    const { selected } = props.current;
    const feats = anim.current.to.map((t) => {
      const p = pos.get(t.id) || [t.lon, t.lat];
      const icon = truckIcon(t);
      const state = t.status === "on_trip" ? ({ driving: t.loaded ? "driving loaded" : "driving empty", dwell: "at a dock", waiting: "waiting for the dock to open", rest: "on a 10-hour rest", restart: "on a 34-hour restart", break: "on a 30-minute break", breakdown: "broken down" } as any)[t.phase || "driving"] || "on a trip" : t.status === "available" ? "parked, available" : t.status === "maintenance" ? "in the shop" : "broken down";
      return { type: "Feature", geometry: { type: "Point", coordinates: p }, properties: { id: t.id, unit: t.unit, icon, heading: icon.startsWith("t-") && !["t-rest", "t-idle"].includes(icon) ? t.heading : 0, sel: selected === t.id ? 1 : 0, z: t.status === "on_trip" ? 2 : 1, state, next: t.next?.name || "" } };
    });
    (m.getSource("trucks") as maplibregl.GeoJSONSource)?.setData(fc(feats));
  }
  function target(list: Truck[], snap = false) {
    if (soft.current && !snap) {
      // Without a graphics card one redraw of the map costs about a third of a second of processor. New positions
      // arrive twice a second; show the latest every two seconds instead, so the computer stays free for real work.
      const h = held.current;
      const wait = SOFT_REDRAW_MS - (performance.now() - h.last);
      if (wait > 0) {
        h.list = list;
        if (!h.timer) h.timer = setTimeout(() => { h.timer = null; const l = h.list; h.list = null; if (l) target(l); }, wait);
        return;
      }
      h.last = performance.now();
    }
    const a = anim.current;
    a.from = new Map(cur.current);
    a.to = list;
    a.t0 = performance.now();
    cancelAnimationFrame(a.raf);
    const dur = Math.max(250, Math.min(1200, props.current.tickMs * 1.05));
    const frame = () => {
      // Gliding between positions redraws the map sixty times a second. Without a graphics card that takes a whole
      // processor and starves everything else the computer is doing, so there the trucks step once per update.
      const k = snap || soft.current ? 1 : Math.min(1, (performance.now() - a.t0) / dur);
      const pos = new Map<number, [number, number]>();
      for (const t of a.to) {
        const f = a.from.get(t.id);
        // a jump of more than a few degrees is a teleport (reset, rescue), not a drive
        if (!f || Math.abs(f[0] - t.lon) + Math.abs(f[1] - t.lat) > 3) pos.set(t.id, [t.lon, t.lat]);
        else pos.set(t.id, [f[0] + (t.lon - f[0]) * k, f[1] + (t.lat - f[1]) * k]);
      }
      cur.current = pos;
      draw(pos);
      if (k < 1) a.raf = requestAnimationFrame(frame);
    };
    frame();
  }
  function syncStatic() {
    const m = map.current;
    if (!m || !ready.current) return;
    const { signals, route, overlays, realWeather } = props.current;
    const shownReal = new Set(signals.filter((s) => s.source === "nws").map((s) => s.id));
    (m.getSource("real") as maplibregl.GeoJSONSource)?.setData(fc((realWeather?.features || []).filter((f: any) => shownReal.has(f.properties?.id))));
    const areas = signals.filter((s) => (s.kind === "weather" || s.kind === "traffic") && s.lon != null && s.source !== "nws").map((s) => ({ type: "Feature", properties: { kind: s.kind, label: s.label, factor: s.factor }, geometry: { type: "Polygon", coordinates: [circle(s.lon!, s.lat!, s.radius_mi)] } }));
    (m.getSource("areas") as maplibregl.GeoJSONSource)?.setData(fc(areas));
    const slow = signals.filter((s) => s.kind === "accident").flatMap((s) => s.edges);
    const closed = signals.filter((s) => s.kind === "closure").flatMap((s) => s.edges);
    m.setFilter("roads-slow", ["in", ["get", "id"], ["literal", slow]]);
    m.setFilter("roads-closed", ["in", ["get", "id"], ["literal", closed]]);
    (m.getSource("route") as maplibregl.GeoJSONSource)?.setData(fc(route && route.length > 1 ? [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: route } }] : []));
    (m.getSource("overlays") as maplibregl.GeoJSONSource)?.setData(fc((overlays || []).filter((o) => o.points.length > 1).map((o) => ({ type: "Feature", properties: { color: o.color || "#4b92f1", width: o.width || 2 }, geometry: { type: "LineString", coordinates: o.points } }))));
  }

  // An uploaded carrier can be anywhere in the country: frame its own network instead of the sample's.
  const { meta } = useLive();
  const boundsKey = meta?.source === "upload" ? JSON.stringify(focus === "northeast" && terminals.length ? terminals.map((t) => [t.lon, t.lat]) : meta.bounds) : "";
  useEffect(() => {
    if (!boundsKey || !map.current) return;
    const v = JSON.parse(boundsKey);
    if (!v) return;
    const pts: number[][] = v;
    const lons = pts.map((p) => p[0]), lats = pts.map((p) => p[1]);
    const w = Math.min(...lons), e = Math.max(...lons), s = Math.min(...lats), n = Math.max(...lats);
    const pad = Math.max(0.6, (e - w) * 0.08, (n - s) * 0.08);
    map.current.fitBounds([[w - pad, s - pad], [e + pad, n + pad]], { padding: 24, duration: 0 });
  }, [boundsKey, focus]);
  useEffect(() => { target(trucks); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [trucks]);
  useEffect(() => { draw(cur.current); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [selected]);
  const sigKey = signals.map((s) => s.id).join(",");
  const ovKey = (overlays || []).length + ":" + (overlays || []).reduce((a, o) => a + o.points.length, 0) + ":" + (route?.length || 0) + ":" + (route?.[0]?.[0] || 0);
  const realKey = (realWeather?.features || []).map((f: any) => f.properties?.id + ":" + (f.geometry?.coordinates?.length || 0)).join(",");
  useEffect(() => { syncStatic(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [sigKey, ovKey, realKey]);

  const fitRef = useRef(fit);
  fitRef.current = fit;
  const fitKey = fit && fit.length ? `${fit.length}:${fit[0][0].toFixed(1)}:${fit[fit.length - 1][0].toFixed(2)}:${fit[fit.length - 1][1].toFixed(2)}` : "";
  useEffect(() => {
    const m = map.current;
    const pts = fitRef.current;
    if (!m || !pts || !pts.length) return;
    const b = new maplibregl.LngLatBounds(pts[0] as [number, number], pts[0] as [number, number]);
    pts.forEach((p) => b.extend(p as [number, number]));
    const go = () => m.fitBounds(b, { padding: { top: 90, bottom: 50, left: 80, right: 80 }, maxZoom: 9, duration: 0 });
    if (m.loaded()) go(); else m.once("load", go);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey]);

  const termKey = terminals.map((t) => t.code).join(",");
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    tmarkers.current.forEach((x) => x.remove());
    tmarkers.current = terminals.map((t) => {
      const d = document.createElement("div");
      d.className = "tlabel" + (t.kind === "market" ? " market" : "");
      d.textContent = t.kind === "hub" ? `${t.code} ◆ HUB` : t.code;
      d.title = t.name;
      return new maplibregl.Marker({ element: d, anchor: "bottom", offset: [0, -9] }).setLngLat([t.lon, t.lat]).addTo(m);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [termKey]);
  const mkKey = (markers || []).map((k) => k.label + k.lon.toFixed(2)).join("|");
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    xmarkers.current.forEach((x) => x.remove());
    xmarkers.current = (markers || []).map((k) => {
      const d = document.createElement("div");
      d.className = "tlabel";
      d.style.borderColor = k.tone === "bad" ? "#f29a9a" : k.tone === "good" ? "#4ade80" : "#4b92f1";
      d.textContent = k.label;
      return new maplibregl.Marker({ element: d, anchor: "bottom", offset: [0, -4] }).setLngLat([k.lon, k.lat]).addTo(m);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mkKey]);

  return (
    <div className="mapwrap" style={{ height }}>
      <div className="map" ref={el} />
      {noMap && <div className="mapnote" role="note">The map cannot be drawn on this computer: its graphics acceleration (WebGL) is switched off or not available. Everything else works, and the lists on this screen show the same trucks and loads.</div>}
      {legend && (
        <div className="maplegend" aria-label="Map legend">
          <span><i style={{ background: COLORS.loaded }} />Loaded</span>
          <span><i style={{ background: "transparent", border: "2px solid " + COLORS.empty }} />Empty</span>
          <span><i style={{ background: COLORS.amber }} />At risk</span>
          <span><i style={{ background: COLORS.red }} />Late or down</span>
          <span><i style={{ background: COLORS.rest }} />Resting</span>
          <span><i style={{ background: COLORS.idle }} />Parked</span>
          <span className="muted">▲ moving · ● stopped</span>
          {signals.some((x) => x.source === "nws") && <span><i style={{ background: "rgba(75,146,241,.3)", border: "1.5px solid #4b92f1", borderRadius: 2 }} />Real weather alert</span>}
          {signals.some((x) => x.kind === "weather" && x.source !== "nws") && <span><i style={{ background: "rgba(196,195,191,.15)", border: "1.5px dashed #c4c3bf" }} />Simulated weather</span>}
        </div>
      )}
    </div>
  );
}
