// Stem Splitter (web) background worker: AI splitting with onnxruntime-web,
// then chord / key / tempo detection. Runs off the main thread so the page
// stays responsive.

const ORT_VERSION = "1.31.1";
let ORT_BASE = `https://cdn.jsdelivr.net/npm/onnxruntime-web@${ORT_VERSION}/dist/`;
const MODELS = {
  // constant-folded export that runs on WebGPU (graphics card)
  webgpu: "https://huggingface.co/kramp/htdemucs-6s-webgpu-onnx/resolve/main/htdemucs_6s.onnx",
  // fp16-weights export for the processor (WASM) when WebGPU isn't available
  wasm: "https://huggingface.co/StemSplitio/htdemucs-6s-onnx/resolve/main/htdemucs_6s_fp16weights.onnx",
};
const STEMS = ["drums", "bass", "other", "vocals", "guitar", "piano"];
const SEG = 343980;          // 7.8 s at 44.1 kHz, fixed by the model
const OVERLAP = 0.25;

let session = null, backend = null, ortLoaded = false;
const post = (type, data = {}) => self.postMessage({ type, ...data });

function loadOrt() {
  if (ortLoaded) return;
  importScripts(ORT_BASE + "ort.webgpu.min.js");
  ort.env.wasm.wasmPaths = ORT_BASE;
  // leave one core free so the page (buttons, meters) stays responsive while the model runs
  ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.max(1, Math.min(8, (navigator.hardwareConcurrency || 4) - 1)) : 1;
  ortLoaded = true;
}

async function fetchModel(url, label) {
  // Cache Storage keeps the model so it downloads only once
  const cache = await caches.open("stemsplitter-models-v1");
  const hit = await cache.match(url);
  if (hit) { post("status", { text: `Loading the AI model (${label})...` }); return await hit.arrayBuffer(); }
  post("status", { text: `Downloading the AI model (${label}, first time only)...` });
  const res = await fetch(url, { mode: "cors" });
  if (!res.ok) throw new Error(`Model download failed (${res.status})`);
  const total = +res.headers.get("content-length") || 0;
  const reader = res.body.getReader();
  const parts = []; let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value); got += value.length;
    if (total) post("progress", { phase: "download", frac: got / total, mb: Math.round(got / 1e6), totalMb: Math.round(total / 1e6) });
  }
  const blob = new Blob(parts);
  try { await cache.put(url, new Response(blob)); } catch (e) { /* storage full: still works this time */ }
  return await blob.arrayBuffer();
}

async function getSession(prefer, overrideUrl) {
  if (session) return session;
  loadOrt();
  if (overrideUrl) {           // tests use a small stand-in model
    const buf = await fetchModel(overrideUrl, "test");
    session = await ort.InferenceSession.create(buf, { executionProviders: [prefer === "webgpu" ? "webgpu" : "wasm"] });
    backend = prefer; return session;
  }
  if (prefer !== "wasm" && self.navigator.gpu) {
    try {
      const adapter = await navigator.gpu.requestAdapter();
      if (adapter) {
        const buf = await fetchModel(MODELS.webgpu, "285 MB, graphics card");
        session = await ort.InferenceSession.create(buf, { executionProviders: ["webgpu"] });
        backend = "webgpu"; return session;
      }
    } catch (e) { post("log", { text: "WebGPU not usable, using the processor: " + e.message }); session = null; }
  }
  const buf = await fetchModel(MODELS.wasm, "136 MB, processor");
  post("status", { text: "Starting the AI model..." });
  const t = Date.now();
  post("log", { text: `creating processor session, ${ort.env.wasm.numThreads} threads, ${buf.byteLength} bytes` });
  session = await ort.InferenceSession.create(buf, { executionProviders: ["wasm"] });
  post("log", { text: `session ready in ${((Date.now() - t) / 1000).toFixed(1)} s` });
  backend = "wasm"; return session;
}

