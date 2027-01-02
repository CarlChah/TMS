# The desktop app, for developers

People who only want to use the app: see [docs/desktop.md](../docs/desktop.md).

The desktop app is the same TMS as the online version, packaged so that a computer needs nothing else installed.
It has three parts:

| Part | What it is | Where it comes from |
| --- | --- | --- |
| The window | Electron: one app window, a menu, downloads, the update check | `desktop/main.js`, `preload.js`, `loading.html` |
| The server | The FastAPI app frozen into one folder with PyInstaller, Python and both solvers included | `api/app/desktop.py`, `desktop/backend/` |
| The screens | The Next.js app built as plain files, served by the server itself | `web/` with `npm run build:desktop`, `api/app/webapp.py` |

When the app starts it launches the server on `127.0.0.1` (port 47815 when it is free), waits for it to answer, and
opens the window on it. Data is a SQLite file in the user's app-data folder. Quitting the app stops the server; if the
app is killed, the server notices its standard input closing and stops by itself.

## Run it from source

```bash
make setup                       # once, in the repository root
make desktop                     # builds the screens, starts the one-program server
```

Then open <http://127.0.0.1:47815> in a browser. That is the whole desktop TMS without the window. To get the window too:

```bash
cd desktop && npm ci && npm start
```

## Build the installer for your own computer

```bash
make desktop-app                 # result in desktop/dist
```

Each system builds its own installer: a Mac makes the `.dmg`, Windows the `.exe`, Linux the `.AppImage` and `.deb`.
Nobody has to do this by hand, though. The [Desktop app workflow](../.github/workflows/desktop.yml) builds all of them
on every merge to `main` that touches the TMS and publishes them as a GitHub release, and the download links in the
README always point at the latest release.

## Tests

| What | How | Covers |
| --- | --- | --- |
| Server side | `cd api && pytest tests/test_desktop.py` | Serving the screens, staying on one computer, the data-folder lock, keeping a demo |
| Load check | `tms-backend --check` (or `python -m app.desktop --check`) | The packaged server can load everything it needs: both solvers, the API, the what-if worker. Seconds, and names what is missing. The workflow runs it before building each installer |
| Self-test | Start the app with `TMS_DESKTOP_SELFTEST=<folder>` | Built into every installer. Signs in, solves a truckload plan (HiGHS) and city routes (OR-Tools), runs a what-if in its own process, opens a tracking page; writes `result.json` and screenshots, exits 0 or 1. The workflow runs it on Mac, Windows and Linux |
| App test | `cd desktop && npm run dist:dir && xvfb-run -a npm test` | Linux. Downloads, second windows, outside links, a second copy, reopening, a taken port, a killed app, and that the app contacts no outside server by itself |
| Speed | `tms-backend --lab-benchmark` (add `--plain` for no profile) | Times one what-if run on this computer and shows where the time goes |

## Versions

`desktop/package.json` holds the first two numbers (`1.2`). The workflow adds the third, its run number, so every
release is newer than the last and the app's update check can compare them. Raise the first two by hand for a change
worth announcing.

## Rules for new screens

The screens are shipped as plain files, so a page cannot do a few things that work online. The `web` job in CI builds
the desktop version too, and fails when a page breaks one of these.

- **No server code in a page.** No route handlers, server actions, `headers()` or `cookies()`. Everything goes through the API.
- **An address with a changing part** (`/track/<code>`) needs the stand-in pattern used in `web/app/track/[code]`: a
  `page.tsx` with `generateStaticParams()` returning `_`, and the screen reading the real value with `useLastSegment()`
  from `web/lib/route.ts`, not `useParams()`.
- **No `window.prompt()`.** Electron does not have it. Ask in the page, as the claim card in `web/components/Paperwork.tsx` does.
- **No files from other sites.** The app must work offline: fonts are in `web/public/fonts`, and there are no map tiles.
- **Wording that differs** on the desktop goes behind `DESKTOP` from `web/lib/build.ts`.

## Signing

The installers are not signed with a paid certificate. The Mac app carries an ad-hoc signature (`identity: "-"`), which
Apple silicon requires and which keeps macOS from calling the app damaged; it does not remove the first-open warning.
To sign properly, add the certificates as repository secrets and set `CSC_LINK`, `CSC_KEY_PASSWORD` and the `APPLE_*`
notarization variables on the electron-builder step, then remove `identity` and `hardenedRuntime: false` from
`desktop/package.json`. What people see until then is written up in [docs/desktop.md](../docs/desktop.md).

## Things that were decided, and why

- **Electron rather than a lighter shell.** The screens were built and tested in Chromium. The system web views differ
  between Mac, Windows and Linux, and the live map needs WebGL to behave the same everywhere.
- **One port, one origin.** The server hands out the screens itself, so there is no cross-origin traffic and no second process.
- **A fixed port with a fallback.** Browser storage belongs to an address including its port, so the port should not change
  between starts. If 47815 is taken the app uses another one, and `preload.js` carries the sign-in across.
- **Local only.** The server listens on 127.0.0.1 and `LocalOnly` in `api/app/desktop.py` refuses requests that name another
  site or host, so a web page open in the person's browser cannot reach their data.
