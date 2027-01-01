"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useAuth } from "@/lib/auth";
import { DESKS } from "@/lib/desks";
import { useLive } from "@/lib/live";

/** Setup > Home screen: choose which desk's work you open on. */
export default function HomeScreen() {
  const { me, setDesk } = useAuth();
  const { toast } = useLive();
  const router = useRouter();
  const [busy, setBusy] = useState("");
  const mine = me?.user.desk || "manager";
  const pick = async (desk: string) => {
    setBusy(desk);
    try {
      await setDesk(desk);
      toast(`Your home screen is now ${DESKS.find((d) => d.id === desk)?.label}.`);
      router.push("/");
    } catch (e: any) {
      toast(e.message, true);
      setBusy("");
    }
  };
  return (
    <div className="page">
      <div className="pagehead"><div className="grow"><h1>Home screen</h1>
        <p>Choose the desk you work at, and the TMS opens on that desk&apos;s work: what is waiting on you, the numbers you watch and the lists you work from. This only changes your own home screen. Every menu stays open to you whichever you pick.</p></div></div>
      <div className="deskgrid" role="group" aria-label="Home screen">
        {DESKS.map((d) => (
          <button key={d.id} aria-pressed={mine === d.id} className="deskcard" disabled={!!busy} onClick={() => pick(d.id)}>
            <span className="row between"><b>{d.label}</b>{mine === d.id && <span className="chip acc">Your home</span>}</span>
            <small>{d.hint}</small>
            <span className="deskgo">{busy === d.id ? "Opening" : mine === d.id ? "Open my home screen" : `Open on ${d.label.toLowerCase()}`}</span>
          </button>
        ))}
      </div>
      <p className="small muted" style={{ marginTop: 14 }}>
        {me?.company.guest ? "In this demo you can switch as often as you like to see how each desk starts its day. The home page also has a Home screen button that switches in one click."
          : "The account owner can also set each person's desk on the Team page, when inviting them or later. The home page has a Home screen button that switches in one click."}
      </p>
    </div>
  );
}
