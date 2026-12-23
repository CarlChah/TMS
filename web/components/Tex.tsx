"use client";
import katex from "katex";
import { useMemo } from "react";

export default function Tex({ children, block }: { children: string; block?: boolean }) {
  const html = useMemo(() => {
    try {
      return katex.renderToString(children, { displayMode: !!block, throwOnError: false, output: "htmlAndMathml" });
    } catch {
      return children;
    }
  }, [children, block]);
  return <span dangerouslySetInnerHTML={{ __html: html }} />;
}

export function ModelCard({ m, courseUrl }: { m: any; courseUrl?: string }) {
  return (
    <div className="panel">
      <div className="ph">
        <h3>{m.name}</h3>
        <span className="chip acc">{m.klass}</span>
      </div>
      <div className="pb">
        <p className="ink2">{m.used_for}</p>
        <p className="small">
          <span className="eyebrow">Starts from the course model </span>
          <a href={courseUrl} target="_blank" rel="noreferrer"><b>{m.course_model}</b></a>
          {m.course_variations?.length > 0 && <span className="muted"> with {m.course_variations.map((v: string) => v.replace(/_/g, " ")).join(", ")}</span>}
        </p>
        <table style={{ marginBottom: 14 }}>
          <thead><tr><th>In the course material</th><th>In the TMS</th></tr></thead>
          <tbody>{m.mapping.map((r: string[], i: number) => <tr key={i}><td>{r[0]}</td><td>{r[1]}</td></tr>)}</tbody>
        </table>
        <div className="grid g3" style={{ marginBottom: 14 }}>
          {[["Sets", m.sets], ["Parameters", m.parameters], ["Decisions", m.variables]].map(([title, rows]: any) => (
            <div key={title}>
              <div className="eyebrow" style={{ marginBottom: 6 }}>{title}</div>
              {rows.map((r: string[], i: number) => <div key={i} className="small" style={{ marginBottom: 5 }}><Tex>{r[0]}</Tex> <span className="ink2">{r[1]}</span></div>)}
            </div>
          ))}
        </div>
        <div className="eyebrow" style={{ marginBottom: 6 }}>Objective</div>
        <div className="mathblock"><Tex block>{m.objective}</Tex></div>
        <div className="eyebrow" style={{ margin: "14px 0 2px" }}>Subject to</div>
        {m.constraints.map((c: string[], i: number) => (
          <div className="con" key={i}><div><Tex>{c[0]}</Tex></div><div className="muted"><Tex>{c[1] || ""}</Tex></div><div className="ink2">{c[2]}</div></div>
        ))}
        {m.path_form && (
          <>
            <div className="eyebrow" style={{ margin: "16px 0 6px" }}>The same model in path form, as it is solved</div>
            <div className="mathblock"><Tex block>{m.path_form.objective}</Tex></div>
            {m.path_form.constraints.map((c: string[], i: number) => (
              <div className="con" key={i}><div><Tex>{c[0]}</Tex></div><div className="muted"><Tex>{c[1] || ""}</Tex></div><div className="ink2">{c[2]}</div></div>
            ))}
          </>
        )}
        {m.beyond && (
          <>
            <div className="eyebrow" style={{ margin: "16px 0 6px" }}>Beyond the course model</div>
            <ul className="small ink2" style={{ margin: 0, paddingLeft: 18 }}>{m.beyond.map((b: string, i: number) => <li key={i} style={{ marginBottom: 5 }}>{b}</li>)}</ul>
          </>
        )}
        {m.notes?.length > 0 && <div className="note" style={{ marginTop: 14 }}>{m.notes.map((n: string, i: number) => <div key={i}>{n}</div>)}</div>}
      </div>
    </div>
  );
}
