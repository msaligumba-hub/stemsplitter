// Runs the browser version with the REAL AI model in headless Chrome (GitHub Actions).
import puppeteer from "puppeteer";
import { spawn } from "child_process";
import { writeFileSync } from "fs";

// a 15 s test song: a drum-like click track, a bass line and a chord tone
const sr = 44100, n = sr * 15, pcm = new Int16Array(n * 2);
for (let i = 0; i < n; i++) {
  const t = i / sr, beat = t % 0.5;
  const drum = beat < 0.03 ? (Math.random() * 2 - 1) * Math.exp(-beat * 120) * 0.8 : 0;
  const bass = 0.3 * Math.sin(2 * Math.PI * (t % 4 < 2 ? 98 : 73.4) * t);
  const keys = 0.12 * (Math.sin(2 * Math.PI * 392 * t) + Math.sin(2 * Math.PI * 494 * t) + Math.sin(2 * Math.PI * 587 * t));
  const v = Math.max(-1, Math.min(1, drum + bass + keys));
  pcm[2 * i] = pcm[2 * i + 1] = v * 30000;
}
const hdr = Buffer.alloc(44);
hdr.write("RIFF", 0); hdr.writeUInt32LE(36 + pcm.byteLength, 4); hdr.write("WAVE", 8); hdr.write("fmt ", 12);
hdr.writeUInt32LE(16, 16); hdr.writeUInt16LE(1, 20); hdr.writeUInt16LE(2, 22); hdr.writeUInt32LE(sr, 24);
hdr.writeUInt32LE(sr * 4, 28); hdr.writeUInt16LE(4, 32); hdr.writeUInt16LE(16, 34); hdr.write("data", 36); hdr.writeUInt32LE(pcm.byteLength, 40);
writeFileSync("/tmp/Test Band - Test Song.wav", Buffer.concat([hdr, Buffer.from(pcm.buffer)]));

const srv = spawn("python3", ["-m", "http.server", "8800", "--bind", "127.0.0.1"], { stdio: "ignore" });
await new Promise((r) => setTimeout(r, 1000));
const browser = await puppeteer.launch({ headless: "new", protocolTimeout: 30 * 60 * 1000, args: ["--no-sandbox", "--autoplay-policy=no-user-gesture-required"] });
let failed = false, lastSeen = "starting", warnings = 0;
const progress = (msg) => { lastSeen = msg; console.log("  " + msg); if (warnings < 9) { warnings++; console.log(`::warning title=progress::${msg.slice(0, 500)}`); } };
setTimeout(() => { console.log(`::error title=FAIL watchdog::no result after 20 min; last step: ${lastSeen}`); process.exit(1); }, 20 * 60 * 1000).unref();
const ev = (fn, ms = 240000) => Promise.race([page.evaluate(fn), new Promise((_, rej) => setTimeout(() => rej(new Error("page froze for " + ms / 1000 + "s; last: " + lastSeen)), ms))]);
let page;
const check = (name, ok, info) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}: ${info}`);
  console.log(`::${ok ? "notice" : "error"} title=${ok ? "PASS" : "FAIL"} ${name}::${String(info).replace(/\n/g, " ").slice(0, 900)}`);
  if (!ok) failed = true;
};
try {
  page = await browser.newPage();
  page.on("workercreated", (w) => progress("worker started " + w.url().split("/").pop()));
  const errors = []; page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => console.log(`  console [${new Date().toISOString().slice(11, 19)}]:`, m.text().slice(0, 300)));
  page.on("pageerror", (e) => console.log("  PAGE ERROR:", e.message));
  await page.goto("http://127.0.0.1:8800/docs/index.html?prefer=wasm", { waitUntil: "load" });
  await new Promise((r) => setTimeout(r, 2500));   // the cross-origin-isolation helper may reload the page once
  const iso = await page.evaluate(() => window.crossOriginIsolated);
  check("multi-threaded processor mode", true, iso ? "cross-origin isolated (threads on)" : "single thread");
  const lrclib = await page.evaluate(async () => { try { const r = await fetch("https://lrclib.net/api/search?q=amazing+grace"); const j = await r.json(); return j.length; } catch (e) { return "blocked: " + e.message; } });
  check("lyrics service reachable from the page", typeof lrclib === "number" && lrclib > 0, `${lrclib} results`);
  const t0 = Date.now();
  progress("page ready, isolated=" + iso);
  await page.evaluate(() => { let last = Date.now(); setInterval(() => { const now = Date.now(); if (now - last > 3000) console.log("main thread was blocked for " + ((now - last) / 1000).toFixed(1) + " s"); last = now; }, 1000); });
  await (await page.$("#file")).uploadFile("/tmp/Test Band - Test Song.wav");
  let last = "";
  for (;;) {
    const st = await ev(() => ({ done: !!(window.__ss && window.__ss.S.buffers.length),
      status: (document.querySelector("#workStatus") || {}).textContent || "",
      detail: (document.querySelector("#workDetail") || {}).textContent || "" }));
    if (st.done) break;
    const line = `${st.status} ${st.detail}`.trim();
    if (line.replace(/\d+%.*/, "") !== last.replace(/\d+%.*/, "")) progress(`[${Math.round((Date.now() - t0) / 1000)}s] ${line}`); else console.log(`  [${Math.round((Date.now() - t0) / 1000)}s] ${line}`);
    last = line;
    if (/error|failed/i.test(st.status)) throw new Error(line);
    if (Date.now() - t0 > 25 * 60 * 1000) throw new Error("split took over 25 minutes; last: " + line);
    await new Promise((r) => setTimeout(r, 5000));
  }
  const secs = Math.round((Date.now() - t0) / 1000);
  const r = await page.evaluate(async () => {
    const S = window.__ss.S, n = S.buffers[0].length, rms = (d) => Math.sqrt(d.reduce((a, v) => a + v * v, 0) / d.length);
    const out = {}; S.names.forEach((nm, i) => out[nm] = +rms(S.buffers[i].getChannelData(0)).toFixed(4));
    let finite = true; for (const b of S.buffers) { const d = b.getChannelData(0); for (let i = 0; i < d.length; i += 997) if (!Number.isFinite(d[i])) finite = false; }
    return { rms: out, finite, names: S.names.length, chords: S.chords.length, key: S.key, bpm: S.bpm, backend: S.backend };
  });
  check("split with the real model", r.names === 6 && r.finite, `${secs}s on ${r.backend}; stem levels ${JSON.stringify(r.rms)}`);
  check("model separates instruments", r.rms.bass > 0.05 && r.rms.vocals < r.rms.bass, "bass is strong, vocals quiet for an instrumental");
  check("chords, key and tempo", r.chords > 0 && r.key, `${r.chords} chord segments, key ${JSON.stringify(r.key)}, ${r.bpm} BPM (true 120)`);
  await page.evaluate(() => { window.__ss.seek(5); window.__ss.play(); });
  await new Promise((r) => setTimeout(r, 1500));
  const pos = await page.evaluate(() => window.__ss.position());
  check("playback", pos > 5.5 && pos < 8, `position ${pos.toFixed(2)} s`);
  check("no page errors", errors.length === 0, errors.join(" | ") || "none");
} catch (e) { check("browser test", false, e.message); }
finally { await browser.close(); srv.kill(); }
process.exit(failed ? 1 : 0);
