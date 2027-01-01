"use client";
import { fmtT } from "@/lib/api";

/** What just happened across the carrier, newest first. A line about an order or a trip opens it. */
export default function EventFeed({ events, limit, maxHeight, openOrder, openTrip }: { events: any[]; limit: number; maxHeight: number; openOrder: (id: number) => void; openTrip: (id: number) => void }) {
  return (
    <ul className="feed scroll" style={{ maxHeight }}>
      {events.slice(0, limit).map((e, i) => (
        <li key={i} style={{ cursor: e.entity_id ? "pointer" : undefined }} onClick={() => e.entity_id && (e.entity === "trip" ? openTrip(e.entity_id) : e.entity === "order" ? openOrder(e.entity_id) : null)}>
          <time>{fmtT(e.ts)}</time><span>{e.message}</span>
        </li>
      ))}
      {!events.length && <li><time /> <span className="muted">Press Run to start the day.</span></li>}
    </ul>
  );
}
