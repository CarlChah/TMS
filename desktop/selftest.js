"use strict";
// Checks a built app the way a person would use it, then quits. The build runs this on every system before an
// installer is published:   TMS_DESKTOP_SELFTEST=<folder for the results> <the app>
// It writes result.json and two screenshots into that folder, and the app's exit code says whether it passed.
//
// What it proves on each system: the packaged server starts, the screens load from it, a demo carrier opens,
// the two solvers work (HiGHS for truckloads, OR-Tools for city routes), a what-if run completes in a worker
// process of its own, and a page with a changing address (a tracking link) opens.
const { app } = require("electron");
const fs = require("node:fs");
const path = require("node:path");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const LIMIT_MINUTES = 25; // a build machine must never be left waiting on a test that cannot finish
const blank = () => ({ ok: false, version: app.getVersion(), platform: process.platform, arch: process.arch, electron: process.versions.electron, steps: [] });
const logTail = (logFile, lines = 40) => {
  try {
    return fs.readFileSync(logFile, "utf8").trim().split("\n").slice(-lines);
  } catch {
    return [];
  }
};
let finished = false;

/** The app could not get as far as the test (the server did not start, or stopped). Record why and leave: under
 *  test nobody is there to answer a dialog box. */
exports.abort = async function abort({ win, dir, logFile, reason, stop }) {
  if (finished) return;
  finished = true;
  const out = blank();
  out.steps.push({ name: "the TMS starts", ok: false, seconds: 0, error: String(reason).slice(0, 600) });
  out.log_tail = logTail(logFile);
  try {
    fs.mkdirSync(dir, { recursive: true });
    if (win && !win.isDestroyed()) fs.writeFileSync(path.join(dir, "failed.png"), (await win.webContents.capturePage()).toPNG());
  } catch {}
  try {
    fs.writeFileSync(path.join(dir, "result.json"), JSON.stringify(out, null, 2));
  } catch {}
  if (stop) await Promise.race([stop(), sleep(8000)]).catch(() => {});
  app.exit(1);
};

