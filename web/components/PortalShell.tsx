"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { fmtT } from "@/lib/api";
import { setKey, usePortal } from "@/lib/portal";

type Me = { customer: { id: number; name: string; code: string; terms_days: number }; carrier: string; now: string; accessorials: { code: string; label: string; amount: number }[]; freight_classes: number[]; quote_valid_hours: number };
const Ctx = createContext<Me | null>(null);
export const useMe = () => useContext(Ctx);

const LINKS = [["/portal", "Shipments"], ["/portal/quote", "Get a price"], ["/portal/invoices", "Invoices"]];

function Brand({ name }: { name: string }) {
  return (
    <span className="brand">
      <svg width="26" height="26" viewBox="0 0 64 64" aria-hidden="true">
        <rect width="64" height="64" rx="14" fill="#16171a" />
        <g fill="#4b92f1"><rect x="8" y="26" width="30" height="20" rx="3" /><path d="M40 31h9l7 8v7H40z" /></g>
        <g fill="#ecebe8"><circle cx="18" cy="49" r="5" /><circle cx="47" cy="49" r="5" /></g>
      </svg>
      <span>{name}</span>
    </span>
  );
}

export default function PortalShell({ children, bare }: { children: React.ReactNode; bare?: boolean }) {
  const path = usePathname() || "";
  const [ready, setReady] = useState(false);
  useEffect(() => {
    // an access link carries its key once; keep it and take it out of the address bar
    const u = new URL(window.location.href);
    const k = u.searchParams.get("key");
    if (k) {
      setKey(k);
      u.searchParams.delete("key");
      window.history.replaceState(null, "", u.pathname + u.search);
    }
    setReady(true);
  }, []);
  const { data: me, denied, error } = usePortal<Me>(ready && !bare ? "/api/portal/me" : null, 30000);
  if (bare) {
    return (
      <>
        <header className="nav"><Brand name="Shipment tracking" /></header>
        <main className="ppage">{children}</main>
      </>
    );
  }
  const signOut = () => { setKey(""); window.location.href = "/portal"; };
  return (
    <Ctx.Provider value={me || null}>
      <header className="nav pnavbar">
        <Link href="/portal" className="brand" style={{ textDecoration: "none" }}><Brand name={me?.carrier || "Customer portal"} /></Link>
        {me && (
          <nav className="pnav" aria-label="Sections">
            {LINKS.map(([href, label]) => (
              <Link key={href} href={href} className="pill" aria-current={(href === "/portal" ? path === "/portal" || path.startsWith("/portal/shipments") : path.startsWith(href)) ? "page" : undefined}>{label}</Link>
            ))}
          </nav>
        )}
        <span className="grow" />
        {me && (
          <div className="pwho">
            <b>{me.customer.name}</b>
            <span className="tiny muted mono" title="All times are the carrier's network time, US Eastern">{fmtT(me.now, "full")} ET</span>
          </div>
        )}
        {me && <button className="pill sm" onClick={signOut}>Sign out</button>}
      </header>
      <main className="ppage">
        {!ready || (!me && !denied && !error) ? <div className="empty">Loading</div> : denied ? (
          <div className="panel" style={{ maxWidth: 560, margin: "8vh auto 0" }}>
            <div className="pb">
              <h2 style={{ marginBottom: 8 }}>Open your access link</h2>
              <p className="ink2">This portal shows one customer&apos;s own freight, so it opens only from the private link your carrier sent you. Open that link on this device and you will stay signed in here.</p>
              <p className="small muted" style={{ marginBottom: 0 }}>Carrier staff: make a link for any customer on the <Link href="/customers">Customers</Link> screen.</p>
            </div>
          </div>
        ) : !me ? <div className="note bad">{error}</div> : children}
      </main>
    </Ctx.Provider>
  );
}
