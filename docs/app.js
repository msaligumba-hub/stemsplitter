// Stem Splitter (web): split a song in the browser and practice with it.
const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);       // test hooks: ?model=&prefer=wasm&ort=
const ORDER = ["vocals", "drums", "bass", "guitar", "piano", "other"];
const INFO = { vocals: ["Vocals", "#ff7aa8"], drums: ["Drums", "#ffb347"], bass: ["Bass", "#7bd88f"],
  guitar: ["Guitar", "#ff6b5b"], piano: ["Keys", "#6cb8ff"], other: ["Other", "#b392f0"] };
const fmt = (s) => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

// ------------------------------------------------------------ chord names
const SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"];
const FLAT_MAJ = new Set([5, 10, 3, 8, 1, 6]), FLAT_MIN = new Set([2, 7, 0, 5, 10, 3]);
const SUFFIX = { maj: "", min: "m", "7": "7", maj7: "maj7", m7: "m7", sus4: "sus4", sus2: "sus2" };
const usesFlats = (k) => k && (k.mode === "minor" ? FLAT_MIN : FLAT_MAJ).has(k.tonic);
const keyLabel = (k) => k ? (usesFlats(k) ? FLAT : SHARP)[k.tonic] + (k.mode === "minor" ? "m" : "") : "";
const chordLabel = (r, q, flats) => q === "N" ? "" : (flats ? FLAT : SHARP)[r] + SUFFIX[q];

// ------------------------------------------------------------ state
const S = { title: "", duration: 0, buffers: [], names: [], chords: [], key: null, bpm: 0, lyrics: null, backend: "" };
let ctx = null, master = null, gains = [], meters = [], sources = [];
let playing = false, startAt = 0, offset = 0, loop = { on: false, a: 0, b: 0 };
let vols = [], mutes = [], solos = [], worker = null;

function audio() {
  if (!ctx) {
    ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 44100 });
    master = ctx.createGain(); master.connect(ctx.destination);
  }
  return ctx;
}

// ------------------------------------------------------------ screens
function show(id) { for (const s of ["start", "work", "song"]) $(s).classList.toggle("hidden", s !== id); $("transport").classList.toggle("hidden", id !== "song"); }
$("device").textContent = navigator.gpu ? "Graphics card support (WebGPU) available" : "Will run on your processor";

// ------------------------------------------------------------ choosing a file
for (const id of ["file", "file2"]) $(id).addEventListener("change", (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) splitFile(f); });
const drop = $("drop");
["dragenter", "dragover"].forEach((ev) => document.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => document.addEventListener(ev, (e) => { e.preventDefault(); if (ev === "dragleave" && e.relatedTarget) return; drop.classList.remove("over"); }));
document.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) splitFile(f); });

async function splitFile(file) {
  stopPlayback();
  S.title = file.name.replace(/\.[^.]+$/, "");
  show("work"); $("workTitle").textContent = S.title; setWork("Reading the song...", 0, "");
  let decoded;
  try {
    decoded = await audio().decodeAudioData(await file.arrayBuffer());
  } catch (e) { return fail("This file couldn't be opened. Try an MP3 or WAV."); }
  const left = new Float32Array(decoded.getChannelData(0));
  const right = new Float32Array(decoded.numberOfChannels > 1 ? decoded.getChannelData(1) : decoded.getChannelData(0));
  S.duration = decoded.duration;
  if (worker) worker.terminate();
  worker = new Worker("worker.js");
  worker.onmessage = onWorker;
  worker.onerror = (e) => fail("Something went wrong while splitting: " + (e.message || "unknown error"));
  worker.postMessage({ type: "split", left, right, prefer: params.get("prefer") || "auto", modelUrl: params.get("model") || null,
    ortBase: params.get("ort") || null }, [left.buffer, right.buffer]);
}
function setWork(status, frac, detail) {
  if (status != null) $("workStatus").textContent = status;
  if (frac != null) $("workBar").style.width = `${Math.round(frac * 100)}%`;
  if (detail != null) $("workDetail").textContent = detail;
}
function fail(msg) { show("start"); alert(msg); }
$("cancel").onclick = () => { if (worker) worker.terminate(); worker = null; show(S.buffers.length ? "song" : "start"); };

function onWorker(e) {
  const m = e.data;
  if (m.type === "status") setWork(m.text, null, null);
  else if (m.type === "progress") {
    if (m.phase === "download") setWork(null, m.frac, `${m.mb} of ${m.totalMb} MB`);
    else setWork(null, m.frac, `${Math.round(m.frac * 100)}%`);
  } else if (m.type === "log") console.log(m.text);
  else if (m.type === "error") fail("Couldn't split the song:\n\n" + m.text);
  else if (m.type === "done") loadStems(m);
}

