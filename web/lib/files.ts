"use client";
import { apiBase, authHeaders } from "./api";

/** Send a file as the request body, with its name and anything else in the address. The server reads it; nothing is parsed in the browser. */
export async function sendFile<T = any>(path: string, file: File, params: Record<string, string> = {}): Promise<T> {
  const qs = new URLSearchParams({ filename: file.name, ...params });
  let res: Response;
  try {
    res = await fetch(`${apiBase()}${path}?${qs}`, { method: "POST", body: file, headers: { "Content-Type": "application/octet-stream", ...authHeaders() }, cache: "no-store" });
  } catch {
    throw new Error("Cannot reach the server. Check your connection and try again.");
  }
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try { const j = await res.json(); if (typeof j?.detail === "string") msg = j.detail; } catch {}
    throw new Error(msg);
  }
  return res.json();
}

/** Types a browser can show safely in a tab of its own. Everything else is saved to disk. */
const VIEWABLE = ["application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp"];
export const canView = (contentType: string) => VIEWABLE.includes(contentType);

/** Fetch a stored file with the sign-in and either show it in a new tab or save it. */
export async function openStored(path: string, filename: string, contentType: string, view: boolean): Promise<void> {
  const tab = view && canView(contentType) ? window.open("", "_blank") : null; // opened now, while the click still counts
  try {
    const res = await fetch(apiBase() + path, { headers: authHeaders(), cache: "no-store" });
    if (!res.ok) {
      let msg = `The server answered ${res.status}.`;
      try { const j = await res.json(); if (typeof j?.detail === "string") msg = j.detail; } catch {}
      throw new Error(msg);
    }
    // The type comes from the server's own list for this file, never from what the uploader claimed.
    const url = URL.createObjectURL(new Blob([await res.arrayBuffer()], { type: canView(contentType) ? contentType : "application/octet-stream" }));
    if (tab) {
      tab.location.href = url;
    } else {
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
    }
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) {
    tab?.close();
    throw e;
  }
}

export function fmtBytes(n: number): string {
  if (n >= 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + " MB";
  if (n >= 1024) return Math.round(n / 1024) + " KB";
  return n + " B";
}
