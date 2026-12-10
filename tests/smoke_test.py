"""
End-to-end check run by GitHub on a real Mac and a Windows PC (no NVIDIA card).
Usage: python tests/smoke_test.py <app folder>
Every step prints PASS/FAIL as a GitHub annotation; exits 1 if anything failed.
"""
import json
import os
import sys
import threading
import time
import traceback

APP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path.insert(0, APP)
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
WORK = os.path.join(os.path.expanduser("~"), "stemsplitter-smoke")
os.makedirs(WORK, exist_ok=True)
failed = []
state = {}


def step(name, fn):
    t = time.time()
    try:
        info = fn()
        print(f"::notice title=PASS {name}::{time.time() - t:.0f}s {info or ''}", flush=True)
    except Exception as e:
        failed.append(name)
        tb = traceback.format_exc().replace("\n", "%0A")
        print(f"::error title=FAIL {name}::{e.__class__.__name__}: {e}%0A{tb[-1500:]}", flush=True)


def make_song():
    import numpy as np
    import soundfile as sf
    sr, bpm = 44100, 90
    beat = 60 / bpm
    prog = [[7, 11, 2], [2, 6, 9], [4, 7, 11], [0, 4, 7]] * 2
    n = int(len(prog) * 4 * beat * sr) + sr
    y = np.zeros(n)
    for i, pcs in enumerate(prog):
        for b in range(4):
            st = int((i * 4 + b) * beat * sr)
            tt = np.arange(int(beat * sr)) / sr
            for pc in pcs:
                f = 261.63 * 2 ** (pc / 12)
                y[st:st + len(tt)] += 0.08 * np.sin(2 * np.pi * f * tt) * np.exp(-tt * 2)
            y[st:st + 2000] += 0.3 * np.random.randn(2000) * np.exp(-np.arange(2000) / 300)
            y[st:st + len(tt)] += 0.15 * np.sin(2 * np.pi * 65.4 * 2 ** (pcs[0] / 12) * tt)
    path = os.path.join(WORK, "Smoke Song.wav")
    sf.write(path, np.stack([y, y], 1).astype("float32") * 0.7, sr)
    state["song"] = path
    return f"{n / sr:.0f}s"


def imports():
    import torch, separator, mixer, chords, online, roformer_engine, updater, lyrics, tabs  # noqa
    sep = separator.Separator()
    state["sep"] = sep
    return f"torch {torch.__version__}, device: {sep.device_label}"


def split(model, quality):
    def run():
        sep = state["sep"]
        out = sep.separate(state["song"], os.path.join(WORK, "out"), model, quality,
                           status=lambda s: None, progress=lambda p: None,
                           title=f"Smoke {model}")
        stems = json.load(open(os.path.join(out, "stems.json")))["stems"]
        assert len(stems) == 6, stems
        state["folder"], state["stems"] = str(out), stems
        return f"stems: {', '.join(stems)} on {sep.device}"
    return run


def chords_step():
    import chords
    r = chords.analyze(state["folder"], state["stems"])
    return f"key {chords.key_label(r['key'])}, {len(r['chords'])} chord segments, {r['bpm']} BPM"


def speed_key():
    from mixer import Mixer
    m = Mixer()
    m.load(state["folder"], state["stems"])
    data = m.render(0.8, -2)
    m.apply(data, 0.8, -2)
    m.seek_seconds(5.0)
    assert abs(m.position_seconds - 5.0) < 0.01
    out = os.path.join(WORK, "mix.mp3")
    m.export(out)
    m.close()
    return f"rendered {m.length / m.sr:.1f}s buffer, exported {os.path.getsize(out) // 1024} KB"


def online_step():
    import online
    opts = online._ydl_opts()
    assert "js_runtimes" in opts and os.path.exists(opts["js_runtimes"]["deno"]["path"]), "deno missing"
    assert opts.get("ffmpeg_location") and os.path.exists(opts["ffmpeg_location"]), "ffmpeg missing"
    t = online._spotify_track_from_page("<title>Way Maker - song and lyrics by Leeland | Spotify</title>")
    assert t["title"] == "Leeland - Way Maker"
    return "yt-dlp, deno, ffmpeg OK"


def video_step():
    import cv2
    import numpy as np
    from PIL import Image  # noqa
    p = os.path.join(WORK, "v.mp4")
    w = cv2.VideoWriter(p, cv2.VideoWriter_fourcc(*"mp4v"), 30, (320, 180))
    for i in range(30):
        w.write(np.full((180, 320, 3), i * 8, np.uint8))
    w.release()
    c = cv2.VideoCapture(p)
    ok, _ = c.read()
    assert ok
    return f"opencv {cv2.__version__}"


def version_step():
    import importlib.util
    spec = importlib.util.spec_from_file_location("app_under_test", os.path.join(APP, "app.py"))
    src = open(os.path.join(APP, "app.py"), encoding="utf-8").read()
    assert 'APP_VERSION = _read_version()' in src, "app version must come from version.json"
    v = json.load(open(os.path.join(APP, "version.json")))["version"]
    import updater
    assert updater.parse_version(v) > (0,), v
    return f"version.json says {v}"


