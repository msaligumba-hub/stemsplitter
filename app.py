"""
Stem Splitter: split songs into instrument stems and practice with them.

Start it with "Stem Splitter.bat" (or the desktop shortcut made by setup.bat).
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import traceback
from pathlib import Path

APP_NAME = "Stem Splitter"
HERE = Path(__file__).resolve().parent


def _read_version() -> str:
    """The app's version comes from version.json, the same file the updater
    compares against on GitHub, so the two can never disagree."""
    try:
        return str(json.loads((HERE / "version.json").read_text(encoding="utf-8"))["version"])
    except Exception:
        return "0"


APP_VERSION = _read_version()
if sys.platform == "win32":
    CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home())) / "StemSplitter"
elif sys.platform == "darwin":
    CONFIG_DIR = Path.home() / "Library" / "Application Support" / "StemSplitter"
else:
    CONFIG_DIR = Path.home() / ".config" / "StemSplitter"
# Apple GPU: let the few operations it can't do run on the CPU instead of failing
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
CONFIG_FILE = CONFIG_DIR / "settings.json"
LOG_FILE = CONFIG_DIR / "error_log.txt"


def log_error(text: str):
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(text + "\n\n")
    except Exception:
        pass


# When started from the desktop shortcut (pythonw) there is no console, so
# sys.stdout / sys.stderr are None. Libraries that print progress bars (the
# model downloader) would crash, so send that output to a log file instead.
if sys.stdout is None or sys.stderr is None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        _console = open(CONFIG_DIR / "console_log.txt", "w", encoding="utf-8", errors="replace")
    except Exception:
        _console = open(os.devnull, "w")
    if sys.stdout is None:
        sys.stdout = _console
    if sys.stderr is None:
        sys.stderr = _console

# Crisp text on high-DPI Windows screens
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    HAS_DND = True
except Exception:
    HAS_DND = False

from mixer import Mixer
from separator import (AUDIO_TYPES, MODELS, QUALITY, STEM_LABELS, Cancelled,
                       list_library)
import online
import chords as chordlib
import lyrics as lyricslib

# ---------- look ----------
BG = "#14161b"
PANEL = "#1d2028"
PANEL2 = "#252935"
LINE = "#2e3342"
TEXT = "#e8eaf0"
MUTED = "#8b91a3"
ACCENT = "#6d8dff"
DANGER = "#ff5d5d"
STEM_COLORS = {
    "vocals": "#ff7aa8", "drums": "#ffb347", "bass": "#7bd88f",
    "guitar": "#ff6b5b", "piano": "#6cb8ff", "other": "#b392f0",
}
FONT = "Segoe UI" if sys.platform == "win32" else ("Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans")


def fmt_time(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def load_settings() -> dict:
    default_out = str(Path.home() / "Music" / "Stem Splitter")
    s = {"output_dir": default_out,
         "model": list(MODELS)[0],
         "quality": list(QUALITY)[0],
         "video": True}
    try:
        s.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    if s.get("model") not in MODELS:
        s["model"] = list(MODELS)[0]
    if s.get("quality") not in QUALITY:
        s["quality"] = list(QUALITY)[0]
    return s


def update_meta(folder: str, **values):
    """Add keys to a song's stems.json."""
    f = Path(folder) / "stems.json"
    try:
        meta = json.loads(f.read_text(encoding="utf-8"))
        meta.update(values)
        f.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    except Exception:
        log_error(traceback.format_exc())


def save_settings(s: dict):
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")
    except Exception:
        pass


class ToggleButton(tk.Label):
    """Small flat toggle (used for Mute / Solo / Loop)."""

    def __init__(self, master, text, on_color, command=None, width=6):
        super().__init__(master, text=text, width=width, bg=PANEL2, fg=MUTED,
                         font=(FONT, 9, "bold"), cursor="hand2", padx=4, pady=3)
        self.on_color = on_color
        self.command = command
        self.value = False
        self.bind("<Button-1>", self._click)

    def _click(self, _e=None):
        self.set(not self.value)
        if self.command:
            self.command(self.value)

    def set(self, value: bool):
        self.value = value
        if value:
            self.config(bg=self.on_color, fg="#111111")
        else:
            self.config(bg=PANEL2, fg=MUTED)


class Slider(tk.Canvas):
    """Flat, colored slider that looks the same on every Windows theme."""

    def __init__(self, master, from_=0.0, to=1.0, value=0.0, color=ACCENT, command=None,
                 on_press=None, on_release=None, length=200, bg=PANEL):
        super().__init__(master, height=22, width=length, bg=bg, highlightthickness=0, cursor="hand2")
        self.from_, self.to, self.value = from_, to, value
        self.color, self.command = color, command
        self.on_press, self.on_release = on_press, on_release
        self.region = None  # (start, end) shaded area, used for the A-B loop
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)

    def _x(self, v):
        w = max(1, self.winfo_width() - 16)
        span = (self.to - self.from_) or 1
        return 8 + (v - self.from_) / span * w

    def _v(self, x):
        w = max(1, self.winfo_width() - 16)
        f = min(1.0, max(0.0, (x - 8) / w))
        return self.from_ + f * (self.to - self.from_)

    def redraw(self):
        self.delete("all")
        w, cy = self.winfo_width(), 11
        self.create_line(8, cy, w - 8, cy, fill=PANEL2, width=6, capstyle="round")
        if self.region:
            self.create_line(self._x(self.region[0]), cy, self._x(self.region[1]), cy,
                             fill="#3b4566", width=10)
        x = self._x(self.value)
        self.create_line(8, cy, x, cy, fill=self.color, width=6, capstyle="round")
        self.create_oval(x - 7, cy - 7, x + 7, cy + 7, fill=TEXT, outline=self.color, width=2)

    def get(self):
        return self.value

    def set(self, v, call=False):
        self.value = min(self.to, max(self.from_, v))
        self.redraw()
        if call and self.command:
            self.command(self.value)

    def set_range(self, to):
        self.to = to
        self.redraw()

    def _press(self, e):
        if self.on_press:
            self.on_press()
        self.set(self._v(e.x), call=True)

    def _drag(self, e):
        self.set(self._v(e.x), call=True)

    def _release(self, e):
        if self.on_release:
            self.on_release()


