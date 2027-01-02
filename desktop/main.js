"use strict";
// GehirnTruckOp TMS, the desktop app.
//
// This file is the window. The TMS itself is the same program as the online version: the server in api/ and the
// screens in web/, packaged so the computer needs no Python, Node or Docker. On start the app
//   1. starts that server on this computer only (127.0.0.1), with its data in the person's own app-data folder,
//   2. waits until it answers,
//   3. shows its screens in a window.
// Quitting the app stops the server. Nothing leaves the computer unless real weather is switched on.
//
// Run from source:  npm start   (needs `make setup` once and `npm run build:desktop` in web/, see desktop/README.md)

const { app, BrowserWindow, Menu, dialog, ipcMain, session, shell, net: web } = require("electron");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const path = require("node:path");

const PREFERRED_PORT = 47815; // matches DEFAULT_PORT in api/app/desktop.py
const ALREADY_RUNNING = 3; // the server's exit code when another copy has the data folder open
const REPO = "carlchah/tms";
const DOWNLOAD_PAGE = `https://github.com/${REPO}/releases/latest`;
const GUIDE_PAGE = `https://github.com/${REPO}/blob/main/docs/desktop.md`;
const SELF_TEST_DIR = process.env.TMS_DESKTOP_SELFTEST || ""; // set by the build to check a packaged app (see selftest.js)
const isMac = process.platform === "darwin";

// The self-test and anyone trying a build can point the app at a throwaway profile instead of the real one.
if (process.env.TMS_DESKTOP_USER_DATA) app.setPath("userData", path.resolve(process.env.TMS_DESKTOP_USER_DATA));
app.setName("GehirnTruckOp");
// The live map is drawn with WebGL. On a computer with no usable graphics card (a virtual machine, some remote
// desktops) let it be drawn in software instead of not at all. Chromium keeps this off for the open web; this
// window only ever shows the TMS's own pages, from this computer.
app.commandLine.appendSwitch("enable-unsafe-swiftshader");
// The browser engine would otherwise ask Google's servers for updates to parts of itself. This app says it keeps to
// this computer, so it does not: the only things it asks the internet are listed in docs/desktop.md.
app.commandLine.appendSwitch("disable-component-update");
app.commandLine.appendSwitch("disable-background-networking");

const userData = app.getPath("userData");
const dataDir = path.join(userData, "data");
const logDir = path.join(userData, "logs");
const logFile = path.join(logDir, "server.log");
const settingsFile = path.join(userData, "settings.json");
const signInFile = path.join(userData, "signin.json");

let mainWindow = null;
let server = null; // { child, port, exited }
let origin = ""; // http://127.0.0.1:<port> once the server is up
let quitting = false;
let restarting = false;
let settings = readJson(settingsFile, {});

function readJson(file, fallback) {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return fallback;
  }
}
function writeJson(file, value) {
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file + ".tmp", JSON.stringify(value), { mode: 0o600 });
    fs.renameSync(file + ".tmp", file);
  } catch {}
}
const saveSettings = () => writeJson(settingsFile, settings);

// ----------------------------------------------------------------------------- the server
function serverCommand(port) {
  if (app.isPackaged) {
    const exe = path.join(process.resourcesPath, "backend", process.platform === "win32" ? "tms-backend.exe" : "tms-backend");
    return { cmd: exe, cwd: path.dirname(exe), args: ["--port", String(port), "--data-dir", dataDir, "--web-dir", path.join(process.resourcesPath, "web"), "--exit-with-parent"] };
  }
  // From source: the repository's own Python environment and freshly built screens.
  const repo = path.join(__dirname, "..");
  const python = process.env.TMS_DESKTOP_PYTHON || path.join(repo, ".venv", process.platform === "win32" ? "Scripts\\python.exe" : "bin/python");
  return { cmd: python, cwd: path.join(repo, "api"), args: ["-m", "app.desktop", "--port", String(port), "--data-dir", dataDir, "--web-dir", path.join(repo, "web", "out"), "--exit-with-parent"] };
}

