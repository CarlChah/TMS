"use client";
import Link from "next/link";
import { useState } from "react";
import { Loading } from "@/components/ui";
import { LOCAL_LINK_NOTE, api, fmtT, money, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import { copyText } from "@/lib/portal";

export default function Customers() {
  const { toast } = useLive();
  const { data, error, reload } = useApi<any[]>("/api/portal-admin/customers", 10000);
  const { data: links, reload: reloadLinks } = useApi<any[]>("/api/portal-admin/links", 15000);
  const { data: quotes } = useApi<any[]>("/api/portal-admin/quotes", 10000);
  const [q, setQ] = useState("");
  const [made, setMade] = useState<{ customer: string; url: string } | null>(null);
  const make = async (c: any, open: boolean) => {
    try {
      const r = await api("/api/portal-admin/links", { body: { customer_id: c.id, label: open ? "Opened by staff" : "Portal link" } });
      const url = window.location.origin + r.path;
      setMade({ customer: c.name, url });
      await copyText(url);
      reload();
      reloadLinks();
    } catch (e: any) { toast(e.message, true); }
  };
  const revoke = async (id: number) => {
    try {
      await api(`/api/portal-admin/links/${id}`, { method: "DELETE" });
      reload();
      reloadLinks();
      toast("That link no longer works.");
    } catch (e: any) { toast(e.message, true); }
  };
  const names: Record<number, string> = Object.fromEntries((data || []).map((c) => [c.id, c.name]));
  const rows = (data || []).filter((c) => !q || c.name.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow"><h1>Customers</h1><p>Each customer gets a private portal: it follows its own shipments on a live map, asks for a price, books it and downloads its paperwork. A customer never sees another customer&apos;s freight, or your costs.</p></div>
        <input type="search" placeholder="Find a customer" value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 240 }} aria-label="Find a customer" />
      </div>
      {made && (
        <div className="note good" style={{ marginBottom: 12 }}>
          Portal link for <b>{made.customer}</b>, good for 90 days. It is shown only now, so send it to the customer: <span className="mono" style={{ wordBreak: "break-all" }}>{made.url}</span>{" "}
          <button className="btn sm" onClick={() => copyText(made.url)}>Copy</button>{LOCAL_LINK_NOTE}
        </div>
      )}
      <div className="grid split">
        <div className="panel scroll" style={{ maxHeight: "calc(100vh - 260px)" }}>
          {!data ? <Loading error={error} /> : (
            <table>
              <thead><tr><th>Customer</th><th>Industry</th><th className="num">In progress</th><th className="num">Delivered</th><th className="num">Quotes</th><th className="num">Links</th><th /></tr></thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.id}>
                    <td>{c.name} {c.priority > 1 && <span className="chip">{["", "", "Preferred", "Key account"][c.priority]}</span>}</td><td className="muted">{c.industry}</td>
                    <td className="num">{c.active}</td><td className="num">{c.delivered}</td><td className="num">{c.quotes}</td><td className="num">{c.links}</td>
                    <td className="right nowrap"><Link href={`/portal/quote?as=${c.id}`} className="btn sm primary" style={{ textDecoration: "none" }} title="Price a job for this customer and book it for them">Price a job</Link> <Link href={`/portal?as=${c.id}`} className="btn sm" style={{ textDecoration: "none" }} title="See what this customer sees. You stay signed in as staff.">Open portal</Link> <button className="btn sm" onClick={() => make(c, false)} title="A private link to send to the customer, so they can sign in themselves">Copy link</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="grid">
          <div className="panel">
            <div className="ph"><h3>Prices customers asked for</h3></div>
            <div className="pb tight scroll" style={{ maxHeight: 300 }}>
              {!quotes ? <Loading /> : quotes.length === 0 ? <div className="empty">None yet. They appear here when a customer uses Get a price.</div> : (
                <table><tbody>
                  {quotes.map((x) => (
                    <tr key={x.id}>
                      <td><span className="mono">{x.number}</span> · {x.customer}<div className="tiny muted">{x.origin?.city} to {x.dest?.city} · {fmtT(x.created)}</div></td>
                      <td className="num">{money(Math.min(...x.options.map((o: any) => o.total)))}</td>
                      <td><span className={"chip " + (x.status === "booked" ? "good" : x.status === "open" ? "acc" : "")}>{x.status === "open" ? "held" : x.status}</span></td>
                    </tr>
                  ))}
                </tbody></table>
              )}
            </div>
          </div>
          <div className="panel">
            <div className="ph"><h3>Links in use</h3></div>
            <div className="pb tight scroll" style={{ maxHeight: 300 }}>
              {!links ? <Loading /> : links.length === 0 ? <div className="empty">No links handed out yet.</div> : (
                <table><tbody>
                  {links.map((l) => (
                    <tr key={l.id}>
                      <td>{names[l.customer_id] || "Customer"}<div className="tiny muted">{l.kind === "shipment" ? `Tracking link for ${l.order}` : "Portal"} · {l.label}</div></td>
                      <td className="right"><button className="btn sm" onClick={() => revoke(l.id)}>Turn off</button></td>
                    </tr>
                  ))}
                </tbody></table>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
