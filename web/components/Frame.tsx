"use client";
import { usePathname } from "next/navigation";
import { LiveProvider } from "@/lib/live";
import Shell from "./Shell";

/** Screens that stand on their own, without the dispatcher's navigation, clock bar or live fleet feed. */
const BARE = ["/driver"];

export default function Frame({ children }: { children: React.ReactNode }) {
  const path = usePathname() || "/";
  if (BARE.some((p) => path === p || path.startsWith(p + "/"))) return <>{children}</>;
  return (
    <LiveProvider>
      <Shell>{children}</Shell>
    </LiveProvider>
  );
}
