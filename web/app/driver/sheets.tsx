"use client";
import { useEffect, useRef, useState } from "react";
import { sendOrQueue, shrink, uid } from "@/lib/driver";

type Done = (msg: string, bad?: boolean) => void;

export function Sheet({ title, onClose, children, footer }: { title: string; onClose: () => void; children: React.ReactNode; footer: React.ReactNode }) {
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, []);
  return (
    <div className="dv-sheet" role="dialog" aria-modal="true" aria-label={title}>
      <header>
        <h2>{title}</h2>
        <button className="dv-btn sm" onClick={onClose}>Cancel</button>
      </header>
      <div className="b">{children}</div>
      <footer>{footer}</footer>
    </div>
  );
}

/** A box to sign in with a finger. Gives back a PNG, or "" while it is empty. */
function SignaturePad({ onChange }: { onChange: (png: string) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const [empty, setEmpty] = useState(true);
  const paper = () => {
    const c = ref.current!;
    const g = c.getContext("2d")!;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.fillStyle = "#f4f3ef";
    g.fillRect(0, 0, c.width, c.height);
  };
  useEffect(() => {
    const c = ref.current!;
    const k = Math.min(2, window.devicePixelRatio || 1);
    c.width = Math.round(c.clientWidth * k);
    c.height = Math.round(c.clientHeight * k);
    paper();
  }, []);
  const at = (e: React.PointerEvent) => {
    const c = ref.current!;
    const r = c.getBoundingClientRect();
    return [((e.clientX - r.left) * c.width) / r.width, ((e.clientY - r.top) * c.height) / r.height];
  };
  const down = (e: React.PointerEvent) => {
    e.preventDefault();
    const c = ref.current!;
    c.setPointerCapture(e.pointerId);
    drawing.current = true;
    const g = c.getContext("2d")!;
    const [x, y] = at(e);
    g.lineWidth = Math.max(2, c.width / 260);
    g.lineCap = g.lineJoin = "round";
    g.strokeStyle = "#16171a";
    g.beginPath();
    g.moveTo(x, y);
    g.lineTo(x + 0.1, y + 0.1);
    g.stroke();
  };
  const move = (e: React.PointerEvent) => {
    if (!drawing.current) return;
    e.preventDefault();
    const g = ref.current!.getContext("2d")!;
    const [x, y] = at(e);
    g.lineTo(x, y);
    g.stroke();
  };
  const up = () => {
    if (!drawing.current) return;
    drawing.current = false;
    setEmpty(false);
    onChange(ref.current!.toDataURL("image/png"));
  };
  const clear = () => { paper(); setEmpty(true); onChange(""); };
  return (
    <div>
      <div className="dv-sign">
        <canvas ref={ref} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} aria-label="Signature box" />
        {empty && <span>Sign here with a finger</span>}
      </div>
      {!empty && <button className="dv-btn sm" style={{ marginTop: 8 }} onClick={clear}>Clear signature</button>}
    </div>
  );
}

const WRONG: [string, string][] = [["none", "Nothing wrong"], ["damage", "Damage"], ["shortage", "Pieces missing"], ["overage", "Extra pieces"]];

