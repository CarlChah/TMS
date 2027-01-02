"use strict";
// Drives a built desktop app the way a person would, across several starts. Linux only (it needs a virtual screen
// where there is no real one):
//
//   npm run dist:dir                                  # builds dist/linux-unpacked
//   xvfb-run -a node test/app.e2e.js                  # or: node test/app.e2e.js <path to the app's program>
//
// The app's own self-test (selftest.js) proves the solvers and the server on every system. This adds what only a
// real window can show: downloads, second windows, outside links, and that closing and reopening keeps your work.
const { _electron: electron } = require("playwright-core");
const { execFileSync, spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");

const program = path.resolve(process.argv[2] || path.join(__dirname, "..", "dist", "linux-unpacked", "gehirntruckop"));
const work = fs.mkdtempSync(path.join(os.tmpdir(), "tms-desktop-e2e-"));
const userData = path.join(work, "profile");
const downloads = path.join(work, "downloads");
const shots = process.env.TMS_E2E_SHOTS || path.join(work, "shots");
for (const d of [downloads, shots]) fs.mkdirSync(d, { recursive: true });
const env = { ...process.env, TMS_DESKTOP_USER_DATA: userData, TMS_DESKTOP_DOWNLOADS: downloads };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const problems = [];
const check = (ok, what) => { console.log((ok ? "  ok    " : "  FAIL  ") + what); if (!ok) problems.push(what); };
const serversRunning = () => {
  try {
    return execFileSync("pgrep", ["-f", "tms-backend.*" + userData]).toString().trim().split("\n").filter(Boolean).length;
  } catch {
    return 0;
  }
};

const netLog = path.join(work, "net.json"); // every connection the first start makes, written by the browser engine itself
async function open(extra = []) {
  const app = await electron.launch({ executablePath: program, args: ["--no-sandbox", ...extra], env });
  const win = await app.firstWindow();
  await win.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\//, { timeout: 120000 });
  const errors = [];
  win.on("pageerror", (e) => errors.push(String(e).slice(0, 200)));
  return { app, win, errors, origin: new URL(win.url()).origin };
}
const api = (win, method, url, body) => win.evaluate(async ([method, url, body]) => {
  const r = await fetch(url, { method, cache: "no-store", headers: { Authorization: "Bearer " + localStorage.getItem("tms_token"), "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  return { status: r.status, data: await r.json().catch(() => null) };
}, [method, url, body]);

(async () => {
  console.log("App: " + program);

  console.log("First start");
  let s = await open(["--log-net-log=" + netLog]);
  await s.win.getByRole("button", { name: /Try the demo/ }).click();
  await s.win.locator("header .acct").waitFor({ timeout: 60000 });
  check((await s.win.locator("header .acct").innerText()).toLowerCase().includes("kept on this computer"), "a demo opens and says it is kept on this computer");
  await s.win.locator(".maplibregl-canvas").waitFor({ timeout: 30000 }).then(() => check(true, "the live map is drawn"), () => check(false, "the live map is drawn"));
  const me = (await api(s.win, "GET", "/api/auth/me")).data;
  await sleep(2500);
  await s.win.screenshot({ path: path.join(shots, "desktop-control-tower.png") });

  console.log("Files");
  await s.win.goto(s.origin + "/data", { waitUntil: "networkidle" });
  await s.win.getByRole("button", { name: /template/i }).first().click();
  let saved = "";
  for (let i = 0; i < 40 && !saved; i++) { await sleep(250); saved = fs.readdirSync(downloads).find((f) => f.endsWith(".xlsx")) || ""; }
  check(!!saved && fs.readFileSync(path.join(downloads, saved)).subarray(0, 2).toString() === "PK", `a download is saved as a real file (${saved || "nothing saved"})`);

  console.log("Windows and links");
  const drivers = (await api(s.win, "GET", "/api/fleet")).data.drivers;
  const [second] = await Promise.all([s.app.waitForEvent("window"), s.win.evaluate((id) => { window.open("/driver?driver_id=" + id, "_blank", "noopener"); }, drivers[0].id)]);
  await second.waitForURL(/\/driver/);
  await second.locator("body").waitFor();
  await sleep(2500);
  const phone = await second.locator("body").innerText();
  check(!/Sign in|PIN/i.test(phone.slice(0, 200)) && phone.length > 40, "a page of the TMS opens in a second window, already signed in");
  await second.screenshot({ path: path.join(shots, "desktop-second-window.png") });
  await second.close();
  await s.app.evaluate(({ shell }) => { global.opened = []; shell.openExternal = (u) => { global.opened.push(u); return Promise.resolve(); }; });
  const before = s.app.windows().length;
  await s.win.evaluate(() => { window.open("https://gehirn.cc/network", "_blank"); });
  await sleep(800);
  const opened = await s.app.evaluate(() => global.opened);
  check(opened.includes("https://gehirn.cc/network") && s.app.windows().length === before, "a link to another site goes to the person's browser, not into the app");
  await s.win.evaluate(() => { location.href = "https://example.com/"; });
  await sleep(800);
  check(s.win.url().startsWith(s.origin), "the app's window never leaves the TMS");

  console.log("A claim is approved inside its card (the app has no pop-up question box)");
  await api(s.win, "POST", "/api/sim/step", { minutes: 1440 }); // a day on, so some freight has been picked up
  const list = (await api(s.win, "GET", "/api/orders?limit=1&status=picked_up,in_transit,delivered,invoiced")).data;
  const order = (list.orders || list)[0];
  const claim = await api(s.win, "POST", `/api/orders/${order.id}/claims`, { kind: "damage", description: "Two cartons crushed on the pallet corner.", amount_claimed: "240" });
  check(claim.status === 200, "a claim is recorded");
  await s.win.goto(s.origin + "/paperwork", { waitUntil: "networkidle" });
  const card = s.win.locator(".panel.flat", { hasText: claim.data && claim.data.number });
  await card.getByRole("button", { name: "Approve", exact: true }).click();
  await card.getByRole("button", { name: "Approve claim" }).click();
  await card.getByRole("button", { name: "Mark paid" }).waitFor({ timeout: 15000 }).then(() => check(true, "approving asks for the amount in the card and goes through"), () => check(false, "approving asks for the amount in the card and goes through"));

  console.log("A tracking link");
  const link = (await api(s.win, "POST", "/api/portal-admin/track-links", { order_id: order.id })).data;
  await s.win.goto(s.origin + link.path, { waitUntil: "networkidle" });
  await s.win.locator("h1", { hasText: order.number }).waitFor({ timeout: 20000 }).then(() => check(true, "a page with a changing address opens"), () => check(false, "a page with a changing address opens"));
  await s.win.goto(s.origin + "/", { waitUntil: "networkidle" });
  const clock = (await api(s.win, "POST", "/api/sim/step", { minutes: 90 })).data.now;
  check(s.errors.length === 0, "no page errors" + (s.errors.length ? ": " + s.errors.join(" | ") : ""));

  console.log("A second copy started while the app is open");
  const copy = spawn(program, ["--no-sandbox"], { env, stdio: "ignore" });
  const code = await new Promise((r) => { const t = setTimeout(() => { copy.kill(); r("still running"); }, 15000); copy.on("exit", (c) => { clearTimeout(t); r(c); }); });
  check(code === 0 && serversRunning() === 1, `it steps aside and leaves one server running (exit ${code}, servers ${serversRunning()})`);

  console.log("Quit and open again");
  await s.app.close();
  await sleep(1500);
  // The app says it keeps to this computer. The one thing it may ask the internet by itself is whether a newer
  // version exists (GitHub). Anything else, such as the browser engine fetching a dictionary, is a fault.
  const outside = new Set();
  try {
    for (const m of fs.readFileSync(netLog, "utf8").matchAll(/"(?:url|host)":"([^"]+)"/g)) {
      const host = m[1].replace(/^[a-z]+:\/\//, "").split("/")[0].replace(/:\d+$/, "");
      if (host && !/^(127\.0\.0\.1|localhost|api\.github\.com)$/.test(host)) outside.add(host);
    }
    check(outside.size === 0, "nothing was sent to an outside server" + (outside.size ? " (it contacted " + [...outside].join(", ") + ")" : ""));
  } catch (e) {
    check(false, "the record of connections could be read: " + e.message);
  }
  await sleep(1500);
  check(serversRunning() === 0, "quitting stops the server");
  s = await open();
  await s.win.locator("header .acct").waitFor({ timeout: 60000 }).then(() => check(true, "still signed in after reopening"), () => check(false, "still signed in after reopening"));
  const again = (await api(s.win, "GET", "/api/auth/me")).data;
  const now = (await api(s.win, "GET", "/api/sim")).data.now;
  check(again && me && again.company.public_id === me.company.public_id, "it is the same carrier");
  check(now >= clock, `the carrier's clock is where it was left (${clock} then, ${now} now)`);
  const firstOrigin = s.origin;
  await s.app.close();
  await sleep(1500);

  console.log("The usual port is taken by something else");
  const squatter = net.createServer();
  await new Promise((r) => squatter.listen({ port: Number(new URL(firstOrigin).port), host: "127.0.0.1" }, r));
  s = await open();
  check(s.origin !== firstOrigin, `the app starts on another port (${s.origin})`);
  await s.win.locator("header .acct").waitFor({ timeout: 60000 }).then(() => check(true, "and the person is still signed in to the same carrier"), () => check(false, "and the person is still signed in to the same carrier"));
  squatter.close();

  console.log("The app is killed outright");
  const pid = s.app.process().pid;
  process.kill(pid, "SIGKILL");
  let left = 1;
  for (let i = 0; i < 40 && left; i++) { await sleep(500); left = serversRunning(); }
  check(left === 0, "the server notices and stops by itself");

  console.log(problems.length ? `\n${problems.length} problem(s):\n- ` + problems.join("\n- ") : "\nAll good. Screenshots in " + shots);
  process.exit(problems.length ? 1 : 0);
})().catch((e) => { console.log("SCRIPT FAILED: " + String(e && e.stack || e).slice(0, 1500)); process.exit(1); });
