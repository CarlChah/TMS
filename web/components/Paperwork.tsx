"use client";
import { useEffect, useRef, useState } from "react";
import { api, fmtT, money, useApi } from "@/lib/api";
import { canView, fmtBytes, openStored, sendFile } from "@/lib/files";
import { useLive } from "@/lib/live";
import { papi, usePortal } from "@/lib/portal";
import { Term } from "./ui";

const CHARGE_TONE: Record<string, string> = { pending: "warn", approved: "acc", invoiced: "good", void: "" };
const CHARGE_WORD: Record<string, string> = { pending: "Waiting for approval", approved: "Approved, goes on the invoice", invoiced: "On the invoice", void: "Withdrawn" };
const CLAIM_TONE: Record<string, string> = { open: "warn", approved: "acc", paid: "good", denied: "bad" };
const CLAIM_WORD: Record<string, string> = { open: "Open", approved: "Approved, to be paid", paid: "Paid", denied: "Denied" };

/** A box to drop files on or click to choose them. */
export function Dropzone({ onFiles, busy, hint, accept, multiple = true }: { onFiles: (files: File[]) => void; busy?: boolean; hint: React.ReactNode; accept?: string; multiple?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const take = (list: FileList | null | undefined) => {
    const files = Array.from(list || []);
    if (files.length) onFiles(multiple ? files : files.slice(0, 1));
    if (input.current) input.current.value = "";
  };
  return (
    <div className="dropzone" role="button" tabIndex={0} aria-busy={busy} data-over={over ? "" : undefined} style={{ minHeight: 92 }}
      onClick={() => input.current?.click()} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), input.current?.click())}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files); }}>
      <b>{busy ? "Uploading" : multiple ? "Drop files here, or click to choose" : "Drop a file here, or click to choose"}</b>
      <span className="small muted">{hint}</span>
      <input ref={input} type="file" hidden multiple={multiple} accept={accept} onChange={(e) => take(e.target.files)} />
    </div>
  );
}

function FileRow({ f, base, onError, children }: { f: any; base: string; onError: (m: string) => void; children?: React.ReactNode }) {
  const open = (view: boolean) => openStored(`${base}/${f.id}`, f.filename, f.content_type, view).catch((e) => onError(e.message));
  return (
    <tr>
      <td style={{ whiteSpace: "normal" }}>
        <button className="linklike" onClick={() => open(true)} title={canView(f.content_type) ? "Open in a new tab" : "Download"}>{f.filename}</button>
        <div className="tiny muted">{f.kind_label} · {fmtBytes(f.size)} · {f.uploaded_by} · {fmtT(f.ts)}{f.note ? ` · ${f.note}` : ""}</div>
      </td>
      <td className="num" style={{ whiteSpace: "nowrap" }}>
        {children}
        <button className="btn sm" onClick={() => open(false)} aria-label={`Download ${f.filename}`}>Download</button>
      </td>
    </tr>
  );
}

