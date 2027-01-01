"use client";
import Link from "next/link";
import { useState } from "react";
import { ModelCard } from "@/components/Tex";
import { Loading, Tabs } from "@/components/ui";
import { useApi } from "@/lib/api";

const TOUR: [string, string, string, string][] = [
  ["1", "Watch the network run", "/tower", "Press Run in the bar at the top. Trucks leave Boston and the market yards, pick up, rest when the law says so, and deliver. Speed it up to see a full day in under a minute."],
  ["2", "Break something", "/tower", "On the control tower, inject an accident, a snowstorm or a breakdown. Watch arrival times move, alerts appear with costed fixes, and the autopilot apply the cheap ones."],
  ["3", "Change what 'best' means", "/planning", "Solve the same loads for dollars, then for emissions, then for dollars under a carbon cap. Compare the plans side by side and trace the trade-off curve."],
  ["4", "See the backhauls", "/planning", "Set 'loads chained per truck' to 1 and solve: that is the textbook transportation problem. Set it to 4 and solve again. The difference in empty miles is what backhaul planning is worth."],
  ["5", "Dispatch by hand", "/dispatch", "Drag an unassigned load onto a truck. The board checks the driver's hours and the pickup window, then locks your choice so the optimizer plans around it."],
  ["6", "Follow one shipment", "/orders", "Open an LTL order and read its history: city pickup, dock, overnight linehaul through the hub, delivery, proof of delivery, invoice."],
  ["7", "Read the results", "/finance", "Service shows on-time performance and the cause of every late order. Finance shows margin by customer and lane, driver pay, and what the backhauls saved."],
];

export default function Learn() {
  const gl = useApi<Record<string, string>>("/api/glossary");
  const models = useApi<any>("/api/planning/models");
  const [tab, setTab] = useState("tour");
  const [q, setQ] = useState("");
  const terms = Object.entries(gl.data || {}).filter(([k, v]) => !q || (k + v).toLowerCase().includes(q.toLowerCase())).sort((a, b) => a[0].localeCompare(b[0]));
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow"><h1>Learn</h1><p>A trucking company in plain words: what the screens do, what the freight terms mean, and the mathematics underneath.</p></div>
        <Tabs tabs={[["tour", "Seven-step tour"], ["how", "How it works"], ["glossary", "Glossary"], ["math", "The models"]]} value={tab} onChange={setTab} />
      </div>
      {tab === "tour" && (
        <div className="grid g2">
          {TOUR.map(([n, title, href, text]) => (
            <div className="panel" key={n}><div className="pb">
              <div className="row" style={{ alignItems: "baseline" }}><span className="eyebrow">Step {n}</span><h3 style={{ margin: 0 }}>{title}</h3></div>
              <p className="ink2" style={{ margin: "8px 0 12px" }}>{text}</p>
              <Link className="btn sm" href={href}>Open the screen</Link>
            </div></div>
          ))}
        </div>
      )}
      {tab === "how" && (
        <div className="grid g2">
          <div className="panel"><div className="ph"><h3>The business</h3></div><div className="pb ink2">
            <p style={{ marginTop: 0 }}>GehirnTruckOp is an asset-owned carrier: it owns its trucks and employs its drivers, so an idle truck or an empty mile is money lost. It sells two services.</p>
            <p><b>Full truckload (FTL).</b> One customer buys the whole trailer, door to door. Long-haul sleeper trucks run from New England to Chicago, Columbus, Charlotte, Atlanta, Jacksonville and Dallas. The hard part is the trip home: the planner looks for a paying load near each delivery so the truck does not come back empty.</p>
            <p style={{ marginBottom: 0 }}><b>Less than truckload (LTL).</b> Many small shipments share a trailer. City trucks collect them by day, trailers move between six northeast terminals overnight, and city trucks deliver the next morning. The hard part is filling trailers: small lanes are combined through the Boston hub.</p>
          </div></div>
          <div className="panel"><div className="ph"><h3>The plan and the road</h3></div><div className="pb ink2">
            <p style={{ marginTop: 0 }}><b>Planning</b> decides which truck hauls which loads, in what order, under the goal you choose: dollars, emissions, service, empty miles or driver time at home.</p>
            <p><b>Live operations</b> moves the clock. Every truck follows the highway network at the speed traffic allows. Signals (rush hours, accidents, storms, closures, breakdowns, slow docks) arrive through one interface, which is simulated now and can be swapped for Google Maps traffic later.</p>
            <p style={{ marginBottom: 0 }}><b>Exceptions</b> close the loop. When a truck will miss a window, the system raises an alert with costed options: reschedule the appointment, hand the load to another truck, or send a rescue truck. On autopilot the cheap fixes are applied for you and logged.</p>
          </div></div>
          <div className="panel"><div className="ph"><h3>The rules that make trucking hard</h3></div><div className="pb ink2">
            <p style={{ marginTop: 0 }}><b>Hours of service.</b> A US driver may drive 11 hours inside a 14-hour day, needs a 30-minute break after 8 hours of driving, must then rest 10 hours, and may work 70 hours in 8 days before a 34-hour restart. Every plan and every arrival time here respects those clocks.</p>
            <p><b>Windows.</b> Shippers and receivers give appointment windows. Arriving early means waiting; arriving late is a service failure.</p>
            <p style={{ marginBottom: 0 }}><b>Equipment.</b> Refrigerated freight needs a reefer trailer. A trailer holds about 44,000 lb or 26 pallets, whichever fills first.</p>
          </div></div>
          <div className="panel"><div className="ph"><h3>What is simulated</h3></div><div className="pb ink2">
            <p style={{ marginTop: 0 }}>The sample company, its customers, orders, drivers and all signals are generated from a seed, so the same demo replays the same way. Distances come from a real highway graph (Natural Earth, public domain), not straight lines.</p>
            <p style={{ marginBottom: 0 }}>The sample data enters through the same import path as a real company&apos;s spreadsheet. On the <a href="/data">Your data</a> screen you can download the Excel template, upload your own terminals, trucks and orders, and run every screen on them. The sample carrier stays one click away.</p>
          </div></div>
        </div>
      )}
      {tab === "glossary" && (
        <div className="panel">
          <div className="ph"><h3>Freight terms</h3><span className="grow" /><input type="search" placeholder="Search terms" value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 240 }} aria-label="Search glossary" /></div>
          <div className="pb">
            {!gl.data ? <Loading error={gl.error} /> : <div className="grid g2">{terms.map(([k, v]) => <div key={k} style={{ paddingBottom: 10, borderBottom: "1px solid var(--line)" }}><b>{k}</b><div className="small ink2" style={{ marginTop: 3 }}>{v}</div></div>)}</div>}
          </div>
        </div>
      )}
      {tab === "math" && (
        <div style={{ display: "grid", gap: 14 }}>
          {!models.data ? <Loading error={models.error} /> : models.data.models.map((m: any) => <ModelCard key={m.id} m={m} courseUrl={models.data.course_url} />)}
        </div>
      )}
    </div>
  );
}
