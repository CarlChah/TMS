"use strict";
// Runs inside each window before the page's own scripts, with nothing of Node handed to the page.
//
// One job: keep the person signed in. The page keeps its sign-in in storage that belongs to the address, port
// included (see web/lib/api.ts). The app also keeps a copy in a small file (main.js), and this gives it back when
// the page's storage has none, which happens if the app ever has to use a different port.
const { contextBridge, ipcRenderer } = require("electron");

const isTms = location.protocol === "http:" && location.hostname === "127.0.0.1";
const KEY = /^tms_[a-z_]+$/;

function current() {
  const out = {};
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k && KEY.test(k)) out[k] = localStorage.getItem(k) || "";
  }
  return out;
}

if (isTms) {
  try {
    const kept = ipcRenderer.sendSync("tms:signin:get") || {};
    if (!Object.keys(current()).length) for (const [k, v] of Object.entries(kept)) if (KEY.test(k) && typeof v === "string") localStorage.setItem(k, v);
  } catch {}
  const keep = () => {
    try {
      ipcRenderer.send("tms:signin:set", current());
    } catch {}
  };
  // "tms-auth" is what the page announces whenever someone signs in or out; "storage" covers another window doing it.
  window.addEventListener("tms-auth", keep);
  window.addEventListener("storage", keep);
  window.addEventListener("pagehide", keep);
}

contextBridge.exposeInMainWorld("tmsDesktop", { platform: process.platform });
