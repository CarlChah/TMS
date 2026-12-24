"use client";
import { usePathname } from "next/navigation";
import { LiveProvider } from "@/lib/live";
import PortalShell from "./PortalShell";
import Shell from "./Shell";

/** Customers and people following a tracking link get their own plain frame; the carrier's staff get the full one. */
export default function Frame({ children }: { children: React.ReactNode }) {
  const path = usePathname() || "/";
  if (path === "/portal" || path.startsWith("/portal/")) return <PortalShell>{children}</PortalShell>;
  if (path.startsWith("/track/")) return <PortalShell bare>{children}</PortalShell>;
  return (
    <LiveProvider>
      <Shell>{children}</Shell>
    </LiveProvider>
  );
}
