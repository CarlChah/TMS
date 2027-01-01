"use client";
import Link from "next/link";

export type QueueItem = { key: string; n: number; label: string; hint: string; href: string };

/**
 * A desk's to-do list: everything waiting on a person, each with a count and a link to the screen where it is
 * handled. Commercial systems open on a list like this so the day starts from the exceptions and not from a menu.
 * The items come from the server (`/api/home`), one list per desk; `live` overrides a count the page already
 * knows more freshly, such as open alerts from the live feed.
 */
export default function WorkQueue({ items, live }: { items: QueueItem[] | undefined; live?: Record<string, number> }) {
  const rows = (items || []).map((i) => ({ ...i, n: live?.[i.key] ?? i.n }));
  const waiting = rows.filter((i) => i.n > 0).length;
  return (
    <section className="queue" aria-label="Needs attention" aria-busy={!items}>
      <div className="queuehead">
        <h3>Needs attention</h3>
        <span className="small muted">{!items ? "Checking what is waiting." : waiting ? "Start here. Each one opens the screen where it is handled." : "Nothing is waiting on you."}</span>
      </div>
      <div className="queueitems">
        {rows.map((i) => (
          <Link key={i.key} href={i.href} className="queueitem" data-on={i.n > 0 || undefined} title={i.hint}><span className="n mono">{i.n}</span><span className="l">{i.label}</span></Link>
        ))}
      </div>
    </section>
  );
}
