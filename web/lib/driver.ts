"use client";
/** The driver's phone talks to the server through here: sign-in, the token, and a queue for when there is no signal. */
import { apiBase } from "./api";

const TOKEN = "tms_token_driver"; // the driver's own slot, so a phone link opened in the office's browser does not sign the office out
const STAFF = "tms_token"; // the office's sign-in, used when staff preview a driver's phone
const held = () => localStorage.getItem(TOKEN) || localStorage.getItem(STAFF);
const ROLE = "tms_driver_signed_in";
const QUEUE = "tms_driver_queue";

export type Queued = { id: string; path: string; body: any; label: string; at: number };

export const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 10);

export function previewId(): number | null {
  if (typeof window === "undefined") return null;
  const v = new URLSearchParams(window.location.search).get("driver_id");
  return v && /^\d+$/.test(v) ? +v : null;
}
export function signedIn(): boolean {
  try { return !!localStorage.getItem(TOKEN); } catch { return false; }  // the slot holds only a driver's sign-in: a PIN, a view-as link or a driver account
}
export function signOut() {
  try { localStorage.removeItem(TOKEN); localStorage.removeItem(ROLE); localStorage.removeItem(QUEUE); } catch {}
}

export class Offline extends Error {}
export class SignedOut extends Error {}

function url(path: string): string {
  const p = previewId();
  if (p == null || signedIn()) return apiBase() + path;
  return apiBase() + path + (path.includes("?") ? "&" : "?") + "driver_id=" + p;
}

export async function dapi<T = any>(path: string, opts?: { method?: string; body?: any }): Promise<T> {
  const headers: Record<string, string> = {};
  let token: string | null = null;
  try { token = held(); } catch {}
  if (token) headers.Authorization = "Bearer " + token;
  if (opts?.body !== undefined) headers["Content-Type"] = "application/json";
  if (path !== "/api/driver/login" && !signedIn() && previewId() == null) throw new SignedOut("Sign in to continue.");
  let res: Response;
  try {
    res = await fetch(url(path), { method: opts?.method || (opts?.body !== undefined ? "POST" : "GET"), headers, body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined, cache: "no-store" });
  } catch {
    throw new Offline("No connection right now.");
  }
  if (res.status === 401 && path !== "/api/driver/login") {
    signOut();
    throw new SignedOut("Your sign-in has ended. Sign in again.");
  }
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try { const j = await res.json(); if (typeof j?.detail === "string") msg = j.detail; } catch {}
    if (res.status >= 502 && res.status <= 504) throw new Offline(msg);
    throw new Error(msg);
  }
  return res.json();
}

export async function signIn(c: string, code: string, pin: string) {
  const r = await dapi<{ token: string; driver: { name: string } }>("/api/driver/login", { body: { c, code, pin } });
  localStorage.setItem(TOKEN, r.token);
  localStorage.setItem(ROLE, "1");
  return r;
}

/** A picture fetched with the driver's sign-in, as an address an <img> can show. */
export async function picture(id: number): Promise<string> {
  const headers: Record<string, string> = {};
  const token = held();
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(url(`/api/driver/documents/${id}`), { headers });
  if (!res.ok) throw new Error("The picture could not be loaded.");
  return URL.createObjectURL(await res.blob());
}

// ---- work saved on the phone until there is signal again
export function queued(): Queued[] {
  try { return JSON.parse(localStorage.getItem(QUEUE) || "[]"); } catch { return []; }
}
function save(q: Queued[]) {
  try { localStorage.setItem(QUEUE, JSON.stringify(q)); return true; } catch { return false; }
}
/** Send now; if there is no connection, keep it on the phone and send it later. Returns "sent" or "queued". */
export async function sendOrQueue(path: string, body: any, label: string): Promise<{ state: "sent" | "queued"; result?: any }> {
  try {
    return { state: "sent", result: await dapi(path, { body }) };
  } catch (e) {
    if (!(e instanceof Offline)) throw e;
    if (!save([...queued(), { id: uid(), path, body, label, at: Date.now() }])) throw new Error("No connection, and the phone has no room to keep this for later. Try again when you have signal.");
    return { state: "queued" };
  }
}
/** Try everything waiting. Things the server refuses are dropped and reported; things that still cannot be sent stay. */
export async function flush(): Promise<{ sent: number; refused: string[]; left: number }> {
  let sent = 0;
  const refused: string[] = [];
  let q = queued();
  while (q.length) {
    const item = q[0];
    try {
      await dapi(item.path, { body: item.body });
      sent++;
    } catch (e: any) {
      if (e instanceof Offline || e instanceof SignedOut) break;
      refused.push(`${item.label}: ${e.message}`);
    }
    q = queued().filter((x) => x.id !== item.id);
    save(q);
  }
  return { sent, refused, left: q.length };
}

/** Shrink a camera photo so it sends quickly on a weak signal. */
export function shrink(file: File, max = 1280, quality = 0.72): Promise<string> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const src = URL.createObjectURL(file);
    img.onload = () => {
      const k = Math.min(1, max / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(img.width * k));
      c.height = Math.max(1, Math.round(img.height * k));
      c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(src);
      resolve(c.toDataURL("image/jpeg", quality));
    };
    img.onerror = () => { URL.revokeObjectURL(src); reject(new Error("That file is not a picture the phone can read.")); };
    img.src = src;
  });
}
