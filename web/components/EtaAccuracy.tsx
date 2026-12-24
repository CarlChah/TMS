"use client";
import { Term, Tile } from "@/components/ui";
import { hrs, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

/** How the arrival times shown by the system have compared with when trucks really arrived. */
export default function EtaAccuracy() {
  const { data } = useApi<any>("/api/eta", 10000);
  const { setSetting, toast } = useLive();
  if (!data) return null;
  const all = data.score.all;
  const on = data.enabled;
  const toggle = async () => {
    await setSetting({ learned_eta: !on });
    toast(on ? "Learned arrival times are off. Every screen shows the plain estimate." : "Learned arrival times are on.");
  };
  const better = (r: any) => (r.learned_mae < r.base_mae - 0.05 ? { color: "#b6f0cb" } : r.learned_mae > r.base_mae + 0.05 ? { color: "var(--warn2)" } : undefined);
  return (
    <div className="panel" style={{ marginTop: 14 }} id="arrival-times">
      <div className="ph">
        <h3>How good are the arrival times?</h3>
        <span className="grow" />
        <div className="seg" role="group" aria-label="Arrival time method">
          <button className={on ? "on" : ""} onClick={() => !on && toggle()}>Learn from past trips</button>
          <button className={!on ? "on" : ""} onClick={() => on && toggle()}>Plain estimate only</button>
        </div>
      </div>
      <div className="pb">
        <p className="ink2" style={{ marginTop: 0, maxWidth: 900 }}>
          Every <Term t="ETA">arrival time</Term> the system shows is saved before the truck gets there and marked afterwards against the real arrival. The <b>plain estimate</b> is
          miles left at the planning speed, plus planned dock time and legal rest stops. The <b>learned estimate</b> corrects it from this carrier&apos;s own finished trips: how long
          legs of each length really take, how long each kind of stop and each dock really takes, and whether early trucks wait for their appointment. The{" "}
          <Term t="Likely range">likely range</Term> is the band that 8 arrivals in 10 have fallen inside.
        </p>
        {!on && <div className="note warn" style={{ marginBottom: 12 }}>Learning is switched off, so nothing new is being recorded and every screen shows the plain estimate.</div>}
        {data.legs === 0 ? (
          <div className="empty">No finished trips yet, so there is nothing to learn from. Run the clock for a day: learning starts with the first completed stop, and the range appears once {data.min_for_range} arrivals have been marked.</div>
        ) : !all.n ? (
          <div className="empty">{num(data.legs)} finished legs recorded. The first marked arrival times will show here shortly.</div>
        ) : (
          <>
            <div className="grid g6" style={{ marginBottom: 14 }}>
              <Tile label="Finished legs learned from" value={num(data.legs)} sub={`${num(data.marked)} arrival times marked`} />
              <Tile label="Average miss, plain" value={hrs(all.base_mae)} sub={`runs ${Math.abs(all.base_bias) < 1 ? "level" : all.base_bias > 0 ? `${hrs(all.base_bias)} optimistic` : `${hrs(-all.base_bias)} cautious`} on average`} />
              <Tile label="Average miss, learned" value={hrs(all.learned_mae)} sub={all.gain_pct >= 0.5 ? `${num(all.gain_pct, 0)}% smaller` : all.gain_pct <= -0.5 ? `${num(-all.gain_pct, 0)}% larger` : "about the same"} />
              <Tile label="Within 15 minutes" value={num(all.learned_within_15, 0)} unit="%" sub={`plain estimate: ${num(all.base_within_15, 0)}%`} />
              <Tile label="Misses over 2 hours" value={num(all.learned_over_2h)} sub={`plain estimate: ${num(all.base_over_2h)}`} />
              <Tile label="Arrivals inside the range" value={all.inside_pct == null ? "n/a" : num(all.inside_pct, 0)} unit={all.inside_pct == null ? "" : "%"} sub={all.inside_pct == null ? "not enough history yet" : `aim: ${num(data.score.cover_target_pct, 0)}% · ${hrs(all.width_min)} wide on average`} />
            </div>
            <div className="grid g2">
              <div>
                <div className="eyebrow" style={{ marginBottom: 6 }}>By how far ahead the forecast looked</div>
                <div className="scroll">
                  <table>
                    <thead><tr><th>Time to arrival</th><th className="num">Forecasts</th><th className="num">Plain miss</th><th className="num">Learned miss</th><th className="num">In range</th><th className="num">Range width</th></tr></thead>
                    <tbody>{data.score.by_bucket.map((r: any) => (
                      <tr key={r.bucket}><td>{r.label}</td><td className="num">{num(r.n)}</td><td className="num">{hrs(r.base_mae)}</td><td className="num" style={better(r)}>{hrs(r.learned_mae)}</td>
                        <td className="num">{r.inside_pct == null ? "" : num(r.inside_pct, 0) + "%"}</td><td className="num">{r.width_min == null ? "" : hrs(r.width_min)}</td></tr>
                    ))}</tbody>
                  </table>
                </div>
                <div className="eyebrow" style={{ margin: "14px 0 6px" }}>By kind of trip</div>
                <div className="scroll">
                  <table>
                    <thead><tr><th>Trip</th><th className="num">Forecasts</th><th className="num">Plain miss</th><th className="num">Learned miss</th><th className="num">Typical miss</th></tr></thead>
                    <tbody>{data.score.by_kind.map((r: any) => (
                      <tr key={r.kind}><td>{r.label}</td><td className="num">{num(r.n)}</td><td className="num">{hrs(r.base_mae)}</td><td className="num" style={better(r)}>{hrs(r.learned_mae)}</td><td className="num">{hrs(r.learned_typical)}</td></tr>
                    ))}</tbody>
                  </table>
                </div>
              </div>
              <div>
                <div className="eyebrow" style={{ marginBottom: 6 }}>What it has learned so far</div>
                {data.lessons.length === 0 ? <div className="muted small">Nothing that differs from the plan by enough to matter yet.</div> : (
                  <ul className="small ink2" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.55 }}>
                    {data.lessons.map((l: any, i: number) => <li key={i}>{l.text} <span className="muted">({num(l.n)} {l.group === "driving" ? "legs" : "stops"})</span></li>)}
                  </ul>
                )}
                <p className="tiny muted" style={{ marginBottom: 0 }}>
                  &quot;Miss&quot; is the average gap between the forecast and the real arrival, early or late. &quot;Typical miss&quot; is the middle one: half were closer. A few very large misses
                  (a breakdown, or a ten-hour rest the forecast did not expect) pull the average well above the typical. Forecasts made before any trip had finished are not counted.
                </p>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
