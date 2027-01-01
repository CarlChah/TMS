/** The office desks. A desk only picks the home screen someone opens on; it grants and removes nothing. */
export type Desk = { id: string; label: string; hint: string };

export const DESKS: Desk[] = [
  { id: "manager", label: "Manager", hint: "The whole carrier at a glance: service, money and what is stuck" },
  { id: "dispatch", label: "Dispatch", hint: "The live map, alerts and today's trucks" },
  { id: "planning", label: "Planning", hint: "Loads that still need a truck, spot offers and the optimizer's plans" },
  { id: "service", label: "Customer service", hint: "Shipments at risk, today's deliveries, quotes and claims" },
  { id: "billing", label: "Billing", hint: "What to invoice, what is unpaid and charges waiting for approval" },
  { id: "fleet", label: "Fleet", hint: "Trucks out of service, maintenance due and drivers' legal hours" },
];

export const deskLabel = (id?: string | null) => DESKS.find((d) => d.id === id)?.label || "";
