"use client";
import { fmtRange, fmtT, money, num, useApi } from "@/lib/api";
import { Term } from "./ui";

/** The truck picked on a live map, and the trip it is on (with its route, for drawing on the map). */
export function useTruck(trucks: any[], selected: number | null) {
  const truck = selected == null ? null : trucks.find((t) => t.id === selected) || null;
  const { data: trip } = useApi<any>(truck?.trip_id ? `/api/trips/${truck.trip_id}` : null, 6000);
  return { truck, trip: truck?.trip_id ? trip : undefined, route: truck && trip?.route?.length ? (trip.route as [number, number][]) : undefined };
}

/** What a picked truck is doing: driver, next stop, arrival time, legal hours left and miles so far. */
export default function TruckPanel({ truck: t, trip, onClear, openTrip }: { truck: any; trip: any; onClear: () => void; openTrip: (id: number) => void }) {
  return (
    <div className="panel">
      <div className="ph">
        <h3>{t.unit}{trip ? ` · ${trip.driver}` : ""}</h3>
        {trip && <button className="btn sm" onClick={() => openTrip(trip.id)}>Open trip {trip.number}</button>}
        <button className="pill sm" onClick={onClear}>Clear</button>
      </div>
      <div className="pb small">
        {trip ? (
          <div className="row wrap" style={{ gap: "6px 22px" }}>
            <span><span className="muted">Next stop</span> {t.next?.name || "none"}</span>
            <span><span className="muted"><Term t="ETA">ETA</Term></span> <span className="mono">{fmtT(t.next?.eta)}</span>{fmtRange(t.next?.eta_lo, t.next?.eta_hi) && <span className="muted" title="8 arrivals in 10 have fallen inside this range, judged from this carrier's own past trips"> · likely {fmtRange(t.next?.eta_lo, t.next?.eta_hi)}</span>}</span>
            <span><span className="muted"><Term t="HOS">Hours left</Term></span> <span className="mono">{trip.hos?.drive_left_h} h driving</span></span>
            <span><span className="muted">Miles so far</span> <span className="mono">{num(trip.loaded_mi)} loaded, {num(trip.empty_mi)} empty</span></span>
            {trip.revenue > 0 && <span><span className="muted">Revenue</span> <span className="mono">{money(trip.revenue)}</span></span>}
          </div>
        ) : <span className="muted">{t.status === "available" ? "Parked and available. No trip assigned." : t.status === "maintenance" ? "In the shop for maintenance." : "Out of service."}</span>}
      </div>
    </div>
  );
}