// Overlap-add with a triangular weight, like Demucs' own apply_model
async function separate(left, right) {
  const n = left.length, stride = Math.floor(SEG * (1 - OVERLAP));
  const out = STEMS.map(() => [new Float32Array(n), new Float32Array(n)]);
  const wsum = new Float32Array(n);
  const weight = new Float32Array(SEG);
  const half = SEG / 2;
  for (let i = 0; i < SEG; i++) weight[i] = (i < half ? i + 1 : SEG - i) / half;
  const starts = []; for (let s = 0; s < n; s += stride) { starts.push(s); if (s + SEG >= n) break; }
  const input = new Float32Array(2 * SEG);
  for (let k = 0; k < starts.length; k++) {
    const s = starts[k], len = Math.min(SEG, n - s);
    input.fill(0);
    input.set(left.subarray(s, s + len), 0);
    input.set(right.subarray(s, s + len), SEG);
    const t = Date.now();
    const res = await session.run({ mix: new ort.Tensor("float32", input, [1, 2, SEG]) });
    post("log", { text: `part ${k + 1}/${starts.length} took ${((Date.now() - t) / 1000).toFixed(1)} s` });
    const y = res.stems.data;              // [1, 6, 2, SEG]
    for (let st = 0; st < 6; st++) for (let ch = 0; ch < 2; ch++) {
      const base = (st * 2 + ch) * SEG, o = out[st][ch];
      for (let i = 0; i < len; i++) o[s + i] += y[base + i] * weight[i];
    }
    for (let i = 0; i < len; i++) wsum[s + i] += weight[i];
    if (res.stems.dispose) res.stems.dispose();
    post("progress", { phase: "split", frac: (k + 1) / starts.length });
  }
  for (const pair of out) for (const o of pair) for (let i = 0; i < n; i++) o[i] /= wsum[i] || 1;
  return out;
}

// ------------------------------------------------------------ chords, key, tempo
const QUALITIES = { maj: [[0, 4, 7], 1.0], min: [[0, 3, 7], 1.0], "7": [[0, 4, 7, 10], 0.92], maj7: [[0, 4, 7, 11], 0.9],
  m7: [[0, 3, 7, 10], 0.9], sus4: [[0, 5, 7], 0.88], sus2: [[0, 2, 7], 0.86] };
const MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88];
const MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17];

