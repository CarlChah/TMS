"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { BarList } from "@/components/charts";
import { useDetail } from "@/components/details";
import { DriverPhone } from "@/components/DriverPhone";
import { Loading, Meter, Tabs, Term, Tile } from "@/components/ui";
import { api, fmtT, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

const ROLE: Record<string, string> = { otr: "Long haul", city: "City", linehaul: "Linehaul" };
const DSTAT: Record<string, string> = { driving: "Driving", on_duty: "On duty", off: "Off duty", sleeper: "Resting", restart: "34 h restart" };

const TABS = ["tractors", "drivers", "trailers", "use"];

function Fleet() {
  const { data, error, reload } = useApi<any>("/api/fleet", 5000);
  const { toast, refresh } = useLive();
  // A link such as /fleet?tab=drivers (from search or the control tower) opens on that tab.
  const want = useSearchParams().get("tab") || "";
  const [tab, setTab] = useState(TABS.includes(want) ? want : "tractors");
  useEffect(() => { if (TABS.includes(want)) setTab(want); }, [want]);
  const [role, setRole] = useState("");
  const [phone, setPhone] = useState<number | null>(null);
  const { data: phones } = useApi<Record<string, { active: boolean; hands_on: boolean; unread: number }>>("/api/fleet/phones", 5000);
  const detail = useDetail();
  const act = async (path: string, body: any, ok: string) => {
    try { await api(path, { body }); toast(ok); reload(); refresh(); } catch (e: any) { toast(e.message, true); }
  };
  if (!data) return <div className="page"><Loading error={error} /></div>;
  const s = data.summary;
  const tractors = data.tractors.filter((t: any) => !role || t.role === role);
  const unreadTotal = Object.values(phones || {}).reduce((a, p) => a + (p.unread || 0), 0);
  const drivers = data.drivers.filter((d: any) => !role || d.kind === role);
  return (
    <div className="page">
      <div className="pagehead"><div className="grow"><h1>Fleet</h1><p>Tractors, drivers and trailers the company owns. Driver clocks follow the federal <Term t="HOS">hours-of-service</Term> rules, and the planner never asks a driver to exceed them.</p></div></div>
      <div className="grid g6" style={{ marginBottom: 14 }}>
        <Tile label="Tractors rolling" value={`${s.rolling} / ${s.tractors}`} sub={`${s.available} available, ${s.down} down`} />
        <Tile label="Utilisation" term="Utilisation" value={num(s.utilisation_pct, 1)} unit="%" sub="share of hours spent on a trip" />
        <Tile label="Empty miles" term="Deadhead" value={num(s.empty_pct, 1)} unit="%" />
        <Tile label="Drivers" value={s.drivers} sub={`${s.drivers_resting} resting now`} />
        <Tile label="Service due soon" term="PM" value={s.pm_due_soon} sub="tractors within 3,000 mi of preventive maintenance" />
        <Tile label="Trailers" value={data.trailers.length} sub={`${data.trailers.filter((t: any) => t.kind === "reefer").length} refrigerated`} />
      </div>
      <div className="row wrap" style={{ marginBottom: 12 }}>
        <Tabs tabs={[["tractors", "Tractors"], ["drivers", unreadTotal ? `Drivers (${unreadTotal} new)` : "Drivers"], ["trailers", "Trailers"], ["use", "Utilisation"]]} value={tab} onChange={setTab} />
        <span className="grow" />
        {tab !== "trailers" && tab !== "use" && <div className="seg" style={{ marginBottom: 12 }}>{[["", "All"], ["otr", "Long haul"], ["city", "City"], ["linehaul", "Linehaul"]].map(([v, l]) => <button key={v} className={role === v ? "on" : ""} onClick={() => setRole(v)}>{l}</button>)}</div>}
      </div>
      {tab === "tractors" && (
        <div className="panel scroll" style={{ maxHeight: "calc(100vh - 340px)" }}>
          <table>
            <thead><tr><th>Unit</th><th>Role</th><th>Status</th><th>Driver</th><th>Trailer</th><th>Home</th><th>Now at</th><th className="num">Loaded mi</th><th className="num">Empty %</th><th className="num">Use %</th><th className="num">MPG</th><th className="num">PM due in</th><th></th></tr></thead>
            <tbody>
              {tractors.map((t: any) => (
                <tr key={t.id}>
                  <td><b>{t.unit}</b><div className="tiny muted">{t.year} {t.make}</div></td>
                  <td>{ROLE[t.role]}<div className="tiny muted">{t.kind === "sleeper" ? "sleeper cab" : "day cab"}</div></td>
                  <td>{t.status === "on_trip" ? <button className="pill sm" onClick={() => detail.openTrip(t.trip_id)}>{t.trip}</button> : t.status === "available" ? <span className="chip good">available</span> : <span className="chip bad">{t.status === "down" ? "broken down" : "in the shop"}</span>}
                    {t.down_until && <div className="tiny muted">until {fmtT(t.down_until)}</div>}{t.status === "available" && t.next_trip && <div className="tiny muted">next {t.next_trip}</div>}</td>
                  <td>{t.driver || <span className="muted">none</span>}</td><td className="mono">{t.trailer || ""}{t.trailer_kind === "reefer" && <span className="chip acc" style={{ marginLeft: 4 }}>reefer</span>}</td>
                  <td className="mono">{t.home}</td><td className="mono">{t.at || <span className="muted">on the road</span>}</td>
                  <td className="num">{num(t.loaded_mi)}</td><td className="num">{num(t.empty_pct, 1)}</td><td className="num">{num(t.utilisation_pct, 0)}</td><td className="num">{t.mpg ? num(t.mpg, 1) : ""}</td>
                  <td className="num" style={t.pm_due_in < 3000 ? { color: "var(--warn2)" } : undefined}>{num(t.pm_due_in)} mi</td>
                  <td className="nowrap">
                    {t.status === "available" && t.at !== t.home && t.role === "otr" && !t.next_trip && <button className="pill sm" onClick={() => act(`/api/fleet/tractors/${t.id}/send-home`, {}, `${t.unit} is heading home empty.`)}>Send home</button>}{" "}
                    {t.status === "available" && <button className="pill sm" onClick={() => act(`/api/fleet/tractors/${t.id}/status`, { status: "maintenance", hours: 8 }, `${t.unit} is in the shop for 8 hours.`)}>To shop</button>}
                    {t.status === "maintenance" && <button className="pill sm" onClick={() => act(`/api/fleet/tractors/${t.id}/status`, { status: "available" }, `${t.unit} is back in service.`)}>Back in service</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {tab === "drivers" && (
        <div className="panel scroll" style={{ maxHeight: "calc(100vh - 340px)" }}>
          <table>
            <thead><tr><th>Driver</th><th>Phone</th><th>Type</th><th>Status</th><th>Home</th><th style={{ width: 150 }}><Term t="HOS">Driving left today</Term></th><th style={{ width: 150 }}>14 h window left</th><th style={{ width: 150 }}>70 h cycle left</th><th className="num">Days out</th><th className="num">Miles</th><th>Pay</th><th className="num">Earned</th></tr></thead>
            <tbody>
              {drivers.map((d: any) => (
                <tr key={d.id}>
                  <td><b>{d.name}</b>{d.spare && <span className="chip" style={{ marginLeft: 6 }}>spare</span>}<div className="tiny muted">{d.code} · {d.license}{d.endorsements ? " · " + d.endorsements : ""}</div></td>
                  <td className="nowrap"><button className="pill sm" onClick={() => setPhone(d.id)} title="Phone access, messages and pictures">
                    {phones?.[d.id]?.active ? "Phone ●" : "Phone"}{phones?.[d.id]?.unread ? <span className="chip warn" style={{ height: 18, padding: "0 6px" }}>{phones[d.id].unread}</span> : null}
                  </button></td>
                  <td>{ROLE[d.kind]}</td><td>{DSTAT[d.status] || d.status}</td><td className="mono">{d.home}</td>
                  <td><div className="row"><Meter pct={100 - d.drive_used_pct} tone={d.drive_left_h < 2 ? "bad" : d.drive_left_h < 4 ? "warn" : ""} /><span className="tiny mono nowrap">{d.drive_left_h} h</span></div></td>
                  <td><div className="row"><Meter pct={100 - d.window_used_pct} tone={d.window_left_h < 2 ? "bad" : ""} /><span className="tiny mono nowrap">{d.window_left_h} h</span></div></td>
                  <td><div className="row"><Meter pct={100 - d.cycle_used_pct} tone={d.cycle_left_h < 11 ? "warn" : ""} /><span className="tiny mono nowrap">{d.cycle_left_h} h</span></div></td>
                  <td className="num">{d.kind === "otr" ? num(d.days_out, 1) : ""}</td><td className="num">{num(d.miles)}</td><td className="small">{d.pay}</td><td className="num">{money(d.earnings)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {tab === "trailers" && (
        <div className="panel scroll" style={{ maxHeight: "calc(100vh - 340px)" }}>
          <table>
            <thead><tr><th>Unit</th><th>Type</th><th>Status</th><th>At</th><th className="num">Capacity, lb</th><th className="num">Pallet positions</th><th className="num">Year</th></tr></thead>
            <tbody>{data.trailers.map((t: any) => <tr key={t.id}><td className="mono"><b>{t.unit}</b></td><td>{t.kind === "reefer" ? "Refrigerated" : t.kind === "pup" ? "28 ft pup" : "53 ft dry van"}</td><td>{t.status.replace("_", " ")}</td><td className="mono">{t.at}</td><td className="num">{num(t.cap_weight)}</td><td className="num">{num(t.cap_pallets)}</td><td className="num">{t.year}</td></tr>)}</tbody>
          </table>
        </div>
      )}
      {tab === "use" && (
        <div className="grid g2">
          <div className="panel"><div className="ph"><h3>Utilisation by role</h3><span className="small muted">% of hours on a trip</span></div><div className="pb"><BarList rows={s.by_role.map((r: any) => ({ label: ROLE[r.role], value: r.utilisation_pct, note: `${r.tractors} tractors` }))} fmt={(v) => num(v, 1) + "%"} max={100} /></div></div>
          <div className="panel"><div className="ph"><h3>Empty miles by role</h3><span className="small muted">% of miles with no freight</span></div><div className="pb"><BarList rows={s.by_role.map((r: any) => ({ label: ROLE[r.role], value: r.empty_pct, note: `${num(r.empty_mi)} of ${num(r.empty_mi + r.loaded_mi)} mi` }))} fmt={(v) => num(v, 1) + "%"} color="var(--s2)" max={Math.max(50, ...s.by_role.map((r: any) => r.empty_pct))} /></div></div>
          <div className="panel"><div className="ph"><h3>Hardest-working tractors</h3><span className="small muted">loaded miles so far</span></div><div className="pb"><BarList rows={[...data.tractors].sort((a: any, b: any) => b.loaded_mi - a.loaded_mi).slice(0, 12).map((t: any) => ({ label: t.unit, value: t.loaded_mi }))} fmt={(v) => num(v)} /></div></div>
          <div className="panel"><div className="ph"><h3>Top driver earnings</h3><span className="small muted">settled pay so far</span></div><div className="pb"><BarList rows={[...data.drivers].sort((a: any, b: any) => b.earnings - a.earnings).slice(0, 12).map((d: any) => ({ label: d.name, value: d.earnings }))} fmt={(v) => money(v)} color="var(--s3)" /></div></div>
        </div>
      )}
      {phone != null && <DriverPhone id={phone} onClose={() => setPhone(null)} />}
      {detail.node}
    </div>
  );
}

export default function FleetPage() {
  return <Suspense fallback={<div className="gatewait">Loading</div>}><Fleet /></Suspense>;
}