// ------------------------------------------------------------ the song
function loadStems(m) {
  const a = audio();
  S.backend = m.backend;
  $("device").textContent = m.backend === "webgpu" ? "Split on your graphics card" : "Split on your processor";
  const byName = Object.fromEntries(m.names.map((n, i) => [n, m.stems[i]]));
  S.names = ORDER.filter((n) => byName[n]);
  S.buffers = S.names.map((n) => {
    const [l, r] = byName[n], b = a.createBuffer(2, l.length, 44100);
    b.copyToChannel(l, 0); b.copyToChannel(r, 1); return b;
  });
  S.chords = m.chords ? m.chords.chords : []; S.key = m.chords ? m.chords.key : null; S.bpm = m.chords ? m.chords.bpm : 0;
  S.lyrics = null;
  gains.forEach((g) => g.disconnect()); gains = []; meters = [];
  vols = S.names.map(() => 1); mutes = S.names.map(() => false); solos = S.names.map(() => false);
  for (let i = 0; i < S.names.length; i++) {
    const g = a.createGain(), an = a.createAnalyser(); an.fftSize = 1024;
    g.connect(an); an.connect(master); gains.push(g); meters.push({ an, buf: new Float32Array(1024), lv: 0 });
  }
  offset = 0; loop = { on: false, a: 0, b: S.duration }; $("loop").classList.remove("on");
  $("title").textContent = S.title;
  $("details").textContent = [S.key ? `Key ${keyLabel(S.key)}` : "", S.bpm ? `${Math.round(S.bpm)} BPM` : "", `${S.names.length} stems`, fmt(S.duration)].filter(Boolean).join("   ·   ");
  $("total").textContent = fmt(S.duration);
  buildStrips(); applyGains(); show("song"); resize();
  findLyrics(false);
  window.__ss = { S, position, play, pause, seek, setLoop, mutes, solos, vols, applyGains };
}

function buildStrips() {
  const box = $("strips"); box.innerHTML = "";
  S.names.forEach((n, i) => {
    const [label, color] = INFO[n] || [n, "#6d8dff"];
    const d = document.createElement("div"); d.className = "strip"; d.style.setProperty("--c", color);
    d.innerHTML = `<div class="fader"><input type="range" min="0" max="150" value="100" aria-label="${label} volume"><div class="meter"><div></div></div></div>
      <span class="pct">100%</span><span class="nm">${label}</span><div class="ms"><button class="m" title="Mute">M</button><button class="s" title="Solo">S</button></div>`;
    const r = d.querySelector("input");
    r.oninput = () => { vols[i] = r.value / 100; d.querySelector(".pct").textContent = `${r.value}%`; applyGains(); };
    r.ondblclick = () => { r.value = 100; r.oninput(); };
    d.querySelector(".m").onclick = (e) => { mutes[i] = !mutes[i]; e.target.classList.toggle("on", mutes[i]); applyGains(); };
    d.querySelector(".s").onclick = (e) => { solos[i] = !solos[i]; e.target.classList.toggle("on", solos[i]); applyGains(); };
    box.appendChild(d);
  });
}
function applyGains() {
  const anySolo = solos.some(Boolean);
  gains.forEach((g, i) => {
    const audible = anySolo ? solos[i] : !mutes[i];
    g.gain.value = audible ? vols[i] : 0;
    const strip = $("strips").children[i]; if (strip) strip.classList.toggle("dimmed", !audible);
  });
}
$("reset").onclick = () => { vols = vols.map(() => 1); mutes = mutes.map(() => false); solos = solos.map(() => false); buildStrips(); applyGains(); };
$("vol").oninput = (e) => { if (master) master.gain.value = e.target.value / 100; };

