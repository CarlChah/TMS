/**
 * The staff menu, in one place. The top bar, the phone menu and the search box all read this list,
 * so a new screen needs one line here: put it in the group a dispatcher would look under.
 */
export type NavItem = { href: string; label: string; hint: string; words?: string };
export type NavGroup = { id: string; label: string; items: NavItem[] };

export const MENU: NavGroup[] = [
  {
    id: "operations", label: "Operations", items: [
      { href: "/", label: "Home", hint: "Your desk's own work: what is waiting on you and the numbers you watch", words: "home start dashboard desk role my work" },
      { href: "/tower", label: "Control tower", hint: "Live map, alerts and what needs attention right now", words: "map trucks alerts signals weather" },
      { href: "/dispatch", label: "Dispatch board", hint: "Which truck hauls which load, hour by hour", words: "assign schedule gantt trips" },
      { href: "/orders", label: "Orders", hint: "Every shipment booked, and where each one stands", words: "shipments loads book new order" },
      { href: "/ltl", label: "LTL network", hint: "Small shipments that share a truck through terminals", words: "less than truckload linehaul city routes terminals" },
    ],
  },
  {
    id: "planning", label: "Planning", items: [
      { href: "/planning", label: "Planning", hint: "Let the optimizer match loads to trucks for cost, emissions or service", words: "optimizer backhaul objective solve trade-offs math model" },
      { href: "/whatif", label: "What-if lab", hint: "Test a storm, a breakdown or a surge before it happens", words: "disruption scenario shock compare" },
    ],
  },
  {
    id: "resources", label: "Fleet and customers", items: [
      { href: "/fleet", label: "Fleet and drivers", hint: "Trucks, trailers, drivers and their legal hours", words: "tractors trailers hours of service maintenance phone" },
      { href: "/customers", label: "Customers", hint: "Who ships with you and how well each is served", words: "accounts shippers portal tracking" },
    ],
  },
  {
    id: "billing", label: "Billing and reports", items: [
      { href: "/paperwork", label: "Paperwork", hint: "Bills of lading, stored files, extra charges and claims", words: "documents detention fuel surcharge proof of delivery" },
      { href: "/finance", label: "Finance and emissions", hint: "Revenue, cost, margin, invoices, driver pay and CO2", words: "money invoices settlements profit carbon" },
      { href: "/service", label: "Service", hint: "On-time delivery, and why late loads ran late", words: "on time late performance report" },
    ],
  },
  {
    id: "setup", label: "Setup", items: [
      { href: "/data", label: "Your data", hint: "Upload your own orders, trucks, drivers and business rules", words: "upload excel template import rules" },
      { href: "/homescreen", label: "Home screen", hint: "Choose which desk's work you open on: dispatch, billing, fleet and more", words: "role desk dashboard start page preference settings" },
      { href: "/team", label: "Team", hint: "Invite people and decide what each one can do", words: "users invite access roles account" },
      { href: "/learn", label: "How it works", hint: "Freight terms in plain words, and the math behind the planner", words: "help glossary learn theory" },
    ],
  },
];

/** A guest demo has no team to manage. */
export function menuFor(guest: boolean): NavGroup[] {
  return guest ? MENU.map((g) => ({ ...g, items: g.items.filter((i) => i.href !== "/team") })) : MENU;
}

export const groupOf = (path: string) => MENU.find((g) => g.items.some((i) => i.href === path));