exports.run = async function run({ win, origin, dir, logFile, stop }) {
  fs.mkdirSync(dir, { recursive: true });
  const out = blank();
  const limit = setTimeout(() => {
    const at = out.steps.length ? `after "${out.steps[out.steps.length - 1].name}"` : "before the first step";
    out.steps.push({ name: "the whole test finishes in time", ok: false, seconds: LIMIT_MINUTES * 60, error: `Stopped ${at}: the test was still going after ${LIMIT_MINUTES} minutes.` });
    finish().catch(() => app.exit(1));
  }, LIMIT_MINUTES * 60 * 1000);
  win.webContents.on("render-process-gone", (_e, details) => {
    out.steps.push({ name: "the window keeps running", ok: false, seconds: 0, error: `The window's process ended: ${details && details.reason}` });
    finish().catch(() => app.exit(1));
  });
  const finish = async () => {
    if (finished) return;
    finished = true;
    clearTimeout(limit);
    out.log_tail = logTail(logFile, out.ok ? 15 : 40);
    fs.writeFileSync(path.join(dir, "result.json"), JSON.stringify(out, null, 2));
    await Promise.race([stop(), sleep(8000)]).catch(() => {}); // the server first, so nothing is left running
    app.exit(out.ok ? 0 : 1); // the verdict is the exit code
  };
  // A page that has crashed or frozen never answers; give up on one question after three minutes.
  const js = (code) => Promise.race([
    win.webContents.executeJavaScript(code, true),
    sleep(180000).then(() => Promise.reject(new Error("the window did not answer within three minutes"))),
  ]);
  const until = async (what, code, seconds = 60) => {
    const end = Date.now() + seconds * 1000;
    for (;;) {
      const v = await js(code).catch(() => null);
      if (v) return v;
      if (Date.now() > end) throw new Error(`Timed out waiting for: ${what}`);
      await sleep(400);
    }
  };
  // Calls the API from inside the page, as the page itself would: same address, the page's own sign-in.
  const call = (method, url, body) => js(`(async () => {
    const r = await fetch(${JSON.stringify(url)}, { method: ${JSON.stringify(method)}, cache: "no-store",
      headers: { Authorization: "Bearer " + (localStorage.getItem("tms_token") || ""), "Content-Type": "application/json" },
      body: ${body === undefined ? "undefined" : JSON.stringify(JSON.stringify(body))} });
    let data = null; try { data = await r.json(); } catch {}
    return { status: r.status, data };
  })()`);
  const shot = async (name) => {
    try {
      fs.writeFileSync(path.join(dir, name), (await win.webContents.capturePage()).toPNG());
    } catch {}
  };
  const step = async (name, fn) => {
    const t = Date.now();
    try {
      const detail = await fn();
      out.steps.push({ name, ok: true, seconds: +((Date.now() - t) / 1000).toFixed(1), detail: detail === undefined ? null : detail });
    } catch (e) {
      out.steps.push({ name, ok: false, seconds: +((Date.now() - t) / 1000).toFixed(1), error: String(e && e.message ? e.message : e).slice(0, 600) });
      throw e;
    }
  };

  try {
    await step("the sign-in screen is shown", async () => {
      await until("the demo button", `!!Array.from(document.querySelectorAll("button")).find((b) => /Try the demo/.test(b.textContent))`);
      await until("the desktop wording", `document.body.innerText.includes("This is the desktop app")`, 10);
      await sleep(600);
      await shot("1-sign-in.png");
      return js("location.pathname");
    });
    await step("a demo carrier opens", async () => {
      await js(`Array.from(document.querySelectorAll("button")).find((b) => /Try the demo/.test(b.textContent)).click()`);
      await until("the carrier's screens", `!!localStorage.getItem("tms_token") && !!document.querySelector("header .acct")`, 120);
      const meta = await call("GET", "/api/meta");
      if (meta.status !== 200) throw new Error(`/api/meta answered ${meta.status}`);
      return { company: meta.data.company, terminals: meta.data.terminals.length };
    });
    await step("the live clock moves", async () => {
      const a = (await call("GET", "/api/sim")).data.now;
      await until("a live connection", `!document.body.innerText.includes("Cannot reach the TMS server")`, 20);
      let b = a;
      for (let i = 0; i < 40 && b === a; i++) {
        await sleep(500);
        b = (await call("GET", "/api/sim")).data.now;
      }
      if (b === a) throw new Error(`the clock stayed at ${a}`);
      return { from: a, to: b };
    });
    await step("a truckload plan solves (HiGHS)", async () => {
      const r = await call("POST", "/api/planning/ftl/run", {});
      if (r.status !== 200 || !/optimal|feasible/.test(String(r.data.solve_status))) throw new Error(`answered ${r.status}: ${JSON.stringify(r.data).slice(0, 300)}`);
      return { solver: r.data.solver && r.data.solver.name, status: r.data.solve_status, columns: r.data.solver && r.data.solver.columns };
    });
    await step("city routes solve (OR-Tools)", async () => {
      const s = await call("POST", "/api/sim/step", { minutes: 200 }); // past the 06:00 wave of the first morning
      if (s.status !== 200) throw new Error(`step answered ${s.status}`);
      const r = await call("GET", "/api/planning/ltl");
      const plans = (r.data && r.data.pnd_plans) || [];
      const solved = plans.filter((p) => p.solver && /OR-Tools/.test(p.solver.name) && /optimal|feasible/.test(String(p.solve_status)));
      if (!solved.length) throw new Error(`no city route plan from OR-Tools: ${JSON.stringify(plans.map((p) => [p.solver && p.solver.name, p.solve_status])).slice(0, 300)}`);
      return { plans: solved.length, now: s.data.now };
    });
    await shot("2-live-map.png");
    await step("a what-if run completes in its own process", async () => {
      // From the what-if screen, where a person would be while one runs. TMS_DESKTOP_SELFTEST_ON_MAP leaves the live
      // map on screen instead: on a computer with no graphics card, drawing the map must not starve the run.
      if (!process.env.TMS_DESKTOP_SELFTEST_ON_MAP) {
        await win.loadURL(origin + "/whatif");
        await until("the what-if screen", `(document.querySelector("h1") || {}).textContent && /what-if/i.test(document.querySelector("h1").textContent)`, 40);
      }
      const made = await call("POST", "/api/lab/runs", { days: 2, policies: ["optimizer"], shock: { type: "fuel" } });
      if (made.status !== 200) throw new Error(`answered ${made.status}: ${JSON.stringify(made.data).slice(0, 300)}`);
      const end = Date.now() + 15 * 60 * 1000;
      for (;;) {
        await sleep(3000);
        const r = (await call("GET", "/api/lab/runs/" + made.data.id)).data || {};
        // per run: seconds it took / seconds the processor worked on it (far apart means the computer was busy elsewhere)
        if (r.status === "done") return { minutes_estimated: made.data.estimate_minutes, runs: (r.arms || []).map((a) => `${a.key}: ${a.seconds} s taken, ${a.cpu_seconds} s of processor, HiGHS ${JSON.stringify(a.solver || {})}`) };
        if (r.status === "failed" || r.status === "cancelled") throw new Error(`the run ${r.status}: ${r.error}`);
        if (Date.now() > end) throw new Error(`still ${r.status} at ${r.progress} after 15 minutes`);
      }
    });
    await step("a tracking link opens", async () => {
      const orders = await call("GET", "/api/orders?limit=1");
      const order = (orders.data.orders || orders.data)[0];
      const link = await call("POST", "/api/portal-admin/track-links", { order_id: order.id });
      if (link.status !== 200) throw new Error(`answered ${link.status}`);
      await win.loadURL(origin + link.data.path);
      await until("the shipment's page", `(document.querySelector("h1") || {}).textContent && document.querySelector("h1").textContent.includes(${JSON.stringify(order.number)})`, 40);
      await sleep(800);
      await shot("3-tracking-page.png");
      return link.data.path.replace(/[^/]+$/, "<code>");
    });
    out.ok = true;
  } catch {
    if (finished) return;
    // what the window showed when it went wrong, for whoever reads the build's results
    await shot("failed.png");
    out.failed_at = await js(`({ address: location.href, text: document.body.innerText.slice(0, 500) })`).catch(() => null);
  }

  await finish();
};
