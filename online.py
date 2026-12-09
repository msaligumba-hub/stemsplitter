"""
Getting songs from links.

YouTube (and YouTube Music, SoundCloud, etc.) is downloaded with yt-dlp.
Spotify streams can't be downloaded (they're encrypted), so for a Spotify
link we read the song title and artist from the Spotify page and download the
same song from YouTube instead.
"""
from __future__ import annotations

import html as htmllib
import re
import threading
from pathlib import Path
from typing import Callable

from tools import DOWNLOADS_DIR, ffmpeg_exe

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
MAX_PLAYLIST = 50


class Cancelled(Exception):
    pass


def is_link(text: str) -> bool:
    t = text.strip().lower()
    return t.startswith(("http://", "https://", "www.", "spotify:", "youtu"))


def is_spotify(url: str) -> bool:
    u = url.lower()
    return "spotify.com" in u or u.startswith("spotify:") or "spotify.link" in u or "spoti.fi" in u


def _normalize(url: str) -> str:
    url = url.strip()
    if url.lower().startswith("spotify:"):
        parts = url.split(":")
        if len(parts) >= 3:
            return f"https://open.spotify.com/{parts[1]}/{parts[2]}"
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    return url


# ---------------- Spotify ----------------
def _meta(page: str, prop: str) -> str:
    for pat in (rf'<meta[^>]+(?:property|name)="{re.escape(prop)}"[^>]*content="([^"]*)"',
                rf'<meta[^>]+content="([^"]*)"[^>]*(?:property|name)="{re.escape(prop)}"'):
        m = re.search(pat, page)
        if m:
            return htmllib.unescape(m.group(1)).strip()
    return ""


def _spotify_track_from_page(page: str) -> dict:
    song = artist = ""
    m = re.search(r"<title>(.*?)</title>", page, re.S | re.I)
    if m:
        title = htmllib.unescape(m.group(1)).strip()
        m2 = re.match(r"(.+?) - (?:song|single)(?: and lyrics)? by (.+?) \| Spotify", title, re.I)
        if m2:
            song, artist = m2.group(1).strip(), m2.group(2).strip()
    if not song:
        song = _meta(page, "og:title")
        desc = _meta(page, "og:description")
        if "·" in desc:
            artist = desc.split("·")[0].strip()
        if not artist:
            artist = _meta(page, "music:musician_description")
    if not song:
        raise RuntimeError("Couldn't read the song name from this Spotify link.")
    label = f"{artist} - {song}" if artist else song
    return {"title": label, "url": f"ytsearch1:{artist} {song} audio".strip(), "via": "spotify"}


def _get(session, url: str) -> tuple[str, str]:
    r = session.get(url, timeout=20, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    r.raise_for_status()
    return r.text, r.url


def resolve_spotify(url: str, status: Callable[[str], None]) -> list[dict]:
    import requests

    s = requests.Session()
    page, final = _get(s, url)
    if "/track/" in final:
        return [_spotify_track_from_page(page)]

    # Album or playlist: the page lists its songs as music:song tags
    links = []
    for m in re.finditer(r'(https://open\.spotify\.com/track/[A-Za-z0-9]+)', page):
        if m.group(1) not in links:
            links.append(m.group(1))
    if not links:
        raise RuntimeError("Couldn't read the songs in this Spotify playlist/album.\n"
                           "Try links to single songs, or the YouTube links instead.")
    items = []
    for i, link in enumerate(links[:MAX_PLAYLIST]):
        status(f"Reading Spotify list... {i + 1}/{min(len(links), MAX_PLAYLIST)}")
        try:
            p, _ = _get(s, link)
            items.append(_spotify_track_from_page(p))
        except Exception:
            continue
    if not items:
        raise RuntimeError("Couldn't read the songs in this Spotify playlist/album.")
    return items


# ---------------- YouTube / yt-dlp ----------------
class _QuietLogger:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def _ydl_opts(extra: dict | None = None) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _QuietLogger(),
        "socket_timeout": 30,
    }
    try:
        import deno

        opts["js_runtimes"] = {"deno": {"path": deno.find_deno_bin()}}
    except Exception:
        pass
    ff = ffmpeg_exe()
    if ff:
        opts["ffmpeg_location"] = ff
    if extra:
        opts.update(extra)
    return opts


