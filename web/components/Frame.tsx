"use client";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { homeFor, useAuth } from "@/lib/auth";
import { LiveProvider } from "@/lib/live";
import PortalShell from "./PortalShell";
import Shell from "./Shell";

/** Pages that draw themselves, without the carrier's navigation and live feed. */
const BARE = ["/signin", "/join", "/enter", "/driver", "/portal", "/track"];
/** Of those, the ones a signed-out visitor may open. Driver and customer pages handle their own sign-in. */
export const isBare = (path: string) => BARE.some((p) => path === p || path.startsWith(p + "/"));

/** Decides what surrounds a page: nothing, or the carrier's shell for signed-in staff. Signed-out visitors go to sign-in. */
export default function Frame({ children }: { children: React.ReactNode }) {
  const path = usePathname() || "/";
  const router = useRouter();
  const { me } = useAuth();
  const bare = isBare(path);
  useEffect(() => {
    if (bare || me === undefined) return;
    if (me === null) router.replace("/signin" + (path !== "/" ? "?next=" + encodeURIComponent(path) : ""));
    else if (!me.user.staff) router.replace(homeFor(me));
  }, [bare, me, path, router]);
  // Customers and people following a tracking link get their own plain frame.
  if (path === "/portal" || path.startsWith("/portal/")) return <PortalShell>{children}</PortalShell>;
  if (path.startsWith("/track/")) return <PortalShell bare>{children}</PortalShell>;
  if (bare) return <>{children}</>;
  if (!me || !me.user.staff) return <div className="gatewait" aria-busy="true">{me === undefined ? "Loading" : "Opening sign-in"}</div>;
  return (
    <LiveProvider key={me.company.public_id}>
      <Shell>{children}</Shell>
    </LiveProvider>
  );
}
