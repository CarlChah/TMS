"use client";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { STATUS_LABEL, api } from "@/lib/api";
import { useLive } from "@/lib/live";
import { menuFor } from "@/lib/nav";

type Hit = { key: string; group: string; title: string; sub: string; go: () => void };
const PER_GROUP = 5;

/** Every word typed must appear somewhere in the text. */
function matcher(q: string) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return (text: string) => {
    const t = text.toLowerCase();
    const tight = t.replace(/[-\s]/g, ""); // so "t101" finds T-101
    return words.every((w) => t.includes(w) || tight.includes(w));
  };
}

/**
 * One search box for the whole system: type part of a screen name, an order or trip number,
 * a truck, a driver or a customer, and go straight there.
 */
export default function JumpTo({ guest, onClose, openOrder, openTrip }: { guest: boolean; onClose: () => void; openOrder: (id: number) => void; openTrip: (id: number) => void }) {
  const router = useRouter();
  const { meta } = useLive();
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const [fleet, setFleet] = useState<any>(null);
  const [trips, setTrips] = useState<any[]>([]);
  const [orders, setOrders] = useState<any[]>([]);
  const list = useRef<HTMLDivElement>(null);

  // Trucks, drivers and trips are few enough to fetch once when the box opens; orders are searched on the server.
  useEffect(() => {
    api("/api/fleet").then(setFleet).catch(() => {});
    api("/api/trips?limit=400").then(setTrips).catch(() => {});
  }, []);
  useEffect(() => {
    const text = q.trim();
    if (text.length < 2) {
      setOrders([]);
      return;
    }
    let live = true;
    const id = setTimeout(() => api(`/api/orders?q=${encodeURIComponent(text)}&limit=${PER_GROUP}&sort=newest`).then((r) => live && setOrders(r.orders)).catch(() => {}), 180);
    return () => {
      live = false;
      clearTimeout(id);
    };
  }, [q]);

  const hits = useMemo<Hit[]>(() => {
    const text = q.trim();
    const m = matcher(text);
    const go = (href: string) => () => router.push(href);
    const out: Hit[] = [];
    for (const g of menuFor(guest))
      for (const i of g.items)
        if (!text || m(`${i.label} ${i.hint} ${i.words || ""} ${g.label}`)) out.push({ key: "s" + i.href, group: "Screens", title: i.label, sub: i.hint, go: go(i.href) });
    if (text.length < 2) return out;
    const screens = out.splice(0, out.length).slice(0, PER_GROUP);
    for (const o of orders)
      out.push({ key: "o" + o.id, group: "Orders", title: o.number, sub: `${o.customer} · ${o.origin?.city || ""} to ${o.dest?.city || ""} · ${STATUS_LABEL[o.status] || o.status}`, go: () => openOrder(o.id) });
    out.push(...trips.filter((t) => m(`${t.number} ${t.driver || ""} ${t.tractor || ""}`)).slice(0, PER_GROUP).map((t) => (
      { key: "t" + t.id, group: "Trips", title: t.number, sub: `${t.driver || "No driver"} · ${t.tractor || "no truck"} · ${STATUS_LABEL[t.status] || t.status}`, go: () => openTrip(t.id) })));
    out.push(...(fleet?.tractors || []).filter((t: any) => m(`${t.unit} ${t.driver || ""} ${t.make || ""}`)).slice(0, PER_GROUP).map((t: any) => (
      { key: "k" + t.id, group: "Trucks", title: t.unit, sub: `${t.driver || "No driver"} · ${STATUS_LABEL[t.status] || t.status}${t.trip ? ` · on trip ${t.trip}` : ""}`, go: t.trip_id ? () => openTrip(t.trip_id) : go("/fleet") })));
    out.push(...(fleet?.drivers || []).filter((d: any) => m(`${d.name} ${d.code}`)).slice(0, PER_GROUP).map((d: any) => (
      { key: "d" + d.id, group: "Drivers", title: d.name, sub: `${d.code} · based at ${d.home} · ${d.drive_left_h} h of driving left today`, go: go("/fleet?tab=drivers") })));
    out.push(...(meta?.customers || []).filter((c: any) => m(c.name)).slice(0, PER_GROUP).map((c: any) => (
      { key: "c" + c.id, group: "Customers", title: c.name, sub: "Customer", go: go("/customers") })));
    return [...out, ...screens];
  }, [q, orders, trips, fleet, meta, guest, router, openOrder, openTrip]);

  useEffect(() => setAt(0), [q]);
  useEffect(() => {
    list.current?.querySelector<HTMLElement>("[aria-selected=true]")?.scrollIntoView({ block: "nearest" });
  }, [at]);
  const pick = (h?: Hit) => {
    if (!h) return;
    onClose();
    h.go();
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") onClose();
    else if (e.key === "ArrowDown") { e.preventDefault(); setAt((a) => Math.min(hits.length - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setAt((a) => Math.max(0, a - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); pick(hits[at]); }
  };
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="jump" role="dialog" aria-modal="true" aria-label="Search" onKeyDown={onKey}>
        <input type="search" autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a screen, order, trip, truck, driver or customer"
          role="combobox" aria-expanded="true" aria-controls="jump-list" aria-activedescendant={hits[at] ? "jump-" + hits[at].key : undefined} />
        <div className="jumplist" id="jump-list" role="listbox" ref={list}>
          {hits.map((h, i) => (
            <div key={h.key}>
              {(i === 0 || hits[i - 1].group !== h.group) && <div className="eyebrow">{h.group}</div>}
              <div id={"jump-" + h.key} role="option" aria-selected={i === at} className="jumphit" onMouseMove={() => setAt(i)} onClick={() => pick(h)}>
                <b>{h.title}</b><small>{h.sub}</small>
              </div>
            </div>
          ))}
          {!hits.length && <div className="empty">Nothing matches &ldquo;{q.trim()}&rdquo;. Try an order number, a truck number or a customer name.</div>}
        </div>
        <div className="jumpfoot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Esc</kbd> close</span></div>
      </div>
    </>
  );
}