// ------------------------------------------------------------ playback
function position() {
  if (!playing) return offset;
  let t = offset + (ctx.currentTime - startAt);
  if (loop.on && loop.b > loop.a && t >= loop.b) t = loop.a + ((t - loop.a) % (loop.b - loop.a));
  return Math.min(t, S.duration);
}
function stopSources() { sources.forEach((s) => { s.onended = null; try { s.stop(); } catch (e) {} }); sources = []; }
function play() {
  if (!S.buffers.length) return;
  audio(); if (ctx.state === "suspended") ctx.resume();
  if (offset >= S.duration - 0.05) offset = 0;
  if (loop.on && (offset < loop.a || offset >= loop.b)) offset = loop.a;
  startAt = ctx.currentTime + 0.04;
  sources = S.buffers.map((b, i) => {
    const s = ctx.createBufferSource(); s.buffer = b; s.connect(gains[i]);
    if (loop.on && loop.b > loop.a) { s.loop = true; s.loopStart = loop.a; s.loopEnd = loop.b; }
    s.start(startAt, offset); return s;
  });
  const first = sources[0];
  first.onended = () => { if (sources[0] === first) { playing = false; offset = 0; sources = []; } };
  playing = true;
}
function pause() { if (!playing) return; offset = position(); stopSources(); playing = false; }
function stopPlayback() { pause(); offset = loop.on ? loop.a : 0; }
function seek(t) { const was = playing; if (was) { stopSources(); playing = false; } offset = Math.max(0, Math.min(S.duration - 0.01, t)); if (was) play(); }
function setLoop(on) { const was = playing, t = position(); if (was) { stopSources(); playing = false; } loop.on = on; offset = t; if (was) play(); $("loop").classList.toggle("on", on); }
$("play").onclick = () => (playing ? pause() : play());
$("stop").onclick = () => stopPlayback();
$("back").onclick = () => seek(position() - 10);
$("fwd").onclick = () => seek(position() + 10);
$("loop").onclick = () => setLoop(!loop.on);
$("setA").onclick = () => { loop.a = position(); if (loop.b <= loop.a) loop.b = S.duration; if (loop.on) setLoop(true); };
$("setB").onclick = () => { loop.b = position(); if (loop.b <= loop.a) loop.b = S.duration; if (loop.on) setLoop(true); };
let seeking = false;
$("seek").oninput = () => { seeking = true; $("time").textContent = fmt($("seek").value / 1000 * S.duration); };
$("seek").onchange = () => { seeking = false; seek($("seek").value / 1000 * S.duration); };
document.addEventListener("keydown", (e) => {
  if (!S.buffers.length || e.target.tagName === "INPUT" && e.target.type !== "range") return;
  if (e.code === "Space") { e.preventDefault(); playing ? pause() : play(); }
  else if (e.code === "ArrowLeft") seek(position() - 5);
  else if (e.code === "ArrowRight") seek(position() + 5);
});

// ------------------------------------------------------------ views
document.querySelectorAll("#views button").forEach((b) => b.onclick = () => {
  document.querySelectorAll("#views button").forEach((x) => x.classList.toggle("on", x === b));
  $("v-mixer").classList.toggle("hidden", b.dataset.v !== "mixer"); $("v-lyrics").classList.toggle("hidden", b.dataset.v !== "lyrics"); resize();
});
function resize() { document.querySelectorAll("canvas").forEach((c) => { const r = c.getBoundingClientRect(); if (r.width) { c.width = r.width * devicePixelRatio; c.height = r.height * devicePixelRatio; } }); }
addEventListener("resize", resize);

