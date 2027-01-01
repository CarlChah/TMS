"use client";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { DESKS } from "@/lib/desks";
import { useLive } from "@/lib/live";

/** Choose which desk's home screen you open on. */
export default function HomeScreen() {
  const { me, reload } = useAuth();
  const { toast } = useLive();
  const [busy, setBusy] = useState("");
  const mine = me?.user.desk || "manager";
  const pick = async (desk: string) => {
    setBusy(desk);
    try {
      await api("/api/auth/desk", { body: { desk } });
      reload();
      toast(`Your home screen is now ${DESKS.find((d) => d.id === desk)?.label}.`);
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  return (
    <div className="page">
      <div className="pagehead"><div className="grow"><h1>Home screen</h1>
        <p>Choose the desk you work at, and the TMS opens on that desk&apos;s work. This only changes your own home screen. Every menu stays open to you whichever you pick.</p></div></div>
      <div className="deskgrid" role="radiogroup" aria-label="Home screen">
        {DESKS.map((d) => (
          <button key={d.id} role="radio" aria-checked={mine === d.id} className="deskcard" disabled={!!busy} onClick={() => pick(d.id)}>
            <span className="row between"><b>{d.label}</b>{mine === d.id && <span className="chip acc">Your home</span>}</span>
            <small>{d.hint}</small>
          </button>
        ))}
      </div>
      <p className="small muted" style={{ marginTop: 14 }}>
        {me?.company.guest ? "In this demo you can switch as often as you like to see each desk." : "The account owner can also set each person's desk on the Team page."}
        {" "}<Link href="/" className="linkish">Go to your home screen</Link>
      </p>
    </div>
  );
}
