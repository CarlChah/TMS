"use client";
import { useParams } from "next/navigation";
import Tracking from "@/components/Tracking";
import { useApi } from "@/lib/api";

export default function Track() {
  const { code } = useParams<{ code: string }>();
  const { data: s, error } = useApi<any>(`/api/public/track/${encodeURIComponent(code)}`, 5000);
  if (!s) return error ? <div className="panel" style={{ maxWidth: 520, margin: "8vh auto 0" }}><div className="pb"><h2 style={{ marginBottom: 8 }}>This link does not work</h2><p className="ink2" style={{ margin: 0 }}>{error}</p></div></div> : <div className="empty">Loading</div>;
  return (
    <>
      <div className="pagehead"><div className="grow"><h1>Shipment {s.number}</h1><p>Carried by {s.carrier_name}. This page follows one shipment and updates by itself.</p></div></div>
      <Tracking s={s} />
    </>
  );
}