/** Staff: everything kept with one order. Shown inside the order drawer. */
export function OrderPaperwork({ orderId, onChange, stamp }: { orderId: number; onChange?: () => void; stamp?: string }) {
  const { data: b, reload } = useApi<any>(`/api/orders/${orderId}/paperwork`, 8000);
  const { data: opt } = useApi<any>("/api/paperwork/options");
  const { toast, refresh } = useLive();
  const [busy, setBusy] = useState("");
  const [kind, setKind] = useState("pod");
  const [share, setShare] = useState(false);
  const [ch, setCh] = useState<any>({ code: "detention", quantity: "", amount: "", note: "" });
  const [paper, setPaper] = useState<Record<string, string> | null>(null);
  const [claim, setClaim] = useState<any>({ kind: "damage", description: "", amount_claimed: "" });
  useEffect(() => { setPaper(null); }, [orderId]);
  useEffect(() => { reload(); }, [stamp]); // eslint-disable-line -- the order was invoiced or changed status elsewhere in the panel
  const saved: Record<string, any> = b?.paperwork?.data || {};
  const done = () => { reload(); refresh(); onChange?.(); };
  const run = async (name: string, fn: () => Promise<any>, ok?: (r: any) => string) => {
    setBusy(name);
    try {
      const r = await fn();
      if (ok) toast(ok(r));
      done();
      setBusy("");
      return true;
    } catch (e: any) {
      toast(e.message, true);
      setBusy("");
      return false;
    }
  };
  const upload = async (files: File[]) => {
    setBusy("upload");
    let n = 0;
    for (const f of files) {
      try {
        await sendFile(`/api/orders/${orderId}/files`, f, { kind, customer_visible: share ? "1" : "0" });
        n++;
      } catch (e: any) {
        toast(`${f.name}: ${e.message}`, true);
      }
    }
    if (n) toast(n === 1 ? "File stored with the order." : `${n} files stored with the order.`);
    done();
    setBusy("");
  };
  if (!b || !opt) return null;
  const type = opt.charge_types.find((t: any) => t.code === ch.code);
  const typed = Number(ch.amount) > 0 ? Number(ch.amount) : type?.rate > 0 ? (type.unit === "flat" ? type.rate : Number(ch.quantity) > 0 ? Number(ch.quantity) * type.rate : 0) : 0;
  const addCharge = (approve: boolean) => run("charge", () => api(`/api/orders/${orderId}/charges`, { body: { ...ch, approve } }), (r) => `${r.label}, ${money(r.amount, 2)}: ${r.result}.`)
    .then((ok) => ok && setCh({ code: ch.code, quantity: "", amount: "", note: "" }));
  const form = paper ?? Object.fromEntries(opt.paper_fields.map((f: any) => [f.name, saved[f.name] == null ? "" : String(saved[f.name]).replace("T", " ").slice(0, f.kind === "datetime" ? 16 : undefined)]));
  const changed = paper != null && opt.paper_fields.some((f: any) => String(paper[f.name] ?? "") !== (saved[f.name] == null ? "" : String(saved[f.name]).replace("T", " ").slice(0, f.kind === "datetime" ? 16 : undefined)));
  const live = b.charges.filter((c: any) => c.status !== "void");
  return (
    <div data-paperwork>
      <h3 style={{ margin: "18px 0 8px" }}><Term t="Extra charge">Extra charges</Term>{b.pending_total !== 0 && <span className="chip warn" style={{ marginLeft: 8 }}>{money(b.pending_total, 2)} waiting</span>}</h3>
      {b.charges.length > 0 && (
        <div className="panel flat" style={{ marginBottom: 8 }}>
          <table><tbody>
            {b.charges.map((c: any) => (
              <tr key={c.id} style={c.status === "void" ? { opacity: 0.55 } : undefined}>
                <td style={{ whiteSpace: "normal" }}>{c.label}<div className="tiny muted"><span className={"chip " + CHARGE_TONE[c.status]} style={{ height: 18, padding: "0 6px", marginRight: 6 }}>{CHARGE_WORD[c.status]}</span>{c.note}{c.source === "upload" ? " · from an uploaded sheet" : ""}</div></td>
                <td className="num mono">{money(c.amount, 2)}</td>
                <td className="num" style={{ whiteSpace: "nowrap" }}>
                  {c.status === "pending" && <button className="btn sm primary" disabled={!!busy} onClick={() => run("c" + c.id, () => api(`/api/charges/${c.id}/approve`, { body: {} }), (r) => `Approved: ${r.result}.`)}>Approve</button>}{" "}
                  {c.status !== "void" && <button className="btn sm" disabled={!!busy} onClick={() => window.confirm(`Withdraw ${c.label} (${money(c.amount, 2)})?`) && run("c" + c.id, () => api(`/api/charges/${c.id}/void`, { body: {} }), () => "Charge withdrawn.")}>Withdraw</button>}
                </td>
              </tr>
            ))}
            {live.length > 1 && <tr><td><b>Extra charges in all</b></td><td className="num mono"><b>{money(live.reduce((s: number, c: any) => s + c.amount, 0), 2)}</b></td><td /></tr>}
          </tbody></table>
        </div>
      )}
      {b.order.can_charge ? (
        <div className="panel flat" style={{ padding: 12 }}>
          <div className="grid g2">
            <label className="field" style={{ gridColumn: "1/-1" }}><span>Add a charge</span>
              <select value={ch.code} onChange={(e) => setCh({ ...ch, code: e.target.value, quantity: "", amount: "" })}>{opt.charge_types.map((t: any) => <option key={t.code} value={t.code}>{t.label}{t.rate > 0 ? ` · ${money(t.rate)}${t.unit === "flat" ? "" : " per " + t.unit}` : ""}</option>)}</select></label>
            {type?.unit !== "flat" && <label className="field"><span>{type.unit === "hour" ? "Hours" : type.unit === "day" ? "Days" : "How many"}</span><input type="number" min={0} step="0.25" value={ch.quantity} onChange={(e) => setCh({ ...ch, quantity: e.target.value })} /></label>}
            <label className="field"><span>Amount, ${type?.rate > 0 ? " (blank for the usual rate)" : ""}</span><input type="number" min={0} step="0.01" value={ch.amount} placeholder={typed > 0 && !ch.amount ? typed.toFixed(2) : ""} onChange={(e) => setCh({ ...ch, amount: e.target.value })} /></label>
            <label className="field" style={{ gridColumn: "1/-1" }}><span>Note{ch.code === "other" ? " (required)" : ""}</span><input value={ch.note} maxLength={300} placeholder="Receipt number, times in and out, who agreed it" onChange={(e) => setCh({ ...ch, note: e.target.value })} /></label>
          </div>
          <p className="tiny muted" style={{ margin: "8px 0" }}>{type?.help}</p>
          <div className="row wrap" style={{ gap: 6 }}>
            <button className="btn sm" disabled={!!busy || typed <= 0} onClick={() => addCharge(false)}>Add, to approve later</button>
            <button className="btn sm primary" disabled={!!busy || typed <= 0} onClick={() => addCharge(true)}>Add and approve{typed > 0 ? ` ${money(typed, 2)}` : ""}</button>
          </div>
        </div>
      ) : <div className="tiny muted">This order is {b.order.status}, so it cannot take charges.</div>}

      <h3 style={{ margin: "18px 0 8px" }}>Files</h3>
      {b.files.length > 0 && (
        <div className="panel flat" style={{ marginBottom: 8 }}>
          <table><tbody>
            {b.files.map((f: any) => (
              <FileRow key={f.id} f={f} base="/api/files" onError={(m) => toast(m, true)}>
                <button className={"btn sm" + (f.customer_visible ? " on" : "")} disabled={!!busy || f.uploaded_role === "customer"} title={f.uploaded_role === "customer" ? "The customer uploaded this, so they can always see it" : f.customer_visible ? "The customer can open this. Click to hide it." : "Only your company can open this. Click to share it with the customer."}
                  onClick={() => run("f" + f.id, () => api(`/api/files/${f.id}`, { method: "PATCH", body: { customer_visible: !f.customer_visible } }), (r) => r.customer_visible ? "The customer can now open this file." : "Hidden from the customer.")}>
                  {f.uploaded_role === "customer" ? "From customer" : f.customer_visible ? "Shared" : "Private"}</button>{" "}
                <button className="btn sm" disabled={!!busy} onClick={() => window.confirm(`Remove ${f.filename}? This cannot be undone.`) && run("f" + f.id, () => api(`/api/files/${f.id}`, { method: "DELETE" }), () => "File removed.")}>Remove</button>{" "}
              </FileRow>
            ))}
          </tbody></table>
        </div>
      )}
      <div className="row wrap" style={{ gap: 10, marginBottom: 8, alignItems: "flex-end" }}>
        <label className="field" style={{ flex: "1 1 180px" }}><span>What the next upload is</span>
          <select value={kind} onChange={(e) => setKind(e.target.value)}>{opt.file_kinds.map((k: any) => <option key={k.code} value={k.code}>{k.label}</option>)}</select></label>
        <label className="row small" style={{ gap: 6, paddingBottom: 8 }}><input type="checkbox" checked={share} onChange={(e) => setShare(e.target.checked)} /> Let the customer see it</label>
      </div>
      <Dropzone onFiles={upload} busy={busy === "upload"} hint={<>PDF, photos, Excel, Word, CSV or text, up to {opt.limits.file_mb} MB each</>} />

      <h3 style={{ margin: "18px 0 8px" }}>Paperwork details</h3>
      <div className="panel flat" style={{ padding: 12 }}>
        <div className="grid g2">
          {opt.paper_fields.map((f: any) => (
            <label key={f.name} className="field" style={f.kind === "long" ? { gridColumn: "1/-1" } : undefined} title={f.help}><span>{f.label}</span>
              {f.kind === "long"
                ? <textarea rows={2} value={form[f.name]} onChange={(e) => setPaper({ ...form, [f.name]: e.target.value })} />
                : <input type={f.kind === "number" ? "number" : f.kind === "datetime" ? "datetime-local" : "text"} min={0} value={f.kind === "datetime" ? form[f.name].replace(" ", "T") : form[f.name]} onChange={(e) => setPaper({ ...form, [f.name]: e.target.value })} />}
            </label>
          ))}
        </div>
        <div className="row wrap" style={{ marginTop: 10, gap: 8 }}>
          <button className="btn sm primary" disabled={!changed || !!busy} onClick={() => run("paper", () => api(`/api/orders/${orderId}/paperwork`, { method: "PUT", body: paper }), () => "Paperwork details saved.").then((ok) => ok && setPaper(null))}>Save details</button>
          {changed && <button className="btn sm" onClick={() => setPaper(null)}>Undo changes</button>}
          <span className="tiny muted">{b.paperwork.ts ? `Last saved ${fmtT(b.paperwork.ts)} by ${b.paperwork.updated_by}.` : "Read these off the bill of lading and the signed delivery receipt."}</span>
        </div>
      </div>

      <h3 style={{ margin: "18px 0 8px" }}><Term t="Claim">Claims</Term></h3>
      {b.claims.map((c: any) => <ClaimCard key={c.id} c={c} busy={!!busy} run={run} />)}
      <details className="fmt" style={{ borderTop: 0, paddingTop: 0 }}>
        <summary className="small">Record a claim from the customer</summary>
        <div className="grid g2">
          <label className="field"><span>What went wrong</span><select value={claim.kind} onChange={(e) => setClaim({ ...claim, kind: e.target.value })}>{opt.claim_kinds.map((k: any) => <option key={k.code} value={k.code}>{k.label}</option>)}</select></label>
          <label className="field"><span>Amount claimed, $</span><input type="number" min={0} step="0.01" value={claim.amount_claimed} onChange={(e) => setClaim({ ...claim, amount_claimed: e.target.value })} /></label>
          <label className="field" style={{ gridColumn: "1/-1" }}><span>What happened</span><textarea rows={2} value={claim.description} onChange={(e) => setClaim({ ...claim, description: e.target.value })} /></label>
        </div>
        <button className="btn sm" style={{ marginTop: 8 }} disabled={!!busy || !(Number(claim.amount_claimed) > 0) || claim.description.trim().length < 5}
          onClick={() => run("claim", () => api(`/api/orders/${orderId}/claims`, { body: claim }), (r) => `Claim ${r.number} recorded.`).then((ok) => ok && setClaim({ kind: "damage", description: "", amount_claimed: "" }))}>Record claim</button>
      </details>
    </div>
  );
}

