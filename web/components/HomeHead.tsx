"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { DESKS, deskLabel } from "@/lib/desks";
import { useLive } from "@/lib/live";
import { useDismiss } from "./TopNav";

const HINT_SEEN = "tms_home_hint_seen";

/** Switch home screen in one click. The same choice as Setup > Home screen, and it is saved the same way. */
function HomeSwitch({ desk }: { desk: string }) {
  const { setDesk } = useAuth();
  const { toast } = useLive();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const ref = useDismiss(open, () => setOpen(false));
  const pick = async (id: string) => {
    if (id === desk) return setOpen(false);
    setBusy(true);
    try {
      await setDesk(id);
      setOpen(false);
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  return (
    <div className="menu homeswitch" ref={ref}>
      <button className="pill menutrigger" aria-haspopup="true" aria-expanded={open} onClick={() => setOpen(!open)} title="Choose which desk's home screen you open on">
        <span className="muted">Home screen</span>
        <b>{deskLabel(desk)}</b>
        <svg className="caret" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 3.5 5 6.5 8 3.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
      </button>
      {open && (
        <div className="menupanel end" role="group" aria-label="Home screen">
          {DESKS.map((d) => (
            <button key={d.id} className="menuitem" aria-pressed={d.id === desk} disabled={busy} onClick={() => pick(d.id)}>
              <b>{d.label}{d.id === desk && <span className="chip acc">Your home</span>}</b>
              <small>{d.hint}</small>
            </button>
          ))}
          <div className="menunote">This only changes the screen you open on. Every menu stays open to you.</div>
        </div>
      )}
    </div>
  );
}

/** Shown until dismissed: what a home screen is and where to change it. */
function HomeHint({ desk }: { desk: string }) {
  const { me } = useAuth();
  const [show, setShow] = useState(false);
  useEffect(() => {
    try {
      setShow(!window.localStorage.getItem(HINT_SEEN));
    } catch {}
  }, []);
  if (!show) return null;
  const done = () => {
    setShow(false);
    try {
      window.localStorage.setItem(HINT_SEEN, "1");
    } catch {}
  };
  return (
    <div className="note homehint" role="note">
      <span>
        This is the <b>{deskLabel(desk).toLowerCase()}</b> home screen. Each desk in the office opens on its own work: switch with the <b>Home screen</b> button here, or under Setup.
        {me?.company.guest && <> New to trucking? <Link href="/learn" className="linkish">Take the seven-step tour</Link>.</>}
      </span>
      <button className="pill sm" onClick={done}>Got it</button>
    </div>
  );
}

/** The heading every home screen shares: whose home this is, and the switch to another desk's. */
export function HomeHead({ desk, title, lead }: { desk: string; title: string; lead: string }) {
  return (
    <>
      <div className="pagehead homehead">
        <div className="grow">
          <h1>{title}</h1>
          <p>{lead}</p>
        </div>
        <HomeSwitch desk={desk} />
      </div>
      <HomeHint desk={desk} />
    </>
  );
}
