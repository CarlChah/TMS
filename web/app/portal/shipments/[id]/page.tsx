import View from "./view";

// The desktop app ships the screens as plain files, so one page is prepared ahead for all shipments;
// the page reads the real number from the address (lib/route.ts). The online version is unaffected.
export function generateStaticParams() {
  return [{ id: "_" }];
}

export default function Page() {
  return <View />;
}