def resolve(url: str, status: Callable[[str], None] = lambda s: None) -> list[dict]:
    """Turn a pasted link into a list of songs to download."""
    url = _normalize(url)
    if is_spotify(url):
        status("Reading Spotify link...")
        return resolve_spotify(url, status)

    import yt_dlp

    is_playlist = "list=" in url and ("/playlist" in url or "watch?v=" not in url)
    if not is_playlist:
        return [{"title": None, "url": url, "via": "link"}]

    status("Reading playlist...")
    with yt_dlp.YoutubeDL(_ydl_opts({"extract_flat": "in_playlist"})) as ydl:
        info = ydl.extract_info(url, download=False)
    items = []
    for e in (info.get("entries") or [])[:MAX_PLAYLIST]:
        u = e.get("url") or e.get("webpage_url")
        if u and e.get("title") not in ("[Private video]", "[Deleted video]"):
            if not u.startswith("http"):
                u = f"https://www.youtube.com/watch?v={u}"
            items.append({"title": e.get("title"), "url": u, "via": "link"})
    if not items:
        raise RuntimeError("This playlist has no songs that can be downloaded.")
    return items


def download(item: dict, status: Callable[[str], None], progress: Callable[[float], None],
             cancel: threading.Event) -> tuple[str, str, str | None]:
    """Download the audio. Returns (file path, song title, YouTube page URL or None)."""
    import yt_dlp

    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    for old in DOWNLOADS_DIR.glob("*.part"):
        try:
            old.unlink()
        except Exception:
            pass

    def hook(d):
        if cancel.is_set():
            raise Cancelled("Cancelled")
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                frac = d.get("downloaded_bytes", 0) / total
                progress(frac)
                status(f"Downloading audio... {int(frac * 100)}%")

    where = "YouTube" if "youtu" in item["url"] or item["url"].startswith("ytsearch") else "the link"
    status(f"Finding the song on {where}..." if item["url"].startswith("ytsearch") else f"Connecting to {where}...")
    opts = _ydl_opts({
        "format": "bestaudio/best",
        "outtmpl": str(DOWNLOADS_DIR / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "progress_hooks": [hook],
        "overwrites": True,
    })
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(item["url"], download=True)
            if info and info.get("entries"):
                entries = [e for e in info["entries"] if e]
                if not entries:
                    raise RuntimeError("No matching song was found on YouTube.")
                info = entries[0]
            path = None
            for key in ("requested_downloads",):
                for rd in info.get(key) or []:
                    path = rd.get("filepath") or path
            if not path:
                path = ydl.prepare_filename(info)
    except Cancelled:
        raise
    except yt_dlp.utils.DownloadError as e:
        msg = str(e).replace("ERROR: ", "")
        if cancel.is_set() or "Cancelled" in msg:
            raise Cancelled()
        raise RuntimeError(
            "Couldn't download this song.\n\n" + msg[:400] +
            "\n\nIf YouTube links stopped working, run \"Update YouTube support.bat\" "
            "in the Stem Splitter folder and try again.")
    if not path or not Path(path).exists():
        raise RuntimeError("The download finished but the audio file is missing.")
    title = item.get("title") if item.get("via") == "spotify" else (info.get("title") or item.get("title") or Path(path).stem)
    page = info.get("webpage_url") if str(info.get("extractor_key", "")).lower().startswith("youtube") else None
    return path, title, page


def download_video(page_url: str, status: Callable[[str], None], progress: Callable[[float], None],
                   cancel: threading.Event, max_height: int = 720) -> str:
    """Download the (silent) video of a YouTube page as MP4/H.264. Returns the file path."""
    import yt_dlp

    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

    def hook(d):
        if cancel.is_set():
            raise Cancelled("Cancelled")
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                frac = d.get("downloaded_bytes", 0) / total
                progress(frac)
                status(f"Downloading video... {int(frac * 100)}%")

    status("Downloading video...")
    h = int(max_height)
    fmt = (f"bestvideo[height<={h}][vcodec^=avc1]/bestvideo[height<={h}][ext=mp4]/"
           f"bestvideo[height<={h}]/best[height<={h}]/best")
    opts = _ydl_opts({
        "format": fmt,
        "outtmpl": str(DOWNLOADS_DIR / "%(id)s.video.%(ext)s"),
        "noplaylist": True,
        "progress_hooks": [hook],
        "overwrites": True,
    })
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(page_url, download=True)
            path = None
            for rd in info.get("requested_downloads") or []:
                path = rd.get("filepath") or path
            path = path or ydl.prepare_filename(info)
    except Cancelled:
        raise
    except yt_dlp.utils.DownloadError as e:
        if cancel.is_set():
            raise Cancelled()
        raise RuntimeError("Couldn't download the video:\n" + str(e).replace("ERROR: ", "")[:300])
    if not path or not Path(path).exists():
        raise RuntimeError("The video download finished but the file is missing.")
    return path