function portIsFree(port) {
  return new Promise((resolve) => {
    const probe = net.createServer();
    probe.once("error", () => resolve(false));
    probe.listen({ port, host: "127.0.0.1", exclusive: true }, () => probe.close(() => resolve(true)));
  });
}
function anyFreePort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", reject);
    probe.listen({ port: 0, host: "127.0.0.1" }, () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}
/** The same port every time where possible: the sign-in the window remembers belongs to the address, port included. */
async function pickPort(avoid) {
  for (const p of [PREFERRED_PORT, settings.port]) if (p && p !== avoid && (await portIsFree(p))) return p;
  return anyFreePort();
}

function healthy(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/health", timeout: 2000 }, (res) => {
      let body = "";
      res.on("data", (d) => (body += d));
      res.on("end", () => resolve(res.statusCode === 200 && body.includes('"ok"')));
    });
    req.on("timeout", () => req.destroy());
    req.on("error", () => resolve(false));
  });
}

function startLog() {
  fs.mkdirSync(logDir, { recursive: true });
  try {
    if (fs.existsSync(logFile)) fs.renameSync(logFile, path.join(logDir, "server.previous.log"));
  } catch {}
  const out = fs.createWriteStream(logFile, { flags: "a" });
  out.on("error", () => {});
  out.write(`${new Date().toISOString()} GehirnTruckOp ${app.getVersion()} on ${process.platform} ${process.arch}\n`);
  return out;
}
function logTail(lines = 12) {
  try {
    return fs.readFileSync(logFile, "utf8").trim().split("\n").slice(-lines).join("\n");
  } catch {
    return "";
  }
}

/** Start the server on `port` and wait until it answers. Resolves with what happened. */
function launch(port, log) {
  return new Promise((resolve) => {
    const { cmd, args, cwd } = serverCommand(port);
    let child;
    try {
      child = spawn(cmd, args, {
        cwd, windowsHide: true, stdio: ["pipe", "pipe", "pipe"],
        env: { ...process.env, TMS_APP_VERSION: app.getVersion(), PYTHONUNBUFFERED: "1", PYTHONUTF8: "1" },
      });
    } catch (e) {
      resolve({ ok: false, reason: `The TMS server could not be started: ${e.message}` });
      return;
    }
    const me = { child, port, exited: false, code: null };
    let settled = false;
    const done = (result) => {
      if (settled) return;
      settled = true;
      clearInterval(poll);
      resolve(result);
    };
    child.stdout.on("data", (d) => log.write(d));
    child.stderr.on("data", (d) => log.write(d));
    child.stdin.on("error", () => {});
    child.on("error", (e) => {
      me.exited = true;
      done({ ok: false, reason: `The TMS server could not be started: ${e.message}` });
    });
    child.on("exit", (code) => {
      me.exited = true;
      me.code = code;
      log.write(`${new Date().toISOString()} server stopped (code ${code})\n`);
      if (!settled) done({ ok: false, code, reason: code === ALREADY_RUNNING ? "already-running" : "The TMS server stopped while starting." });
      else if (server === me && !quitting && !restarting) serverDied();
    });
    const started = Date.now();
    const poll = setInterval(async () => {
      if (settled || me.exited) return;
      if (await healthy(port)) done({ ok: true, server: me });
      else if (Date.now() - started > 180000) {
        child.kill();
        done({ ok: false, reason: "The TMS server did not answer within three minutes." });
      }
    }, 300);
  });
}

async function startServer() {
  const log = startLog();
  let port = await pickPort();
  let result = await launch(port, log);
  if (!result.ok && result.reason !== "already-running") {
    // Most likely something else took the port between the check and the start. Once more, elsewhere.
    port = await pickPort(port);
    result = await launch(port, log);
  }
  if (!result.ok) return result;
  server = result.server;
  origin = `http://127.0.0.1:${port}`;
  settings.port = port;
  saveSettings();
  return result;
}

