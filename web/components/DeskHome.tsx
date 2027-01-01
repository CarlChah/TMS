"use client";
import Link from "next/link";
import { useState } from "react";
import { fmtT, useApi } from "@/lib/api";
import { deskLabel } from "@/lib/desks";
import { useLive } from "@/lib/live";
import { useDetail } from "./details";
import LiveMap from "./LiveMap";
import { Loading, Tile } from "./ui";

type Cell = string | number | { t: string } | null;
type Row = { cells: Cell[]; order_id?: number; href?: string; flag?: string };
type List = { title: string; note: string; href: string; more: string; empty: string; columns: string[]; rows: Row[] };
type HomeData = {
  desk: string; title: string; lead: string; map: boolean;
  queue: { n: number; label: string; hint: string; href: string }[];
  tiles: { label: string; value: string | number; unit: string; sub: string; term: string }[];
  lists: List[];
  shortcuts: { label: string; href: string; hint: string }[];
};

/** The heading every home screen shares: whose home this is, and where to change it. */
export function HomeHead({ desk, title, lead }: { desk: string; title: string; lead: string }) {
  return (
    <div className="pagehead homehead">
      <div className="grow">
        <h1>{title}</h1>
        <p>{lead}</p>
      </div>
      <div className="homedesk">
        <span className="small muted">Home screen</span>
        <b>{deskLabel(desk)}</b>
        <Link href="/homescreen" className="pill sm" title="Choose which desk's home screen you open on">Change</Link>
      </div>
    </div>
  );
}

const show = (c: Cell) => (c && typeof c === "object" ? fmtT(c.t) : c ?? "");
const isNum = (c: Cell) => typeof c === "number" || (typeof c === "string" && /^(from )?[$\d-][\d,.]*( ?(%|h|mi))?$/.test(c));

function ListPanel({ list, openOrder }: { list: List; openOrder: (id: number) => void }) {
  return (
    <div className="panel">
      <div className="ph"><div className="grow"><h3>{list.title}</h3><div className="small muted">{list.note}</div></div><Link href={list.href} className="pill sm">{list.more}</Link></div>
      {list.rows.length === 0 ? <div className="empty">{list.empty}</div> : (
        <div className="pb tight scroll">
          <table className="hometable">
            <thead><tr>{list.columns.map((c, i) => <th key={c} className={isNum(list.rows[0].cells[i]) ? "right" : undefined}>{c}</th>)}</tr></thead>
            <tbody>{list.rows.map((r, i) => (
              <tr key={i}>{r.cells.map((c, j) => (
                <td key={j} className={isNum(c) ? "right mono" : c && typeof c === "object" ? "mono small" : undefined}>
                  {j === 0 && r.order_id ? <button className="linkish" onClick={() => openOrder(r.order_id!)}>{show(c)}</button>
                    : j === 0 && r.href ? <Link href={r.href} className="linkish">{show(c)}</Link> : show(c)}
                  {j === r.cells.length - 1 && r.flag && <> <span className="chip bad">{r.flag}</span></>}
                </td>))}</tr>))}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** One desk's home: work waiting, the numbers that desk watches, the lists it works from and its usual screens. */
export default function DeskHome({ desk }: { desk: string }) {
  const { data, error } = useApi<HomeData>(`/api/home?desk=${desk}`, 5000);
  const { trucks, signals, meta, sim } = useLive();
  const detail = useDetail();
  const [selTruck, setSelTruck] = useState<number | null>(null);
  if (!data || data.desk !== desk) return <div className="page"><Loading error={error} /></div>;
  const waiting = data.queue.filter((q) => q.n > 0).length;
  return (
    <div className="page">
      <HomeHead desk={desk} title={data.title} lead={data.lead} />
      <section className="queue" aria-label="Needs attention">
        <div className="queuehead">
          <h3>Needs attention</h3>
          <span className="small muted">{waiting ? "Start here. Each one opens the screen where it is handled." : "Nothing is waiting on you."}</span>
        </div>
        <div className="queueitems">
          {data.queue.map((q) => (
            <Link key={q.label} href={q.href} className="queueitem" data-on={q.n > 0 || undefined} title={q.hint}><span className="n mono">{q.n}</span><span className="l">{q.label}</span></Link>
          ))}
        </div>
      </section>
      <div className={"grid hometiles g" + Math.min(6, data.tiles.length)} style={{ marginBottom: 14 }}>
        {data.tiles.map((t) => <Tile key={t.label} label={t.label} term={t.term || undefined} value={t.value} unit={t.unit || undefined} sub={t.sub} />)}
      </div>
      <div className={"grid " + (data.map ? "split" : "")}>
        {data.map && (
          <div className="grid">
            <LiveMap trucks={trucks} signals={signals.filter((s) => !s.label.includes("rush hour"))} terminals={meta?.terminals || []} selected={selTruck}
              onSelect={(t) => setSelTruck(t?.id ?? null)} height="min(52vh, 480px)" tickMs={sim?.running ? 500 : 300} />
            <div className="small muted">Every truck, live. <Link href="/tower" className="linkish">Open the control tower</Link> for alerts, signals and the event feed.</div>
          </div>
        )}
        <div className={"grid " + (data.map || data.lists.length < 2 ? "" : "g2 homelists")}>
          {data.lists.map((l) => <ListPanel key={l.title} list={l} openOrder={detail.openOrder} />)}
        </div>
      </div>
      <div className="homeshort">
        <div className="eyebrow">Screens this desk uses most</div>
        <div className="homeshortitems">
          {data.shortcuts.map((s) => <Link key={s.label} href={s.href} className="homeshortitem"><b>{s.label}</b><small>{s.hint}</small></Link>)}
        </div>
      </div>
      {detail.node}
    </div>
  );
}
