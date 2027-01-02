"use client";
import { usePathname } from "next/navigation";

/** Stands in for the changing part of an address when the screens are built as plain files (the desktop app). */
export const PLACEHOLDER = "_";

/** The last part of the address: the code in /track/<code>, the number in /portal/shipments/<id>.
 *
 * Read from the address itself and not from the router's parameters, because the desktop app serves one prepared
 * page for every code, and that page was prepared for the placeholder. Empty until the address is known. */
export function useLastSegment(): string {
  const fromRouter = last(usePathname() || "");
  if (fromRouter && fromRouter !== PLACEHOLDER) return fromRouter;
  const fromWindow = typeof window === "undefined" ? "" : last(window.location.pathname);
  return fromWindow === PLACEHOLDER ? "" : fromWindow;
}

function last(path: string): string {
  const parts = path.split("/").filter(Boolean);
  try {
    return decodeURIComponent(parts[parts.length - 1] || "");
  } catch {
    return parts[parts.length - 1] || "";
  }
}
