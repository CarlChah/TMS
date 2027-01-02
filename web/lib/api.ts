"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { DESKTOP } from "./build";

export { DESKTOP, LOCAL_LINK_NOTE } from "./build";

export function apiBase(): string {
  // In the desktop app one local server hands out the screens and answers the API, so the API is wherever this page came from.
  if (DESKTOP) return typeof window === "undefined" ? "" : window.location.origin;
  const env = process.env.NEXT_PUBLIC_API_URL;
  // A bare host name (as a hosting service hands it over) means https.
  if (env) return (env.includes("://") ? env : "https://" + env).replace(/\/$/, "");
  if (typeof window === "undefined") return "http://localhost:8000";
  return `${window.location.protocol}//${window.location.hostname}:8000`;
}

const TOKEN_KEY = "tms_token";
/** One browser can hold three sign-ins at once: the office's, a customer link's and a driver's. Opening a customer link
 * or a driver's phone page in the browser the office uses must not sign the office out, so each keeps its own slot. */
export type Area = "staff" | "portal" | "driver";
export function areaOf(path: string): Area {
  if (path === "/portal" || path.startsWith("/portal/") || path.startsWith("/track/")) return "portal";
  if (path === "/driver" || path.startsWith("/driver/")) return "driver";
  return "staff";
}
/** Set once the office has signed in on this browser, so signing out leads to the office sign-in and not to a customer or driver page opened here earlier. */
export const OFFICE_SEEN = "tms_office_seen";
export const tokenKey = (area: Area) => (area === "staff" ? TOKEN_KEY : `${TOKEN_KEY}_${area}`);
function here(): Area {
  return typeof window === "undefined" ? "staff" : areaOf(window.location.pathname);
}
/** The sign-in for the page being shown. A customer or driver page with no sign-in of its own uses the office's, which is how staff preview those pages. */
export function getToken(): string | null {
  try {
    if (typeof window === "undefined") return null;
    const area = here();
    // A tab where staff are working on a customer's behalf (opened with ?as=) is the office's, even if a customer link was opened in this browser before.
    if (area === "portal" && window.sessionStorage.getItem("tms_portal_as")) return window.localStorage.getItem(TOKEN_KEY);
    return window.localStorage.getItem(tokenKey(area)) || window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}
export function setToken(token: string | null, area: Area = here()) {
  try {
    if (token) {
      window.localStorage.setItem(tokenKey(area), token);
      if (area === "staff") window.localStorage.setItem(OFFICE_SEEN, "1");
    } else window.localStorage.removeItem(tokenKey(area));
  } catch {}
  window.dispatchEvent(new Event("tms-auth"));
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function api<T = any>(path: string, opts?: { method?: string; body?: any }): Promise<T> {
  const headers: Record<string, string> = {};
  if (opts?.body !== undefined) headers["Content-Type"] = "application/json";
  const token = getToken();
  if (token) headers["Authorization"] = "Bearer " + token;
  const res = await fetch(apiBase() + path, {
    method: opts?.method || (opts?.body !== undefined ? "POST" : "GET"),
    headers,
    body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined,
    cache: "no-store",
  });
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try {
      const j = await res.json();
      if (typeof j?.detail === "string") msg = j.detail;
    } catch {}
    // A sign-in that has ended sends the person back to the sign-in page (see lib/auth.tsx).
    if (res.status === 401 && token && getToken() === token && !path.startsWith("/api/auth/")) setToken(null);
    throw new ApiError(msg, res.status);
  }
  return res.json();
}

/** Headers that identify the signed-in person, for requests that cannot go through `api()` (file bodies, downloads). */
export function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: "Bearer " + token } : {};
}

/** Download a file from the API. A plain link cannot carry the sign-in, so the file is fetched and then saved. */
export async function download(path: string, fallbackName = "download"): Promise<void> {
  const res = await fetch(apiBase() + path, { headers: authHeaders(), cache: "no-store" });
  if (!res.ok) throw new ApiError(`The server answered ${res.status}.`, res.status);
  const m = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get("content-disposition") || "");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = m ? decodeURIComponent(m[1]) : fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/** Fetch a path, and fetch it again every `refreshMs` while the page is visible. */
