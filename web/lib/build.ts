/** True in the desktop app's build (`npm run build:desktop`): the screens are plain files that the API serves
 * itself, on the person's own computer. Kept out of the "use client" files so the page layout can read it too. */
export const DESKTOP = process.env.NEXT_PUBLIC_DESKTOP === "1";

/** Added where the TMS hands out a link to send to someone else. In the desktop app the address is this computer's,
 * so the link opens nowhere else; saying so beats a customer or driver getting a link that does nothing. */
export const LOCAL_LINK_NOTE = DESKTOP ? " It opens on this computer only: the desktop app keeps everything here. To send links to other people, use the online version." : "";
