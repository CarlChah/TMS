"use client";
import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";
import { Frontier } from "@/components/charts";
import { ModelCard } from "@/components/Tex";
import { Loading, Tabs, Term, Tile } from "@/components/ui";
import { api, fmtT, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import type { Overlay } from "@/components/LiveMap";

const LiveMap = dynamic(() => import("@/components/LiveMap"), { ssr: false });

const LIMITS: [string, string, string, number, string][] = [
  ["max_co2_kg", "Carbon cap", "kg CO2 at most", 45000, "carbon_cap"],
  ["min_on_time_pct", "On-time target", "% of stops on time, at least", 98, "service_level"],
  ["max_empty_pct", "Empty-mile cap", "% of miles empty, at most", 8, ""],
  ["min_served_pct", "Loads hauled", "% of loads, at least", 95, "service_level"],
  ["min_profit", "Profit floor", "$ at least", 30000, ""],
];
const WEIGHTS: [string, string, string, number, number, number][] = [
  ["carbon_price", "Carbon price", "$ per tonne CO2", 0, 800, 10],
  ["late_cost", "Late cost", "$ per late hour", 0, 600, 5],
  ["empty_cost", "Extra cost of an empty mile", "$ per mile", 0, 4, 0.05],
  ["home_cost", "Cost of ending far from home", "$ per mile from home", 0, 4, 0.05],
];
const AGAINST: Record<string, { label: string; key: string; unit: string; weight: string }> = {
  emissions: { label: "Emissions", key: "co2_kg", unit: "kg CO2", weight: "carbon price, $/tonne" },
  service: { label: "Late hours", key: "late_hours", unit: "late hours", weight: "late cost, $/hour" },
  empty_miles: { label: "Empty miles", key: "empty_mi", unit: "empty mi", weight: "empty-mile cost, $/mi" },
  home_time: { label: "Miles from home", key: "home_mi", unit: "mi from home at the end", weight: "home cost, $/mi" },
};

function Delta({ v, base, better, fmt }: { v: number; base?: number; better: "up" | "down"; fmt: (n: number) => string }) {
  if (base == null) return null;
  const d = v - base;
  if (Math.abs(d) < 1e-9) return <span className="muted">same as out-and-back</span>;
  const good = better === "up" ? d > 0 : d < 0;
  return <span className={"delta " + (good ? "up" : "down")}>{d > 0 ? "▲" : "▼"} {fmt(Math.abs(d))} <span className="muted">vs out-and-back</span></span>;
}

function KpiRow({ k, b }: { k: any; b?: any }) {
  return (
    <div className="grid g6">
      <Tile label="Profit" value={money(k.profit)} sub={<Delta v={k.profit} base={b?.profit} better="up" fmt={(n) => money(n)} />} />
      <Tile label="Loads hauled" value={`${k.contract_served ?? k.loads_served} / ${k.contract_total ?? k.loads_total}`} sub={k.spot_offered ? <>plus <b>{k.spot_taken}</b> of {k.spot_offered} <Term t="Spot market">spot offers</Term></> : <Delta v={k.loads_served} base={b?.loads_served} better="up" fmt={(n) => num(n)} />} />
      <Tile label="Empty miles" term="Deadhead" value={num(k.empty_pct, 1)} unit="%" sub={<Delta v={k.empty_mi} base={b?.empty_mi} better="down" fmt={(n) => num(n) + " mi"} />} />
      <Tile label="Emissions" value={num(k.co2_t, 1)} unit="t CO2" sub={<Delta v={k.co2_t} base={b?.co2_t} better="down" fmt={(n) => num(n, 1) + " t"} />} />
      <Tile label="On time" value={num(k.on_time_pct, 1)} unit="%" sub={k.late_hours > 0 ? `${num(k.late_hours, 1)} late hours` : "No late stops"} />
      <Tile label="Revenue per mile" value={money(k.revenue_per_mile, 2)} sub={<Delta v={k.revenue_per_mile} base={b?.revenue_per_mile} better="up" fmt={(n) => money(n, 2)} />} />
    </div>
  );
}

export default function Planning() {
  const { meta, sim, toast, setSetting, refresh } = useLive();
  const [tab, setTab] = useState("plan");
  const [obj, setObj] = useState<any>({ mode: "single", primary: "profit", carbon_price: 100, late_cost: 75, empty_cost: 0, home_cost: 0, limits: {}, risk: "expected", cvar_alpha: 0.8, allow_decline: null });
  const [chain, setChain] = useState(4);
  const [horizon, setHorizon] = useState(60);
  const [speed, setSpeed] = useState("standard");
  const [plan, setPlan] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const [against, setAgainst] = useState("emissions");
  const [front, setFront] = useState<any>(null);
  const [cmp, setCmp] = useState<number[]>([]);
  const plans = useApi<any[]>("/api/plans?kind=ftl&limit=40", 8000);
  const problem = useApi<any>(`/api/planning/problem?horizon_hours=${horizon}`, 15000);
  const models = useApi<any>("/api/planning/models");
  const set = (k: string, v: any) => setObj((o: any) => ({ ...o, [k]: v }));
  const setLimit = (k: string, v: number | null) => setObj((o: any) => { const l = { ...o.limits }; if (v == null) delete l[k]; else l[k] = v; return { ...o, limits: l }; });

  useEffect(() => {
    if (sim?.settings?.objective && !plan) setObj((o: any) => ({ ...o, ...sim.settings.objective, carbon_price: sim.settings.objective.carbon_price || o.carbon_price }));
  }, [sim?.settings?.objective?.primary]); // eslint-disable-line

  const body = () => ({ objective: { ...obj, limits: obj.mode === "constrained" ? obj.limits : {} }, overrides: { max_chain: chain, horizon_hours: horizon, speed_policy: speed } });
  const solve = async () => {
    setBusy("solve");
    try {
      const p = await api("/api/planning/ftl/run", { body: body() });
      setPlan(p);
      setSel(null);
      plans.reload();
      if (p.solve_status !== "optimal" && p.solve_status !== "feasible") toast(p.message || "No plan found.", true);
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  const open = async (id: number) => {
    try { setPlan(await api(`/api/plans/${id}`)); setSel(null); setTab("plan"); } catch (e: any) { toast(e.message, true); }
  };
  const commit = async () => {
    if (!plan) return;
    setBusy("commit");
    try {
      const r = await api(`/api/plans/${plan.id}/commit`, { body: {} });
      toast(`Plan committed: ${r.trips ?? ""} trips on the dispatch board.`);
      setPlan({ ...plan, status: "committed" });
      plans.reload();
      refresh();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  const runFrontier = async () => {
    setBusy("frontier");
    try { setFront(await api("/api/planning/ftl/frontier", { body: { against, overrides: { max_chain: chain, horizon_hours: horizon } } })); } catch (e: any) { toast(e.message, true); }
    setBusy("");
  };

  const fk = front ? AGAINST[front.against].key : "";
  const eff = useMemo(() => {
    if (!front) return [];
    const pts = front.points.filter((p: any) => !p.duplicate);
    return pts.filter((p: any) => !pts.some((q: any) => q !== p && q.profit >= p.profit && q[fk] <= p[fk] && (q.profit > p.profit || q[fk] < p[fk]))).sort((a: any, b: any) => b[fk] - a[fk]);
  }, [front, fk]);
  const flat = eff.length < 2 || Math.abs(eff[0][fk] - eff[eff.length - 1][fk]) < 0.01 * Math.max(1, Math.abs(eff[0][fk])) && Math.abs(eff[0].profit - eff[eff.length - 1].profit) < 0.01 * Math.max(1, Math.abs(eff[0].profit));
  const sol = plan?.solution;
  const tm = sol?.truck_meta || {}, lm = sol?.load_meta || {};
  const overlays = useMemo<Overlay[]>(() => {
    if (!sol?.routes) return [];
    const out: Overlay[] = [];
    for (const r of sol.routes) {
      const on = sel == null || sel === r.truck_id;
      const t = tm[r.truck_id];
      if (!t) continue;
      let pos = [t.lon, t.lat];
      for (const id of r.load_ids) {
        const l = lm[id];
        if (!l) continue;
        out.push({ points: [pos, l.o], color: on ? "#e76624" : "rgba(231,102,36,.15)", dashed: true, width: sel === r.truck_id ? 2.5 : 1.5 });
        out.push({ points: [l.o, l.d], color: on ? "#4b92f1" : "rgba(75,146,241,.15)", width: sel === r.truck_id ? 3.5 : 2 });
        pos = l.d;
      }
    }
    return out;
  }, [sol, sel]); // eslint-disable-line
  const markers = useMemo(() => {
    if (!sol?.routes || !sel) return [];
    const r = sol.routes.find((x: any) => x.truck_id === sel);
    if (!r) return [];
    const t = tm[sel];
    return [{ lon: t.lon, lat: t.lat, label: t.unit, tone: "acc" }, ...r.load_ids.flatMap((id: string, i: number) => [{ lon: lm[id].o[0], lat: lm[id].o[1], label: `P${i + 1}` }, { lon: lm[id].d[0], lat: lm[id].d[1], label: `D${i + 1}` }])];
  }, [sol, sel]); // eslint-disable-line
  const at = (m: number) => (sol?.t0 ? fmtT(new Date(Date.parse(sol.t0 + "Z") + m * 60000).toISOString().slice(0, 19)) : "");
  const goals = meta?.goals || [];
  const compared = (plans.data || []).filter((p) => cmp.includes(p.id));

  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow">
          <h1>Planning</h1>
          <p>Choose what &quot;best&quot; means, solve, and compare. The optimizer chains loads so that a truck that delivers in Chicago picks up its next load near Chicago: that chained return load is a <Term t="Backhaul">backhaul</Term>.</p>
        </div>
        <Tabs tabs={[["plan", "Plan"], ["compare", "Compare scenarios"], ["frontier", "Trade-offs"], ["math", "The model, in math"]]} value={tab} onChange={setTab} />
      </div>

      {tab === "plan" && (
        <div className="grid" style={{ gridTemplateColumns: "340px minmax(0,1fr)", alignItems: "start" }}>
          <div className="panel">
            <div className="ph"><h3>What to optimize</h3></div>
            <div className="pb">
              <div className="seg" style={{ marginBottom: 12 }}>
                {[["single", "One goal"], ["weighted", "Blend"], ["constrained", "Goal + limits"]].map(([v, l]) => <button key={v} className={obj.mode === v ? "on" : ""} onClick={() => set("mode", v)}>{l}</button>)}
              </div>
              {obj.mode !== "weighted" && goals.map((g: any) => (
                <label key={g.id} className={"ocard" + (obj.primary === g.id ? " sel" : "")} style={{ display: "block", cursor: "pointer" }}>
                  <input type="radio" name="goal" checked={obj.primary === g.id} onChange={() => set("primary", g.id)} style={{ marginRight: 8 }} />
                  <b>{g.label}</b> <span className="tiny muted">{g.sense === "max" ? "maximise" : "minimise"} {g.unit}</span>
                  <div className="tiny muted" style={{ marginTop: 3 }}>{g.plain}</div>
                </label>
              ))}
              {obj.mode === "weighted" && (
                <>
                  <p className="small muted" style={{ marginTop: 0 }}>Everything is turned into dollars and added up. A carbon price of $100 means one tonne of CO2 counts like $100 of cost.</p>
                  {WEIGHTS.map(([k, label, unit, lo, hi, step]) => (
                    <label className="field" key={k}><span>{label} <b className="mono" style={{ float: "right" }}>{obj[k]}</b></span>
                      <input type="range" min={lo} max={hi} step={step} value={obj[k]} onChange={(e) => set(k, +e.target.value)} /><em className="hint">{unit}</em></label>
                  ))}
                </>
              )}
              {obj.mode === "constrained" && (
                <>
                  <div className="eyebrow" style={{ margin: "12px 0 6px" }}>Limits the plan must respect</div>
                  {LIMITS.map(([k, label, unit, dflt]) => (
                    <div key={k} className="row" style={{ marginBottom: 6 }}>
                      <label className="row small grow" style={{ gap: 6 }}><input type="checkbox" checked={obj.limits[k] != null} onChange={(e) => setLimit(k, e.target.checked ? dflt : null)} />{label}</label>
                      {obj.limits[k] != null && <input type="number" value={obj.limits[k]} onChange={(e) => setLimit(k, +e.target.value)} style={{ width: 96 }} aria-label={unit} />}
                    </div>
                  ))}
                  <div className="tiny muted">A limit that binds gets a price below: what one more unit of it would be worth.</div>
                </>
              )}
              <div className="eyebrow" style={{ margin: "14px 0 6px" }}>Uncertain travel times</div>
              <div className="seg">
                {[["expected", "Expected"], ["cvar", "Bad days"], ["worst", "Worst case"]].map(([v, l]) => <button key={v} className={obj.risk === v ? "on" : ""} onClick={() => set("risk", v)}>{l}</button>)}
              </div>
              <div className="tiny muted" style={{ marginTop: 4 }}>
                {obj.risk === "expected" ? "Plan for the average of the traffic scenarios." : obj.risk === "worst" ? "Plan for the slowest scenario (robust min-max)." : `Plan for the average of the worst ${Math.round((1 - obj.cvar_alpha) * 100)}% of scenarios (CVaR).`}
              </div>
              <div className="eyebrow" style={{ margin: "14px 0 6px" }}><Term t="Speed policy">Cruising speed</Term></div>
              <div className="seg">
                {[["eco", "Eco"], ["standard", "Standard"], ["fast", "Fast"]].map(([v, l]) => <button key={v} className={speed === v ? "on" : ""} onClick={() => setSpeed(v)}>{l}</button>)}
              </div>
              <div className="tiny muted" style={{ marginTop: 4 }}>
                {speed === "eco" ? "3 mph slower: about 7% less fuel and CO2, longer trips." : speed === "fast" ? "3 mph faster: about 7% more fuel and CO2, more loads fit in the driver's hours." : "The fleet's normal cruising speed."}
              </div>
              <div className="eyebrow" style={{ margin: "14px 0 6px" }}>Model</div>
              <label className="field"><span>Loads chained per truck <b className="mono" style={{ float: "right" }}>{chain}</b></span>
                <input type="range" min={1} max={5} value={chain} onChange={(e) => setChain(+e.target.value)} />
                <em className="hint">{chain === 1 ? "1 is the transportation problem: one load per truck, no backhauls." : "Above 1 is the transshipment model in path form: trucks flow from load to load."}</em></label>
              <label className="field"><span>Look ahead <b className="mono" style={{ float: "right" }}>{horizon} h</b></span>
                <input type="range" min={24} max={120} step={12} value={horizon} onChange={(e) => setHorizon(+e.target.value)} /></label>
              <label className="row small" style={{ gap: 6, marginBottom: 12 }}>
                <input type="checkbox" checked={obj.allow_decline !== false} onChange={(e) => set("allow_decline", e.target.checked ? null : false)} />
                Allow the plan to turn down loads that lose money
              </label>
              <div className="small muted" style={{ marginBottom: 10 }}>{problem.data ? `${problem.data.trucks.length} trucks, ${problem.data.loads.filter((l: any) => !l.spot).length} contract loads and ${problem.data.loads.filter((l: any) => l.spot).length} spot offers in this window.` : ""}</div>
              <div className="row wrap">
                <button className="btn primary" onClick={solve} disabled={!!busy}>{busy === "solve" ? "Solving…" : "Solve"}</button>
                <button className="btn" disabled={!!busy} title="The live engine re-plans with this goal every few hours" onClick={() => setSetting({ objective: body().objective, ftl_max_chain: chain, ftl_horizon_hours: horizon, speed_policy: speed }).then(() => toast("The live engine now plans with this goal."))}>Use as standing goal</button>
              </div>
            </div>
          </div>

          <div style={{ display: "grid", gap: 14 }}>
            {!plan ? (
              <div className="panel"><div className="empty" style={{ padding: 60 }}>Pick a goal and press Solve. Nothing changes on the road until you commit a plan.</div></div>
            ) : (
              <>
                <div className="panel">
                  <div className="ph">
                    <h3>{plan.name}</h3>
                    <span className={"chip " + (plan.status === "committed" ? "good" : "")}>{plan.status}</span>
                    <span className={"chip " + (plan.solve_status === "optimal" ? "acc" : "warn")}>{plan.solve_status}</span>
                    <span className="grow" />
                    <button className="btn primary sm" onClick={commit} disabled={!!busy || plan.status === "committed" || !sol?.routes?.length}>{busy === "commit" ? "Committing…" : plan.status === "committed" ? "Committed" : "Commit to dispatch"}</button>
                  </div>
                  <div className="pb">
                    {plan.message && <div className="note bad" style={{ marginBottom: 12 }}>{plan.message}</div>}
                    <KpiRow k={plan.kpis} b={plan.baseline?.profit != null ? plan.baseline : undefined} />
                    <div className="small muted" style={{ marginTop: 10 }}>
                      Compared with the usual manual rule: the nearest free truck takes each load and drives home empty (out-and-back).
                      Solved by {plan.solver?.name} in {num((plan.solver?.generate_seconds || 0) + (plan.solver?.solve_seconds || 0), 2)} s over {num(plan.solver?.paths)} candidate routes
                      {plan.solver?.gap != null && <>, gap {num(plan.solver.gap * 100, 2)}%</>}.
                    </div>
                  </div>
                </div>
                <div className="panel">
                  <div className="ph"><h3>Routes on the map</h3><span className="small muted">Solid blue is loaded, dashed orange is empty. Click a route below to isolate it.</span></div>
                  <LiveMap overlays={overlays} markers={markers} terminals={meta?.terminals || []} height={420} legend={false} />
                </div>
                <div className="panel">
                  <div className="ph"><h3>Routes</h3><span className="chip">{sol.routes.length} trucks</span>{sel && <button className="pill sm" onClick={() => setSel(null)}>Show all</button>}</div>
                  <div className="scroll" style={{ maxHeight: 460 }}>
                    <table>
                      <thead><tr><th>Truck</th><th>Chain</th><th className="num">Loaded</th><th className="num"><Term t="Deadhead">Empty</Term></th><th className="num">Profit</th><th className="num">CO2 kg</th><th className="num"><Term t="Shadow price">Truck value</Term></th></tr></thead>
                      <tbody>
                        {sol.routes.map((r: any) => (
                          <tr key={r.truck_id} className="click" onClick={() => setSel(sel === r.truck_id ? null : r.truck_id)} style={sel === r.truck_id ? { background: "rgba(75,146,241,.08)" } : undefined}>
                            <td className="nowrap"><b>{tm[r.truck_id]?.unit}</b><div className="tiny muted">{tm[r.truck_id]?.driver}</div></td>
                            <td>
                              {r.legs.map((g: any, i: number) => (
                                <div key={g.load_id} className="small">
                                  <span className="mono">{lm[g.load_id]?.number}</span> {lm[g.load_id]?.origin} to {lm[g.load_id]?.dest}
                                  {i > 0 && <span className="chip acc" style={{ marginLeft: 6, height: 17 }}>backhaul</span>}{lm[g.load_id]?.spot && <span className="chip warn" style={{ marginLeft: 6, height: 17 }}>spot</span>}
                                  {sel === r.truck_id && <div className="tiny muted">{num(g.deadhead_mi)} mi empty to the pickup, load {at(g.start_pu)}, deliver {at(g.start_dl)}{g.rests ? `, ${g.rests} rest${g.rests > 1 ? "s" : ""}` : ""}{g.late_dl > 0 ? `, ${num(g.late_dl / 60, 1)} h late` : ""}</div>}
                                </div>
                              ))}
                            </td>
                            <td className="num">{num(r.attrs.loaded_mi)}</td><td className="num">{num(r.attrs.empty_mi)}</td><td className="num">{money(r.attrs.profit)}</td><td className="num">{num(r.attrs.co2_kg)}</td>
                            <td className="num">{sol.duals?.truck_value?.[r.truck_id] != null ? money(sol.duals.truck_value[r.truck_id]) : ""}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
                <div className="grid g2">
                  <div className="panel">
                    <div className="ph"><h3>Loads left out</h3><span className="chip">{sol.unserved?.length || 0}</span></div>
                    <div className="pb scroll" style={{ maxHeight: 260 }}>
                      {!sol.unserved?.length ? <div className="empty">Every load in the window is hauled.</div> : sol.unserved.map((u: any) => (
                        <div key={u.load_id} className="small" style={{ marginBottom: 9 }}>
                          <b className="mono">{lm[u.load_id]?.number}</b> {lm[u.load_id]?.spot && <span className="chip warn" style={{ height: 17 }}>spot</span>} {lm[u.load_id]?.origin} to {lm[u.load_id]?.dest} <span className="muted">· {money(lm[u.load_id]?.revenue)}</span>
                          <div className="tiny muted">{u.note}{u.best_standalone_profit != null && ` Best single-truck result: ${money(u.best_standalone_profit)}.`}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div className="panel">
                    <div className="ph"><h3><Term t="Shadow price">What the limits are worth</Term></h3></div>
                    <div className="pb small">
                      {Object.keys(sol.duals?.limit_price || {}).length === 0 && <p className="muted" style={{ marginTop: 0 }}>No limits set. In &quot;Goal + limits&quot; mode each limit gets a price here, read from the dual of its constraint.</p>}
                      {Object.entries(sol.duals?.limit_price || {}).map(([k, v]: any) => {
                        const L = LIMITS.find((l) => l[0] === k);
                        return <div key={k} className="row between" style={{ marginBottom: 6 }}><span>{L?.[1] || k}</span><b className="mono">{v === 0 ? "not binding" : num(v, 3) + " per unit"}</b></div>;
                      })}
                      <p className="muted">Truck value is the dual of each truck&apos;s &quot;one route&quot; constraint: roughly what one more truck in that spot would add. The most valuable now: {Object.entries(sol.duals?.truck_value || {}).sort((a: any, b: any) => b[1] - a[1]).slice(0, 3).map(([k, v]: any) => `${tm[k]?.unit} (${money(v)})`).join(", ") || "none"}.</p>
                    </div>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {tab === "compare" && (
        <div style={{ display: "grid", gap: 14 }}>
          <div className="panel">
            <div className="ph"><h3>Saved scenarios</h3><span className="small muted">Every solve is kept. Tick up to four to compare side by side.</span></div>
            <div className="scroll" style={{ maxHeight: 380 }}>
              {!plans.data ? <Loading error={plans.error} /> : plans.data.length === 0 ? <div className="empty">No scenarios yet. Solve one on the Plan tab.</div> : (
                <table>
                  <thead><tr><th></th><th>Scenario</th><th>Goal</th><th>By</th><th className="num">Profit</th><th className="num">Loads</th><th className="num">Empty %</th><th className="num">t CO2</th><th className="num">On time %</th><th></th></tr></thead>
                  <tbody>
                    {plans.data.map((p) => (
                      <tr key={p.id}>
                        <td><input type="checkbox" aria-label={"Compare " + p.name} checked={cmp.includes(p.id)} onChange={(e) => setCmp(e.target.checked ? [...cmp, p.id].slice(-4) : cmp.filter((x) => x !== p.id))} /></td>
                        <td>{p.name} {p.status === "committed" && <span className="chip good">committed</span>}</td>
                        <td className="small">{p.objective.mode === "weighted" ? `Blend, carbon $${p.objective.carbon_price}/t` : goals.find((g: any) => g.id === p.objective.primary)?.label}{p.objective.mode === "constrained" && " + limits"}{p.settings?.max_chain === 1 && " · no chaining"}</td>
                        <td className="small muted">{p.actor}</td>
                        <td className="num">{money(p.kpis.profit)}</td><td className="num">{p.kpis.loads_served}/{p.kpis.loads_total}</td><td className="num">{num(p.kpis.empty_pct, 1)}</td><td className="num">{num(p.kpis.co2_t, 1)}</td><td className="num">{num(p.kpis.on_time_pct, 1)}</td>
                        <td className="nowrap"><button className="pill sm" onClick={() => open(p.id)}>Open</button> {p.status !== "committed" && <button className="pill sm" onClick={() => api(`/api/plans/${p.id}`, { method: "DELETE" }).then(plans.reload).catch((e) => toast(e.message, true))}>Delete</button>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
          {compared.length > 0 && (
            <div className="panel">
              <div className="ph"><h3>Side by side</h3></div>
              <div className="scroll">
                <table>
                  <thead><tr><th>Measure</th>{compared.map((p) => <th key={p.id} className="num">{p.name}</th>)}</tr></thead>
                  <tbody>
                    {([["Profit", "profit", money], ["Revenue", "revenue", money], ["Cost", "cost", money], ["Loads hauled", "loads_served", num], ["Trucks used", "trucks_used", num], ["Loaded miles", "loaded_mi", num], ["Empty miles", "empty_mi", num], ["Empty %", "empty_pct", (v: number) => num(v, 1)], ["Tonnes CO2", "co2_t", (v: number) => num(v, 1)], ["Late hours", "late_hours", (v: number) => num(v, 1)], ["On time %", "on_time_pct", (v: number) => num(v, 1)], ["Drivers ending at home %", "home_pct", (v: number) => num(v, 0)], ["Revenue per mile", "revenue_per_mile", (v: number) => money(v, 2)]] as [string, string, (v: number) => string][]).map(([label, key, f]) => (
                      <tr key={key}><td>{label}</td>{compared.map((p) => <td key={p.id} className="num">{f(p.kpis[key])}</td>)}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "frontier" && (
        <div className="panel">
          <div className="ph">
            <h3>What does it cost to do better on something other than dollars?</h3>
            <span className="grow" />
            <div className="seg">{Object.entries(AGAINST).map(([k, v]) => <button key={k} className={against === k ? "on" : ""} onClick={() => { setAgainst(k); setFront(null); }}>{v.label}</button>)}</div>
            <button className="btn primary sm" onClick={runFrontier} disabled={!!busy}>{busy === "frontier" ? "Solving seven plans…" : "Trace the curve"}</button>
          </div>
          <div className="pb">
            <p className="small muted" style={{ marginTop: 0, maxWidth: 820 }}>
              The weighted-sum method from the carbon-price model: put a price on the other goal, solve, raise the price, solve again. Each point is one efficient plan that hauls the same loads.
              The slope between two points is the price of the trade: dollars given up per unit gained.
            </p>
            {!front ? <div className="empty" style={{ padding: 50 }}>Press &quot;Trace the curve&quot; to solve the current problem seven times.</div> : flat ? (
              <div className="note">
                Every price led to practically the same plan{eff[0] ? `: about ${money(eff[0].profit)} profit and ${num(eff[0][fk], 0)} ${AGAINST[front.against].unit}` : ""}. With these loads and trucks there is almost nothing to trade between dollars and {AGAINST[front.against].label.toLowerCase()}, because every point must haul the same freight.
                Try a longer look-ahead, a busier time of the week, or the &quot;Goal + limits&quot; mode with loads allowed to be turned down.
              </div>
            ) : (
              <div className="grid g2" style={{ alignItems: "start" }}>
                <Frontier points={eff} xKey={fk} yKey="profit" xLabel={AGAINST[front.against].unit} yLabel="Profit, $" yFmt={(v) => money(v)}
                  tipFor={(p) => <><b>{money(p.profit)}</b> profit<br />{num(p[fk], 1)} {AGAINST[front.against].unit}<br /><span className="muted">{AGAINST[front.against].weight}: {p.weight}</span></>} />
                <table>
                  <thead><tr><th>{AGAINST[front.against].weight}</th><th className="num">Profit</th><th className="num">{AGAINST[front.against].unit}</th><th className="num">Empty mi</th><th className="num">On time %</th><th className="num">Price of the step</th></tr></thead>
                  <tbody>
                    {eff.map((p: any, i: number) => {
                      const prev = eff[i - 1];
                      const dx = prev ? prev[fk] - p[fk] : 0;
                      return <tr key={i}><td className="mono">{p.weight}</td><td className="num">{money(p.profit)}</td><td className="num">{num(p[fk], 1)}</td><td className="num">{num(p.empty_mi)}</td><td className="num">{num(p.on_time_pct, 1)}</td>
                        <td className="num">{prev && dx > 0 ? `${money((prev.profit - p.profit) / dx, 2)} per unit` : ""}</td></tr>;
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {tab === "math" && (
        <div style={{ display: "grid", gap: 14 }}>
          <div className="note">
            These are the models the solver runs, written in the notation of the network-design course material at <a href={models.data?.course_url} target="_blank" rel="noreferrer">gehirn.cc/network</a>.
            Each one starts from a model in that catalog and says exactly what was added to make it work for trucks, drivers and clocks.
          </div>
          {!models.data ? <Loading error={models.error} /> : models.data.models.map((m: any) => <ModelCard key={m.id} m={m} courseUrl={models.data.course_url} />)}
        </div>
      )}
    </div>
  );
}
