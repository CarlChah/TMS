"use client";
import Link from "next/link";
import { useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

/**
 * The dispatcher's to-do list: everything across the system that is waiting on a person, each with a count
 * and a link to the screen where it is handled. Commercial systems open on a list like this so the day starts
 * from the exceptions and not from a menu.
 */
export default function WorkQueue({ overview }: { overview: any }) {
  const { openAlerts } = useLive();
  const { data: paper } = useApi<any>("/api/paperwork/overview?limit=1", 8000);
  const { data: phones } = useApi<Record<string, { unread: number }>>("/api/fleet/phones", 8000);
  const unread = Object.values(phones || {}).reduce((a, p) => a + (p.unread || 0), 0);
  const k = overview || {};
  const items: { n: number; label: string; hint: string; href: string }[] = [
    { n: openAlerts, label: "Alerts to decide", hint: "Late or at-risk loads, breakdowns and driver reports, each with suggested fixes", href: "#alerts" },
    { n: k.unassigned ?? 0, label: "Truckloads with no truck", hint: "Booked contract loads that still need a truck and driver", href: "/dispatch" },
    { n: k.spot_offers ?? 0, label: "Spot offers open", hint: "One-off loads offered on the open market. Take them if they pay, or let them lapse", href: "/orders?status=booked&mode=FTL" },
    { n: k.trucks_down ?? 0, label: "Trucks out of service", hint: "Broken down or in the shop", href: "/fleet" },
    { n: unread, label: "Driver messages unread", hint: "Messages drivers sent from their phones", href: "/fleet?tab=drivers" },
    { n: paper?.totals?.pending_count ?? 0, label: "Extra charges to approve", hint: "Detention, fuel surcharge and other charges waiting for a yes before they are billed", href: "/paperwork" },
    { n: paper?.totals?.open_claims ?? 0, label: "Claims open", hint: "Customers asking to be paid for damaged, short or late freight", href: "/paperwork" },
  ];
  const waiting = items.filter((i) => i.n > 0).length;
  return (
    <section className="queue" aria-label="Needs attention">
      <div className="queuehead">
        <h3>Needs attention</h3>
        <span className="small muted">{waiting ? "Start here. Each one opens the screen where it is handled." : "Nothing is waiting on you."}</span>
      </div>
      <div className="queueitems">
        {items.map((i) => {
          const body = <><span className="n mono">{i.n}</span><span className="l">{i.label}</span></>;
          return i.href.startsWith("#")
            ? <a key={i.label} href={i.href} className="queueitem" data-on={i.n > 0 || undefined} title={i.hint}>{body}</a>
            : <Link key={i.label} href={i.href} className="queueitem" data-on={i.n > 0 || undefined} title={i.hint}>{body}</Link>;
        })}
      </div>
    </section>
  );
}
