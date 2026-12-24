"use client";
import { useRef, useState } from "react";
import { Loading, Tile } from "@/components/ui";
import { api, apiBase, authHeaders, download as downloadFile, fmtT, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

type Problem = { sheet: string; row: number | null; column: string | null; message: string };
type Report = { ok: boolean; errors: Problem[]; warnings: Problem[]; notes: string[]; error_count: number; warning_count: number; summary: any; loaded?: boolean };

/** Send the chosen file as the request body. The server reads the workbook; nothing is parsed in the browser. */
async function sendFile(path: string, file: File): Promise<Report> {
  const res = await fetch(`${apiBase()}${path}?filename=${encodeURIComponent(file.name)}`, {
    method: "POST", body: file, headers: { "Content-Type": "application/octet-stream", ...authHeaders() }, cache: "no-store",
  });
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try { const j = await res.json(); if (typeof j?.detail === "string") msg = j.detail; } catch {}
    throw new Error(msg);
  }
  return res.json();
}

function Problems({ rows, tone, total }: { rows: Problem[]; tone: "bad" | "warn"; total: number }) {
  return (
    <div className="scroll" style={{ maxHeight: 360 }}>
      <table style={{ minWidth: 560 }}>
        <thead><tr><th style={{ width: 110 }}>Sheet</th><th style={{ width: 60 }} className="num">Row</th><th style={{ width: 130 }}>Column</th><th>{tone === "bad" ? "Problem" : "Worth a look"}</th></tr></thead>
        <tbody>
          {rows.map((p, i) => (
            <tr key={i}><td className="mono">{p.sheet}</td><td className="num mono">{p.row ?? ""}</td><td className="mono">{p.column ?? ""}</td>
              <td style={{ color: tone === "bad" ? "var(--bad2)" : "var(--warn2)", whiteSpace: "normal" }}>{p.message}</td></tr>
          ))}
          {total > rows.length && <tr><td colSpan={4} className="muted">And {num(total - rows.length)} more. Fix these first and check the file again.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

const shown = (v: any) => (v === true ? "yes" : v === false ? "no" : typeof v === "number" ? (Number.isInteger(v) ? num(v) : String(+v.toFixed(3))) : String(v));

/** The business rules a file sets away from the standard value. */
function RulesSet({ rules }: { rules: any[] }) {
  if (!rules?.length) return <div className="note" style={{ marginTop: 10 }}>Business rules: all standard. Add rows to the rules sheet to set your own prices, costs and planning choices.</div>;
  return (
    <div style={{ marginTop: 12 }}>
      <div className="eyebrow" style={{ marginBottom: 6 }}>Business rules this file sets ({rules.length}); every other rule stays standard</div>
      <div className="scroll" style={{ maxHeight: 260 }}>
        <table style={{ minWidth: 520 }}>
          <thead><tr><th>Rule</th><th>Kind</th><th className="num">Yours</th><th className="num">Standard</th></tr></thead>
          <tbody>{rules.map((r) => <tr key={r.rule}><td className="mono">{r.rule}</td><td className="muted">{r.group}</td><td className="num mono" style={{ color: "#cfe1fb" }}>{shown(r.value)}</td><td className="num mono muted">{shown(r.standard)}</td></tr>)}</tbody>
        </table>
      </div>
    </div>
  );
}

function Counts({ s }: { s: any }) {
  return (
    <div className="grid g6">
      <Tile label="Tractors" value={num(s.tractors)} sub={s.by_role ? `${s.by_role.otr} long haul, ${s.by_role.city} city, ${s.by_role.linehaul} linehaul` : undefined} />
      <Tile label="Drivers" value={num(s.drivers)} sub={`${num(s.trailers)} trailers`} />
      <Tile label="Terminals" value={num(s.terminals)} sub={`${num(s.locations)} docks`} />
      <Tile label="Customers" value={num(s.customers)} />
      <Tile label="Truckloads" value={num(s.orders_ftl)} sub="FTL orders" />
      <Tile label="LTL shipments" value={num(s.orders_ltl)} sub={s.days ? `over ${s.days} days from ${fmtT(s.start, "day")}` : undefined} />
    </div>
  );
}

export default function Data() {
  const { data, error, reload } = useApi<any>("/api/data");
  const format = useApi<any[]>("/api/data/format");
  const rules = useApi<any[]>("/api/data/rules");
  const { toast } = useLive();
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState("");
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const choose = async (f: File | null | undefined) => {
    if (!f) return;
    setFile(f);
    setReport(null);
    setBusy("check");
    try {
      setReport(await sendFile("/api/data/check", f));
    } catch (e: any) {
      toast(e.message === "Failed to fetch" ? "Cannot reach the TMS server." : e.message, true);
      setFile(null);
    }
    setBusy("");
    if (input.current) input.current.value = "";
  };
  const load = async () => {
    if (!file || !report?.ok) return;
    if (!window.confirm(`Load ${report.summary.company} in place of ${data.company}? The current run is cleared. The sample carrier stays one click away.`)) return;
    setBusy("load");
    try {
      const r = await sendFile("/api/data/upload", file);
      setReport(r);
      if (r.loaded) {
        toast(`${r.summary.company} is loaded. Press Run to start its first morning.`);
        setTimeout(() => { window.location.href = "/"; }, 900);
        return;
      }
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  const switchTo = async (source: "sample" | "upload", name: string) => {
    if (!window.confirm(`Load ${name} from its first morning? The current run is cleared.`)) return;
    setBusy(source);
    try {
      await api("/api/data/activate", { body: { source } });
      toast(`${name} is loaded.`);
      setTimeout(() => { window.location.href = "/"; }, 700);
      return;
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  const forget = async () => {
    if (!window.confirm("Delete the saved upload? This cannot be undone. You can upload the workbook again later.")) return;
    setBusy("forget");
    try {
      await api("/api/data/upload", { method: "DELETE" });
      toast("The saved upload is deleted.");
      if (data.source === "upload") { setTimeout(() => { window.location.href = "/"; }, 700); return; }
      reload();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  const download = (path: string) => { downloadFile(path, path.split("/").pop() || "download.xlsx").catch((e) => toast(e.message, true)); };

  if (!data) return <div className="page"><Loading error={error} /></div>;
  const up = data.upload;
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow">
          <h1>Your data</h1>
          <p>Run the TMS on your own company instead of the sample carrier. Fill in one Excel workbook with your terminals, trucks, customers and orders, and the planner, live map and dashboards all work from it. The sample carrier is never lost.</p>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="ph">
          <h3>Loaded now: {data.company}</h3>
          <span className={"chip " + (data.source === "upload" ? "acc" : "")}>{data.source === "upload" ? "uploaded data" : "sample carrier"}</span>
        </div>
        <div className="pb">
          <Counts s={data.loaded} />
          {data.source === "upload" && up?.summary && <RulesSet rules={up.summary.rules} />}
          <div className="row wrap" style={{ marginTop: 14 }}>
            {data.source === "upload" && <button className="pill" disabled={!!busy} onClick={() => switchTo("sample", data.sample_company)}>Load the sample carrier</button>}
            {data.source === "sample" && up && <button className="pill" disabled={!!busy} onClick={() => switchTo("upload", up.company)}>Load {up.company}</button>}
            {up && <button className="pill danger" disabled={!!busy} onClick={forget}>Delete the saved upload</button>}
            <span className="small muted">
              {up ? `Saved upload: ${up.company}${up.filename ? ` (${up.filename})` : ""}. Switching carriers starts the chosen one from its first morning.` : "No upload is saved yet."}
            </span>
          </div>
        </div>
      </div>

      <div className="grid steps" style={{ alignItems: "start", marginBottom: 14 }}>
        <div className="panel">
          <div className="ph"><h3>1. Get the workbook</h3></div>
          <div className="pb">
            <p className="ink2">The template has one sheet per table, an instructions sheet, and a small example carrier already filled in. It loads as it is, so you can try an upload before typing anything.</p>
            <div className="row wrap">
              <button className="pill cta" onClick={() => download("/api/data/template.xlsx")}>Download the template</button>
              <button className="pill" onClick={() => download("/api/data/sample.xlsx")}>Download the sample carrier as a workbook</button>
            </div>
            <p className="small muted" style={{ margin: "12px 0 0" }}>
              Only five sheets are needed: terminals, customers, locations, tractors and orders. Give a city and state and the TMS finds it on the map.
              Leave drivers and trailers out and each tractor gets one of each. The rules sheet holds your business rules: prices, costs, planning choices and service promises.
            </p>
          </div>
        </div>
        <div className="panel">
          <div className="ph"><h3>2. Check your file</h3>{file && <span className="chip mono">{file.name}</span>}</div>
          <div className="pb">
            <div
              className="dropzone" data-over={over || undefined} role="button" tabIndex={0} aria-label="Choose an Excel workbook to check"
              onClick={() => input.current?.click()} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files?.[0]); }}
            >
              <b>{busy === "check" ? "Checking the workbook" : "Drop an .xlsx file here, or click to choose one"}</b>
              <span className="small muted">Up to {data.limits.megabytes} MB, {num(data.limits.orders)} orders, {data.limits.tractors} tractors and {data.limits.days} days. Checking saves nothing.</span>
            </div>
            <input ref={input} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden onChange={(e) => choose(e.target.files?.[0])} />
          </div>
        </div>
      </div>

      {report && (
        <div className="panel" style={{ marginBottom: 14 }}>
          <div className="ph">
            <h3>3. {report.ok ? `Ready to load: ${report.summary.company}` : "Fix these and check again"}</h3>
            {report.ok ? <span className="chip good">no problems</span> : <span className="chip bad">{num(report.error_count)} problem{report.error_count === 1 ? "" : "s"}</span>}
            {report.warning_count > 0 && <span className="chip warn">{num(report.warning_count)} to look at</span>}
          </div>
          <div className="pb">
            {report.ok && report.summary && <Counts s={report.summary} />}
            {report.ok && report.summary && <RulesSet rules={report.summary.rules} />}
            {report.ok && report.notes.map((n, i) => <div key={i} className="note" style={{ marginTop: 10 }}>{n}</div>)}
            {!report.ok && <div className="note bad" style={{ marginBottom: 10 }}>Nothing was loaded. Each line below names the sheet, the Excel row and the column to fix.</div>}
            {report.errors.length > 0 && <Problems rows={report.errors} tone="bad" total={report.error_count} />}
            {report.warnings.length > 0 && (
              <>
                <div className="eyebrow" style={{ margin: "14px 0 6px" }}>These do not stop the load</div>
                <Problems rows={report.warnings} tone="warn" total={report.warning_count} />
              </>
            )}
            {report.ok && (
              <div className="row wrap" style={{ marginTop: 14 }}>
                <button className="pill cta" disabled={!!busy} onClick={load}>{busy === "load" ? "Loading" : `Load ${report.summary.company}`}</button>
                <span className="small muted">Replaces {data.company} on every screen and saves the file so Restart brings it back. Prices come from your revenue column, or the rate card where it is blank.</span>
              </div>
            )}
          </div>
        </div>
      )}

      <div className="panel">
        <div className="ph"><h3>What goes in the workbook</h3><span className="small muted">the same list is on the template&apos;s first sheet</span></div>
        <div className="pb">
          {!format.data ? <Loading error={format.error} /> : format.data.map((s) => (
            <details key={s.sheet} className="fmt">
              <summary><b className="mono">{s.sheet}</b> <span className={"chip " + (s.required ? "acc" : "")}>{s.required ? "required" : "optional"}</span> <span className="ink2">{s.what}</span></summary>
              <div className="scroll"><table>
                <thead><tr><th style={{ width: 150 }}>Column</th><th style={{ width: 90 }}>Needed</th><th style={{ width: 200 }}>Values</th><th>What it means</th></tr></thead>
                <tbody>{s.columns.map((c: any) => (
                  <tr key={c.name}><td className="mono">{c.name}</td><td>{c.required ? <span className="chip acc">required</span> : <span className="muted">optional</span>}</td>
                    <td className="small">{c.choices.length ? c.choices.join(", ") : ({ int: "whole number", float: "number", bool: "yes or no", datetime: "date and time", code: "code" } as any)[c.kind] || "text"}</td>
                    <td className="small ink2" style={{ whiteSpace: "normal" }}>{c.help}</td></tr>
                ))}</tbody>
              </table></div>
            </details>
          ))}
          {rules.data && (
            <details className="fmt">
              <summary><b>Every business rule</b> <span className="chip">{rules.data.length} rules</span> <span className="ink2">Every rule the rules sheet can set. Each one changes how the TMS prices, costs or plans.</span></summary>
              <div className="scroll"><table>
                <thead><tr><th style={{ width: 230 }}>Rule</th><th style={{ width: 130 }}>Kind</th><th style={{ width: 90 }} className="num">Standard</th><th style={{ width: 170 }}>Values</th><th>What it changes</th></tr></thead>
                <tbody>{rules.data.map((r: any) => (
                  <tr key={r.name}><td className="mono">{r.name}</td><td className="muted">{r.group}</td><td className="num mono">{shown(r.default)}</td>
                    <td className="small">{r.choices.length ? r.choices.join(", ") : r.kind === "bool" ? "yes or no" : `${r.lo} to ${r.hi}`}</td>
                    <td className="small ink2" style={{ whiteSpace: "normal" }}>{r.help}</td></tr>
                ))}</tbody>
              </table></div>
            </details>
          )}
        </div>
      </div>
    </div>
  );
}