// ------------------------------------------------------------ lyrics (LRCLIB; same timing rules as the desktop app)
function cleanTitle(t) {
  t = t.replace(/\[[^\]]*\]|\([^)]*\)/g, " ").split(/\s+\|\s+|\s+\/\/\s+/)[0];
  t = t.replace(/\b(official|music video|lyric video|lyrics|live|audio|video|hd|4k|feat\.?|ft\.?)\b.*$/i, "").replace(/_/g, " ");
  return t.replace(/\s+/g, " ").trim().replace(/^[-–—\s]+|[-–—\s]+$/g, "");
}
function parseLrc(text) {
  const lines = [], words = {}; let offset = 0;
  for (const raw of text.split(/\r?\n/)) {
    const off = raw.match(/\[offset:\s*([+-]?\d+)\s*\]/i); if (off) { offset = +off[1] / 1000; continue; }
    const stamps = [...raw.matchAll(/\[(\d+):(\d+(?:\.\d+)?)\]/g)];
    const body = raw.replace(/\[[^\]]*\]/g, "").trim();
    for (const s of stamps) lines.push([+s[1] * 60 + +s[2], body.replace(/<[^>]*>/g, "").replace(/\s+/g, " ").trim()]);
  }
  lines.sort((a, b) => a[0] - b[0]);
  return { lines, words, offset };
}
async function findLyrics(manual) {
  $("lyrSource").textContent = "Searching lyrics online...";
  const cleaned = cleanTitle(S.title), qs = [];
  if (cleaned.includes(" - ")) { const [a, b] = cleaned.split(" - ", 2); qs.push({ artist_name: a, track_name: b }, { artist_name: b, track_name: a }); }
  qs.push({ q: cleaned });
  let best = null;
  for (const q of qs) {
    try {
      const r = await fetch("https://lrclib.net/api/search?" + new URLSearchParams(q));
      for (const it of await r.json()) {
        if (!it.syncedLyrics || it.instrumental) continue;
        const diff = Math.abs((it.duration || 0) - S.duration);
        if (diff <= 4 && (!best || diff < best.diff)) best = { diff, it };
      }
    } catch (e) { /* offline */ }
    if (best) break;
  }
  if (!best) {
    S.lyrics = null;
    $("lyrSource").textContent = "No timed lyrics found online for this song. Tip: name the file \"Artist - Song\". (The desktop app can also write lyrics from the vocals with AI.)";
    $("getLyrics").classList.remove("hidden");
    return;
  }
  S.lyrics = parseLrc(best.it.syncedLyrics);
  $("lyrSource").textContent = `Lyrics from LRCLIB: ${best.it.artistName} - ${best.it.trackName}`;
  $("getLyrics").classList.add("hidden");
}
$("getLyrics").onclick = () => findLyrics(true);
function timedWords(i) {
  const L = S.lyrics.lines, [s, text] = L[i], nx = i + 1 < L.length ? L[i + 1][0] : s + 6;
  const toks = text.split(/\s+/).filter(Boolean); if (!toks.length) return [];
  const end = Math.max(Math.min(nx - 0.15, s + Math.max(1.2, 0.3 * text.length + 0.5)), s + 0.4);
  const wt = toks.map((w) => w.length + 1.5), tot = wt.reduce((a, b) => a + b, 0); let t = s;
  return toks.map((w, k) => { const d = (end - s) * wt[k] / tot, r = [w, t, t + d]; t += d; return r; });
}
function lyricState(t) {
  if (!S.lyrics) return null;
  const L = S.lyrics.lines; t -= S.lyrics.offset || 0; let idx = -1;
  for (let i = 0; i < L.length; i++) { if (L[i][0] <= t) idx = i; else break; }
  if (idx >= 0 && idx + 1 < L.length && L[idx + 1][0] - L[idx][0] > 15 && t - L[idx][0] > 8) idx = -1;
  let prev = ""; for (let j = idx - 1; j >= 0; j--) if (L[j][1]) { prev = L[j][1]; break; }
  const nx = []; for (let j = idx + 1; j < L.length && nx.length < 2; j++) if (L[j][1]) nx.push(L[j][1]);
  return { words: idx >= 0 && L[idx][1] ? timedWords(idx) : [], t, prev, n1: nx[0] || "", n2: nx[1] || "" };
}

