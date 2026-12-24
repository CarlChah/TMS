"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Brand } from "@/components/AuthForms";
import { api, setToken } from "@/lib/api";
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
    setToken(token);
    api("/api/auth/me")
      .then((me) => {
        reload();
        const to = q.get("to");
        router.replace(to && to.startsWith("/") && !to.startsWith("//") ? to : homeFor(me));
      })
      .catch(() => {
        setToken(null);
        setError("This link has expired or was switched off. Ask for a new one.");
      });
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