export function ClaimCard({ c, busy, run }: { c: any; busy: boolean; run: (name: string, fn: () => Promise<any>, ok?: (r: any) => string) => Promise<boolean> }) {
  // Approving asks for an amount and denying for a reason, in the card itself: a pop-up question box is not available everywhere (the desktop app has none).
  const [ask, setAsk] = useState<"" | "approve" | "deny">("");
  const [value, setValue] = useState("");
  const decide = (body: any, said: string) => run("k" + c.id, () => api(`/api/claims/${c.id}/decide`, { body }), () => said);
  const open = (what: "approve" | "deny") => { setAsk(what); setValue(what === "approve" ? String(c.amount_claimed) : ""); };
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const ok = ask === "approve" ? await decide({ action: "approve", amount_settled: value }, "Claim approved.") : await decide({ action: "deny", resolution: value.trim() }, "Claim denied.");
    if (ok) setAsk("");
  };
  return (
    <div className="panel flat" style={{ padding: 12, marginBottom: 8 }}>
      <div className="row between wrap"><b>{c.number} · {c.kind_label}{c.order ? ` · ${c.order}` : ""}</b><span className={"chip " + CLAIM_TONE[c.status]}>{CLAIM_WORD[c.status]}</span></div>
      <div className="small ink2" style={{ margin: "4px 0" }}>{c.description}</div>
      <div className="tiny muted">Claimed {money(c.amount_claimed, 2)}{c.amount_settled > 0 ? ` · settled at ${money(c.amount_settled, 2)}` : ""} · filed {fmtT(c.ts)} by {c.filed_role === "customer" ? "the customer" : c.filed_by}{c.customer ? ` · ${c.customer}` : ""}{c.resolution ? ` · ${c.resolution}` : ""}</div>
      {(c.status === "open" || c.status === "approved") && !ask && (
        <div className="row wrap" style={{ gap: 6, marginTop: 8 }}>
          {c.status === "open" && <button className="btn sm primary" disabled={busy} onClick={() => open("approve")}>Approve</button>}
          {c.status === "open" && <button className="btn sm" disabled={busy} onClick={() => open("deny")}>Deny</button>}
          {c.status === "approved" && <button className="btn sm primary" disabled={busy} onClick={() => window.confirm(`Mark ${c.number} paid? ${money(c.amount_settled, 2)} is added to the cost of the load.`) && decide({ action: "pay" }, "Claim paid.")}>Mark paid</button>}
        </div>
      )}
      {ask && (
        <form onSubmit={submit} data-claim-ask={ask} style={{ marginTop: 8 }}>
          <label className="field" style={{ marginBottom: 8 }}>
            <span>{ask === "approve" ? `How much will you pay? The customer claimed ${money(c.amount_claimed, 2)}.` : "Why is it denied? The customer sees this reason."}</span>
            {ask === "approve"
              ? <input type="number" min={0} step="0.01" required autoFocus value={value} onChange={(e) => setValue(e.target.value)} />
              : <input type="text" required autoFocus maxLength={300} value={value} onChange={(e) => setValue(e.target.value)} />}
          </label>
          <div className="row wrap" style={{ gap: 6 }}>
            <button className="btn sm primary" disabled={busy || !value.trim()}>{ask === "approve" ? "Approve claim" : "Deny claim"}</button>
            <button type="button" className="btn sm" disabled={busy} onClick={() => setAsk("")}>Cancel</button>
          </div>
        </form>
      )}
    </div>
  );
}

