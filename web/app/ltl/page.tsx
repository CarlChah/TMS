"use client";
import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { useDetail } from "@/components/details";
import { Chip, Loading, Meter, Term, Tile } from "@/components/ui";
import { api, fmtT, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import type { Overlay } from "@/components/LiveMap";

const LiveMap = dynamic(() => import("@/components/LiveMap"), { ssr: false });
const GOALS = [["profit", "Dollars"], ["emissions", "Emissions"], ["service", "Service"]];

export default function Ltl() {
  const { meta, toast, refresh, sim, setSetting, trucks } = useLive();
  const { data, error, reload } = useApi<any>("/api/planning/ltl", 5000);
  const [busy, setBusy] = useState("");
  const [preview, setPreview] = useState<any>(null);
  const detail = useDetail();
  const goal = sim?.settings?.ltl_goal || "profit";
  const lh = preview || data?.linehaul_plans?.[0];
  const tpos = useMemo(() => Object.fromEntries((meta?.terminals || []).map((t: any) => [t.code, [t.lon, t.lat]])), [meta]);
  const overlays = useMemo<Overlay[]>(() => (lh?.solution?.lanes || []).filter((l: any) => tpos[l.origin] && tpos[l.dest]).map((l: any) => ({ points: [tpos[l.origin], tpos[l.dest]], color: "#4b92f1", width: 1.5 + l.trailers * 1.5 })), [lh, tpos]);
  const run = async (what: "linehaul" | "pnd", commit = false) => {
    setBusy(what + commit);
    try {
      if (what === "linehaul") {
        const p = await api("/api/planning/ltl/linehaul/run", { body: { goal, commit } });
        setPreview(commit ? null : p);
        toast(commit ? `Linehaul dispatched: ${p.kpis.trailers} trailers.` : `Preview: ${p.kpis.trailers} trailers against ${p.baseline.trailers} if every lane ran direct.`);
      } else {
        const ps = await api("/api/planning/ltl/pnd/run", { body: { goal } });
        toast(`Planned ${ps.reduce((a: number, p: any) => a + p.kpis.routes, 0)} local routes at ${ps.length} terminals.`);
      }
      reload();
      refresh();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  if (!data) return <div className="page"><Loading error={error} /></div>;
  const k = lh?.kpis, b = lh?.baseline;
  const ltlTrucks = trucks.filter((t) => t.role !== "otr");
  const hubCity = (meta?.terminals || []).find((t: any) => t.kind === "hub")?.city || "Boston";
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow">
          <h1>LTL network</h1>
          <p>
            <Term t="LTL">Less-than-truckload</Term> freight shares trailers. City trucks collect shipments by day (<Term t="P&D">pickup and delivery</Term>), trailers run between terminals overnight (<Term t="Linehaul">linehaul</Term>),
            and city trucks deliver the next morning. Small lanes are combined through the {hubCity} hub when that saves a trailer.
          </p>
        </div>
        <div>
          <div className="eyebrow" style={{ marginBottom: 4 }}>LTL goal</div>
          <div className="seg">{GOALS.map(([v, l]) => <button key={v} className={goal === v ? "on" : ""} onClick={() => setSetting({ ltl_goal: v })}>{l}</button>)}</div>
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "minmax(0,1.15fr) minmax(0,1fr)", alignItems: "start" }}>
        <div className="panel">
          <div className="ph"><h3>Terminals</h3><span className="chip">{data.in_linehaul} shipments in linehaul</span></div>
          <div className="scroll"><table>
            <thead><tr><th>Terminal</th><th className="num">To pick up</th><th className="num">On routes</th><th className="num">On dock</th><th className="num">To deliver</th><th className="num">City trucks</th><th className="num">Linehaul</th></tr></thead>
            <tbody>
              {data.terminals.map((t: any) => (
                <tr key={t.code}>
                  <td className="nowrap"><b>{t.code}</b> {t.name.replace(" Terminal", "").replace(" Hub", "")} {t.kind === "hub" && <span className="chip acc">hub</span>}</td>
                  <td className="num">{t.to_pick_up}</td><td className="num">{t.on_routes}</td>
                  <td className="num">{t.outbound_on_dock}<div className="tiny muted">{num(t.outbound_weight)} lb</div></td>
                  <td className="num">{t.to_deliver}</td><td className="num">{t.city_trucks}</td><td className="num">{t.linehaul_tractors_here}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          <div className="pb row wrap" style={{ borderTop: "1px solid var(--line)" }}>
            <button className="btn sm" disabled={!!busy} onClick={() => run("pnd")}>{busy.startsWith("pnd") ? "Routing…" : "Plan city routes now"}</button>
            <button className="btn sm" disabled={!!busy} onClick={() => run("linehaul")}>{busy === "linehaulfalse" ? "Solving…" : "Preview tonight's linehaul"}</button>
            <button className="btn primary sm" disabled={!!busy} onClick={() => run("linehaul", true)}>{busy === "linehaultrue" ? "Dispatching…" : "Dispatch linehaul now"}</button>
            <span className="tiny muted">On autopilot, city routes are planned at 06:00 with a second wave at 11:30, and linehaul at 19:30.</span>
          </div>
        </div>
        <div className="panel">
          <div className="ph"><h3>{meta?.source === "upload" ? "Terminal network" : "Northeast network"}</h3><span className="small muted">Line width is trailers on the lane in the plan shown below.</span></div>
          <LiveMap trucks={ltlTrucks} terminals={(meta?.terminals || []).filter((t: any) => t.ltl)} overlays={overlays} focus="northeast" height={330} legend={false} onSelect={(t) => t?.trip_id && detail.openTrip(t.trip_id)} />
        </div>
      </div>

      <div className="panel" style={{ marginTop: 14 }}>
        <div className="ph"><h3>{lh ? lh.name : "Linehaul plan"}</h3>{preview && <span className="chip warn">preview, not dispatched</span>}{lh && !preview && <Chip label={lh.status} tone={lh.status === "committed" ? "good" : ""} />}
          {preview && <button className="pill sm" onClick={() => setPreview(null)}>Back to the last dispatched plan</button>}</div>
        <div className="pb">
          {!lh ? <div className="empty">No linehaul has been planned yet. It runs at 19:30 network time, once the day&apos;s pickups are on the dock.</div> : (
            <>
              <div className="grid g6" style={{ marginBottom: 14 }}>
                <Tile label="Trailers" value={k.trailers} sub={b?.trailers != null ? <span className={"delta " + (k.trailers <= b.trailers ? "up" : "down")}>{b.trailers - k.trailers} fewer <span className="muted">than all direct ({b.trailers})</span></span> : undefined} />
                <Tile label="Linehaul miles" value={num(k.linehaul_miles)} sub={b?.linehaul_miles != null ? `${num(b.linehaul_miles)} if all direct` : undefined} />
                <Tile label="Cost" value={money(k.total_cost)} sub={b?.total_cost != null ? <span className="delta up">{money(b.total_cost - k.total_cost)} saved</span> : undefined} />
                <Tile label="Average fill" term="Cube" value={num(k.avg_fill_pct, 0)} unit="%" />
                <Tile label="Via the hub" value={`${k.via_hub} / ${k.shipments_moved}`} sub={`shipment groups re-handled in ${hubCity}`} />
                <Tile label="Held or late" value={`${k.held} / ${k.late}`} sub="held for tomorrow / arriving after the cut-off" />
              </div>
              <div className="grid g2">
                <div>
                  <div className="eyebrow" style={{ marginBottom: 6 }}>Trailers by lane</div>
                  <table>
                    <thead><tr><th>Lane</th><th className="num">Trailers</th><th className="num">Miles</th><th className="num">Shipments</th><th className="num">Weight</th><th style={{ width: 130 }}>Fill</th></tr></thead>
                    <tbody>{lh.solution.lanes.map((l: any) => (
                      <tr key={l.origin + l.dest}><td className="mono">{l.origin} to {l.dest}</td><td className="num">{l.trailers}</td><td className="num">{num(l.miles)}</td><td className="num">{l.shipments}</td><td className="num">{num(l.weight)}</td>
                        <td><div className="row"><Meter pct={l.fill_pct} tone={l.fill_pct < 35 ? "warn" : ""} /><span className="tiny mono">{num(l.fill_pct)}%</span></div></td></tr>
                    ))}</tbody>
                  </table>
                </div>
                <div>
                  <div className="eyebrow" style={{ marginBottom: 6 }}>How each group of shipments travels</div>
                  <div className="scroll" style={{ maxHeight: 320 }}>
                    <table>
                      <thead><tr><th>From</th><th>To</th><th>Path</th><th className="num">Shipments</th><th className="num">Weight</th><th className="num">Hours</th></tr></thead>
                      <tbody>{lh.solution.assignments.map((a: any) => (
                        <tr key={a.group}><td className="mono">{a.origin}</td><td className="mono">{a.dest}</td>
                          <td>{a.path === "direct" ? <span className="chip">direct</span> : a.path === "hold" ? <span className="chip warn">held</span> : <span className="chip acc">via hub</span>}{a.late && a.path !== "hold" && <span className="chip bad" style={{ marginLeft: 4 }}>late</span>}</td>
                          <td className="num">{a.shipments}</td><td className="num">{num(a.weight)}</td><td className="num">{a.hours ? num(a.hours, 1) : ""}</td></tr>
                      ))}</tbody>
                    </table>
                  </div>
                </div>
              </div>
              <div className="small muted" style={{ marginTop: 10 }}>Solved by {lh.solver?.name} in {num(lh.solver?.solve_seconds, 3)} s: {lh.solver?.columns} variables, {lh.solver?.rows} constraints. The link constraint that ties shipments to trailers is the same one that ties flow to an open facility in the course&apos;s facility-location model.</div>
            </>
          )}
        </div>
      </div>

      <div className="grid g2" style={{ marginTop: 14, alignItems: "start" }}>
        <div className="panel">
          <div className="ph"><h3>City route plans</h3></div>
          <div className="scroll" style={{ maxHeight: 360 }}>
            {data.pnd_plans.length === 0 ? <div className="empty">No city routes planned yet.</div> : (
              <table>
                <thead><tr><th>Plan</th><th className="num">Routes</th><th className="num">Stops</th><th className="num">Miles</th><th className="num">Hours</th><th className="num">Cost</th><th className="num">Left for later</th></tr></thead>
                <tbody>{data.pnd_plans.map((p: any) => (
                  <tr key={p.id}><td>{p.name}</td><td className="num">{p.kpis.routes}</td><td className="num">{p.kpis.stops}</td><td className="num">{num(p.kpis.miles)}</td><td className="num">{num(p.kpis.hours, 1)}</td><td className="num">{money(p.kpis.cost)}</td><td className="num">{p.kpis.dropped || ""}</td></tr>
                ))}</tbody>
              </table>
            )}
          </div>
          <div className="pb small muted" style={{ borderTop: "1px solid var(--line)" }}>Built by OR-Tools as a vehicle routing problem with time windows, weight and pallet limits, deliveries loaded at the terminal and pickups collected on the way.</div>
        </div>
        <div className="panel">
          <div className="ph"><h3>LTL trips in motion</h3><span className="chip">{data.trips.length}</span></div>
          <div className="scroll" style={{ maxHeight: 400 }}>
            {data.trips.length === 0 ? <div className="empty">No city or linehaul trips are open.</div> : (
              <table>
                <thead><tr><th>Trip</th><th>Kind</th><th>Truck</th><th>Status</th><th className="num">Stops</th><th>Ends</th></tr></thead>
                <tbody>{data.trips.map((t: any) => (
                  <tr key={t.id} className="click" onClick={() => detail.openTrip(t.id)}>
                    <td className="mono">{t.number}</td><td>{t.kind === "pnd" ? "City route" : "Linehaul"}</td><td>{t.tractor}<div className="tiny muted">{t.driver}</div></td><td><Chip s={t.status} /></td>
                    <td className="num">{t.stops.filter((s: any) => s.status === "done").length}/{t.stops.length}</td><td className="mono nowrap">{fmtT(t.stops[t.stops.length - 1]?.eta || t.planned_end)}</td>
                  </tr>
                ))}</tbody>
              </table>
            )}
          </div>
        </div>
      </div>
      {detail.node}
    </div>
  );
}
