"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Brand, CreateForm } from "@/components/AuthForms";
import { useApi } from "@/lib/api";
import { homeFor } from "@/lib/auth";

const ROLE: Record<string, string> = { dispatcher: "a dispatcher", driver: "a driver", customer: "a customer", owner: "an owner" };

function Join() {
  const router = useRouter();
  const code = useSearchParams().get("code") || "";
  const { data, error, loading } = useApi<any>(code ? `/api/auth/invite/${encodeURIComponent(code)}` : null);
  return (
    <div className="authcard solo">
      <Brand />
      {!code || error ? <div className="note bad">{error || "This invite link is incomplete. Ask for a new one."}</div>
        : loading || !data ? <div className="empty">Checking the invite</div>
        : <>
          <h2>Join {data.company}</h2>
          <p className="muted" style={{ margin: 0 }}>You were invited as {ROLE[data.role] || data.role}{data.label && data.role !== "dispatcher" ? ` (${data.label})` : ""}. Choose a password to finish.</p>
          <CreateForm invite={code} onDone={(reply) => router.replace(homeFor(reply))} />
        </>}
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<div className="gatewait">Loading</div>}><Join /></Suspense>;
}