/** Customer: the files, paperwork details and claims for one of its own shipments. */
export function ShipmentDocuments({ shipmentId, onChange }: { shipmentId: string | number; onChange?: () => void }) {
  const { data: d, reload } = usePortal<any>(`/api/portal/shipments/${shipmentId}/paperwork`, 10000);
  const [kind, setKind] = useState("other");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null);
  const [claim, setClaim] = useState<any>({ kind: "damage", description: "", amount_claimed: "" });
  if (!d) return null;
  const upload = async (files: File[]) => {
    setBusy(true);
    const errs: string[] = [];
    let n = 0;
    for (const f of files) {
      try {
        await sendFile(`/api/portal/shipments/${shipmentId}/files`, f, { kind });
        n++;
      } catch (e: any) {
        errs.push(`${f.name}: ${e.message}`);
      }
    }
    setMsg(errs.length ? { text: errs.join(" "), bad: true } : { text: n === 1 ? "Your file is stored with this shipment. The carrier can see it too." : `${n} files stored with this shipment. The carrier can see them too.` });
    reload();
    onChange?.();
    setBusy(false);
  };
  const remove = async (f: any) => {
    if (!window.confirm(`Remove ${f.filename}? This cannot be undone.`)) return;
    try {
      await papi(`/api/portal/files/${f.id}`, { method: "DELETE" });
      setMsg({ text: `${f.filename} removed.` });
      reload();
    } catch (e: any) { setMsg({ text: e.message, bad: true }); }
  };
  const sendClaim = async () => {
    try {
      const r = await papi(`/api/portal/shipments/${shipmentId}/claims`, { body: claim });
      setMsg({ text: `Claim ${r.number} is filed. The carrier will review it and you will see the decision here.` });
      setClaim({ kind: "damage", description: "", amount_claimed: "" });
      reload();
    } catch (e: any) { setMsg({ text: e.message, bad: true }); }
  };
  return (
    <div className="grid g2 stack" style={{ marginTop: 14 }} data-shipment-documents>
      <div className="panel">
        <div className="ph"><h3>Files for this shipment</h3><span className="small muted">{d.files.length ? `${d.files.length} stored` : ""}</span></div>
        <div className="pb">
          {msg && <div className={"note " + (msg.bad ? "bad" : "good")} style={{ marginBottom: 10 }} role="status">{msg.text}</div>}
          {d.files.length > 0 ? (
            <div className="scroll" style={{ marginBottom: 12 }}><table><tbody>
              {d.files.map((f: any) => (
                <FileRow key={f.id} f={f} base="/api/portal/files" onError={(m) => setMsg({ text: m, bad: true })}>
                  {f.can_delete && <><button className="btn sm" onClick={() => remove(f)}>Remove</button>{" "}</>}
                </FileRow>
              ))}
            </tbody></table></div>
          ) : <p className="small muted" style={{ marginTop: 0 }}>Nothing is stored yet. Add your purchase order, packing list, photos or anything else the carrier should have. Signed paperwork the carrier shares with you appears here too.</p>}
          <label className="field" style={{ marginBottom: 8, maxWidth: 280 }}><span>What you are adding</span>
            <select value={kind} onChange={(e) => setKind(e.target.value)}>{d.file_kinds.map((k: any) => <option key={k.code} value={k.code}>{k.label}</option>)}</select></label>
          <Dropzone onFiles={upload} busy={busy} hint={<>PDF, photos, Excel, Word, CSV or text, up to {d.limits.file_mb} MB each. Only you and the carrier can open them.</>} />
        </div>
      </div>
      <div className="panel">
        <div className="ph"><h3>Paperwork and claims</h3></div>
        <div className="pb">
          {d.paperwork.length > 0 ? (
            <dl className="kv" style={{ marginBottom: 12 }}>
              {d.paperwork.map((p: any) => <span key={p.label} style={{ display: "contents" }}><dt title={p.help}>{p.label}</dt><dd>{p.kind === "datetime" ? fmtT(p.value, "full") : p.kind === "number" && p.label.includes("$") ? money(p.value, 2) : String(p.value)}</dd></span>)}
            </dl>
          ) : <p className="small muted" style={{ marginTop: 0 }}>The carrier has not entered details from the paperwork yet. They usually follow delivery.</p>}
          {d.charges.length > 0 && (
            <>
              <div className="eyebrow" style={{ margin: "4px 0 6px" }}>Extra charges on this shipment</div>
              <table style={{ marginBottom: 12 }}><tbody>
                {d.charges.map((c: any, i: number) => <tr key={i}><td style={{ whiteSpace: "normal" }}>{c.label}<div className="tiny muted">{c.help}</div></td><td className="num mono">{money(c.amount, 2)}</td></tr>)}
              </tbody></table>
            </>
          )}
          {d.claims.map((c: any) => (
            <div key={c.id} className="panel flat" style={{ padding: 12, marginBottom: 8 }}>
              <div className="row between wrap"><b>Claim {c.number} · {c.kind_label}</b><span className={"chip " + CLAIM_TONE[c.status]}>{CLAIM_WORD[c.status]}</span></div>
              <div className="small ink2" style={{ margin: "4px 0" }}>{c.description}</div>
              <div className="tiny muted">You claimed {money(c.amount_claimed, 2)}{c.amount_settled > 0 ? ` · the carrier ${c.status === "paid" ? "paid" : "will pay"} ${money(c.amount_settled, 2)}` : ""}{c.resolution ? ` · ${c.resolution}` : ""}</div>
            </div>
          ))}
          {d.can_claim && (
            <details className="fmt" style={{ borderTop: 0, paddingTop: 0 }}>
              <summary className="small">Something arrived damaged, short or not at all? File a claim</summary>
              <div className="grid g2">
                <label className="field"><span>What went wrong</span><select value={claim.kind} onChange={(e) => setClaim({ ...claim, kind: e.target.value })}>{d.claim_kinds.map((k: any) => <option key={k.code} value={k.code}>{k.label}</option>)}</select></label>
                <label className="field"><span>Amount you are claiming, $</span><input type="number" min={0} step="0.01" value={claim.amount_claimed} onChange={(e) => setClaim({ ...claim, amount_claimed: e.target.value })} /></label>
                <label className="field" style={{ gridColumn: "1/-1" }}><span>What happened</span><textarea rows={3} value={claim.description} placeholder="Which pieces, what condition, what the driver and receiver noted" onChange={(e) => setClaim({ ...claim, description: e.target.value })} /></label>
              </div>
              <p className="tiny muted" style={{ margin: "8px 0" }}>Add photos and the signed delivery receipt as files on the left. They make a claim much quicker to settle.</p>
              <button className="btn" disabled={!(Number(claim.amount_claimed) > 0) || claim.description.trim().length < 5} onClick={sendClaim}>File claim</button>
            </details>
          )}
        </div>
      </div>
    </div>
  );
}
