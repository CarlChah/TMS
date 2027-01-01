"use client";
import ControlTower from "@/components/ControlTower";
import DeskHome from "@/components/DeskHome";
import { useAuth } from "@/lib/auth";
import { DESKS } from "@/lib/desks";

/** Home: each office desk opens on its own work. The dispatch desk opens on the control tower itself. */
export default function Home() {
  const { me } = useAuth();
  const desk = DESKS.some((d) => d.id === me?.user.desk) ? me!.user.desk! : "manager";
  return desk === "dispatch" ? <ControlTower home /> : <DeskHome desk={desk} />;
}
