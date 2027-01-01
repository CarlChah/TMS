"use client";
import QRCode from "qrcode";
import { useEffect, useRef, useState } from "react";
import { DESKTOP, api, apiBase, authHeaders, fmtT, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import { Drawer, Loading } from "./ui";

/** A picture from the API. An image element cannot send the sign-in, so the file is fetched with it and shown from memory. */
function DocThumb({ id, label, base }: { id: number; label: string; base: string }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let url = "";
    let gone = false;
    fetch(`${apiBase()}${base}/${id}`, { headers: authHeaders(), cache: "force-cache" })
      .then((r) => (r.ok ? r.blob() : Promise.reject()))
      .then((b) => {
        if (gone) return;
        url = URL.createObjectURL(b);
        setSrc(url);
      })
      .catch(() => {});
    return () => {
      gone = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, base]);
  const style = { width: 64, height: 48, objectFit: "cover" as const, borderRadius: 6, border: "1px solid var(--line2)", background: "#f4f3ef", display: "block" };
  if (!src) return <span style={style} aria-label={label} />;
  return <a href={src} target="_blank" rel="noopener noreferrer" title={label}><img src={src} alt={label} style={style} /></a>;
}

/** Pictures a driver captured, each opened full size in a new tab. */
export function DocThumbs({ docs, base = "/api/documents" }: { docs?: { id: number; kind: string }[]; base?: string }) {
  if (!docs?.length) return null;
  return (
    <span className="row wrap" style={{ gap: 6, marginTop: 6 }}>
      {docs.map((d) => <DocThumb key={d.id} id={d.id} base={base} label={d.kind === "signature" ? "Receiver's signature" : "Photo taken at the dock"} />)}
    </span>
  );
}