class ChordLane(tk.Canvas):
    """Scrolling chord display: the current chord is highlighted under the playhead."""
    PX_PER_SEC = 70

    def __init__(self, master):
        super().__init__(master, height=46, bg=PANEL2, highlightthickness=0)
        self.chords = []
        self.message = "Chords appear here after a song is loaded."
        self.bind("<Configure>", lambda e: self.draw(0.0, 0, False))

    def set_chords(self, chords, message=""):
        self.chords = chords or []
        self.message = message

    def current(self, t, transpose=0, flats=False):
        for a, b, root, q in self.chords:
            if a <= t < b:
                return chordlib.chord_label(root, q, transpose, flats)
        return ""

    def draw(self, now, transpose=0, flats=False):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if not self.chords:
            self.create_text(12, h // 2, text=self.message, fill=MUTED, anchor="w", font=(FONT, 10))
            return
        px = self.PX_PER_SEC
        head = int(w * 0.22)
        t_lo, t_hi = now - head / px, now + (w - head) / px
        for a, b, root, q in self.chords:
            if b < t_lo or a > t_hi:
                continue
            x0, x1 = head + (a - now) * px, head + (b - now) * px - 3
            active = a <= now < b
            fill = ACCENT if active else LINE
            self.create_rectangle(x0, 6, x1, h - 6, fill=fill, outline="")
            label = chordlib.chord_label(root, q, transpose, flats)
            if q == "N" and not active:
                continue
            if active or x1 - x0 > 30:
                self.create_text(max(x0, 0) + 8, h // 2, text=label, anchor="w",
                                 fill="#0d1020" if active else TEXT,
                                 font=(FONT, 15 if active else 11, "bold"))
        self.create_line(head, 0, head, h, fill=TEXT, width=2)


class FlatButton(tk.Label):
    def __init__(self, master, text, command, primary=False, **kw):
        self.normal_bg = ACCENT if primary else PANEL2
        self.hover_bg = "#86a0ff" if primary else LINE
        fg = "#0d1020" if primary else TEXT
        super().__init__(master, text=text, bg=self.normal_bg, fg=fg,
                         font=(FONT, 10, "bold" if primary else "normal"),
                         cursor="hand2", padx=14, pady=6, **kw)
        self.command = command
        self.enabled = True
        self.bind("<Button-1>", lambda e: self.enabled and self.command())
        self.bind("<Enter>", lambda e: self.enabled and self.config(bg=self.hover_bg))
        self.bind("<Leave>", lambda e: self.config(bg=self.normal_bg))

    def set_enabled(self, on: bool):
        self.enabled = on
        self.config(fg=(("#0d1020" if self.normal_bg == ACCENT else TEXT) if on else MUTED))


class App:
    def __init__(self):
        self.root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        self.root.configure(bg=BG)
        f = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = min(int(1180 * f), int(sw * 0.95)), min(int(780 * f), int(sh * 0.9))
        self.root.geometry(f"{w}x{h}")
        self.root.minsize(min(int(980 * f), w), min(int(600 * f), h))
        icon = HERE / "icon.ico"
        if icon.exists() and sys.platform == "win32":
            try:
                self.root.iconbitmap(str(icon))
            except Exception:
                pass

        self.settings = load_settings()
        self.events: queue.Queue = queue.Queue()
        self.separator = None
        self.job_queue: list[str] = []
        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.mixer = Mixer()
        self.library: list[dict] = []
        self.current: dict | None = None
        self.dragging_pos = False
        self.stem_rows = []
        self.video_win = None
        self.video_busy = False
        self.speed_target = 1.0
        self.key_target = 0
        self.render_gen = 0
        self.render_cancel = None
        self.render_after = None
        self.chord_data = None
        self.chord_busy_for = None
        self.lyrics_data = None
        self.lyrics_busy = False
        self.tab_windows = {}
        self.tabs_busy = False

        self._style()
        self._build()
        self.refresh_library()
        self._start_engine()
        self.root.after(1500, self._check_updates)
        self.root.after(80, self._poll)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<space>", lambda e: None if isinstance(e.widget, tk.Entry) else self.toggle_play())
        self.root.bind("<Left>", lambda e: None if isinstance(e.widget, tk.Entry) else self.skip(-5))
        self.root.bind("<Right>", lambda e: None if isinstance(e.widget, tk.Entry) else self.skip(5))

    # ---------- styles ----------
    def _style(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=TEXT, font=(FONT, 10))
        st.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2,
                     foreground=TEXT, arrowcolor=TEXT, bordercolor=LINE,
                     lightcolor=PANEL2, darkcolor=PANEL2)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL2)],
               foreground=[("readonly", TEXT)], selectbackground=[("readonly", PANEL2)],
               selectforeground=[("readonly", TEXT)])
        self.root.option_add("*TCombobox*Listbox.background", PANEL2)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        st.configure("Horizontal.TProgressbar", troughcolor=PANEL2, background=ACCENT,
                     bordercolor=PANEL2, lightcolor=ACCENT, darkcolor=ACCENT, thickness=8)
        st.configure("Horizontal.TScale", background=PANEL, troughcolor=PANEL2,
                     bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
        st.configure("Dark.Vertical.TScrollbar", background=LINE, troughcolor=PANEL2,
                     bordercolor=PANEL2, arrowcolor=MUTED, lightcolor=LINE, darkcolor=LINE)

    # ---------- layout ----------
    def _build(self):
        r = self.root
        # Top bar
        top = tk.Frame(r, bg=BG)
        top.pack(fill="x", padx=18, pady=(14, 8))
        tk.Label(top, text=f"{APP_NAME} {APP_VERSION}", bg=BG, fg=TEXT, font=(FONT, 18, "bold")).pack(side="left")
        self.device_lbl = tk.Label(top, text="Starting AI engine...", bg=BG, fg=MUTED, font=(FONT, 10))
        self.device_lbl.pack(side="left", padx=14, pady=(6, 0))
        FlatButton(top, "Output folder...", self.choose_output).pack(side="right")
        self.update_btn = FlatButton(top, "", self.do_update, primary=True)
        self.update_info = None
        self.out_lbl = tk.Label(top, text="", bg=BG, fg=MUTED, font=(FONT, 9))
        self.out_lbl.pack(side="right", padx=10)
        self._update_out_label()

        body = tk.Frame(r, bg=BG)
        body.pack(fill="both", expand=True, padx=18, pady=(0, 14))

        # ----- left: library -----
        left = tk.Frame(body, bg=PANEL, width=300)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(left, text="Song library", bg=PANEL, fg=TEXT, font=(FONT, 12, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(left, text="Songs you've already split", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(anchor="w", padx=14)
        lb_frame = tk.Frame(left, bg=PANEL)
        lb_frame.pack(fill="both", expand=True, padx=10, pady=8)
        self.lib_list = tk.Listbox(lb_frame, bg=PANEL2, fg=TEXT, selectbackground=ACCENT,
                                   selectforeground="#0d1020", relief="flat", highlightthickness=0,
                                   font=(FONT, 10), activestyle="none", borderwidth=0)
        sb = ttk.Scrollbar(lb_frame, command=self.lib_list.yview, style="Dark.Vertical.TScrollbar")
        self.lib_list.config(yscrollcommand=sb.set)
        self.lib_list.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.lib_list.bind("<<ListboxSelect>>", self.on_library_select)
        btns = tk.Frame(left, bg=PANEL)
        btns.pack(fill="x", padx=10, pady=(0, 12))
        FlatButton(btns, "Show in Explorer", self.open_song_folder).pack(side="left")
        FlatButton(btns, "Refresh", self.refresh_library).pack(side="right")

        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))

        # ----- right top: splitter -----
        split = tk.Frame(right, bg=PANEL)
        split.pack(fill="x")
        row = tk.Frame(split, bg=PANEL)
        row.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(row, text="Split new songs", bg=PANEL, fg=TEXT, font=(FONT, 12, "bold")).pack(side="left")
        hint = "or drag files here" if HAS_DND else "MP3, WAV, FLAC..."
        tk.Label(row, text=hint, bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=12)

        row2 = tk.Frame(split, bg=PANEL)
        row2.pack(fill="x", padx=14, pady=4)
        tk.Label(row2, text="Stems", bg=PANEL, fg=MUTED).pack(side="left")
        self.model_var = tk.StringVar(value=self.settings["model"])
        cb = ttk.Combobox(row2, textvariable=self.model_var, values=list(MODELS), state="readonly", width=46)
        cb.pack(side="left", padx=(6, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self._save_choice())
        tk.Label(row2, text="Quality", bg=PANEL, fg=MUTED).pack(side="left")
        self.quality_var = tk.StringVar(value=self.settings["quality"])
        cb2 = ttk.Combobox(row2, textvariable=self.quality_var, values=list(QUALITY), state="readonly", width=22)
        cb2.pack(side="left", padx=6)
        cb2.bind("<<ComboboxSelected>>", lambda e: self._save_choice())
        self.cancel_btn = FlatButton(row, "Cancel", self.cancel_jobs)
        self.cancel_btn.pack(side="right")
        self.cancel_btn.set_enabled(False)
        self.add_btn = FlatButton(row, "Add songs...", self.add_songs, primary=True)
        self.add_btn.pack(side="right", padx=8)

        rowl = tk.Frame(split, bg=PANEL)
        rowl.pack(fill="x", padx=14, pady=(8, 2))
        tk.Label(rowl, text="Link", bg=PANEL, fg=MUTED).pack(side="left")
        self.link_var = tk.StringVar()
        self.link_entry = tk.Entry(rowl, textvariable=self.link_var, bg=PANEL2, fg=TEXT,
                                   insertbackground=TEXT, relief="flat", font=(FONT, 10),
                                   highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT)
        self.link_entry.pack(side="left", fill="x", expand=True, padx=(18, 8), ipady=5)
        self.link_entry.bind("<Return>", lambda e: self.add_link())
        self._set_link_hint()
        self.link_entry.bind("<FocusIn>", self._link_focus_in)
        self.link_entry.bind("<FocusOut>", lambda e: self._set_link_hint())
        FlatButton(rowl, "Split link", self.add_link).pack(side="left")
        self.video_toggle = ToggleButton(rowl, "+ Video", ACCENT, self._set_video_pref, width=8)
        self.video_toggle.pack(side="left", padx=(8, 0))
        self.video_toggle.set(bool(self.settings.get("video", True)))

        row3 = tk.Frame(split, bg=PANEL)
        row3.pack(fill="x", padx=14, pady=(8, 14))
        self.job_lbl = tk.Label(row3, text="Ready.", bg=PANEL, fg=MUTED, anchor="w", font=(FONT, 9))
        self.job_lbl.pack(fill="x")
        self.job_bar = ttk.Progressbar(row3, mode="determinate", maximum=1000)
        self.job_bar.pack(fill="x", pady=(4, 0))

        if HAS_DND:
            for w in (split, row, row2, row3, self.root):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self.on_drop)
                except Exception:
                    pass

        # ----- right main: mixer -----
        mix = tk.Frame(right, bg=PANEL)
        mix.pack(fill="both", expand=True, pady=(14, 0))
        self.mix_frame = mix
        head = tk.Frame(mix, bg=PANEL)
        head.pack(fill="x", padx=14, pady=(12, 4))
        self.title_lbl = tk.Label(head, text="Practice mixer", bg=PANEL, fg=TEXT, font=(FONT, 12, "bold"))
        self.title_lbl.pack(side="left")
        self.sub_lbl = tk.Label(head, text="Pick a song from the library", bg=PANEL, fg=MUTED, font=(FONT, 9))
        self.sub_lbl.pack(side="left", padx=12)
        self.export_btn = FlatButton(head, "Export mix...", self.export_mix)
        self.export_btn.pack(side="right")
        self.export_btn.set_enabled(False)
        self.reset_btn = FlatButton(head, "Reset", self.reset_mix)
        self.reset_btn.pack(side="right", padx=8)
        self.video_btn = FlatButton(head, "▣  Video", self.show_video)
        self.video_btn.pack(side="right")
        self.video_btn.set_enabled(False)
        self.tabs_btn = FlatButton(head, "♫  Tabs", self.tabs_menu)
        self.tabs_btn.pack(side="right", padx=(0, 8))
        self.tabs_btn.set_enabled(False)
        self.lyrics_btn = FlatButton(head, "♪  Lyrics", self.lyrics_menu)
        self.lyrics_btn.pack(side="right", padx=(0, 8))
        self.lyrics_btn.set_enabled(False)

        # transport
        tr = tk.Frame(mix, bg=PANEL)
        tr.pack(fill="x", padx=14, pady=(8, 4))
        self.play_btn = FlatButton(tr, "▶  Play", self.toggle_play, primary=True, width=8)
        self.play_btn.pack(side="left")
        FlatButton(tr, "■  Stop", self.stop).pack(side="left", padx=(8, 4))
        FlatButton(tr, "« 10s", lambda: self.skip(-10)).pack(side="left", padx=4)
        FlatButton(tr, "10s »", lambda: self.skip(10)).pack(side="left", padx=4)
        self.time_lbl = tk.Label(tr, text="0:00 / 0:00", bg=PANEL, fg=TEXT, font=(FONT, 10), width=12)
        self.time_lbl.pack(side="right")
        self.pos_scale = Slider(tr, 0, 1, 0, ACCENT, on_press=self._pos_press, on_release=self._pos_release)
        self.pos_scale.pack(side="left", fill="x", expand=True, padx=12)

        lp = tk.Frame(mix, bg=PANEL)
        lp.pack(fill="x", padx=14, pady=(2, 8))
        tk.Label(lp, text="Practice loop", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left")
        FlatButton(lp, "Set A", self.set_a).pack(side="left", padx=(10, 4))
        FlatButton(lp, "Set B", self.set_b).pack(side="left", padx=4)
        self.loop_btn = ToggleButton(lp, "Loop A-B", ACCENT, self.toggle_loop, width=9)
        self.loop_btn.pack(side="left", padx=8)
        self.loop_lbl = tk.Label(lp, text="", bg=PANEL, fg=MUTED, font=(FONT, 9))
        self.loop_lbl.pack(side="left")
        tk.Label(lp, text="Master", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="right", padx=(8, 0))
        self.master_scale = Slider(lp, 0, 1.5, 1.0, TEXT, length=160,
                                   command=lambda v: setattr(self.mixer, "master", float(v)))
        self.master_scale.pack(side="right")

        pk = tk.Frame(mix, bg=PANEL)
        pk.pack(fill="x", padx=14, pady=(0, 6))
        tk.Label(pk, text="Speed", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left")
        FlatButton(pk, "−", lambda: self.change_speed(-0.05)).pack(side="left", padx=(10, 2))
        self.speed_lbl = tk.Label(pk, text="100%", bg=PANEL, fg=TEXT, width=6, font=(FONT, 10, "bold"), cursor="hand2")
        self.speed_lbl.pack(side="left")
        self.speed_lbl.bind("<Button-1>", lambda e: self.change_speed(None))
        FlatButton(pk, "+", lambda: self.change_speed(0.05)).pack(side="left", padx=2)
        tk.Label(pk, text="Key", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(22, 0))
        FlatButton(pk, "−", lambda: self.change_key(-1)).pack(side="left", padx=(10, 2))
        self.key_lbl = tk.Label(pk, text="0", bg=PANEL, fg=TEXT, width=4, font=(FONT, 10, "bold"), cursor="hand2")
        self.key_lbl.pack(side="left")
        self.key_lbl.bind("<Button-1>", lambda e: self.change_key(None))
        FlatButton(pk, "+", lambda: self.change_key(1)).pack(side="left", padx=2)
        self.render_lbl = tk.Label(pk, text="", bg=PANEL, fg="#ffb347", font=(FONT, 9))
        self.render_lbl.pack(side="left", padx=12)
        self.songkey_lbl = tk.Label(pk, text="", bg=PANEL, fg=TEXT, font=(FONT, 10, "bold"))
        self.songkey_lbl.pack(side="right")

        self.lane = ChordLane(mix)
        self.lane.pack(fill="x", padx=14, pady=(0, 6))

        tk.Frame(mix, bg=LINE, height=1).pack(fill="x", padx=14, pady=(4, 0))
        self.rows_frame = tk.Frame(mix, bg=PANEL)
        self.rows_frame.pack(fill="x", padx=14, pady=8)
        self.empty_lbl = tk.Label(self.rows_frame, text="Split a song or pick one from the library\nto see its instruments here.",
                                  bg=PANEL, fg=MUTED, font=(FONT, 11), justify="center")
        self.empty_lbl.pack(expand=True, pady=20)

        # Lyrics panel: fills the space under the instruments
        self.lyr_panel = tk.Frame(mix, bg=PANEL2)
        self.lyr_panel.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        bar = tk.Frame(self.lyr_panel, bg=PANEL2)
        bar.pack(fill="x", padx=10, pady=(6, 0))
        tk.Label(bar, text="LYRICS", bg=PANEL2, fg=MUTED, font=(FONT, 8, "bold")).pack(side="left")
        self.lyr_window_btn = FlatButton(bar, "⤢  Lyrics window", self.open_lyrics_window)
        self.lyr_window_btn.config(font=(FONT, 9), pady=3)
        self.lyr_window_btn.pack(side="right")
        self.lyr_get_btn = FlatButton(bar, "Get lyrics", lambda: self.get_lyrics("auto"))
        self.lyr_get_btn.config(font=(FONT, 9), pady=3)
        body = tk.Frame(self.lyr_panel, bg=PANEL2)
        body.pack(fill="both", expand=True)
        inner = tk.Frame(body, bg=PANEL2)
        inner.place(relx=0.5, rely=0.5, anchor="center")
        self.lyr_prev = tk.Label(inner, text="", bg=PANEL2, fg="#5d6475", font=(FONT, 12))
        from karaoke import KaraokeLine
        self.lyr_cur_big = KaraokeLine(inner, bg=PANEL2, base=TEXT, lit="#4fc3ff", family=FONT,
                                       max_size=22, shadow=False)
        self.lyr_n1 = tk.Label(inner, text="", bg=PANEL2, fg=MUTED, font=(FONT, 13))
        self.lyr_n2 = tk.Label(inner, text="", bg=PANEL2, fg="#5d6475", font=(FONT, 12))
        self._lyr_rows = None
        body.bind("<Configure>", self._fit_lyrics_panel)
        self.lyrics_win = None
        self._set_lyrics_panel(None)

    def _fit_lyrics_panel(self, e):
        """Show as many lyric lines as fit: current only, then + next, then all four."""
        for w in (self.lyr_prev, self.lyr_n1, self.lyr_n2):
            w.config(wraplength=max(200, e.width - 60))
        big = max(14, min(28, e.height // 6))
        self.lyr_cur_big.set_max_size(big)
        self.lyr_cur_big.config(width=max(200, e.width - 40))
        if e.height >= 150:
            rows = (self.lyr_prev, self.lyr_cur_big, self.lyr_n1, self.lyr_n2)
        elif e.height >= 80:
            rows = (self.lyr_cur_big, self.lyr_n1)
        else:
            rows = (self.lyr_cur_big,)
        if rows != self._lyr_rows:
            for w in (self.lyr_prev, self.lyr_cur_big, self.lyr_n1, self.lyr_n2):
                w.pack_forget()
            for w in rows:
                w.pack(pady=1)
            self._lyr_rows = rows

    def _set_lyrics_panel(self, data):
        """Show the lyric lines, or a hint and a Get lyrics button."""
        if data:
            self.lyr_get_btn.pack_forget()
            self.lyr_window_btn.pack(side="right")
            self.lyr_n1.config(text="")
        else:
            self.lyr_window_btn.pack_forget()
            for w in (self.lyr_prev, self.lyr_n2):
                w.config(text="")
            self.lyr_cur_big.show([], 0)
            if self.current:
                self.lyr_get_btn.pack(side="right")
                self.lyr_prev.config(text="")
                self.lyr_n1.config(text="No lyrics for this song yet")
            else:
                self.lyr_get_btn.pack_forget()
                self.lyr_n1.config(text="")

    def open_lyrics_window(self):
        if not self.current or not self.lyrics_data:
            return
        if self.lyrics_win is not None and self.lyrics_win.running:
            self.lyrics_win.lift()
            return
        from video import LyricsWindow
        keys = {"<space>": self.toggle_play, "<Left>": lambda: self.skip(-5), "<Right>": lambda: self.skip(5)}
        self.lyrics_win = LyricsWindow(self.root, self.current["title"], self._current_lyrics,
                                       self._current_chord_text, keys)

    # ---------- engine ----------
    def _start_engine(self):
        def boot():
            try:
                from separator import Separator
                sep = Separator()
                self.events.put(("engine", sep))
            except Exception:
                tb = traceback.format_exc()
                log_error(tb)
                self.events.put(("engine_error", tb))
        threading.Thread(target=boot, daemon=True).start()

    def _poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                self._handle(ev)
        except queue.Empty:
            pass
        self._tick()
        self.root.after(80, self._poll)

    def _handle(self, ev):
        kind = ev[0]
        if kind == "engine":
            self.separator = ev[1]
            gpu = self.separator.device in ("cuda", "mps")
            self.device_lbl.config(text=self.separator.device_label, fg=("#7bd88f" if gpu else "#ffb347"))
            if not gpu and not self.settings.get("model_set_by_user"):
                self.model_var.set("Fast: 6 stems, Demucs")
            if self.job_queue and not self.worker:
                self._run_jobs()
        elif kind == "engine_error":
            self.device_lbl.config(text="AI engine failed to start", fg=DANGER)
            messagebox.showerror(APP_NAME, "The AI engine could not start. Try running setup.bat again.\n\n"
                                 + ev[1][-800:])
        elif kind == "status":
            self.job_lbl.config(text=ev[1])
        elif kind == "progress":
            self.job_bar["value"] = int(ev[1] * 1000)
        elif kind == "song_done":
            self.refresh_library(select_folder=ev[1])
        elif kind == "song_error":
            messagebox.showerror(APP_NAME, f"Couldn't split \"{ev[1]}\":\n\n{ev[2]}")
        elif kind == "all_done":
            self.worker = None
            self.cancel_btn.set_enabled(False)
            self.job_bar["value"] = 0
            self.job_lbl.config(text=ev[1])
        elif kind == "video_ready":
            self.video_busy = False
            self.job_bar["value"] = 0
            self.job_lbl.config(text="Video ready.")
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self.current["video"] = ev[2]
                self._update_video_btn()
                self.show_video()
        elif kind == "video_error":
            self.video_busy = False
            self.job_bar["value"] = 0
            self._update_video_btn()
            messagebox.showerror(APP_NAME, ev[1])
        elif kind == "render_progress":
            if ev[1] == self.render_gen:
                self.render_lbl.config(text=f"Applying speed/key... {int(ev[2] * 100)}%")
        elif kind == "render_done":
            if ev[1] == self.render_gen and self.current:
                self.mixer.apply(ev[4], ev[2], ev[3])
                self.render_lbl.config(text="")
                self._update_loop_label_if_any()
        elif kind == "render_error":
            if ev[1] == self.render_gen:
                self.render_lbl.config(text="")
                messagebox.showerror(APP_NAME, "Couldn't change speed/key:\n\n" + ev[2])
        elif kind == "chords_done":
            self.chord_busy_for = None
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self.chord_data = ev[2]
                self.lane.set_chords(ev[2]["chords"])
                self._update_key_label()
        elif kind == "chords_error":
            self.chord_busy_for = None
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self.lane.set_chords([], "Couldn't detect chords for this song.")
        elif kind == "lyrics_done":
            self.lyrics_busy = False
            self.lyrics_btn.set_enabled(bool(self.current))
            self.job_bar["value"] = 0
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self.lyrics_data = ev[2]
                self._set_lyrics_panel(ev[2])
                if self.video_win is not None:
                    self.video_win.set_lyrics_visible(True)
            self.job_lbl.config(text="Lyrics ready (" + ev[2].get("source", "") + ").")
        elif kind == "lyrics_error":
            self.lyrics_busy = False
            self.lyrics_btn.set_enabled(bool(self.current))
            self.job_bar["value"] = 0
            self.job_lbl.config(text="Ready.")
            messagebox.showerror(APP_NAME, "Couldn't get lyrics:\n\n" + ev[1])
        elif kind == "tabs_done":
            self.tabs_busy = False
            self.job_bar["value"] = 0
            self.job_lbl.config(text="Ready.")
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self.tabs_btn.set_enabled(True)
                self._show_tab(ev[2], ev[3], ev[4], ev[5])
        elif kind == "tabs_error":
            self.tabs_busy = False
            self.tabs_btn.set_enabled(bool(self.current))
            self.job_bar["value"] = 0
            messagebox.showerror(APP_NAME, "Couldn't make the tab:\n\n" + ev[1])
        elif kind == "update_available":
            self.update_info = ev[1]
            self.update_btn.config(text=f"⬆  Update to {ev[1]['version']}")
            self.update_btn.pack(side="right", padx=(0, 10), before=self.out_lbl)
        elif kind == "update_applied":
            import updater
            try:
                updater.restart(HERE, ev[1])
            except Exception:
                log_error(traceback.format_exc())
                messagebox.showinfo(APP_NAME, "Update installed. Please open Stem Splitter again.")
            self.cancel_event.set()
            self.close_video()
            self.mixer.close()
            self.root.destroy()
        elif kind == "update_error":
            self.update_btn.set_enabled(True)
            self.update_btn.config(text=f"⬆  Update to {self.update_info['version']}")
            messagebox.showerror(APP_NAME, "The update didn't work, so your current version was kept.\n\n" + ev[1])
        elif kind == "export_done":
            self.export_btn.set_enabled(True)
            self.job_lbl.config(text=f"Exported: {ev[1]}")
            self.job_bar["value"] = 0
        elif kind == "export_error":
            self.export_btn.set_enabled(True)
            self.job_bar["value"] = 0
            messagebox.showerror(APP_NAME, f"Export failed:\n\n{ev[1]}")

    # ---------- updates ----------
    def _check_updates(self):
        def work():
            try:
                import updater
                info = updater.check(APP_VERSION)
                if info:
                    self.events.put(("update_available", info))
            except Exception:
                pass  # offline or GitHub unreachable: try again next start
        threading.Thread(target=work, daemon=True).start()

    def do_update(self):
        info = self.update_info
        if not info or not self.update_btn.enabled:
            return
        if self.worker:
            messagebox.showinfo(APP_NAME, "Please wait until the songs finish splitting, then update.")
            return
        notes = info.get("notes") or ""
        if not messagebox.askyesno(APP_NAME, f"Update Stem Splitter from {APP_VERSION} to {info['version']}?\n\n"
                                   + (f"What's new:\n{notes}\n\n" if notes else "")
                                   + "The app will restart. Your songs and settings are kept."):
            return
        self.update_btn.set_enabled(False)
        self.update_btn.config(text="Updating...")

        def work():
            try:
                import updater
                needs = updater.apply(HERE, lambda s: self.events.put(("status", s)))
                self.events.put(("update_applied", needs))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("update_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    # ---------- splitting ----------
    def _save_choice(self):
        self.settings["model"] = self.model_var.get()
        self.settings["quality"] = self.quality_var.get()
        self.settings["model_set_by_user"] = True
        save_settings(self.settings)

    def add_songs(self):
        pats = " ".join("*" + e for e in AUDIO_TYPES)
        files = filedialog.askopenfilenames(title="Choose songs to split",
                                            filetypes=[("Audio files", pats), ("All files", "*.*")])
        if files:
            self.queue_files(list(files))

    def on_drop(self, event):
        files = self.root.tk.splitlist(event.data)
        files = [f for f in files if f.lower().endswith(AUDIO_TYPES)]
        if files:
            self.queue_files(files)
        else:
            messagebox.showinfo(APP_NAME, "Drop audio files (MP3, WAV, FLAC, M4A...).")

    LINK_HINT = "Paste a YouTube or Spotify link (song or playlist) and press Enter"

    def _set_link_hint(self):
        if not self.link_var.get().strip():
            self.link_entry.config(fg=MUTED)
            self.link_var.set(self.LINK_HINT)

    def _link_focus_in(self, _e=None):
        if self.link_var.get() == self.LINK_HINT:
            self.link_var.set("")
            self.link_entry.config(fg=TEXT)

    def _set_video_pref(self, on):
        self.settings["video"] = on
        save_settings(self.settings)

    def add_link(self):
        text = self.link_var.get().strip()
        if not text or text == self.LINK_HINT:
            self.link_entry.focus_set()
            return
        links = [t for t in text.split() if online.is_link(t)]
        if not links:
            messagebox.showinfo(APP_NAME, "That doesn't look like a link.\n\n"
                                "Paste a YouTube link (youtube.com/... or youtu.be/...) "
                                "or a Spotify song link (open.spotify.com/track/...).")
            return
        self.link_var.set("")
        self.root.focus_set()
        self._set_link_hint()
        self.queue_items([{"kind": "link", "value": u} for u in links])

    def queue_files(self, files: list[str]):
        self.queue_items([{"kind": "file", "value": f} for f in files])

    def queue_items(self, items: list[dict]):
        self.job_queue.extend(items)
        if self.separator is None:
            self.job_lbl.config(text=f"{len(self.job_queue)} item(s) waiting for the AI engine to start...")
            return
        if not self.worker:
            self._run_jobs()
        else:
            self.job_lbl.config(text=f"Added. {len(self.job_queue)} more song(s) in the queue.")

    def _run_jobs(self):
        self.cancel_event.clear()
        self.cancel_btn.set_enabled(True)
        model = MODELS[self.model_var.get()]
        quality = QUALITY[self.quality_var.get()]
        out_root = self.settings["output_dir"]
        want_video = bool(self.settings.get("video", True))

        def say(prefix):
            return lambda s: self.events.put(("status", f"{prefix}: {s}"))

        def prog(p):
            self.events.put(("progress", p))

        def work():
            done, failed = 0, 0
            while self.job_queue and not self.cancel_event.is_set():
                item = self.job_queue.pop(0)
                left = len(self.job_queue)
                more = f"  ({left} more waiting)" if left else ""
                name = Path(item["value"]).stem if item["kind"] == "file" else (item.get("title") or "Link")
                downloaded = None
                video_file = None
                page = None
                try:
                    if item["kind"] == "link" and not item.get("resolved"):
                        found = online.resolve(item["value"], say("Link" + more))
                        for f in found:
                            f["kind"], f["value"], f["resolved"] = "link", f["url"], True
                            f["source"] = item["value"]
                        self.job_queue[0:0] = found
                        continue
                    if item["kind"] == "link":
                        prefix = (item.get("title") or "Song from link") + more
                        path, title, page = online.download(item, say(prefix), prog, self.cancel_event)
                        downloaded = path
                        if want_video and page:
                            try:
                                video_file = online.download_video(page, say(prefix), prog, self.cancel_event)
                            except online.Cancelled:
                                raise
                            except Exception:
                                log_error(traceback.format_exc())  # audio still gets split
                        name = title
                        source = item.get("source") or item["value"]
                    else:
                        path, title, source = item["value"], None, None
                    folder = self.separator.separate(
                        path, out_root, model, quality,
                        status=say(name + more), progress=prog,
                        cancel=self.cancel_event, title=title, source=source,
                    )
                    if downloaded:
                        try:
                            dst = Path(folder) / ("original" + Path(downloaded).suffix)
                            os.replace(downloaded, dst)
                        except Exception:
                            pass
                    extra = {}
                    if page:
                        extra["video_page"] = page
                    if video_file:
                        try:
                            vname = "video" + Path(video_file).suffix
                            os.replace(video_file, Path(folder) / vname)
                            extra["video"] = vname
                        except Exception:
                            log_error(traceback.format_exc())
                    if extra:
                        update_meta(str(folder), **extra)
                    try:
                        say(name + more)("Detecting chords and key...")
                        stems_now = json.loads((Path(folder) / "stems.json").read_text(encoding="utf-8"))["stems"]
                        chordlib.analyze(str(folder), stems_now, prog)
                    except Exception:
                        log_error(traceback.format_exc())  # chords are optional
                    done += 1
                    self.events.put(("song_done", str(folder)))
                except (Cancelled, online.Cancelled):
                    break
                except Exception as e:
                    if self.cancel_event.is_set():
                        break
                    failed += 1
                    log_error(traceback.format_exc())
                    msg = str(e) or e.__class__.__name__
                    if "out of memory" in msg.lower():
                        msg = ("The graphics card ran out of memory. Close other programs "
                               "(games, video editors) and try again, or use a Fast option.")
                    self.events.put(("song_error", name, msg))
                finally:
                    for leftover in (downloaded, video_file):
                        if leftover and os.path.exists(leftover):
                            try:
                                os.remove(leftover)
                            except Exception:
                                pass
            try:
                self.separator.release()
            except Exception:
                pass
            if self.cancel_event.is_set():
                self.job_queue.clear()
                summary = "Cancelled."
            else:
                summary = f"Done. {done} song(s) split" + (f", {failed} failed." if failed else ".")
            self.events.put(("all_done", summary))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def cancel_jobs(self):
        if self.worker:
            self.cancel_event.set()
            self.job_lbl.config(text="Cancelling...")

    def choose_output(self):
        d = filedialog.askdirectory(title="Where should the stems be saved?",
                                    initialdir=self.settings["output_dir"])
        if d:
            self.settings["output_dir"] = d
            save_settings(self.settings)
            self._update_out_label()
            self.refresh_library()

    def _update_out_label(self):
        p = self.settings["output_dir"]
        parts = Path(p).parts
        short = p if len(parts) <= 2 else "...\\" + "\\".join(parts[-2:])
        self.out_lbl.config(text="Saving to: " + short)

    # ---------- library ----------
    def refresh_library(self, select_folder: str | None = None):
        self.library = list_library(self.settings["output_dir"])
        self.lib_list.delete(0, "end")
        for item in self.library:
            n = len(item["stems"])
            self.lib_list.insert("end", f"  {item['title']}   ·  {n} stems")
        if select_folder:
            for i, item in enumerate(self.library):
                if os.path.normcase(item["folder"]) == os.path.normcase(select_folder):
                    if not (self.mixer.playing and self.current):
                        self.lib_list.selection_clear(0, "end")
                        self.lib_list.selection_set(i)
                        self.load_song(item)
                    break

    def on_library_select(self, _e=None):
        sel = self.lib_list.curselection()
        if sel:
            self.load_song(self.library[sel[0]])

    def open_song_folder(self):
        target = self.current["folder"] if self.current else self.settings["output_dir"]
        Path(target).mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(target)
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", target])
        else:
            import subprocess
            subprocess.Popen(["xdg-open", target])

    # ---------- mixer ----------
    def load_song(self, item: dict):
        try:
            self.mixer.load(item["folder"], item["stems"])
        except Exception as e:
            log_error(traceback.format_exc())
            messagebox.showerror(APP_NAME, f"Couldn't open the stems:\n\n{e}")
            return
        self.close_video()
        self.current = item
        self.title_lbl.config(text=item["title"])
        self._update_video_btn()
        self.sub_lbl.config(text=f"{len(item['stems'])} stems  ·  {fmt_time(self.mixer.duration_seconds)}")
        self.pos_scale.region = None
        self.pos_scale.set_range(max(1.0, self.mixer.duration_seconds))
        self.pos_scale.set(0)
        self.loop_btn.set(False)
        self.loop_lbl.config(text="")
        self.mixer.master = self.master_scale.get()
        self.export_btn.set_enabled(True)
        self.speed_target, self.key_target = 1.0, 0
        self.render_gen += 1
        self.render_lbl.config(text="")
        self._update_practice_labels()
        self._load_chords(item)
        for w in list(self.tab_windows.values()):
            w.close()
        self.tab_windows = {}
        self.lyrics_data = lyricslib.load(item["folder"])
        if self.lyrics_win is not None:
            self.lyrics_win.close()
            self.lyrics_win = None
        self._set_lyrics_panel(self.lyrics_data)
        self.lyrics_btn.set_enabled(not self.lyrics_busy)
        self.tabs_btn.set_enabled(any(s in item["stems"] for s in ("bass", "guitar")) and not self.tabs_busy)
        self._build_rows()
        if self.mixer.error:
            messagebox.showwarning(APP_NAME, "No audio output device found, so playback won't work.\n"
                                   "You can still export mixes.\n\n" + self.mixer.error)

    def _build_rows(self):
        for w in self.rows_frame.winfo_children():
            w.destroy()
        self.stem_rows = []
        for i, stem in enumerate(self.mixer.names):
            color = STEM_COLORS.get(stem, ACCENT)
            row = tk.Frame(self.rows_frame, bg=PANEL)
            row.pack(fill="x", pady=3)
            tk.Frame(row, bg=color, width=6, height=34).pack(side="left")
            tk.Label(row, text=STEM_LABELS.get(stem, stem.title()), bg=PANEL, fg=TEXT,
                     font=(FONT, 11, "bold"), width=9, anchor="w").pack(side="left", padx=(10, 6))
            mute = ToggleButton(row, "Mute", DANGER, lambda v, i=i: self._set_mute(i, v))
            mute.pack(side="left", padx=3)
            solo = ToggleButton(row, "Solo", "#ffd34d", lambda v, i=i: self._set_solo(i, v))
            solo.pack(side="left", padx=3)
            pct = tk.Label(row, text="100%", bg=PANEL, fg=MUTED, width=5, font=(FONT, 9))
            pct.pack(side="right")

            def on_vol(v, i=i, pct=pct):
                self.mixer.volumes[i] = float(v)
                pct.config(text=f"{int(round(float(v) * 100))}%")
            sc = Slider(row, 0, 1.5, 1.0, color, command=on_vol)
            sc.pack(side="left", fill="x", expand=True, padx=(14, 8))
            self.stem_rows.append({"mute": mute, "solo": solo, "var": sc, "pct": pct})

    def _set_mute(self, i, v):
        self.mixer.mutes[i] = v

    def _set_solo(self, i, v):
        self.mixer.solos[i] = v

    def reset_mix(self):
        if not self.current:
            return
        for i, r in enumerate(self.stem_rows):
            r["mute"].set(False)
            r["solo"].set(False)
            r["var"].set(1.0)
            r["pct"].config(text="100%")
            self.mixer.mutes[i] = False
            self.mixer.solos[i] = False
            self.mixer.volumes[i] = 1.0

    # ---------- speed / key ----------
    def _update_practice_labels(self):
        self.speed_lbl.config(text=f"{int(round(self.speed_target * 100))}%")
        k = self.key_target
        self.key_lbl.config(text=(f"+{k}" if k > 0 else str(k)))
        self._update_key_label()

    def change_speed(self, delta):
        if not self.current:
            return
        self.speed_target = 1.0 if delta is None else round(min(1.5, max(0.5, self.speed_target + delta)), 2)
        self._update_practice_labels()
        self._schedule_render()

    def change_key(self, delta):
        if not self.current:
            return
        self.key_target = 0 if delta is None else int(min(6, max(-6, self.key_target + delta)))
        self._update_practice_labels()
        self._schedule_render()

    def _schedule_render(self):
        if self.render_after:
            self.root.after_cancel(self.render_after)
        self.render_after = self.root.after(450, self._start_render)

    def _start_render(self):
        self.render_after = None
        speed, semis = self.speed_target, self.key_target
        m = self.mixer
        if (speed, semis) == (m.speed, m.semitones):
            self.render_lbl.config(text="")
            return
        if self.render_cancel:
            self.render_cancel.set()
        self.render_gen += 1
        gen = self.render_gen
        cancel = threading.Event()
        self.render_cancel = cancel
        self.render_lbl.config(text="Applying speed/key... 0%")

        def work():
            try:
                data = m.render(speed, semis,
                                progress=lambda p: self.events.put(("render_progress", gen, p)),
                                cancel=cancel)
                if data is not None:
                    self.events.put(("render_done", gen, speed, semis, data))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("render_error", gen, str(e)))
        threading.Thread(target=work, daemon=True).start()

    # ---------- chords ----------
    def _flats(self):
        key = (self.chord_data or {}).get("key")
        return chordlib.uses_flats(key, self.mixer.semitones) if key else False

    def _update_key_label(self):
        d = self.chord_data
        if not d or not d.get("key"):
            self.songkey_lbl.config(text="")
            return
        k = d["key"]
        txt = f"Key {chordlib.key_label(k)}"
        if self.key_target:
            txt += f"  →  {chordlib.key_label(k, self.key_target)}"
        if d.get("bpm"):
            txt += f"   ·   {int(round(d['bpm'] * self.speed_target))} BPM"
        self.songkey_lbl.config(text=txt)

    def _load_chords(self, item):
        self.chord_data = chordlib.load(item["folder"])
        if self.chord_data:
            self.lane.set_chords(self.chord_data["chords"])
        else:
            self.lane.set_chords([], "Detecting chords...")
            self._detect_chords(item)
        self._update_key_label()

    def _detect_chords(self, item):
        folder = item["folder"]
        if self.chord_busy_for == folder:
            return
        self.chord_busy_for = folder

        def work():
            try:
                res = chordlib.analyze(folder, item["stems"])
                self.events.put(("chords_done", folder, res))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("chords_error", folder, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _current_chord_text(self):
        if not self.chord_data:
            return ""
        return self.lane.current(self.mixer.position_seconds, self.mixer.semitones, self._flats())

    # ---------- lyrics ----------
    def _menu(self):
        return tk.Menu(self.root, tearoff=0, bg=PANEL2, fg=TEXT, activebackground=ACCENT,
                       activeforeground="#0d1020", font=(FONT, 10))

    def lyrics_menu(self):
        if not self.current or not self.lyrics_btn.enabled:
            return
        m = self._menu()
        if self.lyrics_data:
            src = self.lyrics_data.get("source", "")
            if src:
                m.add_command(label=f"From: {src[:60]}", state="disabled")
                m.add_separator()
            m.add_command(label="Open lyrics window (for a projector or TV)", command=self.open_lyrics_window)
            m.add_separator()
            synced = bool(self.lyrics_data.get("words"))
            m.add_command(label=("Re-sync highlight to the singing (AI)" if synced
                                 else "Sync highlight to the singing (AI)"), command=self.sync_highlight)
            m.add_separator()
            m.add_command(label="Show earlier (0.25 s)", command=lambda: self.nudge_lyrics(-0.25))
            m.add_command(label="Show later (0.25 s)", command=lambda: self.nudge_lyrics(0.25))
            m.add_separator()
            m.add_command(label="Search online again", command=lambda: self.get_lyrics("online"))
            m.add_command(label="Write from the vocals (AI)", command=lambda: self.get_lyrics("transcribe"))
            m.add_command(label="Edit lyrics file...", command=self.edit_lyrics)
            m.add_command(label="Reload after editing", command=self.reload_lyrics)
        else:
            m.add_command(label="Get lyrics (online, or from the vocals)", command=lambda: self.get_lyrics("auto"))
            m.add_command(label="Write from the vocals (AI)", command=lambda: self.get_lyrics("transcribe"))
        b = self.lyrics_btn
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def get_lyrics(self, mode):
        if not self.current or self.lyrics_busy:
            return
        self.lyrics_busy = True
        self.lyrics_btn.set_enabled(False)
        item = dict(self.current)
        duration = self.mixer.duration_seconds
        device = self.separator.device if self.separator else "cpu"

        def work():
            try:
                data = lyricslib.get_lyrics(item["folder"], item["title"], duration, device, mode,
                                            status=lambda s: self.events.put(("status", s)),
                                            progress=lambda p: self.events.put(("progress", p)))
                self.events.put(("lyrics_done", item["folder"], data))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("lyrics_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def nudge_lyrics(self, delta):
        if self.current and self.lyrics_data:
            off = self.lyrics_data.get("offset", 0.0) + delta
            self.lyrics_data = lyricslib.set_offset(self.current["folder"], off) or self.lyrics_data
            self.job_lbl.config(text=f"Lyrics timing: {off:+.2f} s")

    def edit_lyrics(self):
        f = Path(self.current["folder"]) / lyricslib.LRC_NAME
        if sys.platform == "win32":
            os.startfile(str(f))
        else:
            import subprocess
            subprocess.Popen(["open", "-t", str(f)] if sys.platform == "darwin" else ["xdg-open", str(f)])
        self.job_lbl.config(text="Edit and save the lyrics file, then choose ♪ Lyrics > Reload after editing.")

    def reload_lyrics(self):
        if self.current:
            self.lyrics_data = lyricslib.load(self.current["folder"])
            self._set_lyrics_panel(self.lyrics_data)

    def _current_lyrics(self):
        """(timed words of the current line, lyric time, next line) for the highlight."""
        if not self.lyrics_data:
            return ([], 0.0, "")
        return lyricslib.karaoke_at(self.lyrics_data, self.mixer.position_seconds) or ([], 0.0, "")

    def sync_highlight(self):
        if not self.current or not self.lyrics_data or self.lyrics_busy:
            return
        self.lyrics_busy = True
        self.lyrics_btn.set_enabled(False)
        folder, title = self.current["folder"], self.current["title"]
        data = dict(self.lyrics_data)
        device = self.separator.device if self.separator else "cpu"

        def work():
            try:
                lyricslib.sync_words(folder, data, device,
                                     status=lambda s: self.events.put(("status", s)),
                                     progress=lambda p: self.events.put(("progress", p)))
                lyricslib.save(folder, data, title)
                self.events.put(("lyrics_done", folder, data))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("lyrics_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    # ---------- tabs ----------
    def tabs_menu(self):
        if not self.current or not self.tabs_btn.enabled:
            return
        m = self._menu()
        stems = self.current["stems"]
        if "bass" in stems:
            m.add_command(label="Bass tab", command=lambda: self.open_tab("bass", "bass", "lead"))
        if "guitar" in stems:
            m.add_command(label="Guitar tab: lead line / solos", command=lambda: self.open_tab("guitar", "guitar", "lead"))
            m.add_command(label="Guitar tab: all notes (chords too)", command=lambda: self.open_tab("guitar", "guitar", "all"))
        b = self.tabs_btn
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def open_tab(self, stem, instrument, mode):
        key = (stem, mode)
        if key in self.tab_windows and self.tab_windows[key].running:
            self.tab_windows[key].lift()
            return
        import tabs as tablib
        cached = tablib.load_notes(self.current["folder"], stem)
        if cached:
            self._show_tab(stem, instrument, mode, cached["notes"])
            return
        if self.tabs_busy:
            return
        self.tabs_busy = True
        self.tabs_btn.set_enabled(False)
        folder = self.current["folder"]
        self.job_lbl.config(text=f"Finding the {stem} notes (about a minute the first time)...")

        def work():
            try:
                notes = tablib.detect_notes(folder, stem, instrument,
                                            progress=lambda p: self.events.put(("progress", p)))
                self.events.put(("tabs_done", folder, stem, instrument, mode, notes))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("tabs_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _show_tab(self, stem, instrument, mode, notes):
        from tabview import TabWindow
        if not notes:
            messagebox.showinfo(APP_NAME, f"No {stem} notes were found in this song.")
            return
        w = TabWindow(self.root, self, stem, instrument, mode, notes, self.current["title"], FONT)
        self.tab_windows[(stem, mode)] = w

    # ---------- video ----------
    def _video_path(self):
        if self.current and self.current.get("video"):
            p = Path(self.current["folder"]) / self.current["video"]
            if p.is_file():
                return p
        return None

    def _update_video_btn(self):
        has = self._video_path() is not None
        can_get = bool(self.current and self.current.get("video_page"))
        if has:
            self.video_btn.config(text="▣  Video")
        elif can_get:
            self.video_btn.config(text="▣  Get video")
        else:
            self.video_btn.config(text="▣  No video")
        self.video_btn.set_enabled((has or can_get) and not self.video_busy)

    def show_video(self):
        if not self.current or not self.video_btn.enabled:
            return
        if self.video_win is not None:
            self.video_win.lift()
            return
        path = self._video_path()
        if path:
            try:
                from video import VideoWindow

                keys = {"<space>": self.toggle_play, "<Left>": lambda: self.skip(-5),
                        "<Right>": lambda: self.skip(5)}
                self.video_win = VideoWindow(self.root, str(path), self.current["title"], self.mixer,
                                             keys=keys, on_close=self._video_closed,
                                             chord_fn=self._current_chord_text,
                                             lyrics_fn=self._current_lyrics,
                                             lyrics_on=bool(self.lyrics_data))
            except Exception as e:
                log_error(traceback.format_exc())
                messagebox.showerror(APP_NAME, f"Couldn't open the video:\n\n{e}")
            return
        page = self.current.get("video_page")
        if not page:
            return
        # Song was split before videos were saved: fetch the video now
        self.video_busy = True
        self._update_video_btn()
        folder = self.current["folder"]
        cancel = threading.Event()

        def work():
            try:
                f = online.download_video(page, lambda s: self.events.put(("status", s)),
                                          lambda p: self.events.put(("progress", p)), cancel)
                vname = "video" + Path(f).suffix
                os.replace(f, Path(folder) / vname)
                update_meta(folder, video=vname)
                self.events.put(("video_ready", folder, vname))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("video_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _video_closed(self):
        self.video_win = None

    def close_video(self):
        if self.video_win is not None:
            self.video_win.close()
            self.video_win = None

    def toggle_play(self):
        if not self.current:
            return
        if self.mixer.playing:
            self.mixer.pause()
        else:
            self.mixer.play()

    def stop(self):
        self.mixer.stop()

    def skip(self, seconds: float):
        if self.current:
            self.mixer.seek_seconds(self.mixer.position_seconds + seconds)

    def _pos_press(self, _e=None):
        self.dragging_pos = True

    def _pos_release(self, _e=None):
        self.dragging_pos = False
        if self.current:
            self.mixer.seek_seconds(self.pos_scale.get())

    def set_a(self):
        if self.current:
            self.mixer.set_loop(a_sec=self.mixer.position_seconds)
            self._update_loop_label()

    def set_b(self):
        if self.current:
            self.mixer.set_loop(b_sec=self.mixer.position_seconds)
            self._update_loop_label()

    def toggle_loop(self, on):
        if not self.current:
            self.loop_btn.set(False)
            return
        self.mixer.loop_on = on
        self._update_loop_label()

    def _update_loop_label_if_any(self):
        if self.mixer.loop_on:
            self._update_loop_label()

    def _update_loop_label(self):
        m = self.mixer
        self.loop_lbl.config(text=f"A {fmt_time(m.loop_a_sec)}  →  B {fmt_time(m.loop_b_sec)}")
        self.pos_scale.region = (m.loop_a_sec, m.loop_b_sec) if m.loop_on else None
        self.pos_scale.redraw()

    def _tick(self):
        if not self.current:
            return
        m = self.mixer
        if not self.dragging_pos:
            self.pos_scale.set(m.position_seconds)
        shown = self.pos_scale.get() if self.dragging_pos else m.position_seconds
        self.time_lbl.config(text=f"{fmt_time(shown)} / {fmt_time(m.duration_seconds)}")
        self.play_btn.config(text="❚❚  Pause" if m.playing else "▶  Play")
        self.lane.draw(shown, m.semitones, self._flats())
        if self.lyrics_data:
            prev, _cur, n1, n2 = lyricslib.lines_around(self.lyrics_data, shown)
            for w, txt in zip((self.lyr_prev, self.lyr_n1, self.lyr_n2), (prev, n1, n2)):
                if w.cget("text") != txt:
                    w.config(text=txt)
            k = lyricslib.karaoke_at(self.lyrics_data, shown)
            if k is not None:
                self.lyr_cur_big.show(k[0], k[1])

    def export_mix(self):
        if not self.current or not self.export_btn.enabled:
            return
        g = self.mixer.gains()
        off = [STEM_LABELS.get(n, n).lower() for n, x in zip(self.mixer.names, g) if x == 0]
        on = [STEM_LABELS.get(n, n).lower() for n, x in zip(self.mixer.names, g) if x > 0]
        if not off:
            suffix = "full mix"
        elif len(on) == 1:
            suffix = f"{on[0]} only"
        else:
            suffix = "no " + " no ".join(off)
        m = self.mixer
        if m.speed != 1.0:
            suffix += f", {int(round(m.speed * 100))}% speed"
        if m.semitones:
            suffix += f", key {'+' if m.semitones > 0 else ''}{m.semitones}"
        path = filedialog.asksaveasfilename(
            title="Export mix", initialdir=self.current["folder"],
            initialfile=f"{self.current['title']} - {suffix}.mp3",
            defaultextension=".mp3",
            filetypes=[("MP3 (smaller)", "*.mp3"), ("WAV (full quality)", "*.wav")])
        if not path:
            return
        self.export_btn.set_enabled(False)
        self.job_lbl.config(text="Exporting mix...")

        def work():
            try:
                self.mixer.export(path, progress=lambda p: self.events.put(("progress", p)))
                self.events.put(("export_done", Path(path).name))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("export_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def on_close(self):
        if self.worker and not messagebox.askyesno(APP_NAME, "A song is still being split. Quit anyway?"):
            return
        self.cancel_event.set()
        self.close_video()
        for w in list(self.tab_windows.values()):
            w.close()
        if self.lyrics_win is not None:
            self.lyrics_win.close()
        self.mixer.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    try:
        App().run()
    except Exception:
        tb = traceback.format_exc()
        log_error(tb)
        try:
            messagebox.showerror(APP_NAME, "Something went wrong:\n\n" + tb[-1000:])
        except Exception:
            print(tb)


if __name__ == "__main__":
    main()
