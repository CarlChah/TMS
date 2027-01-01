"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { groupOf, menuFor, type NavGroup } from "@/lib/nav";

/** Close a menu on Escape or a click anywhere outside it. */
export function useDismiss(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      close();
      ref.current?.querySelector<HTMLElement>("[aria-expanded]")?.focus();
    };
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", down);
      document.removeEventListener("keydown", key);
    };
  }, [open, close]);
  return ref;
}

/** Up and down arrows walk the links of an open menu. */
function arrows(e: React.KeyboardEvent<HTMLElement>) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const links = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("a.menuitem"));
  if (!links.length) return;
  e.preventDefault();
  const at = links.indexOf(document.activeElement as HTMLElement);
  links[(at + (e.key === "ArrowDown" ? 1 : -1) + links.length) % links.length].focus();
}

function Items({ group, path, alerts, onPick }: { group: NavGroup; path: string; alerts: number; onPick: () => void }) {
  return (
    <>
      {group.items.map((i) => (
        <Link key={i.href} href={i.href} className="menuitem" aria-current={path === i.href ? "page" : undefined} onClick={onPick}>
          <b>{i.label}{i.href === "/tower" && alerts > 0 && <span className="chip warn">{alerts} {alerts === 1 ? "alert" : "alerts"}</span>}</b>
          <small>{i.hint}</small>
        </Link>
      ))}
    </>
  );
}

/**
 * The staff menu: five groups that open as dropdowns, each screen with a line saying what it is for.
 * On a narrow screen the groups fold into one Menu button.
 */
export default function TopNav({ guest, alerts, onSearch, onSignOut }: { guest: boolean; alerts: number; onSearch: () => void; onSignOut: () => void }) {
  const path = usePathname() || "/";
  const [open, setOpen] = useState<string | null>(null);
  const ref = useDismiss(open !== null, () => setOpen(null));
  const groups = menuFor(guest);
  const here = groupOf(path)?.id;
  useEffect(() => setOpen(null), [path]);
  const mac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || "");
  return (
    <div className="topnav" ref={ref}>
      <nav className="menubar" aria-label="Screens">
        {groups.map((g) => (
          <div key={g.id} className="menu" onKeyDown={arrows}>
            <button className="pill menutrigger" aria-haspopup="true" aria-expanded={open === g.id} data-here={here === g.id || undefined}
              onClick={() => setOpen(open === g.id ? null : g.id)} onMouseEnter={() => open && open !== "all" && setOpen(g.id)}>
              {g.label}
              {g.id === "operations" && alerts > 0 && <span className="chip warn" title={`${alerts} open ${alerts === 1 ? "alert" : "alerts"} on the control tower`}>{alerts}</span>}
              <svg className="caret" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 3.5 5 6.5 8 3.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
            </button>
            {open === g.id && (
              <div className="menupanel" role="group" aria-label={g.label}>
                <Items group={g} path={path} alerts={alerts} onPick={() => setOpen(null)} />
              </div>
            )}
          </div>
        ))}
      </nav>
      <button className="pill menuall" aria-haspopup="true" aria-expanded={open === "all"} onClick={() => setOpen(open === "all" ? null : "all")}>
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M2 3.5h10M2 7h10M2 10.5h10" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" /></svg>
        Menu
        {alerts > 0 && <span className="chip warn">{alerts}</span>}
      </button>
      <button className="pill searchbtn" onClick={onSearch} title="Find a screen, order, trip, truck, driver or customer">
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="6" cy="6" r="4.2" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="m9.3 9.3 3 3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" /></svg>
        <span>Search</span>
        <kbd>{mac ? "⌘K" : "Ctrl K"}</kbd>
      </button>
      {open === "all" && (
        <div className="menusheet" onKeyDown={arrows}>
          {groups.map((g) => (
            <section key={g.id}>
              <div className="eyebrow">{g.label}</div>
              <Items group={g} path={path} alerts={alerts} onPick={() => setOpen(null)} />
            </section>
          ))}
          <section className="sheetfoot">
            <button className="pill" onClick={onSignOut}>{guest ? "Leave the demo" : "Sign out"}</button>
          </section>
        </div>
      )}
    </div>
  );
}
