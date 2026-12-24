"use client";
import { useState } from "react";
import { useDetail } from "@/components/details";
import { ClaimCard, Dropzone } from "@/components/Paperwork";
import { Loading, Term, Tile } from "@/components/ui";
import { api, download as downloadFile, fmtT, money, num, useApi } from "@/lib/api";
import { fmtBytes, openStored, sendFile } from "@/lib/files";
import { useLive } from "@/lib/live";

type Problem = { sheet: string; row: number | null; column: string | null; message: string };
type Report = { ok: boolean; errors: Problem[]; warnings: Problem[]; notes: string[]; error_count: number; warning_count: number; summary: any; loaded?: boolean; saved?: any };

function Problems({ rows, tone, total }: { rows: Problem[]; tone: "bad" | "warn"; total: number }) {
  return (
    <div className="scroll" style={{ maxHeight: 300, marginTop: 10 }}>
      <table style={{ minWidth: 520 }}>
        <thead><tr><th style={{ width: 100 }}>Sheet</th><th style={{ width: 56 }} className="num">Row</th><th style={{ width: 130 }}>Column</th><th>{tone === "bad" ? "Problem" : "Worth a look"}</th></tr></thead>
        <tbody>
          {rows.map((p, i) => (
            <tr key={i}><td className="mono">{p.sheet}</td><td className="num mono">{p.row ?? ""}</td><td className="mono">{p.column ?? ""}</td>
              <td style={{ color: tone === "bad" ? "var(--bad2)" : "var(--warn2)", whiteSpace: "normal" }}>{p.message}</td></tr>
          ))}
          {total > rows.length && <tr><td colSpan={4} className="muted">And {num(total - rows.length)} more.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

export default function PaperworkScreen() {
  const { data, error, reload } = useApi<any>("/api/paperwork/overview", 6000);
  const { toast, refresh } = useLive();
  const detail = useDetail();
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState("");

  const run = async (name: string, fn: () => Promise<any>, ok?: (r: any) => string) => {
    setBusy(name);
    try {
      const r = await fn();
      if (ok) toast(ok(r));
      reload();
      refresh();
      setBusy("");
      return true;
    } catch (e: any) {
      toast(e.message, true);
      setBusy("");
      return false;
    }
  };
  const choose = async (files: File[]) => {
    const f = files[0];
    setFile(f);
    setReport(null);
    setBusy("check");
    try {
      setReport(await sendFile<Report>("/api/paperwork/check", f));
    } catch (e: any) {
      toast(e.message, true);
      setFile(null);
    }
    setBusy("");
  };
  const load = async () => {
    if (!file) return;
    setBusy("load");
    try {
      const r = await sendFile<Report>("/api/paperwork/upload", file);
      setReport(r);
      if (r.loaded) {
        toast(`Saved: paperwork details for ${r.saved.paperwork} orders and ${r.saved.charges} extra charges.`);
        setFile(null);
        reload();
        refresh();
      }
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };

  if (!data) return <div className="page"><Loading error={error} /></div>;
  const t = data.totals;
  const s = report?.summary;
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow">
          <h1>Paperwork and extra charges</h1>
          <p>What the paper says about each shipment, the costs that came up after the price was agreed, and the files kept with every order. To work on one order, open it from the Orders screen: its paperwork, charges and files are all in its panel.</p>
        </div>
      </div>

      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="Charges to approve" term="Extra charge" value={money(t.pending)} sub={`${num(t.pending_count)} waiting`} />
        <Tile label="Approved, not yet invoiced" value={money(t.approved)} sub="goes on the invoice at billing" />
        <Tile label="Extra charges invoiced" value={money(t.invoiced)} sub="on customers' invoices" />
        <Tile label="Open claims" term="Claim" value={num(t.open_claims)} sub={t.open_claims ? `${money(t.claimed_open)} claimed` : `${num(data.usage.files)} files stored, ${fmtBytes(data.usage.used_bytes)}`} />
      </div>

      <div className="grid g2 stack">
        <div className="panel">
          <div className="ph"><h3>Upload paperwork details and charges</h3><button className="pill sm" onClick={() => downloadFile("/api/paperwork/template.xlsx", "paperwork-and-charges.xlsx").catch((e) => toast(e.message, true))}>Download the template</button></div>
          <div className="pb">
            <p className="small muted" style={{ marginTop: 0 }}>For many orders at once. The Excel template has two sheets: <b>paperwork</b> (bill of lading number, seal, pieces signed for, who signed) and <b>charges</b> (detention, lumper fees and the rest). Each row names an order number. A plain .csv works too. The file is checked first, and nothing is saved unless every row is right.</p>
            <Dropzone onFiles={choose} multiple={false} accept=".xlsx,.csv" busy={busy === "check" || busy === "load"} hint={file ? file.name : "An .xlsx or .csv file, checked before anything is saved"} />
            {report && (
              <div style={{ marginTop: 12 }} data-report>
                {report.loaded ? (
                  <div className="note good">Saved. Paperwork details for {num(report.saved.paperwork)} orders and {num(report.saved.charges)} extra charges ({num(report.saved.approved)} approved, the rest are waiting below).</div>
                ) : report.ok ? (
                  <div className="note good">
                    The file is clean: paperwork details for {num(s.paperwork_rows)} orders and {num(s.charge_rows)} extra charges worth {money(s.charge_total, 2)}{s.approved_rows ? `, ${num(s.approved_rows)} marked approved` : ""}.
                    <div style={{ marginTop: 8 }}><button className="btn sm primary" disabled={!!busy || !(s.paperwork_rows + s.charge_rows)} onClick={load}>Save these to the orders</button></div>
                  </div>
                ) : (
                  <div className="note bad">{num(report.error_count)} {report.error_count === 1 ? "problem" : "problems"} to fix. Nothing was saved. Correct the file and drop it here again.</div>
                )}
                {(report.notes || []).map((n, i) => <div key={i} className="small muted" style={{ marginTop: 6 }}>{n}</div>)}
                {report.errors.length > 0 && <Problems rows={report.errors} tone="bad" total={report.error_count} />}
                {report.warnings.length > 0 && <Problems rows={report.warnings} tone="warn" total={report.warning_count} />}
              </div>
            )}
            <p className="tiny muted" style={{ marginBottom: 0 }}>Scans and photos are stored as they are. This TMS does not read text out of a scanned page, so the details are typed in or uploaded in the sheet.</p>
          </div>
        </div>

        <div className="panel">
          <div className="ph"><h3>Claims</h3></div>
          <div className="pb">
            {data.claims.length === 0 && <div className="empty">No claims. A customer files one from its shipment page, or you record one on the order.</div>}
            {data.claims.slice(0, 12).map((c: any) => <ClaimCard key={c.id} c={c} busy={!!busy} run={run} />)}
          </div>
        </div>
      </div>

      <div className="panel" style={{ marginTop: 14 }}>
        <div className="ph">
          <h3>Charges waiting for approval</h3>
          {data.pending.length > 1 && <button className="pill sm" disabled={!!busy} onClick={() => window.confirm(`Approve all ${t.pending_count} charges, ${money(t.pending, 2)} in total? Each goes on its customer's invoice.`) && run("all", () => api("/api/charges/approve-all", { body: {} }), (r) => `${r.approved} charges approved, ${money(r.total, 2)}.`)}>Approve all</button>}
        </div>
        <div className="pb tight scroll">
          {data.pending.length === 0 ? <div className="empty">Nothing is waiting. Charges appear here when someone records one on an order or uploads a sheet.</div> : (
            <table style={{ minWidth: 720 }}>
              <thead><tr><th>Order</th><th>Customer</th><th>Charge</th><th>Note</th><th className="num">Amount</th><th /></tr></thead>
              <tbody>
                {data.pending.map((c: any) => (
                  <tr key={c.id}>
                    <td><button className="linklike mono" onClick={() => detail.openOrder(c.order_id)}>{c.order}</button></td>
                    <td>{c.customer}</td>
                    <td style={{ whiteSpace: "normal" }}>{c.label}</td>
                    <td className="small muted" style={{ whiteSpace: "normal" }}>{c.note}{c.source === "upload" ? (c.note ? " · " : "") + "uploaded sheet" : ""}</td>
                    <td className="num mono">{money(c.amount, 2)}</td>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>
                      <button className="btn sm primary" disabled={!!busy} onClick={() => run("c" + c.id, () => api(`/api/charges/${c.id}/approve`, { body: {} }), (r) => `Approved: ${r.result}.`)}>Approve</button>{" "}
                      <button className="btn sm" disabled={!!busy} onClick={() => window.confirm(`Withdraw ${c.label} on ${c.order}?`) && run("c" + c.id, () => api(`/api/charges/${c.id}/void`, { body: {} }), () => "Charge withdrawn.")}>Withdraw</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="grid g2 stack" style={{ marginTop: 14 }}>
        <div className="panel">
          <div className="ph"><h3>Recently decided</h3></div>
          <div className="pb tight scroll" style={{ maxHeight: 360 }}>
            {data.decided.length === 0 ? <div className="empty">No charges have been approved or withdrawn yet.</div> : (
              <table><tbody>
                {data.decided.map((c: any) => (
                  <tr key={c.id} className="click" onClick={() => detail.openOrder(c.order_id)}>
                    <td className="mono">{c.order}</td><td style={{ whiteSpace: "normal" }}>{c.label}<div className="tiny muted">{c.customer}</div></td>
                    <td className="num mono">{money(c.amount, 2)}</td>
                    <td><span className={"chip " + ({ approved: "acc", invoiced: "good", void: "" } as any)[c.status]}>{({ approved: "Approved", invoiced: "Invoiced", void: "Withdrawn" } as any)[c.status]}</span></td>
                  </tr>
                ))}
              </tbody></table>
            )}
          </div>
        </div>
        <div className="panel">
          <div className="ph"><h3>Latest files</h3><span className="small muted">{fmtBytes(data.usage.used_bytes)} of {fmtBytes(data.usage.limit_bytes)} used</span></div>
          <div className="pb tight scroll" style={{ maxHeight: 360 }}>
            {data.files.length === 0 ? <div className="empty">No files yet. Open an order and drop its bill of lading or delivery receipt in.</div> : (
              <table><tbody>
                {data.files.map((f: any) => (
                  <tr key={f.id}>
                    <td><button className="linklike mono" onClick={() => detail.openOrder(f.order_id)}>{f.order}</button></td>
                    <td style={{ whiteSpace: "normal" }}><button className="linklike" onClick={() => openStored(`/api/files/${f.id}`, f.filename, f.content_type, true).catch((e) => toast(e.message, true))}>{f.filename}</button>
                      <div className="tiny muted">{f.kind_label} · {fmtBytes(f.size)} · {f.uploaded_role === "customer" ? "from the customer" : f.uploaded_by} · {fmtT(f.ts)}</div></td>
                    <td>{f.uploaded_role === "customer" ? <span className="chip acc">From customer</span> : f.customer_visible ? <span className="chip">Shared</span> : null}</td>
                  </tr>
                ))}
              </tbody></table>
            )}
          </div>
        </div>
      </div>
      <p className="small muted" style={{ marginTop: 14 }}>New to the words? <Term t="Bill of lading" />, <Term t="Proof of delivery" />, <Term t="Lumper" />, <Term t="Detention" />, <Term t="Layover" />, <Term t="Redelivery" />, <Term t="Reweigh" />, <Term t="TONU" />, <Term t="Seal" />, <Term t="Exception" />. Hover any of them.</p>
      {detail.node}
    </div>
  );
}
