"use client";
import { useMemo, useState } from "react";
import { useDetail } from "@/components/details";
import { Loading, Term } from "@/components/ui";
import { api, fmtT, money, num, parseT, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

export default function Dispatch() {
  const [role, setRole] = useState("otr");
  const [hours, setHours] = useState(72);
  const { data, error, reload } = useApi<any>(`/api/dispatch/board?role=${role}&hours=${hours}&back=10`, 3000);
  const { toast, refresh } = useLive();
  const detail = useDetail();
  const [drag, setDrag] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const [pick, setPick] = useState<number | null>(null);
  const t0 = parseT(data?.from)?.getTime() || 0, t1 = parseT(data?.to)?.getTime() || 1;
  const pxPerHour = hours <= 48 ? 26 : hours <= 72 ? 18 : 11;
  const width = ((t1 - t0) / 3600e3) * pxPerHour;
  const x = (s: string) => (((parseT(s)?.getTime() || t0) - t0) / (t1 - t0)) * width;
  const ticks = useMemo(() => {
    const out: { x: number; label: string; day: boolean }[] = [];
    if (!data) return out;
    const stepH = hours <= 72 ? 6 : 12;
    const start = new Date(t0);
    start.setUTCMinutes(0, 0, 0);
    start.setUTCHours(Math.ceil(start.getUTCHours() / stepH) * stepH);
    for (let t = start.getTime(); t < t1; t += stepH * 3600e3) {
      const d = new Date(t);
      const day = d.getUTCHours() === 0;
      out.push({ x: ((t - t0) / (t1 - t0)) * width, label: day ? ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getUTCDay()] + " " + d.getUTCDate() : String(d.getUTCHours()).padStart(2, "0") + ":00", day });
    }
    return out;
  }, [data, hours, t0, t1, width]);
  const assign = async (orderId: number, tractorId: number) => {
    try {
      const t = await api(`/api/orders/${orderId}/assign`, { body: { tractor_id: tractorId } });
      toast(`Assigned to ${t.tractor}: ${num(t.planned_empty_mi)} empty miles to the pickup. The trip is locked, so the optimizer plans around it.`);
      setPick(null);
      reload();
      refresh();
    } catch (e: any) {
      toast(e.message, true);
    }
  };
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow">
          <h1>Dispatch board</h1>
          <p>One row per truck, one block per trip. Drag an unassigned load onto a truck, or select it and click a row. The hatched part of a block is the empty drive to the pickup.</p>
        </div>
        <div className="seg">{[["otr", "Long haul"], ["city", "City"], ["linehaul", "Linehaul"], ["all", "All"]].map(([v, l]) => <button key={v} className={role === v ? "on" : ""} onClick={() => setRole(v)}>{l}</button>)}</div>
        <div className="seg">{[48, 72, 120].map((h) => <button key={h} className={hours === h ? "on" : ""} onClick={() => setHours(h)}>{h} h</button>)}</div>
      </div>
      {!data ? <Loading error={error} /> : (
        <div className="grid" style={{ gridTemplateColumns: "300px minmax(0,1fr)", alignItems: "start" }}>
          <div className="panel">
            <div className="ph"><h3>Unassigned truckloads</h3><span className="chip">{data.unassigned.filter((o: any) => o.source !== "spot").length} + {data.unassigned.filter((o: any) => o.source === "spot").length} spot</span></div>
            <div className="pb scroll" style={{ maxHeight: "calc(100vh - 300px)" }}>
              {data.unassigned.length === 0 && <div className="empty">Every booked truckload has a truck.</div>}
              {data.unassigned.map((o: any) => (
                <div key={o.id} className={"ocard" + (pick === o.id ? " sel" : "")} draggable onDragStart={(e) => { setDrag(o.id); e.dataTransfer.setData("text/plain", String(o.id)); }} onDragEnd={() => { setDrag(null); setOver(null); }}
                  onClick={() => setPick(pick === o.id ? null : o.id)}>
                  <div className="row between"><span><b className="mono">{o.number}</b>{o.source === "spot" && <span className="chip warn" style={{ marginLeft: 6, height: 17 }} title="Load-board offer: optional freight at the market rate">spot</span>}</span><span className="mono">{money(o.revenue)}</span></div>
                  <div>{o.origin.city}, {o.origin.state} to {o.dest.city}, {o.dest.state}</div>
                  <div className="tiny muted">Pickup {fmtT(o.pickup_open)} to {fmtT(o.pickup_close, "time")} · {num(o.miles)} mi{o.equipment === "reefer" ? " · reefer" : ""}</div>
                  <div className="row" style={{ marginTop: 5 }}><button className="pill sm" onClick={(e) => { e.stopPropagation(); detail.openOrder(o.id); }}>Details</button>{pick === o.id && <span className="tiny" style={{ color: "#cfe1fb" }}>Now click a truck row</span>}</div>
                </div>
              ))}
            </div>
          </div>
          <div className="panel">
            <div className="gantt">
              <div style={{ width: width + 190 }}>
                <div className="gaxis">
                  <div className="eyebrow" style={{ padding: "8px 10px" }}>Truck · driver</div>
                  <div className="ticks">{ticks.map((t, i) => <div key={i} className={"tick" + (t.day ? " day" : "")} style={{ left: t.x }}>{t.label}</div>)}</div>
                </div>
                {data.rows.map((r: any) => (
                  <div key={r.tractor_id} className={"grow-row" + (over === r.tractor_id ? " over" : "")}
                    onDragOver={(e) => { if (drag != null) { e.preventDefault(); setOver(r.tractor_id); } }} onDragLeave={() => setOver(null)}
                    onDrop={(e) => { e.preventDefault(); const id = +e.dataTransfer.getData("text/plain"); setOver(null); if (id) assign(id, r.tractor_id); }}
                    onClick={() => pick != null && assign(pick, r.tractor_id)} style={pick != null ? { cursor: "copy" } : undefined}>
                    <div className="who">
                      <b>{r.unit}</b> <span className="muted">{r.home}</span>{r.status !== "on_trip" && r.status !== "available" && <span className="chip bad" style={{ marginLeft: 4, height: 16 }}>{r.status === "down" ? "down" : "shop"}</span>}
                      <div className="muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.driver || "No driver"}{r.drive_left_h != null && <> · <Term t="HOS">{r.drive_left_h} h</Term></>}</div>
                    </div>
                    <div className="lane" style={{ width }}>
                      {ticks.filter((t) => t.day).map((t, i) => <div key={i} style={{ position: "absolute", left: t.x, top: 0, bottom: 0, borderLeft: "1px solid var(--line)" }} />)}
                      <div className="nowline" style={{ left: x(data.now) }} />
                      {r.blocks.map((b: any) => {
                        const left = Math.max(0, x(b.start)), right = Math.min(width, x(b.end));
                        const w = Math.max(8, right - left);
                        const dh = b.pickup_at ? Math.max(0, Math.min(w, x(b.pickup_at) - left)) : 0;
                        return (
                          <div key={b.id} className={`gblock ${b.kind === "reposition" ? "reposition" : b.status} ${b.status === "in_progress" ? b.risk : ""}`} style={{ left, width: w }}
                            title={`${b.number} · ${b.label} · ${b.lane}\n${fmtT(b.start)} to ${fmtT(b.end)}\n${b.loaded_mi} loaded mi, ${b.empty_mi} empty mi${b.locked ? "\nLocked" : ""}`}
                            onClick={(e) => { e.stopPropagation(); detail.openTrip(b.id); }}>
                            {dh > 2 && <span className="dh" style={{ width: dh }} />}
                            <span style={{ position: "relative", paddingLeft: dh > 2 && dh < w - 30 ? dh : 0, display: "block" }}><b>{b.locked ? "🔒 " : ""}{b.label}</b>{b.lane}</span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </div>
            <div className="pb row wrap small muted" style={{ borderTop: "1px solid var(--line)" }}>
              <span><span className="gblock planned" style={{ position: "static", display: "inline-block", width: 16, height: 10, padding: 0, verticalAlign: -1 }} /> Planned</span>
              <span><span className="gblock dispatched" style={{ position: "static", display: "inline-block", width: 16, height: 10, padding: 0, verticalAlign: -1 }} /> Dispatched</span>
              <span><span className="gblock in_progress" style={{ position: "static", display: "inline-block", width: 16, height: 10, padding: 0, verticalAlign: -1 }} /> On the road</span>
              <span><span className="gblock completed" style={{ position: "static", display: "inline-block", width: 16, height: 10, padding: 0, verticalAlign: -1 }} /> Completed</span>
              <span><span className="gblock reposition" style={{ position: "static", display: "inline-block", width: 16, height: 10, padding: 0, verticalAlign: -1 }} /> Empty move</span>
              <span>Amber or red underline: at risk or late</span><span style={{ color: "var(--warn)" }}>│ now</span>
            </div>
          </div>
        </div>
      )}
      {detail.node}
    </div>
  );
}