/** What the dispatch office sees of one driver's phone: sign-in, messages and pictures. */
export function DriverPhone({ id, onClose }: { id: number; onClose: () => void }) {
  const { data, error, reload } = useApi<any>(`/api/fleet/drivers/${id}/phone`, 4000);
  const { toast } = useLive();
  const [issued, setIssued] = useState<{ code: string; pin: string; company: string } | null>(null);
  const [qr, setQr] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const link = issued ? `${window.location.origin}/driver?c=${encodeURIComponent(issued.company)}&code=${encodeURIComponent(issued.code)}#pin=${issued.pin}` : "";
  useEffect(() => {
    if (!link) { setQr(""); return; }
    QRCode.toDataURL(link, { margin: 2, width: 232, color: { dark: "#0c0d0f", light: "#f4f3ef" } }).then(setQr).catch(() => setQr(""));
  }, [link]);
  const n = data?.messages?.length || 0;
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [n]);
  const issue = async () => {
    if (data?.access?.active && !window.confirm("Give this driver a new PIN? The PIN they have now stops working and their phone is signed out.")) return;
    setBusy(true);
    try { setIssued(await api(`/api/fleet/drivers/${id}/phone-access`, { method: "POST" })); reload(); } catch (e: any) { toast(e.message, true); }
    setBusy(false);
  };
  const revoke = async () => {
    if (!window.confirm("Remove phone access? The driver's phone is signed out until you issue a new PIN.")) return;
    try { await api(`/api/fleet/drivers/${id}/phone-access`, { method: "DELETE" }); setIssued(null); reload(); toast("Phone access removed."); } catch (e: any) { toast(e.message, true); }
  };
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    try { await api(`/api/fleet/drivers/${id}/messages`, { body: { body: text.trim() } }); setText(""); reload(); } catch (x: any) { toast(x.message, true); }
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(link); toast("Link copied."); } catch { toast("Copy the link from the box.", true); }
  };
  const local = typeof window !== "undefined" && /^(localhost|127\.|\[::1\])/.test(window.location.hostname);
  return (
    <Drawer title={data ? `${data.driver.name}'s phone` : "Driver's phone"} onClose={onClose}>
      {!data ? <Loading error={error} /> : (
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          <section>
            <h3>Phone access</h3>
            <p className="small muted" style={{ margin: "4px 0 10px" }}>The driver opens a web page on their phone, with nothing to install, and sees only their own trips, hours, pay and messages. They sign in with their driver code and a PIN you issue here.</p>
            {issued ? (
              <div className="panel flat" style={{ padding: 14 }}>
                <div className="row wrap" style={{ alignItems: "flex-start", gap: 16 }}>
                  {qr && <img src={qr} width={116} height={116} alt="QR code that opens the driver's sign-in link" style={{ borderRadius: 8 }} />}
                  <div className="grow" style={{ minWidth: 200 }}>
                    <dl className="kv" style={{ gridTemplateColumns: "100px 1fr" }}>
                      <dt>Driver code</dt><dd className="mono">{issued.code}</dd>
                      <dt>PIN</dt><dd className="mono" style={{ fontSize: 18, letterSpacing: ".12em" }}>{issued.pin}</dd>
                    </dl>
                    <p className="small muted" style={{ margin: "8px 0" }}>Scan the code with the phone&apos;s camera, or send the link. The PIN is shown only now; issue a new one if it is lost.</p>
                    <div className="row wrap" style={{ gap: 6 }}>
                      <button className="btn sm" onClick={copy}>Copy link</button>
                    </div>
                  </div>
                </div>
                <input type="text" readOnly value={link} onFocus={(e) => e.currentTarget.select()} aria-label="Sign-in link" style={{ width: "100%", marginTop: 10, fontSize: 12 }} className="mono" />
                {local && <div className="note warn" style={{ marginTop: 10 }}>{DESKTOP
                  ? <>This is the desktop app, which only this computer can open, so a phone cannot use this link. Use <b>Preview their screen</b> to see the driver&apos;s page here, or run the online version for real phones.</>
                  : <>This address is <span className="mono">localhost</span>, which only this computer can open. For a phone, open the TMS through this computer&apos;s network address, or use the online version, then issue the PIN from there.</>}</div>}
              </div>
            ) : (
              <div className="small">
                {data.access.active ? <>A PIN is active{data.access.last_seen ? <>, and the phone was last used {new Date(data.access.last_seen + "Z").toLocaleString()}.</> : <>. The driver has not signed in yet.</>}</> : "No phone access yet."}
              </div>
            )}
            <div className="row wrap" style={{ gap: 6, marginTop: 10 }}>
              <button className={"btn sm " + (data.access.active || issued ? "" : "primary")} disabled={busy} onClick={issue}>{data.access.active || issued ? "Issue a new PIN" : "Issue a PIN"}</button>
              {(data.access.active || issued) && <button className="btn sm" onClick={revoke}>Remove access</button>}
              <a className="btn sm" href={`/driver?driver_id=${id}`} target="_blank" rel="noopener noreferrer" title="See what this driver sees, without a PIN">Preview their screen</a>
            </div>
            {data.driver.hands_on && <div className="note" style={{ marginTop: 10 }}>This driver confirms each stop on the phone, so their truck waits on the dock until they do (up to 4 hours).</div>}
          </section>
          <section>
            <h3>Messages</h3>
            <div style={{ display: "flex", flexDirection: "column", gap: 6, margin: "8px 0", maxHeight: 300, overflow: "auto" }}>
              {data.messages.length === 0 && <div className="small muted">Nothing yet. Reports the driver sends from the road also appear here.</div>}
              {data.messages.map((m: any) => (
                <div key={m.id} style={{ alignSelf: m.sender === "dispatch" ? "flex-end" : "flex-start", maxWidth: "86%", padding: "7px 10px", borderRadius: 10, fontSize: 13.5, overflowWrap: "anywhere",
                  border: "1px solid " + (m.kind === "report" ? "rgba(250,178,25,.45)" : "var(--line)"), background: m.sender === "dispatch" ? "rgba(75,146,241,.16)" : "var(--panel2)" }}>
                  {m.kind === "report" && <span className="eyebrow" style={{ display: "block" }}>Report</span>}
                  {m.body}
                  <div className="tiny muted mono">{m.sender === "dispatch" ? "Dispatch" : data.driver.name} · {fmtT(m.ts)}</div>
                </div>
              ))}
              <div ref={end} />
            </div>
            <form className="row" onSubmit={send} style={{ flexWrap: "nowrap" }}>
              <input type="text" className="grow" value={text} maxLength={600} onChange={(e) => setText(e.target.value)} placeholder={`Message ${data.driver.name.split(" ")[0]}`} aria-label="Message the driver" style={{ minWidth: 0 }} />
              <button className="btn primary" disabled={!text.trim()}>Send</button>
            </form>
          </section>
          {data.documents.length > 0 && (
            <section>
              <h3>Recent pictures</h3>
              <div className="row wrap" style={{ gap: 10, marginTop: 8 }}>
                {data.documents.map((x: any) => (
                  <div key={x.id} className="tiny muted" style={{ width: 96 }}>
                    <DocThumbs docs={[x]} />
                    <div style={{ marginTop: 3 }}>{x.kind === "signature" ? "Signature" : "Photo"}{x.stop ? `, ${x.stop}` : ""}</div>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </Drawer>
  );
}
