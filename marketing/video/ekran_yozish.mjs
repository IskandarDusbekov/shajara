// e-Shajara sahifalarini telefon ekranidek (1080x1920) yozib oladi — CapCut'da ovoz qo'shish uchun.
//
//   node marketing/video/ekran_yozish.mjs <BASE_URL> <SESSIONID> <TREE_KEY> [sahna...]
//
// Har sahna alohida mp4 bo'ladi: marketing/video/ekran/NN-nom.mp4 (ovozsiz, 30 fps).
// Barmoq bosgan joy yarim shaffof doira bilan ko'rsatiladi.

import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUTDIR = path.join(HERE, "ekran");
const CHROME = process.env.CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const FFMPEG = process.env.FFMPEG || "C:/Program Files (x86)/UDL/Client/4.8.2.744/ffmpeg.exe";
const [BASE, SESSION, TREE, ...ONLY] = process.argv.slice(2);
const PORT = 9333;
const VW = 405, VH = 720, DPR = 1080 / 405;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ------------------------------------------------------------------ CDP --
let ws, nextId = 1;
const pending = new Map();
const listeners = new Set();

async function connect() {
  for (let i = 0; i < 50; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" });
      const t = await res.json();
      ws = new WebSocket(t.webSocketDebuggerUrl);
      await new Promise((ok, bad) => { ws.onopen = ok; ws.onerror = bad; });
      ws.onmessage = (m) => {
        const msg = JSON.parse(m.data);
        if (msg.id && pending.has(msg.id)) {
          const { ok, bad } = pending.get(msg.id);
          pending.delete(msg.id);
          msg.error ? bad(new Error(msg.error.message)) : ok(msg.result);
        } else if (msg.method) listeners.forEach((f) => f(msg));
      };
      return;
    } catch { await sleep(200); }
  }
  throw new Error("Chrome'ga ulanib bo'lmadi");
}

function send(method, params = {}) {
  const id = nextId++;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((ok, bad) => pending.set(id, { ok, bad }));
}

async function js(expr) {
  const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error("JS: " + r.exceptionDetails.text + " " + expr.slice(0, 80));
  return r.result.value;
}

function waitEvent(name, ms = 15000) {
  return new Promise((ok) => {
    const f = (m) => { if (m.method === name) { listeners.delete(f); ok(m); } };
    listeners.add(f);
    setTimeout(() => { listeners.delete(f); ok(null); }, ms);
  });
}

async function go(url) {
  const loaded = waitEvent("Page.loadEventFired");
  await send("Page.navigate", { url });
  await loaded;
  await sleep(400);
}

// -------------------------------------------------------------- recorder --
let frames = null;
listeners.add((m) => {
  if (m.method === "Page.javascriptDialogOpening") send("Page.handleJavaScriptDialog", { accept: true });
});
listeners.add((m) => {
  if (m.method !== "Page.screencastFrame") return;
  send("Page.screencastFrameAck", { sessionId: m.params.sessionId });
  if (frames) frames.push({ t: m.params.metadata.timestamp, data: m.params.data });
});

async function record(name, body) {
  if (ONLY.length && !ONLY.some((o) => name.includes(o))) return;
  console.log("yozilmoqda:", name);
  frames = [];
  await send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: 1080, maxHeight: 1920 });
  await sleep(300);
  await body();
  await sleep(600);
  // oxirgi kadr ham to'liq ko'rinsin
  frames.push({ t: Date.now() / 1000 + 0.5, data: null });
  await send("Page.stopScreencast");
  const got = frames.filter((f) => f.data);
  const end = frames[frames.length - 1].t;
  frames = null;
  await encode(name, got, end);
}

async function encode(name, got, end) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ekran-"));
  let list = "";
  got.forEach((f, i) => {
    const p = path.join(dir, `f${String(i).padStart(5, "0")}.jpg`).replaceAll("\\", "/");
    fs.writeFileSync(p, Buffer.from(f.data, "base64"));
    const next = i + 1 < got.length ? got[i + 1].t : end;
    list += `file '${p}'\nduration ${Math.max(0.001, next - f.t).toFixed(4)}\n`;
    if (i + 1 === got.length) list += `file '${p}'\n`;
  });
  const lp = path.join(dir, "list.txt");
  fs.writeFileSync(lp, list);
  fs.mkdirSync(OUTDIR, { recursive: true });
  const out = path.join(OUTDIR, name + ".mp4");
  const r = spawnSync(FFMPEG, ["-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", lp,
    "-vf", "scale=1080:1920:flags=lanczos,fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium",
    "-crf", "17", "-threads", "2", "-movflags", "+faststart", out], { stdio: "inherit" });
  if (r.status) throw new Error("ffmpeg xato");
  fs.rmSync(dir, { recursive: true, force: true });
  console.log("  ->", out, (end - got[0].t).toFixed(1) + "s,", got.length, "kadr");
}