function stopServer() {
  const s = server;
  server = null;
  if (!s || s.exited) return Promise.resolve();
  return new Promise((resolve) => {
    const force = setTimeout(() => {
      try {
        s.child.kill();
      } catch {}
      resolve();
    }, 5000);
    s.child.once("exit", () => {
      clearTimeout(force);
      resolve();
    });
    // The server watches its standard input and stops cleanly when it closes (see app/desktop.py).
    try {
      s.child.stdin.end();
    } catch {}
  });
}

async function serverDied() {
  if (quitting || !mainWindow) return;
  if (SELF_TEST_DIR) return require("./selftest").abort({ win: mainWindow, dir: SELF_TEST_DIR, logFile, reason: "The TMS server stopped while the test was running." });
  const { response } = await dialog.showMessageBox(mainWindow, {
    type: "error", buttons: ["Start it again", "Show the log", "Quit"], defaultId: 0, cancelId: 2,
    message: "The TMS stopped unexpectedly", detail: "Your data is safe: it is saved as you work. Starting again picks up where the clock stopped.",
  });
  if (response === 1) shell.showItemInFolder(logFile);
  if (response === 2 || response === 1) return app.quit();
  await boot();
}

// ----------------------------------------------------------------------------- windows
const ours = (url) => !!origin && (url === origin || url.startsWith(origin + "/") || url.startsWith("blob:" + origin));
const loadingPage = path.join(__dirname, "loading.html");

function openOutside(url) {
  if (/^(https?:|mailto:)/i.test(url)) shell.openExternal(url);
}

