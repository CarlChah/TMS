"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Brand } from "@/components/AuthForms";
import { apiBase, areaOf, setToken } from "@/lib/api";
import { homeFor, useAuth } from "@/lib/auth";

/** Opens a "view as" link: a link made by the carrier's staff that signs this browser in as one driver or customer. */
function Enter() {
  const router = useRouter();
  const q = useSearchParams();
  const { reload } = useAuth();
  const [error, setError] = useState("");
  useEffect(() => {
    const token = q.get("token");
    if (!token) {
      setError("This link is incomplete. Ask for a new one.");
      return;
    }
    // Ask who the link is for before storing it, so a driver's or customer's link lands in its own slot and the office stays signed in.
    fetch(apiBase() + "/api/auth/me", { headers: { Authorization: "Bearer " + token }, cache: "no-store" })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((me) => {
        const home = homeFor(me);
        setToken(token, areaOf(home));
        reload();
        const to = q.get("to");
        router.replace(to && to.startsWith("/") && !to.startsWith("//") && areaOf(to) === areaOf(home) ? to : home);
      })
      .catch(() => setError("This link has expired or was switched off. Ask for a new one."));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div className="authcard solo">
      <Brand />
      {error ? <div className="note bad">{error}</div> : <div className="empty">Opening</div>}
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<div className="gatewait">Loading</div>}><Enter /></Suspense>;
}