/** Confirm a pickup, or capture proof of delivery. */
export function ConfirmSheet({ stop, onClose, done }: { stop: any; onClose: () => void; done: Done }) {
  const delivery = stop.kind === "delivery";
  const [pieces, setPieces] = useState<number>(stop.expected_pieces || 0);
  const [name, setName] = useState("");
  const [seal, setSeal] = useState("");
  const [sig, setSig] = useState("");
  const [photos, setPhotos] = useState<string[]>([]);
  const [wrong, setWrong] = useState("none");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const id = useRef(uid());
  const addPhoto = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    try { const p = await shrink(f); setPhotos((old) => [...old, p].slice(0, 4)); } catch (x: any) { setErr(x.message); }
  };
  const missing = delivery && !name.trim() ? "Type the name of the person who received the freight." : delivery && !sig ? "Ask the receiver to sign in the box." : wrong !== "none" && !note.trim() ? "Describe what is wrong." : "";
  const submit = async () => {
    if (missing) { setErr(missing); return; }
    setBusy(true);
    setErr("");
    try {
      const body = { uid: id.current, pieces, received_by: name.trim(), seal: seal.trim(), signature: sig || undefined, photos, exception: wrong === "none" ? undefined : { type: wrong, note: note.trim() } };
      const r = await sendOrQueue(`/api/driver/stops/${stop.id}/confirm`, body, delivery ? `Proof of delivery, ${stop.name}` : `Pickup at ${stop.name}`);
      done(r.state === "sent" ? (delivery ? "Proof of delivery sent. The office can see it now." : "Pickup confirmed.") : "No signal. Saved on this phone and it will send by itself when you are back in coverage.");
      onClose();
    } catch (x: any) {
      setErr(x.message);
    }
    setBusy(false);
  };
  return (
    <Sheet title={delivery ? "Proof of delivery" : "Confirm pickup"} onClose={onClose}
      footer={<><button className="dv-btn primary full" disabled={busy} onClick={submit}>{busy ? "Sending" : delivery ? "Send proof of delivery" : "Confirm pickup"}</button></>}>
      <div>
        <div className="dv-h">{stop.name}</div>
        <div className="small muted">{stop.orders.map((o: any) => o.number).join(", ") || "No shipment listed"} · paperwork says {stop.expected_pieces} pallets, {stop.expected_weight.toLocaleString("en-US")} lb</div>
      </div>
      <label className="dv-field">
        <span>Pallets {delivery ? "delivered" : "loaded"}</span>
        <div className="dv-step">
          <button type="button" onClick={() => setPieces((p) => Math.max(0, p - 1))} aria-label="One fewer">−</button>
          <input type="number" inputMode="numeric" min={0} max={999} value={pieces} onChange={(e) => setPieces(Math.max(0, Math.min(999, Math.round(+e.target.value || 0))))} />
          <button type="button" onClick={() => setPieces((p) => Math.min(999, p + 1))} aria-label="One more">+</button>
        </div>
        {pieces !== stop.expected_pieces && <em style={{ color: "var(--warn2)" }}>This differs from the paperwork, so the office will be told there is a {pieces < stop.expected_pieces ? "shortage" : "surplus"}.</em>}
      </label>
      {!delivery && (
        <label className="dv-field">
          <span>Seal number (optional)</span>
          <input type="text" value={seal} maxLength={24} onChange={(e) => setSeal(e.target.value)} autoCapitalize="characters" />
          <em>The numbered tag the shipper locks on the trailer doors. If it is unbroken at delivery, nobody opened the trailer on the way.</em>
        </label>
      )}
      {delivery && (
        <>
          <label className="dv-field">
            <span>Received by</span>
            <input type="text" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="Name of the person signing" autoComplete="off" />
          </label>
          <div className="dv-field">
            <span>Their signature</span>
            <SignaturePad onChange={setSig} />
            <em>The signature is the proof of delivery (POD): it lets the office send the invoice.</em>
          </div>
        </>
      )}
      <div className="dv-field">
        <span>Photos (optional, up to 4)</span>
        <div className="dv-photos">
          {photos.map((p, i) => (
            <div className="ph" key={i}><img src={p} alt={`Photo ${i + 1}`} /><button aria-label={`Remove photo ${i + 1}`} onClick={() => setPhotos((old) => old.filter((_, j) => j !== i))}>×</button></div>
          ))}
          {photos.length < 4 && <label>Take a photo<input type="file" accept="image/*" capture="environment" hidden onChange={addPhoto} /></label>}
        </div>
        <em>{delivery ? "The freight on the dock, or the signed paperwork." : "The loaded trailer, or the bill of lading (the shipper's paperwork for the load)."}</em>
      </div>
      <div className="dv-field">
        <span>Anything wrong with the freight?</span>
        <div className="dv-choice">
          {WRONG.map(([k, l]) => <button key={k} type="button" className={k === "none" ? "" : "bad"} aria-pressed={wrong === k} onClick={() => setWrong(k)}>{l}</button>)}
        </div>
        {wrong !== "none" && <textarea value={note} maxLength={400} onChange={(e) => setNote(e.target.value)} placeholder="What is wrong, and on how many pallets?" />}
      </div>
      {err && <div className="note bad" role="alert">{err}</div>}
    </Sheet>
  );
}

const KINDS: [string, string, string][] = [
  ["delay", "Running late", "Traffic, weather or a slow start."],
  ["dock", "Held at the dock", "The shipper or receiver is keeping you waiting."],
  ["breakdown", "Breakdown", "The truck cannot continue. Dispatch arranges a repair or a rescue truck."],
  ["safety", "Safety concern", "Anything unsafe about the load, the site or the road."],
  ["other", "Something else", ""],
];

