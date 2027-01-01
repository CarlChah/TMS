// Build the screens for the desktop app: plain files in web/out (see next.config.mjs).
// A script and not `TMS_DESKTOP=1 next build`, so the same command works on Windows, macOS and Linux.
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";

const next = createRequire(import.meta.url).resolve("next/dist/bin/next");
const run = spawnSync(process.execPath, [next, "build"], { stdio: "inherit", env: { ...process.env, TMS_DESKTOP: "1", NEXT_TELEMETRY_DISABLED: "1" } });
process.exit(run.status ?? 1);
