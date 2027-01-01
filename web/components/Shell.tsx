"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { DESKTOP, api, fmtT, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLive } from "@/lib/live";
import { useDetail } from "./details";
import JumpTo from "./JumpTo";
import TopNav, { useDismiss } from "./TopNav";

const SPEEDS = [1, 30, 60, 180, 600, 1800];
/** The switches behind "Run settings": setting key, name, and what it does in plain words. */
const SWITCHES: [string, string, string][] = [
  ["autopilot", "Autopilot", "The system plans, dispatches and applies low-cost fixes by itself. Off, a dispatcher approves each step."],
  ["random_signals", "Random signals", "Let the simulator invent traffic, weather, breakdowns and dock delays."],
  ["real_weather", "Real weather", "Also apply the weather alerts in effect right now, from the National Weather Service, in their true outlines on the map."],
  ["broker_overflow", "Partner carriers", "When no truck of ours can reach a contract load in time, hand it to a partner carrier at a quoted price."],
];

export default function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const { me, signOut } = useAuth();
  const { sim, connected, control, setSetting, openAlerts, refresh, toast, meta } = useLive();
  // In the desktop app a guest demo stays on the computer for good, and leaving is the one thing that removes it, so ask first.
  const leave = () => {
    if (DESKTOP && me?.company.guest && !window.confirm("Leave the demo? It is removed from this computer. To keep it, cancel and choose Save to an account first.")) return;
    signOut();
  };
  const realOn = !!sim?.settings?.real_weather;
  const { data: wx } = useApi<any>(realOn ? "/api/weather?outlines=false" : null, 15000);
  // what the switch is doing right now, so nobody has to guess whether it worked
  const wxNote = !realOn ? "" : !wx ? "Switching on." : wx.error ? wx.error + " It will try again by itself."
    : !wx.fetched_at ? "On. Asking the weather service what is in effect now."
    : wx.applied || !wx.outlines_loading ? `On and working: ${wx.applied} real ${wx.applied === 1 ? "alert is" : "alerts are"} slowing roads now, of ${wx.alerts_relevant} in effect that matter to trucks. See the Control tower map.`
    : `On. Loading the outlines of ${wx.alerts_relevant} alerts, about a minute.`;
  const own = meta?.source === "upload"; // a company's uploaded data is loaded, not the sample carrier
  const [busy, setBusy] = useState(false);
  const [searching, setSearching] = useState(false);
  const [setup, setSetup] = useState(false);
  const setupRef = useDismiss(setup, () => setSetup(false));
  const detail = useDetail();
  // Ctrl or Cmd + K opens search from anywhere; so does "/" when the cursor is not in a box.
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement)?.tagName || "");
      if ((e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey)) {
        e.preventDefault();
        setSearching(true);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const reset = async (network?: string) => {
    const net = network || sim?.network || "regional";
    const what = net === "national" ? "the national network (198 tractors coast to coast, about 1,700 orders)" : "the regional network (62 tractors around the Northeast, about 720 orders)";
    const which = own && !network ? meta.company : `the sample carrier on ${what}`;
    if (!window.confirm(`Restart ${which} from its first morning? Everything that happened in this run is cleared. Your account, team and uploaded data stay.`)) return;
    setBusy(true);
    try {
      await api("/api/sim/reset", { body: { running: false, ...(network ? { network } : {}) } });
      refresh();
      toast(`${own ? meta.company : "The demo"} is back at its first morning. Press Run to start the clock.`);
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
        <Link href="/" className="brand" aria-label="GehirnTruckOp TMS home">
          <svg width="26" height="26" viewBox="0 0 64 64" aria-hidden="true">
            <rect width="64" height="64" rx="14" fill="#16171a" />
            <g fill="#4b92f1"><rect x="8" y="26" width="30" height="20" rx="3" /><path d="M40 31h9l7 8v7H40z" /></g>
            <g fill="#ecebe8"><circle cx="18" cy="49" r="5" /><circle cx="47" cy="49" r="5" /></g>
          </svg>
          <span>GehirnTruckOp <small>TMS</small></span>
        </Link>
        <TopNav guest={!!me?.company.guest} alerts={openAlerts} onSearch={() => setSearching(true)} onSignOut={leave} />
        <span className="grow" />
        <div className="acct">
          <span className="who" title={me?.user.email || "Guest demo"}>
            <b>{me?.company.guest ? "Guest demo" : me?.company.name}</b>
            <small>{me?.company.guest ? (DESKTOP ? "kept on this computer" : "not saved to an account") : me?.user.name}{meta?.company ? ` · ${meta.company}` : ""}</small>
          </span>
          {me?.company.guest
            ? <Link href="/signin?mode=create" className="pill sm cta" title="Create an account and keep everything in this demo">Save to an account</Link>
            : <Link href="/team" className="pill sm" aria-current={path === "/team" ? "page" : undefined}>Team</Link>}
          <button className="pill sm signout" onClick={leave}>{me?.company.guest ? "Leave" : "Sign out"}</button>
        </div>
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
        <span className="grow" />
        <span className="row small muted" style={{ gap: 6 }}>
          <i className={"dot " + (connected ? "live" : "off")} /> {connected ? "Live" : "Reconnecting"}
        </span>
        <div className="menu" ref={setupRef}>
          <button className="pill sm menutrigger" aria-haspopup="true" aria-expanded={setup} onClick={() => setSetup(!setup)} title="Autopilot, signals, weather, partner carriers, network size and restart">
            Run settings
            <span className={"chip " + (sim?.settings?.autopilot ? "acc" : "")}>Autopilot {sim?.settings?.autopilot ? "on" : "off"}</span>
            <svg className="caret" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 3.5 5 6.5 8 3.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </button>
          {setup && (
            <div className="menupanel end runsettings" role="group" aria-label="Run settings">
              {SWITCHES.map(([key, label, hint]) => (
                <label key={key} className="switchrow">
                  <input type="checkbox" checked={key === "broker_overflow" ? sim?.settings?.broker_overflow !== false : !!sim?.settings?.[key]} onChange={(e) => setSetting({ [key]: e.target.checked })} />
                  <span><b>{label}</b><small>{hint}</small>{key === "real_weather" && wxNote && <small style={{ color: wx?.error ? "var(--warn2)" : "#cfe1fb" }}>{wxNote}</small>}</span>
                </label>
              ))}
              <div className="switchrow">
                <span><b>Sample network</b><small>Regional is 62 trucks around the Northeast. National is 198 trucks coast to coast. Changing it restarts the sample.</small></span>
                <select className="pillsel" aria-label="Sample network size" value={sim?.network || "regional"} disabled={busy || !sim} onChange={(e) => reset(e.target.value)}>
                  <option value="regional">Regional</option>
                  <option value="national">National</option>
                </select>
              </div>
              <div className="switchrow">
                <span><b>Start over</b><small>Go back to the first morning. Your account, team and uploaded data stay.</small></span>
                <button className="pill sm" onClick={() => reset()} disabled={busy}>Restart</button>
              </div>
            </div>
          )}
        </div>
        {sim?.error && <div className="note bad" style={{ flexBasis: "100%" }}>The clock hit a problem and is retrying: {sim.error}</div>}
      </div>
      <main>{children}</main>
      {searching && <JumpTo guest={!!me?.company.guest} onClose={() => setSearching(false)} openOrder={detail.openOrder} openTrip={detail.openTrip} />}
      {detail.node}
    </>
  );
}
