import type { Metadata } from "next";
import "maplibre-gl/dist/maplibre-gl.css";
import "katex/dist/katex.min.css";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import Frame from "@/components/Frame";
import { DESKTOP } from "@/lib/build";

export const metadata: Metadata = {
  title: "GehirnTruckOp TMS · Fleet planning and live operations",
  description: "A transportation management system for an asset-owned carrier: orders, FTL and LTL planning, backhaul optimization, live operations and billing.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        {DESKTOP ? (
          // The desktop app carries its typefaces, so it looks right with no internet connection.
          <link href="/fonts/fonts.css" rel="stylesheet" />
        ) : (
          <>
            <link rel="preconnect" href="https://fonts.googleapis.com" />
            <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
            <link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet" />
          </>
        )}
        <meta name="theme-color" content="#0c0d0f" />
      </head>
      <body>
        <AuthProvider>
          <Frame>{children}</Frame>
        </AuthProvider>
      </body>
    </html>
  );
}
