"use client";
import { useRef, useState } from "react";
import { compact } from "@/lib/api";

export const SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)"];
const DEFAULT_SERIES = SERIES;

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return <div className="legend">{items.map((i) => <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>)}</div>;
}

/** Ranked horizontal bars: one measure, one colour, value at the tip. */
export function BarList({ rows, fmt = compact, color = "var(--s1)", max }: { rows: { label: string; value: number; note?: string }[]; fmt?: (v: number) => string; color?: string; max?: number }) {
  const m = max ?? Math.max(1e-9, ...rows.map((r) => Math.abs(r.value)));
  if (!rows.length) return <div className="empty">Nothing to show yet.</div>;
  return (
    <div className="barlist">
      {rows.map((r) => (
        <div key={r.label} style={{ display: "contents" }} title={r.note}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.label}</span>
          <span className="track"><span className="fill" style={{ width: (100 * Math.abs(r.value)) / m + "%", background: color }} /></span>
          <span className="mono">{fmt(r.value)}</span>
        </div>
      ))}
    </div>
  );
}

type Pt = { label: string; values: (number | null)[] };
/** Lines over an ordered axis, one y scale, crosshair tooltip. */
export function LineChart({ data, series, height = 200, fmt = compact, area = false, yMax, yMin = 0, colors, dashed }: { data: Pt[]; series: string[]; height?: number; fmt?: (v: number) => string; area?: boolean; yMax?: number; yMin?: number; colors?: string[]; dashed?: boolean[] }) {
  const SERIES = colors || DEFAULT_SERIES;
  const W = 640, H = height, L = 46, R = 14, T = 10, B = 26;
  const [hover, setHover] = useState<number | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  if (!data.length) return <div className="empty">Nothing to show yet.</div>;
  const all = data.flatMap((d) => d.values.filter((v): v is number => v != null));
  const max = yMax ?? niceMax(Math.max(1e-9, ...all));
  const x = (i: number) => L + (data.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (data.length - 1));
  const y = (v: number) => T + (1 - (v - yMin) / (max - yMin)) * (H - T - B);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((k) => yMin + k * (max - yMin));
  const every = Math.ceil(data.length / 8);
  const move = (e: React.MouseEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    let best = 0;
    for (let i = 0; i < data.length; i++) if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i;
    setHover(best);
  };
  return (
    <div className="chart" ref={ref} onMouseMove={move} onMouseLeave={() => setHover(null)}>
      {series.length > 1 && <Legend items={series.map((s, i) => ({ label: s, color: SERIES[i] }))} />}
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={series.join(", ")}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="hsla(0,0%,100%,.08)" />
            <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{fmt(t)}</text>
          </g>
        ))}
        {data.map((d, i) => i % every === 0 && <text key={i} x={x(i)} y={H - 7} textAnchor="middle" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{d.label}</text>)}
        {series.map((s, si) => {
          const pts = data.map((d, i) => (d.values[si] == null ? null : [x(i), y(d.values[si] as number)])).filter(Boolean) as number[][];
          if (!pts.length) return null;
          const path = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
          return (
            <g key={s}>
              {area && <path d={`${path} L${pts[pts.length - 1][0]} ${y(yMin)} L${pts[0][0]} ${y(yMin)} Z`} fill={SERIES[si]} opacity={0.1} />}
              <path d={path} fill="none" stroke={SERIES[si]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" strokeDasharray={dashed?.[si] ? "5 5" : undefined} />
              <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r={4} fill={SERIES[si]} stroke="#141518" strokeWidth={2} />
            </g>
          );
        })}
        {hover != null && <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke="hsla(0,0%,100%,.3)" />}
        {hover != null && series.map((s, si) => data[hover].values[si] != null && <circle key={s} cx={x(hover)} cy={y(data[hover].values[si] as number)} r={4.5} fill={SERIES[si]} stroke="#141518" strokeWidth={2} />)}
      </svg>
      {hover != null && (
        <div className="tip" style={{ left: `${(x(hover) / W) * 100}%`, top: 4, transform: x(hover) > W * 0.65 ? "translateX(-105%)" : "translateX(10px)" }}>
          <b>{data[hover].label}</b>
          {series.map((s, si) => (
            <div key={s}><i style={{ display: "inline-block", width: 8, height: 8, borderRadius: 2, background: SERIES[si], marginRight: 6 }} />{s}: <span className="mono">{data[hover].values[si] == null ? "none" : fmt(data[hover].values[si] as number)}</span></div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Columns for a count per period. */
export function Columns({ data, height = 180, fmt = compact, color = "var(--s1)", name = "" }: { data: { label: string; value: number }[]; height?: number; fmt?: (v: number) => string; color?: string; name?: string }) {
  const W = 640, H = height, L = 46, R = 10, T = 10, B = 26;
  const [hover, setHover] = useState<number | null>(null);
  if (!data.length) return <div className="empty">Nothing to show yet.</div>;
  const max = niceMax(Math.max(1e-9, ...data.map((d) => d.value)));
  const band = (W - L - R) / data.length;
  const bw = Math.min(24, band - 2);
  const y = (v: number) => T + (1 - v / max) * (H - T - B);
  const every = Math.ceil(data.length / 10);
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={name}>
        {[0, 0.5, 1].map((k) => (
          <g key={k}>
            <line x1={L} x2={W - R} y1={y(k * max)} y2={y(k * max)} stroke="hsla(0,0%,100%,.08)" />
            <text x={L - 8} y={y(k * max) + 4} textAnchor="end" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{fmt(k * max)}</text>
          </g>
        ))}
        {data.map((d, i) => {
          const cx = L + band * (i + 0.5);
          const h = Math.max(0, y(0) - y(d.value));
          return (
            <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={L + band * i} y={T} width={band} height={H - T - B} fill="transparent" />
              {h > 0 && <path d={`M${cx - bw / 2} ${y(0)} V${y(d.value) + Math.min(4, h)} Q${cx - bw / 2} ${y(d.value)} ${cx - bw / 2 + 4} ${y(d.value)} H${cx + bw / 2 - 4} Q${cx + bw / 2} ${y(d.value)} ${cx + bw / 2} ${y(d.value) + Math.min(4, h)} V${y(0)} Z`} fill={color} opacity={hover == null || hover === i ? 1 : 0.55} />}
              {i % every === 0 && <text x={cx} y={H - 7} textAnchor="middle" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{d.label}</text>}
            </g>
          );
        })}
      </svg>
      {hover != null && <div className="tip" style={{ left: `${((L + band * (hover + 0.5)) / W) * 100}%`, top: 0, transform: "translateX(-50%)" }}><b>{data[hover].label}</b>: <span className="mono">{fmt(data[hover].value)}</span> {name}</div>}
    </div>
  );
}

/** One bar split into parts, with a legend that carries the numbers. */
export function StackBar({ parts, fmt = compact }: { parts: { label: string; value: number; color?: string }[]; fmt?: (v: number) => string }) {
  const tot = parts.reduce((a, p) => a + Math.max(0, p.value), 0) || 1;
  return (
    <div>
      <div style={{ display: "flex", gap: 2, height: 18, marginBottom: 10 }}>
        {parts.map((p, i) => p.value > 0 && <div key={p.label} title={`${p.label}: ${fmt(p.value)}`} style={{ width: (100 * p.value) / tot + "%", background: p.color || SERIES[i % SERIES.length], borderRadius: i === 0 ? "4px 0 0 4px" : i === parts.length - 1 ? "0 4px 4px 0" : 0 }} />)}
      </div>
      <div className="barlist" style={{ gridTemplateColumns: "1fr auto auto" }}>
        {parts.map((p, i) => (
          <div key={p.label} style={{ display: "contents" }}>
            <span><i style={{ display: "inline-block", width: 10, height: 10, borderRadius: 2, background: p.color || SERIES[i % SERIES.length], marginRight: 8 }} />{p.label}</span>
            <span className="mono">{fmt(p.value)}</span>
            <span className="mono muted">{((100 * p.value) / tot).toFixed(0)}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** The trade-off frontier: each dot is one solved plan. */
export function Frontier({ points, xKey, yKey, xLabel, yLabel, xFmt = compact, yFmt = compact, tipFor }: { points: any[]; xKey: string; yKey: string; xLabel: string; yLabel: string; xFmt?: (v: number) => string; yFmt?: (v: number) => string; tipFor: (p: any) => React.ReactNode }) {
  const W = 640, H = 300, L = 64, R = 20, T = 14, B = 44;
  const [hover, setHover] = useState<number | null>(null);
  if (points.length < 1) return <div className="empty">No points yet.</div>;
  const xs = points.map((p) => p[xKey]), ys = points.map((p) => p[yKey]);
  const pad = (lo: number, hi: number) => { const d = (hi - lo) || Math.abs(hi) * 0.1 || 1; return [lo - d * 0.12, hi + d * 0.12]; };
  const [x0, x1] = pad(Math.min(...xs), Math.max(...xs));
  const [y0, y1] = pad(Math.min(...ys), Math.max(...ys));
  const x = (v: number) => L + ((v - x0) / (x1 - x0)) * (W - L - R);
  const y = (v: number) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
  const sorted = [...points].sort((a, b) => a[xKey] - b[xKey]);
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${yLabel} against ${xLabel}`}>
        {[0, 0.25, 0.5, 0.75, 1].map((k) => (
          <g key={k}>
            <line x1={L} x2={W - R} y1={T + k * (H - T - B)} y2={T + k * (H - T - B)} stroke="hsla(0,0%,100%,.08)" />
            <text x={L - 8} y={T + k * (H - T - B) + 4} textAnchor="end" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{yFmt(y1 - k * (y1 - y0))}</text>
            <text x={L + k * (W - L - R)} y={H - B + 16} textAnchor="middle" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{xFmt(x0 + k * (x1 - x0))}</text>
          </g>
        ))}
        <text x={(L + W - R) / 2} y={H - 6} textAnchor="middle" fontSize="12" fill="#c4c3bf">{xLabel}</text>
        <text x={14} y={(T + H - B) / 2} textAnchor="middle" fontSize="12" fill="#c4c3bf" transform={`rotate(-90 14 ${(T + H - B) / 2})`}>{yLabel}</text>
        <path d={sorted.map((p, i) => (i ? "L" : "M") + x(p[xKey]).toFixed(1) + " " + y(p[yKey]).toFixed(1)).join(" ")} fill="none" stroke="var(--s1)" strokeWidth={2} strokeLinejoin="round" />
        {points.map((p, i) => (
          <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <circle cx={x(p[xKey])} cy={y(p[yKey])} r={14} fill="transparent" />
            <circle cx={x(p[xKey])} cy={y(p[yKey])} r={hover === i ? 7 : 5} fill="var(--s1)" stroke="#141518" strokeWidth={2} />
          </g>
        ))}
      </svg>
      {hover != null && <div className="tip" style={{ left: `${(x(points[hover][xKey]) / W) * 100}%`, top: `${(y(points[hover][yKey]) / H) * 100}%`, transform: x(points[hover][xKey]) > W * 0.6 ? "translate(-108%,-50%)" : "translate(14px,-50%)" }}>{tipFor(points[hover])}</div>}
    </div>
  );
}

/** Pairs of bars: each group is one entity (its colour), shown before (pale) and after (solid). */
export function PairBars({ groups, pair, fmt = compact, height = 230, name = "" }: { groups: { label: string; color: string; values: [number, number] }[]; pair: [string, string]; fmt?: (v: number) => string; height?: number; name?: string }) {
  const W = 640, H = height, L = 52, R = 10, T = 26, B = 30;
  const [hover, setHover] = useState<[number, number] | null>(null);
  if (!groups.length) return <div className="empty">Nothing to show yet.</div>;
  const max = niceMax(Math.max(1e-9, ...groups.flatMap((g) => g.values)));
  const band = (W - L - R) / groups.length;
  const bw = Math.min(64, (band - 34) / 2);
  const y = (v: number) => T + (1 - Math.max(0, v) / max) * (H - T - B);
  return (
    <div className="chart">
      <div className="legend" style={{ marginBottom: 4 }}>
        <span><i style={{ background: "transparent", border: "1.5px solid var(--ink2)" }} />{pair[0]}</span>
        <span><i style={{ background: "var(--ink2)" }} />{pair[1]}</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={name}>
        {[0, 0.5, 1].map((k) => (
          <g key={k}>
            <line x1={L} x2={W - R} y1={y(k * max)} y2={y(k * max)} stroke="hsla(0,0%,100%,.08)" />
            <text x={L - 8} y={y(k * max) + 4} textAnchor="end" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{fmt(k * max)}</text>
          </g>
        ))}
        {groups.map((g, gi) => {
          const cx = L + band * (gi + 0.5);
          return (
            <g key={g.label}>
              {g.values.map((v, j) => {
                const x0 = j === 0 ? cx - bw - 1 : cx + 1;
                const h = Math.max(0, y(0) - y(v));
                const on = hover == null || (hover[0] === gi && hover[1] === j);
                const r = Math.min(4, h);
                return (
                  <g key={j} onMouseEnter={() => setHover([gi, j])} onMouseLeave={() => setHover(null)} opacity={on ? 1 : 0.55}>
                    <rect x={x0} y={T} width={bw} height={H - T - B} fill="transparent" />
                    {h > 0 && <path d={`M${x0} ${y(0)} V${y(v) + r} Q${x0} ${y(v)} ${x0 + r} ${y(v)} H${x0 + bw - r} Q${x0 + bw} ${y(v)} ${x0 + bw} ${y(v) + r} V${y(0)} Z`}
                      fill={g.color} fillOpacity={j === 0 ? 0.22 : 1} stroke={g.color} strokeWidth={j === 0 ? 1.5 : 0} />}
                    <text x={x0 + bw / 2} y={y(v) - 6} textAnchor="middle" fontSize="11.5" fill="#ecebe8" fontFamily="var(--mono)">{fmt(v)}</text>
                  </g>
                );
              })}
              <text x={cx} y={H - 9} textAnchor="middle" fontSize="12" fill="#c4c3bf">{g.label}</text>
            </g>
          );
        })}
      </svg>
      {hover != null && (
        <div className="tip" style={{ left: `${((L + band * (hover[0] + 0.5)) / W) * 100}%`, top: 0, transform: "translateX(-50%)" }}>
          <b>{groups[hover[0]].label}</b>, {pair[hover[1]].toLowerCase()}: <span className="mono">{fmt(groups[hover[0]].values[hover[1]])}</span>
        </div>
      )}
    </div>
  );
}
