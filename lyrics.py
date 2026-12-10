"""
Lyrics for a song, saved as lyrics.lrc (a plain text file you can edit).

1. Online: LRCLIB (free lyrics database with timing), matched by title and
   song length so the timing fits.
2. If it isn't there: Whisper (speech-to-text AI) writes the lyrics from the
   clean vocal stem, with timing.

LRC format: one line per lyric, e.g. "[01:23.45] First line of the song".
An "[offset:+250]" line shifts all lyrics later by 250 ms (adjustable in the app).
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

from tools import MODELS_DIR

LRCLIB = "https://lrclib.net/api"
UA = "StemSplitter/1.7 (https://github.com/msaligumba-hub/stemsplitter)"
LRC_NAME = "lyrics.lrc"

# Things Whisper sometimes "hears" in music or silence
HALLUCINATIONS = (
    "thank you for watching", "thanks for watching", "subscribe", "like and subscribe",
    "please subscribe", "subtitles by", "amara.org", "transcribed by", "copyright",
    "♪", "music", "[music]", "(music)", "you",
)


# ---------------- LRC files ----------------
WORD_TAG = re.compile(r"<(\d+):(\d+(?:\.\d+)?)>\s*([^<]*)")


def parse_lrc(text: str) -> dict:
    """Returns {"lines": [(seconds, text), ...], "words": {line index: [(word, seconds), ...]},
    "offset": seconds, "source": str}. Word timings use the enhanced LRC
    format: [00:12.50] <00:12.50>First <00:12.90>line"""
    entries, offset, source = [], 0.0, ""
    for raw in text.splitlines():
        m = re.match(r"\[offset:\s*([+-]?\d+)\s*\]", raw.strip(), re.I)
        if m:
            offset = int(m.group(1)) / 1000.0
            continue
        m = re.match(r"\[(?:by|re):\s*(.*)\]", raw.strip(), re.I)
        if m:
            source = m.group(1)
            continue
        stamps = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", raw)
        body = re.sub(r"\[[^\]]*\]", "", raw).strip()
        timed = [(w.strip(), int(mm) * 60 + float(ss)) for mm, ss, w in WORD_TAG.findall(body) if w.strip()]
        words = " ".join(w for w, _t in timed) if timed else body
        for mm, ss in stamps:
            entries.append((int(mm) * 60 + float(ss), words, timed if len(stamps) == 1 else None))
    entries.sort(key=lambda x: x[0])
    lines = [(t, w) for t, w, _ in entries]
    word_map = {i: tw for i, (_t, _w, tw) in enumerate(entries) if tw}
    return {"lines": lines, "words": word_map, "offset": offset, "source": source}


def _stamp(t: float) -> str:
    m, s = divmod(max(0.0, t), 60)
    return f"{int(m):02d}:{s:05.2f}"


def format_lrc(lines: list[tuple[float, str]], source: str, offset: float = 0.0, title: str = "",
               words: dict | None = None) -> str:
    out = []
    if title:
        out.append(f"[ti:{title}]")
    out.append(f"[by:{source}]")
    if offset:
        out.append(f"[offset:{int(round(offset * 1000)):+d}]")
    for i, (t, text) in enumerate(lines):
        timed = (words or {}).get(i)
        if timed:
            text = " ".join(f"<{_stamp(wt)}>{w}" for w, wt in timed)
        out.append(f"[{_stamp(t)}] {text}".rstrip())
    return "\n".join(out) + "\n"


def load(folder: str) -> dict | None:
    f = Path(folder) / LRC_NAME
    if not f.is_file():
        return None
    try:
        d = parse_lrc(f.read_text(encoding="utf-8", errors="replace"))
        return d if d["lines"] else None
    except Exception:
        return None


def save(folder: str, data: dict, title: str = ""):
    (Path(folder) / LRC_NAME).write_text(
        format_lrc(data["lines"], data.get("source", ""), data.get("offset", 0.0), title, data.get("words")),
        encoding="utf-8")


def set_offset(folder: str, offset: float) -> dict | None:
    d = load(folder)
    if d:
        d["offset"] = round(offset, 3)
        save(folder, d)
    return d


def line_at(data: dict, t: float) -> tuple[str, str]:
    """(current line, next line) at song time t."""
    if not data:
        return "", ""
    t = t - data.get("offset", 0.0)
    lines = data["lines"]
    idx = -1
    for i, (start, _w) in enumerate(lines):
        if start <= t:
            idx = i
        else:
            break
    cur = lines[idx][1] if idx >= 0 else ""
    nxt = ""
    for j in range(idx + 1, len(lines)):
        if lines[j][1]:
            nxt = lines[j][1]
            break
    # Blank the current line if the next one is far away (instrumental part)
    if idx >= 0 and idx + 1 < len(lines) and lines[idx + 1][0] - lines[idx][0] > 15 and t - lines[idx][0] > 8:
        cur = ""
    return cur, nxt


def _current_index(data: dict, t: float) -> int:
    """Index of the line being sung at lyric time t (offset already removed), or -1."""
    lines = data["lines"]
    idx = -1
    for i, (start, _w) in enumerate(lines):
        if start <= t:
            idx = i
        else:
            break
    if idx >= 0 and idx + 1 < len(lines) and lines[idx + 1][0] - lines[idx][0] > 15 and t - lines[idx][0] > 8:
        return -1  # long instrumental gap
    return idx


def timed_words(data: dict, idx: int) -> list[tuple[str, float, float]]:
    """[(word, start, end)] for a line. Uses real word timings when the lyrics
    have them, otherwise spreads the words over the line by their length."""
    lines = data["lines"]
    start, text = lines[idx]
    nxt = lines[idx + 1][0] if idx + 1 < len(lines) else start + 6.0
    words = data.get("words", {}).get(idx)
    if words:
        out = []
        for k, (w, wt) in enumerate(words):
            end = words[k + 1][1] if k + 1 < len(words) else min(nxt, wt + 0.9)
            out.append((w, wt, max(end, wt + 0.05)))
        return out
    toks = text.split()
    if not toks:
        return []
    # roughly how long the line takes to sing (never past the next line)
    end = min(nxt - 0.15, start + max(1.2, 0.30 * len(text) + 0.5))
    end = max(end, start + 0.4)
    weights = [len(w) + 1.5 for w in toks]
    total = sum(weights)
    out, t = [], start
    for w, wgt in zip(toks, weights):
        d = (end - start) * wgt / total
        out.append((w, t, t + d))
        t += d
    return out


def karaoke_at(data: dict, t: float):
    """(timed words of the current line, lyric time, next line text) for the highlight,
    or None when no line is being sung."""
    if not data:
        return None
    lt = t - data.get("offset", 0.0)
    idx = _current_index(data, lt)
    lines = data["lines"]
    nxt = ""
    for j in range(idx + 1, len(lines)):
        if lines[j][1]:
            nxt = lines[j][1]
            break
    if idx < 0 or not lines[idx][1]:
        return ([], lt, nxt)
    return (timed_words(data, idx), lt, nxt)


def lines_around(data: dict, t: float) -> tuple[str, str, str, str]:
    """(previous, current, next, the one after) at song time t, for the lyrics panel."""
    if not data:
        return "", "", "", ""
    t = t - data.get("offset", 0.0)
    lines = [l for l in data["lines"]]
    idx = -1
    for i, (start, _w) in enumerate(lines):
        if start <= t:
            idx = i
        else:
            break
    cur = lines[idx][1] if idx >= 0 else ""
    if idx >= 0 and idx + 1 < len(lines) and lines[idx + 1][0] - lines[idx][0] > 15 and t - lines[idx][0] > 8:
        cur = ""
    prev = ""
    for j in range(idx - 1, -1, -1):
        if lines[j][1]:
            prev = lines[j][1]
            break
    nxt = [w for _s, w in lines[idx + 1:] if w][:2]
    nxt += [""] * (2 - len(nxt))
    return prev, cur, nxt[0], nxt[1]


# ---------------- online (LRCLIB) ----------------
def clean_title(title: str) -> str:
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", title)            # (Official Video), [Live]
    t = re.split(r"\s+\|\s+|\s+//\s+", t)[0]                     # "Song | Artist"
    t = re.sub(r"\b(official|music video|lyric video|lyrics|live|audio|video|hd|4k|feat\.?|ft\.?)\b.*$",
               "", t, flags=re.I)
    t = t.replace("_", " ")
    return re.sub(r"\s+", " ", t).strip(" -–—")


def _get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def search_online(title: str, duration: float, tolerance: float = 4.0) -> dict | None:
    """Find timed lyrics whose song length matches. Returns lyrics data or None."""
    queries = []
    cleaned = clean_title(title)
    if " - " in cleaned:
        a, b = cleaned.split(" - ", 1)
        queries.append({"artist_name": a.strip(), "track_name": b.strip()})
        queries.append({"artist_name": b.strip(), "track_name": a.strip()})
    parts = re.split(r"\s+\|\s+|\s+//\s+", title)
    if len(parts) > 1 and " - " not in cleaned:      # "Song | Artist"
        artist = clean_title(parts[1])
        if artist:
            queries.append({"artist_name": artist, "track_name": cleaned})
            queries.append({"q": f"{artist} {cleaned}"})
    queries.append({"q": cleaned})
    if cleaned != title:
        queries.append({"q": title})

    best = None
    for q in queries:
        try:
            results = _get_json(f"{LRCLIB}/search?" + urllib.parse.urlencode(q))
        except Exception:
            continue
        for r in results or []:
            if not r.get("syncedLyrics") or r.get("instrumental"):
                continue
            diff = abs(float(r.get("duration") or 0) - duration)
            if diff <= tolerance and (best is None or diff < best[0]):
                best = (diff, r)
        if best:
            break
    if not best:
        return None
    r = best[1]
    data = parse_lrc(r["syncedLyrics"])
    data["source"] = f"LRCLIB: {r.get('artistName', '')} - {r.get('trackName', '')}"
    return data


# ---------------- Whisper ----------------
def _whisper_settings(device: str) -> tuple[str, str]:
    if device == "cuda":
        return "medium", "cuda"     # ~1.5 GB, best accuracy on an NVIDIA card
    return "small", "cpu"           # ~460 MB; Apple GPU isn't supported by Whisper yet


def _run_whisper(folder: str, device: str, status=lambda s: None, progress=lambda p: None):
    """Transcribe the vocal stem with word timings. Returns (result, energy frames, loud level)."""
    import soundfile as sf
    import whisper

    vocals = Path(folder) / "vocals.wav"
    if not vocals.is_file():
        raise RuntimeError("This song has no vocal stem to listen to.")
    y, sr = sf.read(str(vocals), dtype="float32", always_2d=True)
    y = y.mean(axis=1)
    if sr != 16000:
        import librosa

        y = librosa.resample(y, orig_sr=sr, target_sr=16000, res_type="soxr_hq")
    peak = float(np.abs(y).max())
    if peak < 1e-4:
        raise RuntimeError("The vocal stem is silent, so there are no lyrics to write.")
    y = (y / peak * 0.9).astype(np.float32)

    name, dev = _whisper_settings(device)
    status(f"Loading Whisper ({name} model, first time downloads it)...")
    root = MODELS_DIR / "whisper"
    root.mkdir(parents=True, exist_ok=True)
    model = whisper.load_model(name, device=dev, download_root=str(root))
    status("Writing lyrics from the vocals...")
    progress(0.1)
    result = model.transcribe(
        y, fp16=(dev == "cuda"), temperature=0.0, condition_on_previous_text=False,
        no_speech_threshold=0.6, logprob_threshold=-1.0, compression_ratio_threshold=2.2,
        verbose=None, word_timestamps=True,
    )
    del model
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass

    # Energy of the vocal stem, to drop "lyrics" heard during silence
    hop = 1600  # 0.1 s
    frames = np.sqrt(np.mean(y[: len(y) // hop * hop].reshape(-1, hop) ** 2, axis=1))
    loud = np.percentile(frames, 90) + 1e-9
    name, _dev = _whisper_settings(device)
    return result, frames, loud, name


def transcribe(folder: str, device: str, status=lambda s: None, progress=lambda p: None) -> dict:
    result, frames, loud, name = _run_whisper(folder, device, status, progress)
    lines, words = [], {}
    for seg in result.get("segments", []):
        text = seg.get("text", "").strip()
        low = text.lower().strip(" .!?,")
        if not text or low in HALLUCINATIONS or any(h in low for h in HALLUCINATIONS[:9]):
            continue
        if seg.get("no_speech_prob", 0) > 0.6 and seg.get("avg_logprob", 0) < -0.8:
            continue
        a, b = int(seg["start"] * 10), max(int(seg["end"] * 10), int(seg["start"] * 10) + 1)
        if frames[a:b].size and float(frames[a:b].mean()) < 0.06 * loud:
            continue
        if lines and lines[-1][1] == text and seg["start"] - lines[-1][0] < 2:
            continue  # repeated line
        timed = [(w["word"].strip(), float(w["start"])) for w in seg.get("words", []) if w.get("word", "").strip()]
        if timed:
            words[len(lines)] = timed
            text = " ".join(w for w, _t in timed)
        lines.append((float(seg["start"]), text))
    progress(1.0)
    if not lines:
        raise RuntimeError("Whisper couldn't make out any lyrics in the vocals.")
    lang = result.get("language", "")
    return {"lines": lines, "words": words, "offset": 0.0,
            "source": f"Whisper ({name}{', ' + lang if lang else ''}) - may contain mistakes"}


def _norm(w: str) -> str:
    return re.sub(r"[^\w']+", "", w.lower())


def align_words(data: dict, heard: list[tuple[str, float]]) -> dict:
    """Give each word of the lyrics a time by matching it, letter by letter, to
    the words Whisper heard in the vocals (within that line's time window).
    Letter matching copes with split or merged words ("to night" / "tonight")
    and near misses. Unmatched words are placed between their neighbours."""
    import difflib

    lines = data["lines"]
    word_map = {}
    for i, (start, text) in enumerate(lines):
        toks = text.split()
        if not toks:
            continue
        end = lines[i + 1][0] if i + 1 < len(lines) else start + 8.0
        cand = [(w, t) for w, t in heard if start - 0.6 <= t < end + 0.3]
        if not cand:
            continue
        # heard letters, each with a time spread across its word
        h_chars, h_times = [], []
        for k, (w, t) in enumerate(cand):
            n = _norm(w)
            t_end = cand[k + 1][1] if k + 1 < len(cand) else t + 0.4
            dur = max(0.05, min(t_end - t, 1.5))
            for j, ch in enumerate(n):
                h_chars.append(ch)
                h_times.append(t + dur * j / max(1, len(n)))
        # lyric letters, remembering which word each belongs to
        l_chars, l_word = [], []
        for wi, w in enumerate(toks):
            for ch in _norm(w):
                l_chars.append(ch)
                l_word.append(wi)
        if not l_chars or not h_chars:
            continue
        sm = difflib.SequenceMatcher(None, l_chars, h_chars, autojunk=False)
        first = {}      # word index -> (letter position in word, time)
        word_start_pos = {}
        for pos, wi in enumerate(l_word):
            word_start_pos.setdefault(wi, pos)
        for a, b, size in sm.get_matching_blocks():
            for k in range(size):
                wi = l_word[a + k]
                if wi not in first:
                    first[wi] = (a + k - word_start_pos[wi], h_times[b + k])
        matched_letters = sum(size for _a, _b, size in sm.get_matching_blocks())
        if matched_letters < 0.4 * len(l_chars):
            continue  # not confident: keep the estimated timing for this line
        times = [None] * len(toks)
        for wi, (offset_in_word, t) in first.items():
            times[wi] = t - 0.06 * offset_in_word   # matched mid-word: step back a little
        # fill gaps: between known words interpolate; after the last known word, ~0.35 s per word
        known = [k for k, t in enumerate(times) if t is not None]
        for k in range(len(toks)):
            if times[k] is not None:
                continue
            before = [j for j in known if j < k]
            after = [j for j in known if j > k]
            if before and after:
                j0, j1 = before[-1], after[0]
                times[k] = times[j0] + (times[j1] - times[j0]) * (k - j0) / (j1 - j0)
            elif before:
                times[k] = times[before[-1]] + 0.35 * (k - before[-1])
            elif after:
                times[k] = max(start, times[after[0]] - 0.35 * (after[0] - k))
            else:
                times[k] = start
        last = start
        for k in range(len(times)):
            times[k] = min(max(times[k], last), end - 0.05)
            last = times[k]
        word_map[i] = list(zip(toks, times))
    data["words"] = word_map
    return data


def sync_words(folder: str, data: dict, device: str, status=lambda s: None, progress=lambda p: None) -> dict:
    """Match online lyrics' words to the singing, for an accurate highlight."""
    result, _frames, _loud, _name = _run_whisper(folder, device, status, progress)
    heard = [(w["word"].strip(), float(w["start"])) for seg in result.get("segments", [])
             for w in seg.get("words", []) if w.get("word", "").strip()]
    shifted = dict(data)
    off = data.get("offset", 0.0)
    # lyric times = song times - offset
    align_words(shifted, [(w, t - off) for w, t in heard])
    data["words"] = shifted["words"]
    return data


def get_lyrics(folder: str, title: str, duration: float, device: str, mode: str = "auto",
               status=lambda s: None, progress=lambda p: None) -> dict:
    """mode: "auto" (online first, then Whisper), "online", or "transcribe"."""
    data = None
    if mode in ("auto", "online"):
        status("Searching lyrics online...")
        data = search_online(title, duration)
        if not data and mode == "online":
            raise RuntimeError("No timed lyrics with a matching song length were found online.")
    if not data:
        data = transcribe(folder, device, status, progress)
    elif device == "cuda":
        # On an NVIDIA card it's quick to match each word to the singing
        try:
            status("Matching the highlight to the singing...")
            sync_words(folder, data, device, status, progress)
        except Exception:
            pass  # estimated word timing still works
    save(folder, data, title)
    return data