def tabs_step():
    import tabs
    stem = "bass" if "bass" in state["stems"] else state["stems"][0]
    notes = tabs.detect_notes(state["folder"], stem, "bass")
    line = tabs.lead_line(notes, "low")
    fing = tabs.fingering(line, "bass", 2)
    out = os.path.join(WORK, "bass.mid")
    tabs.export_midi(line, out, "bass", 0, 90)
    tabs.export_text_tab(fing, os.path.join(WORK, "bass.txt"), "bass", 90, "Smoke")
    assert len(line) > 0, "no notes found"
    return f"{len(notes)} notes -> {len(line)} in the bass line; MIDI + text tab exported"


def lyrics_online_step():
    import lyrics
    data = lyrics._get_json(lyrics.LRCLIB + "/search?q=amazing+grace")
    synced = [r for r in data if r.get("syncedLyrics")]
    assert synced, "LRCLIB returned no timed lyrics"
    r = synced[0]
    found = lyrics.search_online(f"{r['artistName']} - {r['trackName']}", float(r["duration"]))
    assert found and found["lines"], "duration matching failed"
    return f"LRCLIB OK ({len(synced)} timed results; matched {len(found['lines'])} lines)"


def lyrics_whisper_step():
    speech = os.environ.get("SMOKE_SPEECH_WAV")
    if not speech or not os.path.exists(speech):
        return "skipped (no test speech file)"
    import shutil
    import soundfile as sf
    import lyrics
    folder = os.path.join(WORK, "speech_song")
    os.makedirs(folder, exist_ok=True)
    y, sr = sf.read(speech, dtype="float32", always_2d=True)
    sf.write(os.path.join(folder, "vocals.wav"), y, sr)
    data = lyrics.transcribe(folder, "cpu")
    text = " ".join(t for _s, t in data["lines"]).lower()
    assert "practice" in text or "morning" in text or "music" in text, text
    n_words = sum(len(v) for v in data.get("words", {}).values())
    assert n_words >= 3, "no word timings for the karaoke highlight"
    # matching online-style lyrics to what was heard (karaoke highlight)
    heard = [(w, t) for v in data["words"].values() for w, t in v]
    test = {"lines": [(max(0.0, data["lines"][0][0] - 0.2), "Practice every morning and the music will grow stronger")],
            "offset": 0.0}
    lyrics.align_words(test, heard)
    assert test["words"], "word alignment failed"
    return f"heard: {text[:60]!r}; {n_words} timed words; alignment OK"


def app_window_step():
    import app
    a = app.App()
    a.root.update()
    from dialogs import AddSongDialog, SettingsDialog
    d1 = AddSongDialog(a); a.root.update(); d1.top.destroy()
    d2 = SettingsDialog(a); a.root.update(); d2.top.destroy()
    for v in ("lyrics", "tabs", "mixer"):
        a.show_view(v); a.root.update()
    n = len(a.library)
    a.root.destroy()
    return f"main window, Add song and Settings open fine ({n} songs in the library)"


def share_step():
    import json, urllib.request
    from webshare import WebShare
    got = []
    w = WebShare(got.append)
    w.start()
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        page = op.open(f"http://127.0.0.1:{w.port}/", timeout=10).read()
        req = urllib.request.Request(f"http://127.0.0.1:{w.port}/api/cmd", data=json.dumps(
            {"pin": w.pin, "action": "toggle"}).encode(), headers={"Content-Type": "application/json"})
        op.open(req, timeout=10)
        assert page.startswith(b"<!doctype html>") and got and got[0]["action"] == "toggle"
    finally:
        w.stop()
    return f"Wi-Fi page served on port {w.port or 'n/a'}, remote command received"


def gui_step():
    import tkinter as tk
    import video  # noqa  (the floating video window)
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
        dnd = "with drag-and-drop"
    except Exception as e:
        root = tk.Tk()
        dnd = f"without drag-and-drop ({e.__class__.__name__})"
    root.update()
    root.destroy()
    return f"Tk {tk.TkVersion} {dnd}"


step("imports and device", imports)
step("make test song", make_song)
step("Fast split (Demucs 6 stems)", split("htdemucs_6s", (1, 2)))
if os.environ.get("SMOKE_SKIP_BEST") != "1":
    step("Best split (RoFormer, 2 passes)", split("roformer_6s", (1, 2)))
step("chord detection", chords_step)
step("speed and key change", speed_key)
step("YouTube/Spotify support", online_step)
step("video support", video_step)
step("tabs from the bass stem", tabs_step)
step("lyrics online (LRCLIB)", lyrics_online_step)
step("lyrics from vocals (Whisper)", lyrics_whisper_step)
step("version number", version_step)
step("Wi-Fi sharing", share_step)
step("window toolkit", gui_step)
step("app window", app_window_step)

summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a") as f:
        f.write(f"### Smoke test: {'all passed' if not failed else 'FAILED: ' + ', '.join(failed)}\n")
sys.exit(1 if failed else 0)