export function ReportSheet({ onTrip, onClose, done }: { onTrip: boolean; onClose: () => void; done: Done }) {
  const [kind, setKind] = useState("delay");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const id = useRef(uid());
  const needNote = kind === "other" || kind === "safety";
  const submit = async () => {
    if (needNote && !note.trim()) { setErr("Say what is happening."); return; }
    setBusy(true);
    setErr("");
    try {
      const r = await sendOrQueue("/api/driver/report", { type: kind, note: note.trim(), uid: id.current }, "Report to dispatch");
      done(r.state === "sent" ? r.result?.result || "Dispatch has been told." : "No signal. Saved on this phone and it will send by itself when you are back in coverage.");
      onClose();
    } catch (x: any) {
      setErr(x.message);
    }
    setBusy(false);
  };
  const hint = KINDS.find((k) => k[0] === kind)?.[2];
  return (
    <Sheet title="Report a problem" onClose={onClose} footer={<button className={"dv-btn full " + (kind === "breakdown" ? "danger" : "primary")} disabled={busy} onClick={submit}>{busy ? "Sending" : "Tell dispatch"}</button>}>
      <div className="dv-field">
        <span>What is happening?</span>
        <div className="dv-choice">
          {KINDS.filter((k) => onTrip || k[0] !== "breakdown").map(([k, l]) => <button key={k} type="button" className={k === "breakdown" || k === "safety" ? "bad" : ""} aria-pressed={kind === k} onClick={() => setKind(k)}>{l}</button>)}
        </div>
        {hint && <em>{hint}</em>}
      </div>
      <label className="dv-field">
        <span>Details{needNote ? "" : " (optional)"}</span>
        <textarea value={note} maxLength={400} onChange={(e) => setNote(e.target.value)} placeholder={kind === "breakdown" ? "What failed? For example: coolant leak, flat tire." : "A sentence is enough."} />
      </label>
      {err && <div className="note bad" role="alert">{err}</div>}
    </Sheet>
  );
}

export function InspectSheet({ trip, items, unit, onClose, done }: { trip: any; items: string[]; unit: string; onClose: () => void; done: Done }) {
  const [failed, setFailed] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async () => {
    if (failed.length && !note.trim()) { setErr("Describe the defect so the shop knows what to fix."); return; }
    setBusy(true);
    setErr("");
    try {
      const r = await sendOrQueue(`/api/driver/trips/${trip.id}/inspection`, { failed, defects: note.trim() }, `Inspection for ${trip.number}`);
      done(r.state === "queued" ? "No signal. Saved on this phone and it will send by itself." : failed.length ? "Inspection sent. The office has been told about the defect." : "Inspection sent: no defects.");
      onClose();
    } catch (x: any) {
      setErr(x.message);
    }
    setBusy(false);
  };
  return (
    <Sheet title="Pre-trip inspection" onClose={onClose} footer={<button className="dv-btn primary full" disabled={busy} onClick={submit}>{busy ? "Sending" : failed.length ? "Send with defect" : "All good, send"}</button>}>
      <p className="small muted" style={{ margin: 0 }}>Walk round {unit} before rolling and mark anything that is not right. Drivers are required to do this check before every trip; a defect goes straight to the office.</p>
      <div>
        {items.map((it) => {
          const bad = failed.includes(it);
          return (
            <div className="dv-check" key={it}>
              <span>{it}</span>
              <div className="seg" role="group" aria-label={it}>
                <button type="button" className={bad ? "" : "on"} onClick={() => setFailed((f) => f.filter((x) => x !== it))}>OK</button>
                <button type="button" className={bad ? "on bad" : ""} onClick={() => setFailed((f) => (f.includes(it) ? f : [...f, it]))}>Defect</button>
              </div>
            </div>
          );
        })}
      </div>
      {failed.length > 0 && (
        <label className="dv-field">
          <span>What is wrong?</span>
          <textarea value={note} maxLength={400} onChange={(e) => setNote(e.target.value)} placeholder="For example: low tread on the left steer tire." />
        </label>
      )}
      {err && <div className="note bad" role="alert">{err}</div>}
    </Sheet>
  );
}
