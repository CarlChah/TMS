"use client";
import ControlTower from "@/components/ControlTower";
import DeskHome, { HomeHead } from "@/components/DeskHome";
import { useAuth } from "@/lib/auth";

/** Home: each office desk opens on its own work. The dispatch desk opens on the control tower itself. */
export default function Home() {
  const { me } = useAuth();
  const desk = me?.user.desk || "manager";
  if (desk === "dispatch") {
    return <ControlTower head={<HomeHead desk="dispatch" title="Dispatch home" lead="The control tower: every truck live, and what needs a dispatcher. Blue arrows are hauling freight, hollow ones are running empty." />} />;
  }
  return <DeskHome desk={desk} />;
}
