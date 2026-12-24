"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiBase, getToken, tokenKey } from "./api";

/** Where the browser keeps a customer link's key: its own slot, so opening a customer link does not sign the office out. */
export const TOKEN_KEY = tokenKey("portal");
export const getKey = () => (typeof window === "undefined" ? "" : getToken() || "");
export const setKey = (k: string) => (k ? window.localStorage.setItem(TOKEN_KEY, k) : window.localStorage.removeItem(TOKEN_KEY));

/** Carrier staff work on one customer's behalf at a time; which one is remembered per browser tab. */
const AS_KEY = "tms_portal_as";
export const getAs = () => { try { return typeof window === "undefined" ? "" : window.sessionStorage.getItem(AS_KEY) || ""; } catch { return ""; } };
export const setAs = (id: string) => { try { id ? window.sessionStorage.setItem(AS_KEY, id) : window.sessionStorage.removeItem(AS_KEY); } catch {} };

export class Denied extends Error {}

/** Call the customer API with this browser's key. */
export async function papi<T = any>(path: string, opts?: { method?: string; body?: any }): Promise<T> {
  const headers: Record<string, string> = {};
  const key = getKey();
  if (key) headers.Authorization = "Bearer " + key;
  if (opts?.body !== undefined) headers["Content-Type"] = "application/json";
  const as = getAs();
  if (as && path.startsWith("/api/portal/")) path += (path.includes("?") ? "&" : "?") + "customer_id=" + encodeURIComponent(as);
  let res: Response;
  try {
    res = await fetch(apiBase() + path, { method: opts?.method || (opts?.body !== undefined ? "POST" : "GET"), headers, body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined, cache: "no-store" });
  } catch {
    throw new Error("Cannot reach the carrier's system. Check your connection and try again.");
  }
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try {
      const j = await res.json();
      if (typeof j?.detail === "string") msg = j.detail;
    } catch {}
    if (res.status === 401 || res.status === 403) throw new Denied(msg);
    throw new Error(msg);
  }
  return res.json();
}

export function usePortal<T = any>(path: string | null, refreshMs = 0) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState("");
  const [denied, setDenied] = useState(false);
  const seq = useRef(0);
  const load = useCallback(() => {
    if (!path) return;
    const mine = ++seq.current;
    papi<T>(path)
      .then((d) => { if (mine === seq.current) { setData(d); setError(""); setDenied(false); } })
      .catch((e) => { if (mine === seq.current) { setError(e.message); setDenied(e instanceof Denied); } });
  }, [path]);
  useEffect(() => {
    load();
    if (!refreshMs || !path) return;
    const id = setInterval(() => document.visibilityState === "visible" && load(), refreshMs);
    return () => clearInterval(id);
  }, [load, refreshMs, path]);
  return { data, error, denied, reload: load };
}

/** Copy to the clipboard; where the browser will not allow it, show the text to copy by hand. */
export async function copyText(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    window.prompt("Copy this link", text);
  }
}

export function phaseTone(phase: string): string {
  if (phase === "delivered") return "good";
  if (phase === "cancelled" || phase === "declined") return "bad";
  if (phase === "booked" || phase === "scheduled") return "";
  return "acc";
}
export const MODE_NAME: Record<string, string> = { FTL: "Full truckload", LTL: "Shared truck (LTL)" };
export const MODE_HELP: Record<string, string> = {
  FTL: "A whole truck for your freight alone. It drives straight from pickup to delivery.",
  LTL: "Less-than-truckload: your pallets share a trailer with other shippers' freight and pass through our terminals. Cheaper for small shipments, a little slower.",
};
