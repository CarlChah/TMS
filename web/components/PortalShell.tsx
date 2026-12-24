"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { fmtT } from "@/lib/api";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { getAs, setAs, setKey, usePortal } from "@/lib/portal";

type Me = { customer: { id: number; name: string; code: string; terms_days: number }; carrier: string; now: string; accessorials: { code: string; label: string; amount: number }[]; freight_classes: number[]; quote_valid_hours: number; staff: boolean };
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

/** Carrier staff choose which customer they are working for. */
function StaffPicker({ value, onPick, compact }: { value: string; onPick: (id: string) => void; compact?: boolean }) {
  const { data } = useApi<any[]>("/api/portal-admin/customers");
  return (
    <select value={value} onChange={(e) => e.target.value && onPick(e.target.value)} aria-label="Customer" style={compact ? { maxWidth: 260, height: 32 } : undefined}>
      <option value="">{data ? "Choose a customer" : "Loading customers"}</option>
      {(data || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </select>
  );
}

export default function PortalShell({ children, bare }: { children: React.ReactNode; bare?: boolean }) {
  const path = usePathname() || "";
  const { me: who } = useAuth();
  const staff = !!who?.user.staff;
  const [ready, setReady] = useState(false);
  const [as, setAsState] = useState("");
  useEffect(() => {
    const u = new URL(window.location.href);
    // an access link carries its key once; keep it and take it out of the address bar
    const k = u.searchParams.get("key");
    if (k) {
      setKey(k);
      setAs("");  // a customer's own link: this tab is the customer's, not staff working on their behalf
      window.dispatchEvent(new Event("tms-auth"));
    }
    // staff arrive with ?as=<customer>; remember it for this tab
    const a = u.searchParams.get("as");
    if (a) setAs(a);
    if (k || a) {
      u.searchParams.delete("key");
      u.searchParams.delete("as");
      window.history.replaceState(null, "", u.pathname + u.search);
    }
    setAsState(getAs());
    setReady(true);
  }, []);
  const pick = (id: string) => { setAs(id); window.location.reload(); };
  const waitStaff = ready && !bare && who === undefined;  // still finding out who is signed in
  const needPick = ready && staff && !as;
  const { data: me, denied, error } = usePortal<Me>(ready && !bare && !waitStaff && !needPick ? "/api/portal/me" : null, 30000);
  if (bare) {
    return (
      <>
        <header className="nav"><Brand name="Shipment tracking" /></header>
        <main className="ppage">{children}</main>
      </>
    );
  }
  const signOut = async () => { try { await api("/api/auth/logout", { method: "POST" }); } catch {} setKey(""); window.location.href = "/portal"; };
  return (
    <Ctx.Provider value={me || null}>
      {staff && (
        <div className="pstaff" role="region" aria-label="Staff view">
          <span className="chip acc">Staff view</span>
          <span className="small">{me ? <>You are working for <b>{me.customer.name}</b>. Prices you book here become orders on your board.</> : "Choose the customer you are working for."}</span>
          <span className="grow" />
          <StaffPicker value={as} onPick={pick} compact />
          <Link href="/customers" className="pill sm">Back to the TMS</Link>
        </div>
      )}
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
        {me && !staff && <button className="pill sm" onClick={signOut}>Sign out</button>}
      </header>
      <main className="ppage">
        {needPick ? (
          <div className="panel" style={{ maxWidth: 560, margin: "8vh auto 0" }}>
            <div className="pb">
              <h2 style={{ marginBottom: 8 }}>Which customer?</h2>
              <p className="ink2">You are signed in as carrier staff. Choose a customer to see their portal, price a job for them or book it.</p>
              <StaffPicker value="" onPick={pick} />
            </div>
          </div>
        ) : !ready || waitStaff || (!me && !denied && !error) ? <div className="empty">Loading</div> : denied ? (
          <div className="panel" style={{ maxWidth: 560, margin: "8vh auto 0" }}>
            <div className="pb">
              <h2 style={{ marginBottom: 8 }}>{staff ? "That customer is not in this company" : "Open your access link"}</h2>
              {staff ? <><p className="ink2">Choose one of your customers.</p><StaffPicker value="" onPick={pick} /></> : <>
                <p className="ink2">This portal shows one customer&apos;s own freight, so it opens only from the private link your carrier sent you. Open that link on this device and you will stay signed in here.</p>
                <p className="small muted" style={{ marginBottom: 0 }}>Carrier staff: <Link href="/signin?next=%2Fportal">sign in</Link>, then choose a customer.</p>
              </>}
            </div>
          </div>
        ) : !me ? <div className="note bad">{error}</div> : children}
      </main>
    </Ctx.Provider>
  );
}