export function useApi<T = any>(path: string | null, refreshMs = 0): { data: T | undefined; error: string; loading: boolean; reload: () => void } {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(!!path);
  const seq = useRef(0);
  const load = useCallback(() => {
    if (!path) return;
    const mine = ++seq.current;
    api<T>(path)
      .then((d) => {
        if (mine === seq.current) {
          setData(d);
          setError("");
        }
      })
      .catch((e) => mine === seq.current && setError(e.message === "Failed to fetch" ? "Cannot reach the TMS server." : e.message))
      .finally(() => mine === seq.current && setLoading(false));
  }, [path]);
  useEffect(() => {
    setLoading(!!path);
    load();
    if (!refreshMs || !path) return;
    const id = setInterval(() => document.visibilityState === "visible" && load(), refreshMs);
    return () => clearInterval(id);
  }, [load, refreshMs, path]);
  return { data, error, loading, reload: load };
}

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** Times from the server are network time (US Eastern) with no zone; parse them as written. */
export function parseT(s?: string | null): Date | null {
  if (!s) return null;
  const m = /^(\d+)-(\d+)-(\d+)T(\d+):(\d+)(?::(\d+))?/.exec(s);
  if (!m) return null;
  return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0)));
}
const p2 = (n: number) => String(n).padStart(2, "0");
export function fmtT(s?: string | null, mode: "full" | "time" | "day" | "short" = "short"): string {
  const d = parseT(s);
  if (!d) return "";
  const hm = `${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`;
  if (mode === "time") return hm;
  if (mode === "day") return `${DOW[d.getUTCDay()]} ${d.getUTCDate()} ${MON[d.getUTCMonth()]}`;
  if (mode === "full") return `${DOW[d.getUTCDay()]} ${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}, ${hm}`;
  return `${DOW[d.getUTCDay()]} ${hm}`;
}
/** The likely arrival range, "13:05 to 13:50", or with the day when it runs past midnight. Empty until the system has history to base it on. */
export function fmtRange(lo?: string | null, hi?: string | null): string {
  const a = parseT(lo), b = parseT(hi);
  if (!a || !b || b.getTime() - a.getTime() < 10 * 60000) return "";
  return `${fmtT(lo, "time")} to ${a.getUTCDate() === b.getUTCDate() ? fmtT(hi, "time") : fmtT(hi)}`;
}
export const money = (v?: number | null, digits = 0) =>
  v == null || isNaN(v) ? "" : (v < 0 ? "-$" : "$") + Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const num = (v?: number | null, digits = 0) =>
  v == null || isNaN(v) ? "" : v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const compact = (v: number) =>
  Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(1) + "M" : Math.abs(v) >= 1e4 ? (v / 1e3).toFixed(1) + "K" : Math.round(v).toLocaleString("en-US");
export const hrs = (min?: number | null) => (min == null ? "" : min >= 60 ? `${(min / 60).toFixed(1)} h` : `${Math.round(min)} min`);

export const STATUS_LABEL: Record<string, string> = {
  booked: "Booked", planned: "Planned", dispatched: "Dispatched", picked_up: "Picked up", in_transit: "In transit", delivered: "Delivered",
  invoiced: "Invoiced", cancelled: "Cancelled", declined: "Turned down", brokered: "With a partner carrier", expired: "Offer lapsed", in_progress: "On the road", completed: "Completed",
  available: "Available", on_trip: "On a trip", maintenance: "In the shop", down: "Broken down", off: "Off duty", driving: "Driving",
  on_duty: "At a dock", resting: "Resting", waiting: "Waiting",
};
export const STAGE_LABEL: Record<string, string> = {
  on_pickup_route: "On the pickup truck", at_origin_terminal: "At origin terminal", linehaul: "On linehaul", at_hub: "At the hub",
  at_dest_terminal: "At destination terminal", out_for_delivery: "Out for delivery",
};
export function statusTone(s: string): string {
  if (["delivered", "invoiced", "completed", "available"].includes(s)) return "good";
  if (["cancelled", "declined", "down"].includes(s)) return "bad";
  if (["in_transit", "in_progress", "dispatched", "picked_up", "on_trip", "driving", "brokered"].includes(s)) return "acc";
  if (["maintenance", "resting"].includes(s)) return "warn";
  return "";
}
