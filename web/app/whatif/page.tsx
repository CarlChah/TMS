"use client";
import { useEffect, useMemo, useState } from "react";
import { LineChart, PairBars } from "@/components/charts";
import { Chip, Loading, Meter, Term, Tile } from "@/components/ui";
import { api, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

const COLOR: Record<string, string> = { optimizer: "var(--s1)", out_and_back: "var(--s2)", greedy: "var(--s3)" };
const CAUSE: Record<string, string> = { traffic: "Traffic", weather: "Weather", breakdown: "Breakdown", dock: "Slow dock", planning: "Tight plan", capacity: "No truck free", "partner carrier": "Partner carrier", other: "Other" };
const GOAL: Record<string, string> = { profit: "profit", emissions: "lowest emissions", service: "best service", empty_miles: "fewest empty miles", home_time: "driver home time" };

function fmtCell(v: number, unit: string) {
  if (unit === "$") return money(v);
  if (unit === "%") return num(v, 1) + "%";
  return num(v, Math.abs(v) < 100 && v % 1 ? 1 : 0) + (unit ? " " + unit : "");
}
function fmtDelta(v: number, unit: string) {
  const s = v > 0 ? "+" : v < 0 ? "-" : "";
  const a = Math.abs(v);
  if (unit === "$") return s + "$" + num(a);
  if (unit === "%") return s + num(a, 1) + " pts";
  return s + num(a, a < 100 && a % 1 ? 1 : 0) + (unit ? " " + unit : "");
}
/** A change, coloured only when it is larger than chance. */
function Delta({ d, unit, better }: { d: any; unit: string; better: string }) {
  if (!d) return null;
  const good = better === "up" ? d.mean > 0 : d.mean < 0;
  const range = d.min !== d.max ? `Across the worlds: ${fmtDelta(d.min, unit)} to ${fmtDelta(d.max, unit)}. ` : "";
  return (
    <span className="mono nowrap" title={range + (d.real ? "Larger than chance." : "Within what a different draw of weather and breakdowns would do.")}
      style={{ color: !d.real ? "var(--muted)" : good ? "var(--good)" : "var(--bad2)" }}>
      {d.real ? (d.mean > 0 ? "▲ " : "▼ ") : "≈ "}{fmtDelta(d.mean, unit)}
    </span>
  );
}

function Param({ p, value, onChange }: { p: any; value: any; onChange: (v: any) => void }) {
  if (p.type === "choice") {
    return (
      <label className="field" style={{ marginBottom: 10 }}><span>{p.label}</span>
        <select value={value} onChange={(e) => onChange(e.target.value)}>{p.options.map((o: any) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
      </label>
    );
  }
  return (
    <label className="field" style={{ marginBottom: 10 }}><span>{p.label} <b className="mono" style={{ float: "right" }}>{value} {p.unit}</b></span>
      <input type="range" min={p.min} max={p.max} step={p.step} value={value} onChange={(e) => onChange(+e.target.value)} />
      {p.hint && <em className="hint">{p.hint}</em>}
    </label>
  );
}

export default function WhatIf() {
  const { toast } = useLive();
  const [len, setLen] = useState<number | null>(null);
  const cat = useApi<any>(len ? `/api/lab/catalog?days=${len}` : "/api/lab/catalog");
  const [est, setEst] = useState<any>(null);
  const [type, setType] = useState("storm");
  const [vals, setVals] = useState<Record<string, any>>({});
  const [rules, setRules] = useState<string[]>(["out_and_back"]);
  const [worlds, setWorlds] = useState(1);
  const [sel, setSel] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [vs, setVs] = useState("");
  const [all, setAll] = useState(false);
  const runs = useApi<any[]>("/api/lab/runs", 4000);
  const active = (runs.data || []).some((r) => r.status === "queued" || r.status === "running");
  const run = useApi<any>(sel ? `/api/lab/runs/${sel}` : null, 1500);
  const shock = cat.data?.shocks.find((s: any) => s.type === type);

  useEffect(() => {
    if (shock) setVals(Object.fromEntries(shock.params.map((p: any) => [p.key, p.default])));
    else if (cat.data?.shocks.length) setType(cat.data.shocks[0].type);
  }, [type, !!shock, cat.data?.days]); // eslint-disable-line
  useEffect(() => {
    if (sel == null && runs.data?.length) setSel((runs.data.find((r) => r.status === "running") || runs.data.find((r) => r.status === "done") || runs.data[0]).id);
  }, [runs.data, sel]);

  const r = run.data && run.data.id === sel ? run.data : null;
  const s = r?.summary;
  const others = (r?.policies || []).filter((p: string) => p !== "optimizer");
  const against = others.includes(vs) ? vs : others[0];
  const v = s?.value.find((x: any) => x.against === against);
  const label = (p: string) => cat.data?.policies.find((x: any) => x.id === p)?.label || p;
  const arms = (1 + rules.length) * 2 * worlds;
  const runDays = cat.data?.days || 14;
  const who = cat.data?.carrier;
  const off = cat.data?.off || est?.refused || "";
  useEffect(() => {
    if (!cat.data) return;
    let live = true;
    api("/api/lab/estimate", { body: { days: runDays, rules: rules.length, worlds } }).then((e) => live && setEst(e)).catch(() => live && setEst(null));
    return () => { live = false; };
  }, [runDays, rules.length, worlds, who?.name, who?.tractors, !!cat.data]); // eslint-disable-line

  const start = async () => {
    setBusy(true);
    try {
      const made = await api("/api/lab/runs", { body: { shock: { type, ...vals }, policies: ["optimizer", ...rules], worlds, days: runDays } });
      setSel(made.id);
      runs.reload();
      window.scrollTo({ top: 0, behavior: "smooth" });
      toast("Running. You can leave this screen; the result is kept.");
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  const remove = async (id: string) => {
    try {
      await api(`/api/lab/runs/${id}`, { method: "DELETE" });
      if (sel === id) setSel(null);
      runs.reload();
    } catch (e: any) {
      toast(e.message, true);
    }
  };
  const days = useMemo(() => {
    if (!s) return [];
    const n = s.daily.optimizer.normal, k = s.daily.optimizer.shock;
    return n.slice(0, r?.days || 14).map((d: any, i: number) => ({ label: d.label, values: [d.delivered >= 8 ? d.on_time_pct : null, k[i]?.delivered >= 8 ? k[i].on_time_pct : null] }));
  }, [s, r?.days]);
  const lowest = Math.min(100, ...days.flatMap((d: any) => d.values.filter((x: any) => x != null)));
  const rows = (s?.metrics || []).filter((m: any) => all || ["margin", "on_time_pct", "ftl_on_time_pct", "late", "ftl_own", "ftl_partner", "ftl_declined", "tl_empty_pct", "co2_t"].includes(m.key));

  if (!cat.data) return <div className="page"><Loading error={cat.error} /></div>;
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow">
          <h1>What-if lab</h1>
          <p>Pick something that goes wrong and replay the same days of {who?.source === "upload" ? "your own freight" : "freight"} with and without it. Each run uses the same orders, fleet, weather and luck, so the only difference is the shock, and then who plans the <Term t="FTL">truckloads</Term>: the optimizer or a manual rule.</p>
        </div>
      </div>

      <div className="grid splitl" style={{ ["--side" as any]: "360px" }}>
        <div style={{ display: "grid", gap: 14 }}>
          {who && (
            <div className="panel">
              <div className="ph"><h3>Whose freight</h3><Chip label={who.source === "upload" ? "Your upload" : "Sample carrier"} tone={who.source === "upload" ? "good" : "acc"} /></div>
              <div className="pb small">
                <b>{who.name}</b>
                <div className="muted">{num(who.tractors, 0)} trucks, {num(who.orders, 0)} orders over {who.days} days. Each run starts again from this data as it was first loaded, so nothing on your live screens changes.</div>
              </div>
            </div>
          )}
          <div className="panel">
            <div className="ph"><h3>1. Pick a shock</h3></div>
            <div className="pb">
              {cat.data.shocks.map((sh: any) => (
                <label key={sh.type} className={"ocard" + (type === sh.type ? " sel" : "")} style={{ display: "block", cursor: "pointer" }}>
                  <input type="radio" name="shock" checked={type === sh.type} onChange={() => setType(sh.type)} style={{ marginRight: 8 }} />
                  <b>{sh.label}</b>
                  {type === sh.type && <div className="tiny muted" style={{ marginTop: 3 }}>{sh.plain}</div>}
                </label>
              ))}
            </div>
          </div>
          <div className="panel">
            <div className="ph"><h3>2. Set it up</h3></div>
            <div className="pb">
              {shock?.params.map((p: any) => vals[p.key] !== undefined && <Param key={p.key} p={p} value={vals[p.key]} onChange={(x) => setVals({ ...vals, [p.key]: x })} />)}
              <div className="eyebrow" style={{ margin: "8px 0 6px" }}>Compare the optimizer with</div>
              {cat.data.policies.filter((p: any) => p.id !== "optimizer").map((p: any) => (
                <label key={p.id} className="row small" style={{ gap: 8, alignItems: "flex-start", marginBottom: 8, cursor: "pointer", flexWrap: "nowrap" }}>
                  <input type="checkbox" checked={rules.includes(p.id)} style={{ marginTop: 3 }}
                    onChange={(e) => setRules(e.target.checked ? [...rules, p.id] : rules.length > 1 ? rules.filter((x) => x !== p.id) : rules)} />
                  <span><b>{p.label}</b><span className="hint">{p.plain}</span></span>
                </label>
              ))}
              {(cat.data.day_choices || []).length > 1 && (
                <>
                  <div className="eyebrow" style={{ margin: "10px 0 6px" }}>How many days to replay</div>
                  <div className="seg">
                    {cat.data.day_choices.map((n: number) => <button key={n} className={runDays === n ? "on" : ""} onClick={() => setLen(n)}>{n}</button>)}
                  </div>
                  <div className="tiny muted" style={{ margin: "4px 0 2px" }}>Counted from the first day of the data. A shorter replay is quicker and keeps only the orders picked up in those days.</div>
                </>
              )}
              <div className="eyebrow" style={{ margin: "10px 0 6px" }}>How many worlds</div>
              <div className="seg">
                {[1, 3].map((n) => <button key={n} className={worlds === n ? "on" : ""} onClick={() => setWorlds(n)}>{n === 1 ? "One" : "Three"}</button>)}
              </div>
              <div className="tiny muted" style={{ margin: "4px 0 12px" }}>
                A world is one draw of background weather, traffic and breakdowns. Three worlds take three times as long and show how much of a gap is luck.
              </div>
              <button className="btn primary" onClick={start} disabled={busy || !!off}>{busy ? "Starting…" : "Run the comparison"}</button>
              {off ? (
                <div className="tiny" style={{ marginTop: 8, color: "var(--warn2)" }}>{off}</div>
              ) : (
                <div className="tiny muted" style={{ marginTop: 8 }}>
                  {arms} full {runDays}-day runs{est ? `, about ${est.minutes < 1.5 ? "a minute" : `${num(Math.ceil(est.minutes), 0)} minutes`} on this server at most` : ""}. Runs without the shock are kept and reused, so later shocks finish in about half the time.
                  {active && " Another comparison is running; this one will wait its turn."}
                </div>
              )}
            </div>
          </div>
          <div className="panel">
            <div className="ph"><h3>Results</h3></div>
            <div className="pb tight">
              {!(runs.data || []).length && <div className="empty">No comparisons yet.</div>}
              {(runs.data || []).map((x) => (
                <div key={x.id} className="alert" style={{ cursor: "pointer", background: sel === x.id ? "rgba(75,146,241,.1)" : undefined }} onClick={() => setSel(x.id)}>
                  <div className="row" style={{ flexWrap: "nowrap" }}>
                    <span className="small grow">{x.shock_text}</span>
                    {!x.example && <button className="pill sm" title={x.status === "running" || x.status === "queued" ? "Stop this run" : "Remove this result"} onClick={(e) => { e.stopPropagation(); remove(x.id); }}>
                      {x.status === "running" || x.status === "queued" ? "Stop" : "Remove"}
                    </button>}
                  </div>
                  <div className="row tiny muted" style={{ marginTop: 4 }}>
                    {x.status === "done" ? <Chip label={x.example ? "Saved example" : "Done"} tone={x.example ? "acc" : "good"} /> : x.status === "running" ? <Chip label={`${Math.round(x.progress * 100)}%`} tone="acc" /> : x.status === "queued" ? <Chip label="Waiting" /> : <Chip label={x.status === "cancelled" ? "Stopped" : "Failed"} tone="bad" />}
                    <span>{x.policies.length} planners · {x.worlds} {x.worlds === 1 ? "world" : "worlds"}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div style={{ display: "grid", gap: 14 }}>
          {!r ? (
            <div className="panel"><div className="empty">{sel ? <Loading error={run.error} /> : "Pick a shock on the left and run the comparison. A full run replays the same days of operations several times, so it takes a few minutes."}</div></div>
          ) : (
            <>
              <div className="panel">
                <div className="ph">
                  <h3>{r.shock_text}</h3>
                  {r.example && <Chip label="Saved example" tone="acc" />}
                  {r.stale && r.status === "done" && <span title="The simulator or optimizer has changed since this was computed. Run it again for current numbers."><Chip label="Older version" tone="warn" /></span>}
                </div>
                <div className="pb">
                  <div className="small muted">
                    {r.carrier ? `${r.carrier.name}${r.carrier.source === "upload" ? " (uploaded data)" : `, sample carrier, seed ${r.seed}`}` : `Harborline Freight, sample carrier, seed ${r.seed}`}, {r.days} days plus two to let the last loads deliver. The optimizer plans for {GOAL[r.objective?.primary] || "profit"}{r.objective?.mode && r.objective.mode !== "single" ? ` (${r.objective.mode})` : ""}.
                    {s?.surge_loads ? ` The surge added ${s.surge_loads} truckloads.` : ""}
                  </div>
                  {(r.status === "running" || r.status === "queued") && (
                    <div style={{ marginTop: 12 }}>
                      {r.status === "queued" && <div className="note" style={{ marginBottom: 10 }}>Waiting for {r.waiting_behind === 1 ? "another comparison" : `${r.waiting_behind} other comparisons`} to finish.</div>}
                      {r.arms.map((a: any) => (
                        <div key={a.key} className="row small" style={{ marginBottom: 6, flexWrap: "nowrap" }}>
                          <span style={{ width: 250, flex: "0 1 250px" }}>{label(a.policy)}, {a.shocked ? "with the shock" : "normal"}{r.worlds > 1 ? `, world ${a.world + 1}` : ""}</span>
                          <span className="grow"><Meter pct={(100 * a.day) / a.days} /></span>
                          <span className="mono muted" style={{ width: 92, textAlign: "right" }}>{a.status === "cached" ? "kept" : a.status === "done" ? "done" : a.status === "queued" ? "waiting" : `day ${a.day}/${a.days}`}</span>
                        </div>
                      ))}
                    </div>
                  )}
                  {(r.status === "failed" || r.status === "cancelled") && <div className="note bad" style={{ marginTop: 12 }}>{r.status === "cancelled" ? "This run was stopped." : `This run failed: ${r.error}`}</div>}
                </div>
              </div>

              {s && (
                <>
                  <div className="panel">
                    <div className="ph"><h3>What it shows</h3></div>
                    <div className="pb" style={{ display: "grid", gap: 8 }}>
                      {s.findings.map((f: any, i: number) => <div key={i} className={"note " + (f.tone === "neutral" ? "" : f.tone)}>{f.text}</div>)}
                    </div>
                  </div>

                  {others.length > 1 && (
                    <div className="row small">
                      <span className="muted">Compare the optimizer with</span>
                      <div className="seg">{others.map((p: string) => <button key={p} className={against === p ? "on" : ""} onClick={() => setVs(p)}>{label(p)}</button>)}</div>
                    </div>
                  )}
                  <div className="grid g4">
                    <Tile label="Shock cost, optimizer" value={<span style={{ fontSize: "clamp(19px,5.4vw,30px)" }}><Delta d={s.hit.optimizer.margin} unit="$" better="up" /></span>} sub={`change in margin over the ${r.days === 14 ? "fortnight" : "run"}`} />
                    <Tile label={`Shock cost, ${label(against).toLowerCase()}`} value={<span style={{ fontSize: "clamp(19px,5.4vw,30px)" }}><Delta d={s.hit[against].margin} unit="$" better="up" /></span>} sub={`change in margin over the ${r.days === 14 ? "fortnight" : "run"}`} />
                    <Tile label="Optimizer's edge, normal" value={<span style={{ fontSize: "clamp(19px,5.4vw,30px)" }}><Delta d={v.normal.margin} unit="$" better="up" /></span>} sub={`margin over the ${label(against).toLowerCase()}`} />
                    <Tile label="Optimizer's edge, shock" value={<span style={{ fontSize: "clamp(19px,5.4vw,30px)" }}><Delta d={v.shock.margin} unit="$" better="up" /></span>} sub={<>on time: <Delta d={v.shock.on_time_pct} unit="%" better="up" /></>} />
                  </div>
                  <div className="tiny muted">Green and red mark a change larger than chance, for better or worse. ≈ marks one that a different draw of weather and breakdowns could produce on its own. Hover a figure for the detail.</div>

                  <div className="grid g2">
                    <div className="panel">
                      <div className="ph"><h3>Margin over the {r.days === 14 ? "fortnight" : "run"}</h3></div>
                      <div className="pb">
                        <PairBars name="Margin by planner, normal and with the shock" pair={[r.days === 14 ? "Normal fortnight" : "Without the shock", "With the shock"]} fmt={(x) => "$" + num(x / 1000, 0) + "K"}
                          groups={r.policies.map((p: string) => ({ label: label(p), color: COLOR[p], values: [s.cells[p].normal.margin, s.cells[p].shock.margin] }))} />
                        <div className="tiny muted chartcap">Revenue from delivered freight, less fuel, driver pay, equipment, tolls, partner carriers and fleet overhead.</div>
                      </div>
                    </div>
                    <div className="panel">
                      <div className="ph"><h3>On-time delivery by day, optimizer</h3></div>
                      <div className="pb">
                        <LineChart data={days} series={[r.days === 14 ? "Normal fortnight" : "Without the shock", "With the shock"]} colors={["#8e8d89", "var(--s1)"]} dashed={[true, false]} yMax={100} yMin={Math.max(0, Math.floor((lowest - 5) / 10) * 10)} fmt={(x) => num(x, 0) + "%"} />
                        <div className="tiny muted chartcap">Share of each day&apos;s deliveries that arrived inside the promised window{r.worlds > 1 ? ", in the first world" : ""}. Days with fewer than eight deliveries are left out, and so are the two wrap-up days.</div>
                      </div>
                    </div>
                  </div>

                  <div className="panel">
                    <div className="ph">
                      <h3>The numbers</h3>
                      <button className="pill sm" onClick={() => setAll(!all)}>{all ? "Show the main rows" : "Show every row"}</button>
                    </div>
                    <div className="pb tight scroll">
                      <table>
                        <thead>
                          <tr>
                            <th rowSpan={2}>Measure</th>
                            {r.policies.map((p: string) => <th key={p} colSpan={3} style={{ borderLeft: "1px solid var(--line2)" }}><i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 2, background: COLOR[p], marginRight: 6 }} />{label(p)}</th>)}
                          </tr>
                          <tr>{r.policies.map((p: string) => [<th key={p + "n"} className="num" style={{ borderLeft: "1px solid var(--line2)", top: 33 }}>Normal</th>, <th key={p + "s"} className="num" style={{ top: 33 }}>Shock</th>, <th key={p + "d"} className="num" style={{ top: 33 }}>Change</th>])}</tr>
                        </thead>
                        <tbody>
                          {rows.map((m: any) => (
                            <tr key={m.key}>
                              <td>{m.label}</td>
                              {r.policies.map((p: string) => [
                                <td key={p + "n"} className="num" style={{ borderLeft: "1px solid var(--line2)" }}>{fmtCell(s.cells[p].normal[m.key], m.unit)}</td>,
                                <td key={p + "s"} className="num">{fmtCell(s.cells[p].shock[m.key], m.unit)}</td>,
                                <td key={p + "d"} className="num"><Delta d={s.hit[p][m.key]} unit={m.unit} better={m.better} /></td>,
                              ])}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <div className="grid g2">
                    <div className="panel">
                      <div className="ph"><h3>Why orders were late, with the shock</h3></div>
                      <div className="pb tight scroll">
                        <table>
                          <thead><tr><th>Cause</th>{r.policies.map((p: string) => <th key={p} className="num" style={{ whiteSpace: "normal" }}>{label(p)}</th>)}</tr></thead>
                          <tbody>
                            {Array.from(new Set(r.policies.flatMap((p: string) => Object.keys(s.late_causes[p].shock)))).map((c: any) => (
                              <tr key={c}><td className="nowrap">{CAUSE[c] || c}</td>{r.policies.map((p: string) => <td key={p} className="num">{s.late_causes[p].shock[c] || ""}</td>)}</tr>
                            ))}
                          </tbody>
                        </table>
                        <div className="tiny muted" style={{ padding: "8px 12px" }}>Late orders by their main cause{r.worlds > 1 ? ", in the first world" : ""}. LTL and truckload together.</div>
                      </div>
                    </div>
                    <div className="panel">
                      <div className="ph"><h3>How to read this</h3></div>
                      <div className="pb small ink2">
                        <p>Every run starts from the same Monday with the same orders, trucks and drivers. Background weather, rush hours, crashes and breakdowns are drawn from the seed before any truck moves, so each planner faces the same ones.</p>
                        <p>Only truckload planning differs between the columns. LTL routes, automatic fixes for late or broken-down trucks, and handing overflow to <Term t="Brokering a load">partner carriers</Term> work the same way in all of them.</p>
                        <p style={{ marginBottom: 0 }}>Limits worth knowing: partner carriers are not slowed by the storm or closure, customers do not cancel, and prices already quoted do not change when diesel does. Saved examples are the sample carrier&apos;s; your own comparisons replay whichever carrier is loaded, the sample or your upload.</p>
                      </div>
                    </div>
                  </div>
                </>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