function downsample4(...chans) {   // sum channels, 44.1k -> 11.025k with a small averaging filter
  const n = Math.floor(chans[0].length / 4), y = new Float32Array(n);
  for (let i = 0; i < n; i++) { let s = 0; for (const c of chans) s += c[4 * i] + c[4 * i + 1] + c[4 * i + 2] + c[4 * i + 3]; y[i] = s / 4; }
  return y;
}
function fft(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) { let bit = n >> 1; for (; j & bit; bit >>= 1) j ^= bit; j ^= bit; if (i < j) { [re[i], re[j]] = [re[j], re[i]]; [im[i], im[j]] = [im[j], im[i]]; } }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = -2 * Math.PI / len, wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) { let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) { const a = i + k, b = a + len / 2, tr = re[b] * cr - im[b] * ci, ti = re[b] * ci + im[b] * cr;
        re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti; const nr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = nr; } } }
}
function chromagram(y, sr, N, hop, fmin, fmax) {
  const frames = Math.max(1, Math.floor((y.length - N) / hop) + 1), win = new Float32Array(N);
  for (let i = 0; i < N; i++) win[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / N);
  const pcOf = new Int16Array(N / 2).fill(-1);
  for (let k = 1; k < N / 2; k++) { const f = k * sr / N; if (f >= fmin && f <= fmax) pcOf[k] = ((Math.round(69 + 12 * Math.log2(f / 440)) % 12) + 12) % 12; }
  const C = [], re = new Float32Array(N), im = new Float32Array(N), energy = new Float32Array(frames);
  for (let t = 0; t < frames; t++) {
    const off = t * hop; let e = 0;
    for (let i = 0; i < N; i++) { const v = (y[off + i] || 0); re[i] = v * win[i]; im[i] = 0; e += v * v; }
    energy[t] = Math.sqrt(e / N); fft(re, im);
    const c = new Float32Array(12);
    for (let k = 1; k < N / 2; k++) if (pcOf[k] >= 0) c[pcOf[k]] += Math.sqrt(Math.hypot(re[k], im[k]));
    C.push(c);
  }
  return { C, energy };
}
function tempoAndBeats(drums, sr, hop) {
  // onset strength = positive change in energy, then autocorrelation for the beat period
  const N = 1024, frames = Math.floor((drums.length - N) / hop);
  const env = new Float32Array(Math.max(frames, 1)); let prev = 0;
  for (let t = 0; t < frames; t++) { let e = 0; for (let i = 0; i < N; i++) { const v = drums[t * hop + i]; e += v * v; } e = Math.log1p(1000 * e / N); env[t] = Math.max(0, e - prev); prev = e; }
  const fps = sr / hop; let best = 0, bestLag = Math.round(fps * 0.5);
  for (let lag = Math.round(fps * 60 / 180); lag <= Math.round(fps * 60 / 60); lag++) {
    let s = 0; for (let t = lag; t < env.length; t++) s += env[t] * env[t - lag];
    s *= 1 + 0.3 * Math.exp(-Math.pow(Math.log2((60 * fps / lag) / 110), 2));   // gentle preference for common tempos
    if (s > best) { best = s; bestLag = lag; }
  }
  let bestPhase = 0, bestSum = -1;
  for (let ph = 0; ph < bestLag; ph++) { let s = 0; for (let t = ph; t < env.length; t += bestLag) s += env[t]; if (s > bestSum) { bestSum = s; bestPhase = ph; } }
  return { bpm: 60 * fps / bestLag, period: bestLag / fps, phase: bestPhase / fps };
}
function detectKey(sum) {
  const tot = sum.reduce((a, b) => a + b, 0) || 1, c = sum.map(v => v / tot); let best = null;
  const corr = (a, b) => { const ma = a.reduce((x, y) => x + y) / 12, mb = b.reduce((x, y) => x + y) / 12; let n = 0, da = 0, db = 0;
    for (let i = 0; i < 12; i++) { n += (a[i] - ma) * (b[i] - mb); da += (a[i] - ma) ** 2; db += (b[i] - mb) ** 2; } return n / Math.sqrt(da * db || 1); };
  for (let t = 0; t < 12; t++) for (const [mode, prof] of [["major", MAJOR], ["minor", MINOR]]) {
    const rolled = prof.map((_, i) => prof[(i - t + 12) % 12]); const r = corr(c, rolled);
    if (!best || r > best.r) best = { r, tonic: t, mode };
  }
  return { tonic: best.tonic, mode: best.mode };
}
function detectChords(stems, duration) {
  const S = Object.fromEntries(STEMS.map((s, i) => [s, stems[i]]));
  const sr = 11025, N = 8192, hop = 1024;
  const harm = downsample4(S.guitar[0], S.guitar[1], S.piano[0], S.piano[1], S.other[0], S.other[1]);
  const bass = downsample4(S.bass[0], S.bass[1]);
  const drums = downsample4(S.drums[0], S.drums[1]);
  const { C, energy } = chromagram(harm, sr, N, hop, 60, 2000);
  const { C: B } = chromagram(bass, sr, N, hop, 35, 260);
  const tb = tempoAndBeats(drums.some(v => Math.abs(v) > 1e-3) ? drums : harm, sr, 512);
  const fps = sr / hop, tFrame = i => (i * hop + N / 2) / sr;
  // beat segments
  const bounds = []; for (let t = tb.phase; t < duration; t += tb.period) bounds.push(t);
  if (bounds.length < 8) { bounds.length = 0; for (let t = 0; t < duration; t += 0.5) bounds.push(t); }
  if (bounds[0] > 0.05) bounds.unshift(0);
  const segs = [];
  for (let i = 0; i < bounds.length; i++) {
    const a = bounds[i], b = i + 1 < bounds.length ? bounds[i + 1] : duration, c = new Float32Array(12), bc = new Float32Array(12); let e = 0, n = 0;
    for (let f = 0; f < C.length; f++) { const t = tFrame(f); if (t >= a && t < b) { for (let k = 0; k < 12; k++) { c[k] += C[f][k]; bc[k] += B[f] ? B[f][k] : 0; } e += energy[f]; n++; } }
    segs.push({ a, b, c, bc, e: n ? e / n : 0 });
  }
  const total = new Float32Array(12); for (const f of C) for (let k = 0; k < 12; k++) total[k] += f[k];
  const key = detectKey(Array.from(total));
  const t = key.tonic, dia = new Set((key.mode === "major" ? [[0, "maj"], [2, "min"], [4, "min"], [5, "maj"], [7, "maj"], [9, "min"]]
    : [[0, "min"], [3, "maj"], [5, "min"], [7, "min"], [7, "maj"], [8, "maj"], [10, "maj"]]).map(([s, q]) => ((t + s) % 12) + q));
  const labels = [], T = [];
  for (let r = 0; r < 12; r++) for (const [q, [iv, w]] of Object.entries(QUALITIES)) {
    const v = new Float32Array(12); for (const i of iv) v[(r + i) % 12] = 1; v[r] += 0.5; const nrm = Math.hypot(...v);
    T.push(v.map(x => w * x / nrm)); labels.push([r, q]);
  }
  labels.push([0, "N"]);
  const eMax = segs.map(s => s.e).sort((a, b) => a - b)[Math.floor(segs.length * 0.9)] || 1;
  const prob = segs.map(sg => {
    const nrm = Math.hypot(...sg.c) || 1, bmax = Math.max(...sg.bc) || 1, sc = [];
    for (let j = 0; j < T.length; j++) { let s = 0; for (let k = 0; k < 12; k++) s += T[j][k] * sg.c[k] / nrm;
      const [r, q] = labels[j]; s += 0.18 * sg.bc[r] / bmax; if (dia.has(r + (["maj", "7", "maj7", "sus4", "sus2"].includes(q) ? "maj" : "min"))) s += 0.06; sc.push(s); }
    sc.push(sg.e < 0.08 * eMax ? 1.2 : 0); const m = Math.max(...sc); const ex = sc.map(v => Math.exp((v - m) * 18)); const z = ex.reduce((a, b) => a + b); return ex.map(v => v / z);
  });
  // Viterbi smoothing
  const K = labels.length, stay = 0.72, move = (1 - stay) / (K - 1);
  let score = prob[0].map(p => Math.log(p + 1e-12)); const back = [];
  for (let i = 1; i < prob.length; i++) {
    let bestPrev = 0; for (let j = 1; j < K; j++) if (score[j] > score[bestPrev]) bestPrev = j;
    const ns = new Float64Array(K), bk = new Int32Array(K);
    for (let j = 0; j < K; j++) { const sStay = score[j] + Math.log(stay), sMove = score[bestPrev] + Math.log(move);
      if (sStay >= sMove) { ns[j] = sStay; bk[j] = j; } else { ns[j] = sMove; bk[j] = bestPrev; } ns[j] += Math.log(prob[i][j] + 1e-12); }
    score = ns; back.push(bk);
  }
  let k = 0; for (let j = 1; j < K; j++) if (score[j] > score[k]) k = j;
  const path = new Array(prob.length); for (let i = prob.length - 1; i >= 0; i--) { path[i] = k; if (i > 0) k = back[i - 1][k]; }
  const out = [];
  path.forEach((st, i) => { const [r, q] = labels[st]; const last = out[out.length - 1];
    if (last && last[2] === r && last[3] === q) last[1] = segs[i].b; else out.push([segs[i].a, segs[i].b, r, q]); });
  const clean = []; for (const s of out) { if (clean.length && s[1] - s[0] < 0.35) clean[clean.length - 1][1] = s[1]; else clean.push(s); }
  return { key, bpm: Math.round(tb.bpm * 10) / 10, chords: clean };
}

self.onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.ortBase) ORT_BASE = m.ortBase;
    if (m.type === "split") {
      await getSession(m.prefer || "auto", m.modelUrl);
      post("status", { text: backend === "webgpu" ? "Splitting on your graphics card..." : "Splitting on your processor (slower)..." });
      const t0 = performance.now();
      const stems = await separate(m.left, m.right);
      const secs = (performance.now() - t0) / 1000;
      post("status", { text: "Detecting chords and key..." });
      let chords = null;
      try { chords = detectChords(stems, m.left.length / 44100); } catch (err) { post("log", { text: "chords: " + err.message }); }
      const transfer = []; stems.forEach(p => p.forEach(a => transfer.push(a.buffer)));
      self.postMessage({ type: "done", stems, names: STEMS, chords, backend, secs }, transfer);
    }
  } catch (err) {
    post("error", { text: err && err.message ? err.message : String(err) });
  }
};
