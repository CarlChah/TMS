"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { api, fmtT } from "@/lib/api";
import { useLive } from "@/lib/live";
import { Term } from "./ui";

const LINKS = [
  ["/", "Control tower"], ["/dispatch", "Dispatch board"], ["/orders", "Orders"], ["/planning", "Planning"], ["/ltl", "LTL network"],
  ["/fleet", "Fleet and drivers"], ["/service", "Service"], ["/finance", "Finance and emissions"], ["/learn", "How it works"],
];
const SPEEDS = [1, 30, 60, 180, 600, 1800];

export default function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const { sim, connected, control, setSetting, openAlerts, refresh, toast } = useLive();
  const [busy, setBusy] = useState(false);
  const reset = async (network?: string) => {
    const net = network || sim?.network || "regional";
    const what = net === "national" ? "the national network (198 tractors coast to coast, about 1,700 orders)" : "the regional network (62 tractors around the Northeast, about 720 orders)";
    if (!window.confirm(`Restart the sample carrier on ${what} from its first morning? Everything that happened in this run is cleared.`)) return;
    setBusy(true);
    try {
      await api("/api/sim/reset", { body: { running: false, network: net } });
      refresh();
      toast("The demo is back at its first morning. Press Run to start the clock.");
      setTimeout(() => window.location.reload(), 600);
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  const step = async (minutes: number) => {
    setBusy(true);
    try {
      await api("/api/sim/step", { body: { minutes } });
      refresh();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  return (
    <>
      <header className="nav">
        <Link href="/" className="brand" aria-label="Harborline TMS home">
          <svg width="26" height="26" viewBox="0 0 64 64" aria-hidden="true">
            <rect width="64" height="64" rx="14" fill="#16171a" />
            <g fill="#4b92f1"><rect x="8" y="26" width="30" height="20" rx="3" /><path d="M40 31h9l7 8v7H40z" /></g>
            <g fill="#ecebe8"><circle cx="18" cy="49" r="5" /><circle cx="47" cy="49" r="5" /></g>
          </svg>
          <span>Harborline <small>TMS</small></span>
        </Link>
        <nav className="navlinks" aria-label="Screens">
          {LINKS.map(([href, label]) => (
            <Link key={href} href={href} className="pill" aria-current={path === href ? "page" : undefined}>
              {label}
              {href === "/" && openAlerts > 0 && <span className="chip warn" style={{ height: 18, padding: "0 6px" }}>{openAlerts}</span>}
            </Link>
          ))}
        </nav>
      </header>
      <div className="simbar" role="region" aria-label="Simulation clock">
        <div className="clock">
          <small>{sim ? `Day ${sim.day} of ${sim.days} · network time` : "Connecting"}</small>
          {sim ? fmtT(sim.now, "full") : "··"}
        </div>
        <button className={"pill " + (sim?.running ? "" : "cta")} onClick={() => control({ running: !sim?.running })} disabled={!sim}>
          {sim?.running ? "Pause" : "Run"}
        </button>
        <div className="seg" role="group" aria-label="Clock speed">
          {SPEEDS.map((s) => (
            <button key={s} className={sim?.speed === s ? "on" : ""} onClick={() => control({ speed: s })} title={`${s} simulated seconds per real second`}>
              {s}×
            </button>
          ))}
        </div>
        <button className="pill sm" onClick={() => step(60)} disabled={busy || !sim} title="Jump the clock forward one hour">+1 h</button>
        <button className="pill sm" onClick={() => step(360)} disabled={busy || !sim} title="Jump the clock forward six hours">+6 h</button>
        <label className="row small" style={{ gap: 6, cursor: "pointer" }}>
          <input type="checkbox" checked={!!sim?.settings?.autopilot} onChange={(e) => setSetting({ autopilot: e.target.checked })} />
          <Term t="Autopilot" />
        </label>
        <label className="row small" style={{ gap: 6, cursor: "pointer" }}>
          <input type="checkbox" checked={!!sim?.settings?.random_signals} onChange={(e) => setSetting({ random_signals: e.target.checked })} />
          <span title="Let the simulator invent traffic, weather, breakdowns and dock delays">Random signals</span>
        </label>
        <label className="row small" style={{ gap: 6, cursor: "pointer" }}>
          <input type="checkbox" checked={sim?.settings?.broker_overflow !== false} onChange={(e) => setSetting({ broker_overflow: e.target.checked })} />
          <Term t="Brokering a load">Partner carriers</Term>
        </label>
        <span className="grow" />
        <span className="row small muted" style={{ gap: 6 }}>
          <i className={"dot " + (connected ? "live" : "off")} /> {connected ? "Live" : "Reconnecting"}
        </span>
        <select className="pillsel" aria-label="Sample network size" title="How big a carrier to simulate: regional is 62 trucks around the Northeast, national is 198 trucks coast to coast. Changing it restarts the sample." value={sim?.network || "regional"} disabled={busy || !sim} onChange={(e) => reset(e.target.value)}>
          <option value="regional">Regional</option>
          <option value="national">National</option>
        </select>
        <button className="pill sm" onClick={() => reset()} disabled={busy} title="Restart the sample from its first morning">Restart</button>
        {sim?.error && <div className="note bad" style={{ flexBasis: "100%" }}>The clock hit a problem and is retrying: {sim.error}</div>}
      </div>
      <main>{children}</main>
    </>
  );
}
