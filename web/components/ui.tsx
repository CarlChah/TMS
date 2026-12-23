"use client";
import { useEffect } from "react";
import { STATUS_LABEL, statusTone } from "@/lib/api";
import { useLive } from "@/lib/live";

/** A freight term with its plain-language meaning on hover. */
export function Term({ t, children }: { t: string; children?: React.ReactNode }) {
  const { tip } = useLive();
  const text = tip(t);
  if (!text) return <span>{children || t}</span>;
  return <span className="term" tabIndex={0} data-tip={text}>{children || t}</span>;
}

export function Chip({ s, label, tone }: { s?: string; label?: string; tone?: string }) {
  const tn = tone ?? (s ? statusTone(s) : "");
  return <span className={"chip " + tn}>{label || (s ? STATUS_LABEL[s] || s : "")}</span>;
}

export function Risk({ risk }: { risk: string }) {
  if (risk === "red") return <span className="chip bad">▲ Late</span>;
  if (risk === "amber") return <span className="chip warn">◆ At risk</span>;
  return <span className="chip good">● On time</span>;
}

export function Tile({ label, value, unit, sub, term }: { label: string; value: React.ReactNode; unit?: string; sub?: React.ReactNode; term?: string }) {
  return (
    <div className="tile">
      <div className="eyebrow">{term ? <Term t={term}>{label}</Term> : label}</div>
      <div className="v">{value}{unit && <small>{unit}</small>}</div>
      {sub != null && <div className="s">{sub}</div>}
    </div>
  );
}

export function Drawer({ title, onClose, children, wide }: { title: React.ReactNode; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" style={wide ? { width: "min(760px,100vw)" } : undefined}>
        <div className="dh">
          <h2 className="grow">{title}</h2>
          <button className="pill sm" onClick={onClose}>Close</button>
        </div>
        <div className="db">{children}</div>
      </aside>
    </>
  );
}

export function Meter({ pct, tone }: { pct: number; tone?: string }) {
  return <div className={"meter " + (tone || "")}><i style={{ width: Math.max(0, Math.min(100, pct)) + "%" }} /></div>;
}

export function Loading({ error, what }: { error?: string; what?: string }) {
  if (error) return <div className="note bad">{error} {error.includes("reach") && "Start the API (see the README), then reload."}</div>;
  return <div className="empty">Loading{what ? " " + what : ""}</div>;
}

export function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(([k, label]) => (
        <button key={k} role="tab" aria-selected={value === k} className={"pill" + (value === k ? " on" : "")} onClick={() => onChange(k)}>{label}</button>
      ))}
    </div>
  );
}
