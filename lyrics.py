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
def parse_lrc(text: str) -> dict:
    """Returns {"lines": [(seconds, text), ...], "offset": seconds, "source": str}."""
    lines, offset, source = [], 0.0, ""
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
        words = re.sub(r"\[[^\]]*\]", "", raw).strip()
        for mm, ss in stamps:
            lines.append((int(mm) * 60 + float(ss), words))
    lines.sort(key=lambda x: x[0])
    return {"lines": lines, "offset": offset, "source": source}


def format_lrc(lines: list[tuple[float, str]], source: str, offset: float = 0.0, title: str = "") -> str:
    out = []
    if title:
        out.append(f"[ti:{title}]")
    out.append(f"[by:{source}]")
    if offset:
        out.append(f"[offset:{int(round(offset * 1000)):+d}]")
    for t, words in lines:
        m, s = divmod(max(0.0, t), 60)
        out.append(f"[{int(m):02d}:{s:05.2f}] {words}".rstrip())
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
        format_lrc(data["lines"], data.get("source", ""), data.get("offset", 0.0), title),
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


def transcribe(folder: str, device: str, status=lambda s: None, progress=lambda p: None) -> dict:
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
        verbose=None,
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

    lines = []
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
        lines.append((float(seg["start"]), text))
    progress(1.0)
    if not lines:
        raise RuntimeError("Whisper couldn't make out any lyrics in the vocals.")
    lang = result.get("language", "")
    return {"lines": lines, "offset": 0.0,
            "source": f"Whisper ({name}{', ' + lang if lang else ''}) - may contain mistakes"}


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
    save(folder, data, title)
    return data