// ---------------------------------------------------------------- input --
async function touch(type, x, y) {
  await send("Input.dispatchTouchEvent", {
    type, touchPoints: type === "touchEnd" ? [] : [{ x, y, radiusX: 8, radiusY: 8, force: 1 }],
  });
}

async function tap(x, y, hold = 110) {
  await touch("touchStart", x, y);
  await sleep(hold);
  await touch("touchEnd", x, y);
}

async function drag(x1, y1, x2, y2, ms = 900) {
  const steps = Math.round(ms / 16);
  await touch("touchStart", x1, y1);
  for (let i = 1; i <= steps; i++) {
    const k = i / steps, e = 1 - Math.pow(1 - k, 2.2);   // tez boshlanadi: «bosib turish» deb tushunilmasin
    await touch("touchMove", x1 + (x2 - x1) * e, y1 + (y2 - y1) * e);
    await sleep(16);
  }
  await sleep(60);
  await touch("touchEnd", x2, y2);
}

// Xaritaning bo'sh joyini topadi (kartochka yoki tugma ustida emas) — kartochkani surib yubormaslik uchun.
async function freePoint(x, y) {
  return js(`(() => { const bad = "[data-person], [class*=leaf], button, a, input, .nc-card, .next-card, .pp-panel, header, nav";
    for (let r = 0; r < 160; r += 8) for (let a = 0; a < 6.28; a += 0.5) {
      const px = ${x} + r * Math.cos(a), py = ${y} + r * Math.sin(a);
      if (px < 20 || px > 330 || py < 90 || py > 640) continue;
      const el = document.elementFromPoint(px, py); if (el && !el.closest(bad)) return [px, py];
    } return [${x}, ${y}]; })()`);
}

async function pan(dx, dy, x = 200, y = 400, ms = 1400) {
  const [sx, sy] = await freePoint(x - dx / 2, y - dy / 2);
  await drag(sx, sy, sx + dx, sy + dy, ms);
}

async function mapPrep() {
  if (await rect("#nc-min:not([hidden])")) { await tapEl("#nc-min", 700); }
  await tapEl('[data-map-action="zoom-in"]', 500);
  await tapEl('[data-map-action="zoom-in"]', 700);
}

async function rect(sel) {
  return js(`(() => { const el = document.querySelector(${JSON.stringify(sel)}); if (!el) return null;
    el.scrollIntoView({block: "nearest"}); const r = el.getBoundingClientRect();
    return {x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height}; })()`);
}

async function tapEl(sel, pause = 350) {
  const r = await rect(sel);
  if (!r) throw new Error("topilmadi: " + sel);
  await tap(r.x, r.y);
  await sleep(pause);
}

async function typeText(text, perChar = 110) {
  for (const ch of text) {
    await send("Input.insertText", { text: ch });
    await sleep(perChar);
  }
}

async function smoothScroll(px, ms) {
  await js(`new Promise(ok => { const y0 = scrollY, t0 = performance.now(), d = ${ms};
    (function f(t) { const k = Math.min(1, (t - t0) / d), e = k < .5 ? 2*k*k : 1 - Math.pow(-2*k + 2, 2) / 2;
      scrollTo(0, y0 + ${px} * e); k < 1 ? requestAnimationFrame(f) : ok(); })(t0); })`);
}

// Barmoq izi: bosilgan joyda yarim shaffof doira.
const FINGER = `(() => {
  if (window.__finger) return; window.__finger = 1;
  const add = () => {
    const s = document.createElement("style");
    s.textContent = ".__f{position:fixed;z-index:2147483647;width:44px;height:44px;margin:-22px 0 0 -22px;border-radius:50%;" +
      "background:rgba(255,255,255,.55);border:2px solid rgba(20,60,40,.35);box-shadow:0 2px 10px rgba(0,0,0,.25);" +
      "pointer-events:none;transition:opacity .35s,transform .35s;transform:scale(.6);opacity:0}" +
      ".__f.on{opacity:1;transform:scale(1)}";
    document.head.appendChild(s);
    const d = document.createElement("div"); d.className = "__f"; document.body.appendChild(d);
    const at = (e) => { const t = e.touches ? e.touches[0] : e; if (!t) return; d.style.left = t.clientX + "px"; d.style.top = t.clientY + "px"; };
    addEventListener("touchstart", (e) => { at(e); d.classList.add("on"); }, {capture: true, passive: true});
    addEventListener("touchmove", at, {capture: true, passive: true});
    addEventListener("touchend", () => setTimeout(() => d.classList.remove("on"), 120), {capture: true, passive: true});
  };
  document.readyState === "loading" ? addEventListener("DOMContentLoaded", add) : add();
})();`;