// ------------------------------------------------------------ drawing
function drawKaraoke(cv, words, t, maxPx) {
  const c = cv.getContext("2d"), w = cv.width, h = cv.height; c.clearRect(0, 0, w, h); if (!words.length) return;
  let size = maxPx * devicePixelRatio, full;
  do { c.font = `800 ${size}px -apple-system,"Segoe UI",sans-serif`; full = c.measureText(words.map((x) => x[0]).join(" ")).width; size -= 1; } while (full > w - 20 && size > 10);
  const sp = c.measureText(" ").width; let x = (w - full) / 2; c.textBaseline = "middle";
  for (const [wd, a, b] of words) {
    const k = t >= b ? wd.length : t <= a ? 0 : Math.round(wd.length * (t - a) / Math.max(0.01, b - a));
    const lit = wd.slice(0, k), rest = wd.slice(k);
    c.fillStyle = "#4fc3ff"; c.fillText(lit, x, h / 2); const lw = c.measureText(lit).width;
    c.fillStyle = "#e8eaf0"; c.fillText(rest, x + lw, h / 2); x += c.measureText(wd).width + sp;
  }
}
function drawLane(t) {
  const cv = $("lane"), c = cv.getContext("2d"), w = cv.width, h = cv.height, d = devicePixelRatio, px = 70 * d, head = w * 0.22;
  c.clearRect(0, 0, w, h);
  if (!S.chords.length) { c.fillStyle = "#8b91a3"; c.font = `${13 * d}px sans-serif`; c.textBaseline = "middle"; c.fillText("No chords detected", 12 * d, h / 2); return; }
  const flats = usesFlats(S.key);
  for (const [a, b, r, q] of S.chords) {
    const x0 = head + (a - t) * px, x1 = head + (b - t) * px - 3; if (x1 < 0 || x0 > w || q === "N") continue;
    const act = a <= t && t < b; c.fillStyle = act ? "#6d8dff" : "#2c3140"; c.fillRect(x0, 5 * d, x1 - x0, h - 10 * d);
    if (act || x1 - x0 > 32 * d) { c.fillStyle = act ? "#0d1020" : "#e8eaf0"; c.font = `bold ${(act ? 17 : 13) * d}px sans-serif`; c.textBaseline = "middle"; c.fillText(chordLabel(r, q, flats), Math.max(x0, 0) + 8 * d, h / 2); }
  }
  c.fillStyle = "#e8eaf0"; c.fillRect(head, 0, 2 * d, h);
}
function frame() {
  if (S.buffers.length && !$("song").classList.contains("hidden")) {
    const t = position();
    if (!seeking) { $("time").textContent = fmt(t); $("seek").value = S.duration ? t / S.duration * 1000 : 0; }
    $("play").textContent = playing ? "❚❚" : "▶";
    drawLane(t);
    const ls = lyricState(t);
    if (!$("v-mixer").classList.contains("hidden")) {
      meters.forEach((m, i) => {
        let lv = 0;
        if (playing) { m.an.getFloatTimeDomainData(m.buf); let s = 0; for (const v of m.buf) s += v * v; const db = 20 * Math.log10(Math.sqrt(s / m.buf.length) + 1e-6); lv = Math.max(0, Math.min(1, (db + 48) / 48)); }
        m.lv = Math.max(lv, m.lv * 0.85);
        const bar = $("strips").children[i]; if (bar) bar.querySelector(".meter div").style.height = `${Math.round(m.lv * 100)}%`;
      });
      drawKaraoke($("mixLyric"), ls ? ls.words : [], ls ? ls.t : 0, 18);
    } else {
      drawKaraoke($("lyrCur"), ls ? ls.words : [], ls ? ls.t : 0, 30);
      $("lyrPrev").textContent = ls ? ls.prev : ""; $("lyrNext").textContent = ls ? ls.n1 : ""; $("lyrNext2").textContent = ls ? ls.n2 : "";
    }
  }
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

// ------------------------------------------------------------ export
function wav(chs, sr) {
  const n = chs[0].length, buf = new ArrayBuffer(44 + n * 4), v = new DataView(buf);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, "RIFF"); v.setUint32(4, 36 + n * 4, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 2, true);
  v.setUint32(24, sr, true); v.setUint32(28, sr * 4, true); v.setUint16(32, 4, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, n * 4, true);
  let o = 44; for (let i = 0; i < n; i++) for (let c = 0; c < 2; c++) { const s = Math.max(-1, Math.min(1, chs[c][i])); v.setInt16(o, s * 32767, true); o += 2; }
  return new Blob([buf], { type: "audio/wav" });
}
function download(blob, name) { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 60000); }
function mixSuffix() {
  const anySolo = solos.some(Boolean), on = [], off = [];
  S.names.forEach((n, i) => ((anySolo ? solos[i] : !mutes[i]) ? on : off).push(INFO[n][0].toLowerCase()));
  return !off.length ? "full mix" : on.length === 1 ? `${on[0]} only` : "no " + off.join(" no ");
}
$("exportBtn").onclick = (e) => { e.stopPropagation(); $("exportMenu").classList.toggle("hidden"); };
document.addEventListener("click", () => $("exportMenu").classList.add("hidden"));
document.querySelectorAll("#exportMenu button").forEach((b) => b.onclick = async () => {
  $("exportMenu").classList.add("hidden");
  if (b.dataset.x === "mix") {
    const n = S.buffers[0].length, L = new Float32Array(n), R = new Float32Array(n), anySolo = solos.some(Boolean), mg = master.gain.value;
    S.buffers.forEach((buf, i) => { const g = ((anySolo ? solos[i] : !mutes[i]) ? vols[i] : 0) * mg; if (!g) return;
      const l = buf.getChannelData(0), r = buf.getChannelData(1); for (let k = 0; k < n; k++) { L[k] += l[k] * g; R[k] += r[k] * g; } });
    download(wav([L, R], 44100), `${S.title} - ${mixSuffix()}.wav`);
  } else {
    const { default: JSZip } = await import("https://cdn.jsdelivr.net/npm/jszip@3.10.1/+esm");
    const zip = new JSZip();
    S.buffers.forEach((buf, i) => zip.file(`${INFO[S.names[i]][0]}.wav`, wav([buf.getChannelData(0), buf.getChannelData(1)], 44100)));
    download(await zip.generateAsync({ type: "blob", compression: "STORE" }), `${S.title} - stems.zip`);
  }
});