const webPreferences = () => ({ preload: path.join(__dirname, "preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false, plugins: true });

function createMainWindow() {
  const b = settings.window || {};
  const win = new BrowserWindow({
    width: b.width || 1440, height: b.height || 900, x: b.x, y: b.y, minWidth: 400, minHeight: 560,
    backgroundColor: "#0c0d0f", show: false, title: "GehirnTruckOp TMS",
    icon: process.platform === "linux" ? path.join(__dirname, "assets", "icon.png") : undefined,
    webPreferences: webPreferences(),
  });
  if (b.maximized) win.maximize();
  win.once("ready-to-show", () => win.show());
  win.on("close", () => {
    settings.window = { ...win.getNormalBounds(), maximized: win.isMaximized() };
    saveSettings();
  });
  win.on("closed", () => {
    if (mainWindow === win) mainWindow = null;
  });
  return win;
}

app.on("web-contents-created", (_e, contents) => {
  // A link to one of the TMS's own pages opens in another window of the app; anything else opens in the person's browser.
  contents.setWindowOpenHandler(({ url }) => {
    if (ours(url) || url === "about:blank" || url === "") {
      return { action: "allow", overrideBrowserWindowOptions: { width: 1180, height: 820, backgroundColor: "#0c0d0f", autoHideMenuBar: true, webPreferences: webPreferences() } };
    }
    openOutside(url);
    return { action: "deny" };
  });
  contents.on("will-navigate", (e, url) => {
    if (ours(url)) return;
    e.preventDefault();
    openOutside(url);
  });
});

function status(text, failed = false) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.webContents.executeJavaScript(`window.setStatus && window.setStatus(${JSON.stringify(text)}, ${failed})`).catch(() => {});
}

/** Show the loading page, start the server, then show the TMS. Also how the app recovers if the server stops. */
async function boot() {
  restarting = true;
  if (!mainWindow || mainWindow.isDestroyed()) mainWindow = createMainWindow();
  await mainWindow.loadFile(loadingPage);
  status("Starting the TMS on this computer");
  await stopServer();
  const slow = setTimeout(() => status("Still starting. The first start after installing takes longest, while the computer checks the app."), 12000);
  const result = await startServer();
  clearTimeout(slow);
  restarting = false;
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (!result.ok) {
    if (SELF_TEST_DIR) return require("./selftest").abort({ win: mainWindow, dir: SELF_TEST_DIR, logFile, reason: result.reason, stop: stopServer });
    const running = result.reason === "already-running";
    status(running ? "GehirnTruckOp is already open" : "The TMS could not start", true);
    const { response } = await dialog.showMessageBox(mainWindow, running
      ? { type: "info", buttons: ["Quit"], message: "GehirnTruckOp is already open", detail: "Another copy is using your data. Close it first, or use that window." }
      : { type: "error", buttons: ["Try again", "Show the log", "Quit"], defaultId: 0, cancelId: 2, message: "The TMS could not start", detail: `${result.reason}\n\n${logTail(8)}`.slice(0, 1500) });
    if (!running && response === 0) return boot();
    if (!running && response === 1) shell.showItemInFolder(logFile);
    return app.quit();
  }
  await mainWindow.loadURL(origin + "/");
  if (SELF_TEST_DIR) require("./selftest").run({ win: mainWindow, origin, dir: SELF_TEST_DIR, logFile, stop: stopServer });
  else if (app.isPackaged) setTimeout(() => checkForUpdate(false), 8000);
}

// ----------------------------------------------------------------------------- staying signed in
// The window keeps the sign-in in storage that belongs to the address, port included. If the usual port is ever
// taken and the app has to use another, that storage starts empty and the person would seem to have lost their
// work. So the sign-in is also kept in a small file here, and given back to the page when its storage has none.
const fromOurPage = (event) => !!origin && String(event.senderFrame && event.senderFrame.url).startsWith(origin + "/");
ipcMain.on("tms:signin:get", (event) => {
  event.returnValue = fromOurPage(event) ? readJson(signInFile, {}) : {};
});
ipcMain.on("tms:signin:set", (event, values) => {
  if (!fromOurPage(event) || !values || typeof values !== "object") return;
  const clean = {};
  for (const [k, v] of Object.entries(values)) if (/^tms_[a-z_]+$/.test(k) && typeof v === "string" && v.length < 400) clean[k] = v;
  writeJson(signInFile, clean);
});

// ----------------------------------------------------------------------------- newer versions
const newer = (a, b) => {
  const x = a.split(".").map(Number), y = b.split(".").map(Number);
  for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0);
  return false;
};
/** Ask GitHub what the latest release is. Quiet unless there is one, or the person asked. */
async function checkForUpdate(asked) {
  const parent = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
  try {
    const res = await web.fetch(`https://api.github.com/repos/${REPO}/releases/latest`, { headers: { Accept: "application/vnd.github+json" } });
    if (!res.ok) throw new Error(String(res.status));
    const latest = String((await res.json()).tag_name || "").replace(/^v/, "");
    if (latest && newer(latest, app.getVersion())) {
      if (!asked && settings.toldAbout === latest) return;
      settings.toldAbout = latest;
      saveSettings();
      const { response } = await dialog.showMessageBox(parent, {
        type: "info", buttons: ["Open the download page", "Later"], defaultId: 0, cancelId: 1, message: `Version ${latest} is available`,
        detail: `You have ${app.getVersion()}. Install the new one over this one; your data stays where it is.`,
      });
      if (response === 0) shell.openExternal(DOWNLOAD_PAGE);
    } else if (asked) {
      dialog.showMessageBox(parent, { type: "info", message: "You have the latest version", detail: `GehirnTruckOp ${app.getVersion()}` });
    }
  } catch {
    if (!asked) return;
    const { response } = await dialog.showMessageBox(parent, {
      type: "info", buttons: ["Open the download page", "Close"], defaultId: 0, cancelId: 1, message: "Could not check for a newer version",
      detail: "This needs an internet connection. You can also look on the download page.",
    });
    if (response === 0) shell.openExternal(DOWNLOAD_PAGE);
  }
}

// ----------------------------------------------------------------------------- menu
function buildMenu() {
  const current = () => BrowserWindow.getFocusedWindow() || mainWindow;
  const go = (dir) => () => {
    const w = current();
    if (!w) return;
    const h = w.webContents.navigationHistory;
    if (dir < 0 && h.canGoBack()) h.goBack();
    if (dir > 0 && h.canGoForward()) h.goForward();
  };
  const dataItems = [
    { label: "Show where my data is kept", click: () => shell.openPath(dataDir) },
    { label: "Show the log", click: () => shell.showItemInFolder(logFile) },
  ];
  const template = [
    ...(isMac ? [{ label: app.name, submenu: [{ role: "about" }, { label: "Check for a newer version", click: () => checkForUpdate(true) }, { type: "separator" }, { role: "services" }, { type: "separator" }, { role: "hide" }, { role: "hideOthers" }, { role: "unhide" }, { type: "separator" }, { role: "quit" }] }] : []),
    { label: "File", submenu: [...dataItems, { type: "separator" }, isMac ? { role: "close" } : { role: "quit" }] },
    { label: "Edit", submenu: [{ role: "undo" }, { role: "redo" }, { type: "separator" }, { role: "cut" }, { role: "copy" }, { role: "paste" }, { role: "selectAll" }] },
    {
      label: "View",
      submenu: [
        { label: "Back", accelerator: isMac ? "Cmd+[" : "Alt+Left", click: go(-1) },
        { label: "Forward", accelerator: isMac ? "Cmd+]" : "Alt+Right", click: go(1) },
        { role: "reload" },
        { type: "separator" },
        { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" },
        { type: "separator" },
        { role: "togglefullscreen" },
        ...(app.isPackaged ? [] : [{ type: "separator" }, { role: "toggleDevTools" }]),
      ],
    },
    { role: "windowMenu" },
    {
      role: "help",
      submenu: [
        { label: "How the desktop app works", click: () => shell.openExternal(GUIDE_PAGE) },
        ...(isMac ? [] : [{ label: "Check for a newer version", click: () => checkForUpdate(true) }, { type: "separator" }, { role: "about" }]),
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ----------------------------------------------------------------------------- life of the app
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  });
  app.setAboutPanelOptions({
    applicationName: "GehirnTruckOp TMS", applicationVersion: app.getVersion(), version: "",
    copyright: "Transportation management for a carrier that owns its trucks.\nEverything in this app runs and stays on this computer.",
    website: `https://github.com/${REPO}`,
  });
  app.whenReady().then(() => {
    // Spell checking would make the browser engine download a dictionary from Google's servers. The app keeps to
    // this computer (see docs/desktop.md for the two things it does ask the internet), so it is switched off.
    try {
      session.defaultSession.setSpellCheckerEnabled(false);
      if (!isMac) session.defaultSession.setSpellCheckerLanguages([]);
    } catch {}
    buildMenu();
    // A file the TMS hands over (the Excel template, an invoice, a stored document) is saved where the person says,
    // starting from their Downloads folder. The build's tests name a folder instead, so no dialog waits for a click.
    session.defaultSession.on("will-download", (_e, item) => {
      const fixed = process.env.TMS_DESKTOP_DOWNLOADS;
      if (fixed) item.setSavePath(path.join(fixed, item.getFilename()));
      else item.setSaveDialogOptions({ defaultPath: path.join(app.getPath("downloads"), item.getFilename()) });
    });
    boot();
  });
  // One window is the app: closing it quits, on every system, so no server is left running unseen.
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", (e) => {
    if (quitting) return;
    quitting = true;
    if (server && !server.exited) {
      e.preventDefault();
      stopServer().finally(() => app.quit());
    }
  });
  process.on("exit", () => {
    try {
      if (server && !server.exited) server.child.kill();
    } catch {}
  });
}
