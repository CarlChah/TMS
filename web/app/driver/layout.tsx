import type { Metadata, Viewport } from "next";
import "./driver.css";

export const metadata: Metadata = {
  title: "GehirnTruckOp Driver",
  description: "Your trip, stops, hours and messages.",
  manifest: "/driver.webmanifest",
  appleWebApp: { capable: true, title: "Driver", statusBarStyle: "black-translucent" },
  icons: { apple: "/driver-180.png" },
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#0c0d0f" };

export default function DriverLayout({ children }: { children: React.ReactNode }) {
  return children;
}