// --------------------------------------------------------------- scenes --
async function main() {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "ekran-chrome-"));
  const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
    "--no-first-run", "--no-default-browser-check", "--hide-scrollbars", "--mute-audio", "--lang=uz",
    `--window-size=${VW},${VH}`], { stdio: "ignore" });
  try {
    await connect();
    await send("Page.enable");
    await send("Runtime.enable");
    await send("Network.enable");
    await send("Emulation.setDeviceMetricsOverride", { width: VW, height: VH, deviceScaleFactor: DPR, mobile: true });
    await send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
    await send("Emulation.setUserAgentOverride", {
      userAgent: "Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36",
    });
    await send("Page.addScriptToEvaluateOnNewDocument", { source: FINGER });
    const host = new URL(BASE).hostname;

    // 1) Ochiq bosh sahifa (kirmagan holda)
    if (!ONLY.length || ONLY.some((o) => "01-bosh-sahifa".includes(o))) await go(BASE + "/");
    await record("01-bosh-sahifa", async () => {
      await sleep(1800);
      await smoothScroll(620, 3200);
      await sleep(900);
      await smoothScroll(700, 3200);
      await sleep(900);
      await smoothScroll(700, 3200);
      await sleep(1200);
    });

    await send("Network.setCookie", { name: "sessionid", value: SESSION, domain: host, path: "/" });

    // 2) Shajara xaritasi: surish
    if (!ONLY.length || ONLY.some((o) => "02-shajara-xaritasi".includes(o))) await go(`${BASE}/shajara/${TREE}/`);
    await record("02-shajara-xaritasi", async () => {
      await sleep(1500);
      await mapPrep();
      await sleep(600);
      await pan(-60, -260);
      await sleep(700);
      await pan(210, -40);
      await sleep(700);
      await pan(-200, 180, 200, 400, 1600);
      await sleep(700);
      await pan(30, 260);
      await sleep(1200);
    });

    // 3) Qarindosh qo'shish: kartochka -> Farzandi -> ism -> Saqlash
    if (!ONLY.length || ONLY.some((o) => "03-qarindosh-qoshish".includes(o))) await go(`${BASE}/shajara/${TREE}/`);
    await record("03-qarindosh-qoshish", async () => {
      await sleep(800);
      if (await rect("#nc-min:not([hidden])")) await tapEl("#nc-min", 700);
      await tapEl('[data-map-action="zoom-in"]', 700);
      await sleep(400);
      const pid = await js(`(() => { const vis = [...document.querySelectorAll(".leaf-node")].filter(n => {
          const r = n.getBoundingClientRect(); return r.top > 100 && r.bottom < 600 && r.left > 10 && r.right < 395; });
        const c = vis.find(n => !n.classList.contains("leaf-node-ayol") && !n.classList.contains("leaf-node-root")) || vis[0];
        return c ? c.dataset.person : null; })()`);
      if (!pid) throw new Error("ko'rinadigan kartochka yo'q");
      await tapEl(`.leaf-node[data-person="${pid}"]`, 1400);
      await tapEl('#pp-relations a[data-relation="farzand"]', 1000);
      await tapEl("#qa-first", 500);
      await typeText("Aziza", 170);
      await sleep(900);
      await tapEl("#qa-born", 400);
      await typeText("2016", 160);
      await sleep(900);
      await tapEl(".qa-save", 300);
      await waitEvent("Page.loadEventFired", 8000);
      await sleep(3200);
    });

    // 4) Bosh sahifa: doiralar va oila yangiliklari, keyin profil
    if (!ONLY.length || ONLY.some((o) => "04-yangiliklar-profil".includes(o))) await go(`${BASE}/shajaralarim/`);
    await record("04-yangiliklar-profil", async () => {
      await sleep(3200);
      await go(`${BASE}/profil/`);
      await sleep(1800);
      await smoothScroll(380, 2600);
      await sleep(1400);
    });
  } finally {
    try { ws?.close(); } catch {}
    chrome.kill();
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
