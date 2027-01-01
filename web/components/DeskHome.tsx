"use client";
import Link from "next/link";
import { useState } from "react";
import { STAGE_LABEL, api, fmtT, money, num, parseT, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import { useDetail } from "./details";
import EventFeed from "./EventFeed";
import { HomeHead } from "./HomeHead";
import LiveMap from "./LiveMap";
import TruckPanel, { useTruck } from "./TruckPanel";
import { Chip, Loading, Tile } from "./ui";
import WorkQueue, { type QueueItem } from "./WorkQueue";

/** One value in a home list. The server says what it is; this screen formats it the way every other screen does. */
type Cell = string | number | null | { t: string } | { money: number; cents?: boolean } | { pct: number; digits?: number } | { status: string; stage?: string };
type Row = { cells: Cell[]; order_id?: number; href?: string; flag?: { label: string; tone: string }; action?: { label: string; post: string; done: string } };
type List = { key: string; title: string; note: string; href: string; more: string; empty: string; total: number; columns: { label: string; num: boolean }[]; rows: Row[] };
export type HomeData = {
  desk: string; label: string; title: string; lead: string; now: string; map: boolean; tower: boolean;
  queue: QueueItem[];
  tiles: { label: string; value: string | number; unit: string; sub: string; term: string }[];
  lists: List[];
  shortcuts: { label: string; href: string; hint: string }[];
};

/** A time within the week reads as "Wed 09:45"; further off, the weekday alone would mislead, so it shows the date. */
function when(t: string, now: string) {
  const a = parseT(t), b = parseT(now);
  return a && b && Math.abs(a.getTime() - b.getTime()) > 6 * 86400000 ? fmtT(t, "day") : fmtT(t);
}

function CellView({ c, now }: { c: Cell; now: string }) {
  if (c == null || c === "") return null;
  if (typeof c === "number") return <>{num(c)}</>;
  if (typeof c === "string") return <>{c}</>;
  if ("t" in c) return <>{when(c.t, now)}</>;
  if ("money" in c) return <>{money(c.money, c.cents ? 2 : 0)}</>;
  if ("pct" in c) return <>{c.pct.toFixed(c.digits ?? 0)}%</>;
  return <><Chip s={c.status} />{c.stage && STAGE_LABEL[c.stage] && <div className="tiny muted">{STAGE_LABEL[c.stage]}</div>}</>;
}

const isTime = (c: Cell) => !!c && typeof c === "object" && "t" in c;

function ListPanel({ list, now, openOrder, onChanged }: { list: List; now: string; openOrder: (id: number) => void; onChanged: () => void }) {
  const { toast, refresh } = useLive();
  const [busy, setBusy] = useState("");
  const extra = list.rows.some((r) => r.flag || r.action);
  const run = async (a: NonNullable<Row["action"]>) => {
    setBusy(a.post);
    try {
      await api(a.post, { body: {} });
      toast(a.done);
      onChanged();
      refresh();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  return (
    <div className={"panel homelist" + (list.columns.length + (extra ? 1 : 0) > 4 ? " wide" : "")} data-list={list.key}>
      <div className="ph"><div className="grow"><h3>{list.title}</h3><div className="small muted">{list.note}</div></div><Link href={list.href} className="pill sm">{list.more}</Link></div>
      {list.rows.length === 0 ? <div className="empty">{list.empty}</div> : (
        <div className="scroll">
          <table className="hometable">
            <thead><tr>{list.columns.map((c) => <th key={c.label} className={c.num ? "num" : undefined}>{c.label}</th>)}{extra && <th />}</tr></thead>
            <tbody>{list.rows.map((r, i) => (
              <tr key={i}>
                {r.cells.map((c, j) => (
                  <td key={j} data-label={j ? list.columns[j]?.label : undefined} className={[list.columns[j]?.num ? "num" : isTime(c) ? "mono nowrap" : "", c == null || c === "" ? "blank" : ""].join(" ").trim() || undefined}>
                    {j === 0 && r.order_id ? <button className="linkish" onClick={() => openOrder(r.order_id!)} title="Open this order"><CellView c={c} now={now} /></button>
                      : j === 0 && r.href ? <Link href={r.href} className="linkish"><CellView c={c} now={now} /></Link> : <CellView c={c} now={now} />}
                  </td>))}
                {extra && (
                  <td className={"rowend" + (r.flag || r.action ? "" : " blank")}>
                    {r.flag && <span className={"chip " + r.flag.tone}>{r.flag.label}</span>}
                    {r.action && <button className="pill sm" disabled={!!busy} onClick={() => run(r.action!)}>{busy === r.action.post ? "Working" : r.action.label}</button>}
                  </td>)}
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {list.total > list.rows.length && <div className="listmore">Showing {list.rows.length} of {num(list.total)}. <Link href={list.href} className="linkish">{list.more}</Link></div>}
    </div>
  );
}

/** One desk's home: work waiting, the numbers that desk watches, the lists it works from and its usual screens. */
export default function DeskHome({ desk }: { desk: string }) {
  const { data, error, reload } = useApi<HomeData>(`/api/home?desk=${desk}`, 5000);
  const { trucks, signals, events, meta, sim } = useLive();
  const detail = useDetail();
  const [selTruck, setSelTruck] = useState<number | null>(null);
  const { truck, trip, route } = useTruck(trucks, selTruck);
  if (!data || data.desk !== desk) return <div className="page"><Loading error={error} /></div>;
  const lists = data.lists.map((l) => <ListPanel key={l.key} list={l} now={data.now} openOrder={detail.openOrder} onChanged={reload} />);
  return (
    <div className="page">
      <HomeHead desk={desk} title={data.title} lead={data.lead} />
      <WorkQueue items={data.queue} />
      <div className={"grid g" + Math.min(6, data.tiles.length)} style={{ marginBottom: 14 }}>
        {data.tiles.map((t) => <Tile key={t.label} label={t.label} term={t.term || undefined} value={t.value} unit={t.unit || undefined} sub={t.sub} />)}
      </div>
      {data.map ? (
        <div className="grid split">
          <div className="grid">
            <LiveMap trucks={trucks} signals={signals.filter((s) => !s.label.includes("rush hour"))} terminals={meta?.terminals || []} selected={selTruck}
              onSelect={(t) => setSelTruck(t?.id ?? null)} route={route} height="min(52vh, 480px)" tickMs={sim?.running ? 500 : 300} />
            {truck && <TruckPanel truck={truck} trip={trip} onClear={() => setSelTruck(null)} openTrip={detail.openTrip} />}
            <div className="panel">
              <div className="ph"><div className="grow"><h3>What just happened</h3><div className="small muted">Click a truck on the map, or a line here, to open it</div></div><Link href="/tower" className="pill sm">Control tower</Link></div>
              <EventFeed events={events} limit={12} maxHeight={300} openOrder={detail.openOrder} openTrip={detail.openTrip} />
            </div>
          </div>
          <div className="grid">{lists}</div>
        </div>
      ) : <div className={"grid " + (lists.length > 1 ? "g2 homelists" : "")}>{lists}</div>}
      <nav className="homeshort" aria-label="Screens this desk uses most">
        <div className="eyebrow">Screens this desk uses most</div>
        <div className="homeshortitems">
          {data.shortcuts.map((s) => <Link key={s.label} href={s.href} className="homeshortitem"><b>{s.label}</b><small>{s.hint}</small></Link>)}
        </div>
      </nav>
      {detail.node}
    </div>
  );
}
