"use client";
import { BarList, Columns, LineChart, Legend } from "@/components/charts";
import { useDetail } from "@/components/details";
import EtaAccuracy from "@/components/EtaAccuracy";
import { Loading, Term, Tile } from "@/components/ui";
import { num, useApi } from "@/lib/api";

const CAUSE: Record<string, string> = { traffic: "Traffic", accident: "Accident", weather: "Weather", closure: "Road closure", breakdown: "Breakdown", dock_delay: "Dock delay", planning: "Tight plan", hos: "Driver hours", shipper: "Late at the shipper", capacity: "No truck free", dock: "Slow dock", "partner carrier": "Partner carrier" };

function OnTimeTable({ rows, name }: { rows: any[]; name: string }) {
  if (!rows.length) return <div className="empty">Nothing delivered yet. Run the simulation for a day.</div>;
  return (
    <table>
      <thead><tr><th>{name}</th><th className="num">Delivered</th><th className="num">Late</th><th className="num">On time %</th><th className="num">Pickup on time %</th><th className="num">Avg late, h</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.key}><td>{r.key}</td><td className="num">{r.orders}</td><td className="num">{r.late || ""}</td>
        <td className="num" style={r.on_time_pct < 90 ? { color: "var(--bad2)" } : r.on_time_pct < 96 ? { color: "var(--warn2)" } : undefined}>{num(r.on_time_pct, 1)}</td><td className="num">{num(r.pickup_on_time_pct, 1)}</td><td className="num">{r.avg_late_h || ""}</td></tr>)}</tbody>
    </table>
  );
}

export default function Service() {
  const { data, error } = useApi<any>("/api/analytics/service", 8000);
  const daily = useApi<any[]>("/api/analytics/daily", 8000);
  const detail = useDetail();
  if (!data) return <div className="page"><Loading error={error} /></div>;
  const days = (daily.data || []).filter((d) => d.delivered > 0);
  return (
    <div className="page">
      <div className="pagehead"><div className="grow"><h1>Service</h1><p>Did freight arrive inside the window the customer was promised? <Term t="OTD">On-time delivery</Term> is the number carriers are judged on, so every late order is traced to its cause.</p></div></div>
      <div className="grid g6" style={{ marginBottom: 14 }}>
        <Tile label="On-time delivery" term="OTD" value={num(data.delivery_on_time_pct, 1)} unit="%" sub={`${data.delivered} delivered`} />
        <Tile label="On-time pickup" value={num(data.pickup_on_time_pct, 1)} unit="%" sub={`${data.picked_up} picked up`} />
        <Tile label="Late deliveries" value={data.late} />
        <Tile label="Handed to partners" term="Brokering a load" value={data.brokered} sub={`${data.brokered_late} of them late · ${data.declined} loads turned down`} />
        <Tile label="Most common cause" value={data.causes[0] ? CAUSE[data.causes[0].cause] || data.causes[0].cause : "None"} sub={data.causes[0] ? `${data.causes[0].orders} late orders` : "no late orders yet"} />
        <Tile label="Key accounts on time" value={data.by_priority.find((r: any) => r.key === "Key account") ? num(data.by_priority.find((r: any) => r.key === "Key account").on_time_pct, 1) : "n/a"} unit={data.by_priority.find((r: any) => r.key === "Key account") ? "%" : ""} />
      </div>
      <div className="grid g2">
        <div className="panel"><div className="ph"><h3>On-time delivery by day</h3><Legend items={[{ label: "On time %", color: "var(--s1)" }]} /></div><div className="pb"><LineChart data={days.map((d) => ({ label: d.label, values: [d.on_time_pct] }))} series={["On time %"]} yMax={100} fmt={(v) => num(v, 0) + "%"} /></div></div>
        <div className="panel"><div className="ph"><h3>Deliveries by day</h3></div><div className="pb"><Columns data={(daily.data || []).map((d) => ({ label: d.label, value: d.delivered }))} name="Delivered" fmt={(v) => num(v)} /></div></div>
        <div className="panel"><div className="ph"><h3>Why orders were late</h3></div><div className="pb"><BarList rows={data.causes.map((c: any) => ({ label: CAUSE[c.cause] || c.cause, value: c.orders }))} fmt={(v) => num(v)} color="var(--s2)" /></div></div>
        <div className="panel"><div className="ph"><h3>How late</h3></div><div className="pb"><BarList rows={data.late_distribution.map((c: any) => ({ label: c.label, value: c.orders }))} fmt={(v) => num(v)} color="var(--s4)" /></div></div>
        <div className="panel"><div className="ph"><h3>By mode and account tier</h3></div><OnTimeTable rows={[...data.by_mode, ...data.by_priority]} name="Group" /></div>
        <div className="panel"><div className="ph"><h3>By LTL delivery terminal</h3></div><OnTimeTable rows={data.by_terminal} name="Terminal" /></div>
        <div className="panel"><div className="ph"><h3>By customer</h3></div><div className="scroll" style={{ maxHeight: 380 }}><OnTimeTable rows={data.by_customer} name="Customer" /></div></div>
        <div className="panel"><div className="ph"><h3>By lane</h3></div><div className="scroll" style={{ maxHeight: 380 }}><OnTimeTable rows={data.by_lane} name="Lane" /></div></div>
      </div>
      <div className="panel" style={{ marginTop: 14 }}>
        <div className="ph"><h3>Latest deliveries that missed their window</h3></div>
        {data.worst.length === 0 ? <div className="empty">No late deliveries.</div> : (
          <table>
            <thead><tr><th>Order</th><th>Customer</th><th>Destination</th><th className="num">Hours late</th><th>Cause</th></tr></thead>
            <tbody>{data.worst.map((o: any) => <tr key={o.id} className="click" onClick={() => detail.openOrder(o.id)}><td className="mono">{o.number} <span className="chip">{o.mode}</span></td><td>{o.customer}</td><td>{o.dest}</td><td className="num">{o.late_h}</td><td>{CAUSE[o.cause] || o.cause}</td></tr>)}</tbody>
          </table>
        )}
      </div>
      <EtaAccuracy />
      {detail.node}
    </div>
  );
}
