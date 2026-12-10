"""
Floating video window that follows the mixer.

The video is silent: the sound comes from the stems in the mixer, and the
picture follows the mixer's playback position (play, pause, seek, A-B loop).
Drag the window to any screen. Double-click (or F11) for fullscreen on that
screen, Esc to leave fullscreen.
"""
from __future__ import annotations

import threading
import time
import tkinter as tk


class LyricsWindow:
    """Big lyrics on a black screen, for songs without a video. Drag it to the
    projector, double-click (or F11) for fullscreen, Esc to leave. C shows chords."""

    def __init__(self, root, title, lyrics_fn, chord_fn=None, keys=None):
        self.lyrics_fn, self.chord_fn = lyrics_fn, chord_fn
        self.running = True
        self.fullscreen = False
        self.show_chords = False
        self.top = tk.Toplevel(root)
        self.top.title(f"{title}  (lyrics)")
        self.top.configure(bg="black")
        self.top.geometry("960x540")
        self.top.minsize(320, 180)
        self.chord_lbl = tk.Label(self.top, text="", bg="black", fg="#ffffff", font=("Segoe UI", 28, "bold"))
        box = tk.Frame(self.top, bg="black")
        box.place(relx=0.5, rely=0.5, anchor="center")
        self.cur = tk.Label(box, text="", bg="black", fg="#ffffff", font=("Segoe UI", 40, "bold"))
        self.nxt = tk.Label(box, text="", bg="black", fg="#8a8f9c", font=("Segoe UI", 26))
        self.cur.pack(pady=(0, 14))
        self.nxt.pack()
        self.top.bind("<Configure>", self._resize)
        self.top.bind("<Double-Button-1>", lambda e: self.toggle_fullscreen())
        self.top.bind("<F11>", lambda e: self.toggle_fullscreen())
        self.top.bind("<Escape>", lambda e: self.set_fullscreen(False))
        self.top.bind("<c>", lambda e: self.toggle_chords())
        self.top.bind("<C>", lambda e: self.toggle_chords())
        for key, fn in (keys or {}).items():
            self.top.bind(key, lambda e, fn=fn: fn())
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self._tick()

    def _resize(self, e):
        if e.widget is self.top and e.height > 50:
            size = max(18, min(72, e.height // 10))
            self.cur.config(font=("Segoe UI", size, "bold"), wraplength=int(e.width * 0.9))
            self.nxt.config(font=("Segoe UI", int(size * 0.62)), wraplength=int(e.width * 0.9))
            self.chord_lbl.config(font=("Segoe UI", max(16, int(size * 0.7)), "bold"))

    def toggle_chords(self):
        self.show_chords = not self.show_chords and self.chord_fn is not None
        if self.show_chords:
            self.chord_lbl.place(relx=0.03, rely=0.04, anchor="nw")
        else:
            self.chord_lbl.place_forget()

    def set_fullscreen(self, on):
        self.fullscreen = on
        self.top.attributes("-fullscreen", on)
        try:
            self.top.config(cursor="none" if on else "")
        except tk.TclError:
            pass

    def toggle_fullscreen(self):
        self.set_fullscreen(not self.fullscreen)

    def _tick(self):
        if not self.running:
            return
        try:
            cur, nxt = self.lyrics_fn()
            if cur != self.cur.cget("text"):
                self.cur.config(text=cur)
            if nxt != self.nxt.cget("text"):
                self.nxt.config(text=nxt)
            if self.show_chords:
                txt = self.chord_fn() or ""
                if txt != self.chord_lbl.cget("text"):
                    self.chord_lbl.config(text=txt)
            self.top.after(80, self._tick)
        except tk.TclError:
            pass

    def lift(self):
        self.top.deiconify()
        self.top.lift()

    def close(self):
        self.running = False
        try:
            self.top.destroy()
        except Exception:
            pass


class VideoWindow:
    def __init__(self, root: tk.Tk, path: str, title: str, mixer, keys: dict | None = None,
                 on_close=None, chord_fn=None, lyrics_fn=None, lyrics_on=False):
        import cv2

        self.cv2 = cv2
        self.mixer = mixer
        self.on_close = on_close
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise RuntimeError("Couldn't open the video file.")
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        if not (1 < self.fps < 240):
            self.fps = 30.0
        self.vw = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1280
        self.vh = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 720
        self.cur = -1                 # index of the last decoded frame
        self.raw = None               # last decoded frame (BGR)
        self.latest = None            # frame ready to show (RGB, window size)
        self.new_frame = False
        self.size = (960, 540)
        self.running = True
        self.lock = threading.Lock()
        self.fullscreen = False

        self.top = tk.Toplevel(root)
        self.top.title(f"{title}  (video)")
        self.top.configure(bg="black")
        w = 960
        h = int(w * self.vh / max(1, self.vw))
        self.top.geometry(f"{w}x{h}")
        self.top.minsize(320, 180)
        self.label = tk.Label(self.top, bg="black", bd=0, highlightthickness=0)
        self.label.pack(fill="both", expand=True)
        self.photo = None
        # Chord overlay (press C to show/hide)
        self.chord_fn = chord_fn
        self.show_chords = False
        self.chord_lbl = tk.Label(self.top, text="", bg="#000000", fg="#ffffff",
                                  font=("Segoe UI", 28, "bold"), padx=16, pady=4)
        self._chord_tick = 0
        # Lyrics overlay (press L to show/hide): current line big, next line smaller
        self.lyrics_fn = lyrics_fn
        self.show_lyrics = False
        self.lyr_box = tk.Frame(self.top, bg="#000000")
        self.lyr_cur = tk.Label(self.lyr_box, text="", bg="#000000", fg="#ffffff",
                                font=("Segoe UI", 26, "bold"), padx=18)
        self.lyr_next = tk.Label(self.lyr_box, text="", bg="#000000", fg="#9aa0b0",
                                 font=("Segoe UI", 16), padx=18)
        self.lyr_cur.pack()
        self.lyr_next.pack(pady=(0, 6))

        self.top.bind("<Configure>", self._on_resize)
        self.top.bind("<Double-Button-1>", lambda e: self.toggle_fullscreen())
        self.top.bind("<F11>", lambda e: self.toggle_fullscreen())
        self.top.bind("<Escape>", lambda e: self.set_fullscreen(False))
        for key, fn in (keys or {}).items():
            self.top.bind(key, lambda e, fn=fn: fn())
        self.top.bind("<l>", lambda e: self.set_lyrics_visible(not self.show_lyrics))
        self.top.bind("<L>", lambda e: self.set_lyrics_visible(not self.show_lyrics))
        self.top.bind("<c>", lambda e: self.toggle_chords())
        self.top.bind("<C>", lambda e: self.toggle_chords())
        self.top.protocol("WM_DELETE_WINDOW", self.close)

        if lyrics_on:
            self.set_lyrics_visible(True)

        self.thread = threading.Thread(target=self._decode_loop, daemon=True)
        self.thread.start()
        self.top.after(15, self._show)

    # ---------- window ----------
    def _on_resize(self, e):
        if e.widget is self.top and e.width > 10 and e.height > 10:
            with self.lock:
                if (e.width, e.height) != self.size:
                    self.size = (e.width, e.height)
                    self._prepare()

    def set_fullscreen(self, on: bool):
        self.fullscreen = on
        self.top.attributes("-fullscreen", on)
        try:
            self.label.config(cursor="none" if on else "")
        except tk.TclError:
            pass

    def toggle_fullscreen(self):
        self.set_fullscreen(not self.fullscreen)

    def toggle_chords(self):
        self.show_chords = not self.show_chords and self.chord_fn is not None
        if self.show_chords:
            self.chord_lbl.place(relx=0.03, rely=0.04, anchor="nw")
        else:
            self.chord_lbl.place_forget()

    def set_lyrics_visible(self, on: bool):
        self.show_lyrics = bool(on) and self.lyrics_fn is not None
        if self.show_lyrics:
            self.lyr_box.place(relx=0.5, rely=0.96, anchor="s")
        else:
            self.lyr_box.place_forget()

    def lift(self):
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()

    def close(self):
        self.running = False
        try:
            self.top.destroy()
        except Exception:
            pass
        if self.on_close:
            self.on_close()

    # ---------- frames ----------
    def _prepare(self):
        """Scale the last decoded frame to the window, letterboxed (call with lock held)."""
        if self.raw is None:
            return
        cv2 = self.cv2
        W, H = self.size
        h, w = self.raw.shape[:2]
        scale = min(W / w, H / h)
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
        frame = cv2.resize(self.raw, (nw, nh), interpolation=interp)
        self.latest = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        self.new_frame = True

    def _target_frame(self) -> int:
        t = self.mixer.position_seconds
        stream = getattr(self.mixer, "stream", None)
        if stream is not None and self.mixer.playing:
            try:
                lat = stream.latency
                t -= float(lat[0] if isinstance(lat, (tuple, list)) else lat) * getattr(self.mixer, "speed", 1.0)
            except Exception:
                pass
        return max(0, int(t * self.fps))

    def _decode_loop(self):
        cap = self.cap
        while self.running:
            target = self._target_frame()
            if target == self.cur:
                time.sleep(0.004)
                continue
            if target < self.cur or target > self.cur + int(self.fps * 2):
                # jump (seek, loop, or far behind)
                cap.set(self.cv2.CAP_PROP_POS_FRAMES, target)
                self.cur = target - 1
            # skip frames we don't need to show
            while self.cur < target - 1 and self.running:
                if not cap.grab():
                    break
                self.cur += 1
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.02)  # past the end of the video
                self.cur = target
                continue
            self.cur = target
            with self.lock:
                self.raw = frame
                self._prepare()
        cap.release()

    def _show(self):
        if not self.running:
            return
        frame = None
        with self.lock:
            if self.new_frame:
                frame = self.latest
                self.new_frame = False
        if frame is not None:
            from PIL import Image, ImageTk

            self.photo = ImageTk.PhotoImage(Image.fromarray(frame))
            self.label.config(image=self.photo)
        self._chord_tick += 1
        if self.show_chords and self._chord_tick % 6 == 0:
            try:
                txt = self.chord_fn() or ""
            except Exception:
                txt = ""
            if txt != self.chord_lbl.cget("text"):
                self.chord_lbl.config(text=txt)
        if self.show_lyrics and self._chord_tick % 4 == 0:
            try:
                cur, nxt = self.lyrics_fn()
            except Exception:
                cur, nxt = "", ""
            if cur != self.lyr_cur.cget("text"):
                self.lyr_cur.config(text=cur)
            if nxt != self.lyr_next.cget("text"):
                self.lyr_next.config(text=nxt)
            # scale text with the window so it fits a projector or a small window
            size = max(14, min(48, self.size[1] // 18))
            if self._chord_tick % 40 == 0:
                self.lyr_cur.config(font=("Segoe UI", size, "bold"), wraplength=int(self.size[0] * 0.9))
                self.lyr_next.config(font=("Segoe UI", int(size * 0.62)), wraplength=int(self.size[0] * 0.9))
        self.top.after(12, self._show)
