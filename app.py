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

from theme import (ACCENT, BG, DANGER, DIM, FONT, LINE, LIT, MUTED, PANEL, PANEL2, SIDEBAR,
                   STEM_COLORS, TEXT, WARNING)
from ui import (ChannelStrip, ChordLane, FlatButton, LibraryList, MenuButton, Segmented, Slider,
                ToggleButton)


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


class App:
    def __init__(self):
        self.root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        self.root.configure(bg=BG)
        f = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        self.scale = f
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = min(int(1240 * f), int(sw * 0.95)), min(int(800 * f), int(sh * 0.9))
        self.root.geometry(f"{w}x{h}")
        self.root.minsize(min(int(1000 * f), w), min(int(620 * f), h))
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
        self.levels = []
        from webshare import WebShare
        self.share = WebShare(lambda cmd: self.events.put(("remote", cmd)))
        self.song_rev = 0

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
        self.model_var = tk.StringVar(value=self.settings["model"])
        self.quality_var = tk.StringVar(value=self.settings["quality"])
        self._build_transport(r)                     # bottom bar first so it keeps its height
        side = tk.Frame(r, bg=SIDEBAR, width=int(270 * self.scale))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self._build_sidebar(side)
        tk.Frame(r, bg=LINE, width=1).pack(side="left", fill="y")
        main = tk.Frame(r, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        self._build_main(main)
        if HAS_DND:
            try:
                self.root.drop_target_register(DND_FILES)
                self.root.dnd_bind("<<Drop>>", self.on_drop)
            except Exception:
                pass

    # --- bottom bar: play controls that are always there
    def _build_transport(self, r):
        bar = tk.Frame(r, bg=SIDEBAR)
        bar.pack(side="bottom", fill="x")
        tk.Frame(bar, bg=LINE, height=1).pack(fill="x")
        row = tk.Frame(bar, bg=SIDEBAR)
        row.pack(fill="x", padx=16, pady=10)
        self.play_btn = FlatButton(row, "▶", self.toggle_play, primary=True, width=3)
        self.play_btn.config(font=(FONT, 13, "bold"), pady=4)
        self.play_btn.pack(side="left")
        for text, cmd in (("■", self.stop), ("«10", lambda: self.skip(-10)), ("10»", lambda: self.skip(10))):
            FlatButton(row, text, cmd, small=True, bg=SIDEBAR).pack(side="left", padx=(6, 0))
        loop = tk.Frame(row, bg=SIDEBAR)
        loop.pack(side="left", padx=(14, 0))
        self.loop_btn = ToggleButton(loop, "⟲ Loop", ACCENT, self.toggle_loop, width=7, bg=PANEL2)
        self.loop_btn.pack(side="left")
        FlatButton(loop, "A", self.set_a, small=True, bg=SIDEBAR).pack(side="left", padx=(4, 0))
        FlatButton(loop, "B", self.set_b, small=True, bg=SIDEBAR).pack(side="left", padx=(2, 0))
        self.loop_lbl = tk.Label(loop, text="", bg=SIDEBAR, fg=MUTED, font=(FONT, 8))
        self.loop_lbl.pack(side="left", padx=(6, 0))

        right = tk.Frame(row, bg=SIDEBAR)
        right.pack(side="right")
        self.render_lbl = tk.Label(right, text="", bg=SIDEBAR, fg=WARNING, font=(FONT, 9))
        self.render_lbl.pack(side="left", padx=(0, 10))
        for name, minus, plus in (("Speed", lambda: self.change_speed(-0.05), lambda: self.change_speed(0.05)),
                                  ("Key", lambda: self.change_key(-1), lambda: self.change_key(1))):
            g = tk.Frame(right, bg=PANEL2)
            g.pack(side="left", padx=(0, 8))
            tk.Label(g, text=name, bg=PANEL2, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(8, 2))
            FlatButton(g, "−", minus, small=True).pack(side="left")
            val = tk.Label(g, text="", bg=PANEL2, fg=TEXT, width=5, font=(FONT, 10, "bold"), cursor="hand2")
            val.pack(side="left")
            FlatButton(g, "+", plus, small=True).pack(side="left", padx=(0, 4))
            if name == "Speed":
                self.speed_lbl = val
                val.bind("<Button-1>", lambda e: self.change_speed(None))
            else:
                self.key_lbl = val
                val.bind("<Button-1>", lambda e: self.change_key(None))
        tk.Label(right, text="Vol", bg=SIDEBAR, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(6, 2))
        self.master_scale = Slider(right, 0, 1.5, 1.0, TEXT, length=90, bg=SIDEBAR,
                                   command=lambda v: setattr(self.mixer, "master", float(v)))
        self.master_scale.pack(side="left")

        self.time_lbl = tk.Label(row, text="0:00", bg=SIDEBAR, fg=TEXT, font=(FONT, 10), width=5)
        self.time_lbl.pack(side="left", padx=(14, 0))
        self.total_lbl = tk.Label(row, text="0:00", bg=SIDEBAR, fg=MUTED, font=(FONT, 10), width=5)
        self.total_lbl.pack(side="right", padx=(0, 12))
        self.pos_scale = Slider(row, 0, 1, 0, ACCENT, on_press=self._pos_press, on_release=self._pos_release,
                                bg=SIDEBAR)
        self.pos_scale.pack(side="left", fill="x", expand=True, padx=6)

    # --- left: library
    def _build_sidebar(self, side):
        head = tk.Frame(side, bg=SIDEBAR)
        head.pack(fill="x", padx=14, pady=(14, 0))
        tk.Label(head, text=APP_NAME, bg=SIDEBAR, fg=TEXT, font=(FONT, 13, "bold")).pack(side="left")
        gear = tk.Label(head, text="⚙", bg=SIDEBAR, fg=MUTED, font=(FONT, 15), cursor="hand2")
        gear.pack(side="right")
        gear.bind("<Button-1>", lambda e: self.open_settings())
        gear.bind("<Enter>", lambda e: gear.config(fg=TEXT))
        gear.bind("<Leave>", lambda e: gear.config(fg=MUTED))
        self.device_lbl = tk.Label(side, text="Starting AI engine...", bg=SIDEBAR, fg=MUTED, font=(FONT, 9),
                                   anchor="w")
        self.device_lbl.pack(fill="x", padx=14)
        self.share_lbl = tk.Label(side, text="", bg=SIDEBAR, fg="#7bd88f", font=(FONT, 9, "bold"),
                                  anchor="w", cursor="hand2")
        self.share_lbl.bind("<Button-1>", lambda e: self.open_share())
        self.update_slot = tk.Frame(side, bg=SIDEBAR)
        self.update_slot.pack(fill="x", padx=14)
        self.update_btn = FlatButton(self.update_slot, "", self.do_update, primary=True)
        self.update_info = None
        FlatButton(side, "+  Add song", self.open_add_dialog, primary=True).pack(fill="x", padx=14, pady=(14, 10))

        self.search_var = tk.StringVar()
        self.search = tk.Entry(side, textvariable=self.search_var, bg=PANEL2, fg=MUTED, insertbackground=TEXT,
                               relief="flat", font=(FONT, 10), highlightthickness=0)
        self.search.pack(fill="x", padx=14, ipady=5)
        self.search.insert(0, self.SEARCH_HINT)
        self.search.bind("<FocusIn>", lambda e: self._search_focus(True))
        self.search.bind("<FocusOut>", lambda e: self._search_focus(False))
        self.search_var.trace_add("write", lambda *a: self._show_library())

        # status area (splitting progress, messages) at the bottom of the sidebar
        self.status_box = tk.Frame(side, bg=SIDEBAR)
        self.status_box.pack(side="bottom", fill="x", padx=14, pady=(6, 12))
        self.job_lbl = tk.Label(self.status_box, text="", bg=SIDEBAR, fg=MUTED, font=(FONT, 9), anchor="w",
                                justify="left", wraplength=int(235 * self.scale))
        self.job_lbl.pack(fill="x")
        self.job_bar = ttk.Progressbar(self.status_box, mode="determinate", maximum=1000)
        self.cancel_btn = FlatButton(self.status_box, "Cancel", self.cancel_jobs, small=True)

        tk.Label(side, text="YOUR SONGS", bg=SIDEBAR, fg=DIM, font=(FONT, 8, "bold")).pack(anchor="w", padx=14,
                                                                                             pady=(14, 4))
        self.lib = LibraryList(side, self._lib_select, self._lib_context)
        self.lib.pack(fill="both", expand=True, padx=2)

    # --- right: the song
    def _build_main(self, main):
        self.empty_frame = tk.Frame(main, bg=BG)
        box = tk.Frame(self.empty_frame, bg=BG)
        box.place(relx=0.5, rely=0.42, anchor="center")
        tk.Label(box, text="♫", bg=BG, fg=ACCENT, font=(FONT, 36)).pack()
        tk.Label(box, text="Pick a song, or add a new one", bg=BG, fg=TEXT, font=(FONT, 16, "bold")).pack(pady=(4, 4))
        tk.Label(box, text="Split any song into vocals, drums, bass, guitar, keys and other,\n"
                           "then practice with chords, lyrics and tabs.",
                 bg=BG, fg=MUTED, font=(FONT, 10), justify="center").pack()
        FlatButton(box, "+  Add song", self.open_add_dialog, primary=True).pack(pady=(16, 0))

        self.song_frame = sf = tk.Frame(main, bg=BG)
        head = tk.Frame(sf, bg=BG)
        head.pack(fill="x", padx=22, pady=(18, 10))
        titles = tk.Frame(head, bg=BG)
        titles.pack(side="left", fill="x", expand=True)
        self.title_lbl = tk.Label(titles, text="", bg=BG, fg=TEXT, font=(FONT, 17, "bold"), anchor="w")
        self.title_lbl.pack(fill="x")
        self.songkey_lbl = tk.Label(titles, text="", bg=BG, fg=MUTED, font=(FONT, 10), anchor="w")
        self.songkey_lbl.pack(fill="x")
        self.export_btn = MenuButton(head, "Export", self._fill_export_menu)
        self.export_btn.pack(side="right")
        self.screen_btn = MenuButton(head, "Show on screen", self._fill_screen_menu)
        self.screen_btn.pack(side="right", padx=8)

        nav = tk.Frame(sf, bg=BG)
        nav.pack(fill="x", padx=22)
        self.view_seg = Segmented(nav, [("mixer", "Mixer"), ("lyrics", "Lyrics"), ("tabs", "Tabs")],
                                  self.show_view)
        self.view_seg.pack(side="left")
        self.lane = ChordLane(sf, bg=PANEL)
        self.lane.pack(fill="x", padx=22, pady=(12, 10))

        self.views = tk.Frame(sf, bg=BG)
        self.views.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        self.view_frames = {}
        self._build_mixer_view(self.views)
        self._build_lyrics_view(self.views)
        self._build_tabs_view(self.views)
        self.current_view = "mixer"
        self.show_view("mixer")
        self._set_song_visible(False)

    def _build_mixer_view(self, parent):
        v = self.view_frames["mixer"] = tk.Frame(parent, bg=PANEL)
        bar = tk.Frame(v, bg=PANEL)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        tk.Label(bar, text="Drag a fader to change an instrument's volume, double-click to reset it.",
                 bg=PANEL, fg=DIM, font=(FONT, 9)).pack(side="left")
        FlatButton(bar, "Reset mix", self.reset_mix, small=True).pack(side="right")
        self.rows_frame = tk.Frame(v, bg=PANEL)
        self.rows_frame.pack(fill="both", expand=True, padx=16, pady=(8, 4))
        from karaoke import KaraokeLine
        self.mix_lyric = KaraokeLine(v, bg=PANEL, base=TEXT, lit=LIT, family=FONT, max_size=15, shadow=False)
        self.mix_lyric.pack(fill="x", padx=16, pady=(0, 12))

    def _build_lyrics_view(self, parent):
        v = self.view_frames["lyrics"] = tk.Frame(parent, bg=PANEL)
        bar = tk.Frame(v, bg=PANEL)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        self.lyr_source = tk.Label(bar, text="", bg=PANEL, fg=DIM, font=(FONT, 9))
        self.lyr_source.pack(side="left")
        self.lyrics_btn = MenuButton(bar, "Lyrics options", self._fill_lyrics_menu, small=True)
        self.lyrics_btn.pack(side="right")
        self.lyr_window_btn = FlatButton(bar, "⤢  Lyrics window", self.open_lyrics_window, small=True)
        self.lyr_get_btn = FlatButton(bar, "Get lyrics", lambda: self.get_lyrics("auto"), primary=True, small=True)
        body = tk.Frame(v, bg=PANEL)
        body.pack(fill="both", expand=True)
        inner = tk.Frame(body, bg=PANEL)
        inner.place(relx=0.5, rely=0.5, anchor="center")
        self.lyr_prev = tk.Label(inner, text="", bg=PANEL, fg=DIM, font=(FONT, 12))
        from karaoke import KaraokeLine
        self.lyr_cur_big = KaraokeLine(inner, bg=PANEL, base=TEXT, lit=LIT, family=FONT, max_size=24, shadow=False)
        self.lyr_n1 = tk.Label(inner, text="", bg=PANEL, fg=MUTED, font=(FONT, 13))
        self.lyr_n2 = tk.Label(inner, text="", bg=PANEL, fg=DIM, font=(FONT, 12))
        self._lyr_rows = None
        body.bind("<Configure>", self._fit_lyrics_panel)
        self.lyrics_win = None

    def _build_tabs_view(self, parent):
        v = self.view_frames["tabs"] = tk.Frame(parent, bg=PANEL)
        bar = tk.Frame(v, bg=PANEL)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        self.tab_seg = Segmented(bar, [("bass", "Bass"), ("lead", "Guitar: solos"), ("all", "Guitar: all notes")],
                                 self._tab_choice, font_size=9)
        self.tab_seg.pack(side="left")
        self.tab_btns = []
        for text, cmd in (("⤢  Pop out", self._tab_popout), ("Export text tab...", lambda: self._tab_export("text")),
                          ("Export MIDI...", lambda: self._tab_export("midi"))):
            b = FlatButton(bar, text, cmd, small=True)
            b.pack(side="right", padx=(6, 0))
            self.tab_btns.append(b)
        self.tab_area = tk.Frame(v, bg=PANEL)
        self.tab_area.pack(fill="both", expand=True, padx=16, pady=(10, 4))
        tk.Label(v, text="Made by AI from the stem: great for learning, but check tricky parts by ear. "
                         "Click the tab to jump there.", bg=PANEL, fg=DIM, font=(FONT, 9)).pack(anchor="w", padx=16,
                                                                                                pady=(0, 10))
        self.tab_choice = "bass"
        self.tab_panel = None

    def show_view(self, name):
        self.current_view = name
        for k, f in self.view_frames.items():
            if k == name:
                f.pack(fill="both", expand=True)
            else:
                f.pack_forget()
        self.view_seg.select(name)
        if name == "tabs" and self.current:
            self._refresh_tabs_view()

    def _set_song_visible(self, on):
        if on:
            self.empty_frame.pack_forget()
            self.song_frame.pack(fill="both", expand=True)
        else:
            self.song_frame.pack_forget()
            self.empty_frame.pack(fill="both", expand=True)

    SEARCH_HINT = "Search songs"

    def _search_focus(self, focused):
        if focused and self.search.get() == self.SEARCH_HINT:
            self.search.delete(0, "end")
            self.search.config(fg=TEXT)
        elif not focused and not self.search.get():
            self.search.insert(0, self.SEARCH_HINT)
            self.search.config(fg=MUTED)

    # --- sharing on Wi-Fi
    def open_share(self):
        from dialogs import ShareDialog
        ShareDialog(self)

    def start_share(self):
        self.share.start()
        self._share_song()
        self.share_lbl.config(text="●  Sharing on Wi-Fi")
        self.share_lbl.pack(fill="x", padx=14, after=self.device_lbl)

    def stop_share(self):
        self.share.stop()
        self.share_lbl.pack_forget()

    def _share_song(self):
        """Send the song's chords, lyrics and tabs to the phone page (when they change)."""
        if not self.share.running:
            return
        self.song_rev += 1
        if not self.current:
            self.share.set_song(None)
            return
        semis, flats = self.mixer.semitones, self._flats()
        song = {"title": self.current["title"], "chords": [], "lyrics": None, "tabs": {}}
        if self.chord_data:
            song["chords"] = [[a, b, chordlib.chord_label(r, q, semis, flats)]
                              for a, b, r, q in self.chord_data["chords"]]
        if self.lyrics_data:
            song["lyrics"] = {"lines": self.lyrics_data["lines"], "offset": self.lyrics_data.get("offset", 0.0),
                              "words": {str(k): v for k, v in self.lyrics_data.get("words", {}).items()}}
        import tabs as tablib
        for stem, label in (("bass", "Bass"), ("guitar", "Guitar")):
            if stem not in self.current["stems"]:
                continue
            cached = tablib.load_notes(self.current["folder"], stem)
            if cached and cached.get("notes"):
                inst = "bass" if stem == "bass" else "guitar"
                line = tablib.lead_line(cached["notes"], "low" if inst == "bass" else "high")
                fing = tablib.fingering(line, inst, semis)
                song["tabs"][stem] = {"label": label, "strings": tablib.INSTRUMENTS[inst][0],
                                      "notes": [[round(s0, 3), round(e0, 3), st, fr] for s0, e0, _m, st, fr in fing]}
        self.share.set_song(song)

    def _share_state(self):
        if not self.share.running:
            return
        m = self.mixer
        st = {"song_id": self.current["folder"] if self.current else None, "song_rev": self.song_rev}
        if self.current:
            d = self.chord_data or {}
            st.update({
                "playing": m.playing, "pos": round(m.position_seconds, 3), "dur": round(m.duration_seconds, 3),
                "speed": m.speed, "semis": m.semitones, "loop": bool(m.loop_on),
                "key": chordlib.key_label(d["key"], m.semitones) if d.get("key") else "",
                "bpm": int(round(d["bpm"] * m.speed)) if d.get("bpm") else 0,
                "stems": [{"label": STEM_LABELS.get(n, n.title()), "color": STEM_COLORS.get(n, ACCENT),
                           "vol": m.volumes[i], "mute": m.mutes[i], "solo": m.solos[i]}
                          for i, n in enumerate(m.names)],
            })
        self.share.set_state(st)

    def _remote(self, cmd):
        """A phone or tablet pressed something on the Remote page."""
        if not self.current:
            return
        a, b, act = cmd.get("a"), cmd.get("b"), cmd.get("action")
        try:
            if act == "toggle":
                self.toggle_play()
            elif act == "skip":
                self.skip(float(a))
            elif act == "seek":
                self.mixer.seek_seconds(float(a))
            elif act == "loop":
                self.loop_btn.set(bool(a))
                self.toggle_loop(bool(a))
            elif act == "speed":
                self.change_speed(float(a))
            elif act == "key":
                self.change_key(int(a))
            elif act in ("mute", "solo", "volume"):
                i = int(a)
                row = self.stem_rows[i]
                if act == "mute":
                    row["mute"].set(bool(b))
                    self._set_mute(i, bool(b))
                elif act == "solo":
                    row["solo"].set(bool(b))
                    self._set_solo(i, bool(b))
                else:
                    v = min(1.5, max(0.0, float(b)))
                    row["strip"].set(v)
                    self.mixer.volumes[i] = v
        except (ValueError, IndexError, TypeError):
            pass

    # --- dialogs
    def open_add_dialog(self):
        from dialogs import AddSongDialog
        AddSongDialog(self)

    def open_settings(self):
        from dialogs import SettingsDialog
        SettingsDialog(self)

    @property
    def version(self):
        return APP_VERSION

    @property
    def has_dnd(self):
        return HAS_DND

    def model_short(self):
        v = self.model_var.get()
        return f"{v.split(':')[0]} ({'6' if '6 stems' in v else '4'} stems)"

    def save_settings(self):
        save_settings(self.settings)

    def save_choice(self):
        self._save_choice()

    def check_updates_now(self, parent=None):
        def work():
            try:
                import updater
                info = updater.check(APP_VERSION)
                self.events.put(("update_available", info) if info else ("status", "You have the latest version."))
            except Exception:
                self.events.put(("status", "Couldn't check for updates (offline?)."))
        self.job_lbl.config(text="Checking for updates...")
        threading.Thread(target=work, daemon=True).start()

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
        self.lyr_get_btn.pack_forget()
        self.lyr_window_btn.pack_forget()
        if data:
            self.lyr_window_btn.pack(side="right", padx=(0, 8))
            self.lyr_n1.config(text="")
            src = data.get("source", "")
            self.lyr_source.config(text=("Lyrics from " + src) if src else "")
        else:
            for w in (self.lyr_prev, self.lyr_n2):
                w.config(text="")
            self.lyr_cur_big.show([], 0)
            self.mix_lyric.show([], 0)
            self.lyr_source.config(text="")
            if self.current:
                self.lyr_get_btn.pack(side="right", padx=(0, 8))
                self.lyr_n1.config(text="No lyrics for this song yet. Click Get lyrics to find them online,\n"
                                        "or have the AI write them from the vocals.")
            else:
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

    # --- menus
    def _fill_screen_menu(self, m):
        if not self.current:
            m.add_command(label="Phones and tablets on Wi-Fi...", command=self.open_share)
            return
        if self._video_path():
            m.add_command(label="Video window", command=self.show_video)
        elif self.current.get("video_page"):
            m.add_command(label="Video window (download the video first)", command=self.show_video,
                          state="disabled" if self.video_busy else "normal")
        else:
            m.add_command(label="Video window (no video for this song)", state="disabled")
        m.add_command(label="Lyrics window" if self.lyrics_data else "Lyrics window (get lyrics first)",
                      command=self.open_lyrics_window, state="normal" if self.lyrics_data else "disabled")
        stems = self.current["stems"]
        m.add_separator()
        m.add_command(label="Bass tab window", command=lambda: self.open_tab("bass", "bass", "lead", popout=True),
                      state="normal" if "bass" in stems else "disabled")
        m.add_command(label="Guitar tab window", command=lambda: self.open_tab("guitar", "guitar", "lead", popout=True),
                      state="normal" if "guitar" in stems else "disabled")
        m.add_separator()
        m.add_command(label=("Phones and tablets (sharing on Wi-Fi)..." if self.share.running
                             else "Phones and tablets on Wi-Fi..."), command=self.open_share)
        m.add_separator()
        m.add_command(label="Tip: drag a window to the projector, then double-click it for fullscreen",
                      state="disabled")

    def _fill_export_menu(self, m):
        if not self.current:
            m.add_command(label="Pick a song first", state="disabled")
            return
        m.add_command(label="Export mix (what you hear)...", command=self.export_mix)
        m.add_command(label="Show the stem files", command=self.open_song_folder)
        m.add_separator()
        m.add_command(label="Tabs and MIDI: open the Tabs view", command=lambda: self.show_view("tabs"))

    # --- library
    def _lib_select(self, item):
        self.load_song(item)

    def _lib_context(self, event, item):
        from ui import make_menu
        m = make_menu(self.root)
        m.add_command(label="Open", command=lambda: (self.lib.select(item["folder"]), self.load_song(item)))
        m.add_command(label="Show in folder", command=lambda: self._open_path(item["folder"]))
        m.add_command(label="Rename...", command=lambda: self._rename_song(item))
        m.add_command(label="Detect chords again", command=lambda: self._redetect_chords(item))
        m.add_separator()
        m.add_command(label="Delete...", command=lambda: self._delete_song(item))
        m.tk_popup(event.x_root, event.y_root)

    def _open_path(self, target):
        if sys.platform == "win32":
            os.startfile(target)
        else:
            import subprocess
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", target])

    def _rename_song(self, item):
        from tkinter import simpledialog
        name = simpledialog.askstring(APP_NAME, "New name for this song:", initialvalue=item["title"],
                                      parent=self.root)
        if name and name.strip():
            update_meta(item["folder"], title=name.strip())
            if self.current and self.current["folder"] == item["folder"]:
                self.current["title"] = name.strip()
                self.title_lbl.config(text=name.strip())
            self.refresh_library()

    def _redetect_chords(self, item):
        try:
            (Path(item["folder"]) / "chords.json").unlink()
        except Exception:
            pass
        if self.current and self.current["folder"] == item["folder"]:
            self._load_chords(self.current)
        else:
            self._detect_chords(item)

    def _delete_song(self, item):
        if not messagebox.askyesno(APP_NAME, f"Delete \"{item['title']}\"?\n\nIts stems, lyrics, video and "
                                             "notes will be removed from your computer."):
            return
        if self.current and self.current["folder"] == item["folder"]:
            self.unload_song()
        import shutil
        try:
            shutil.rmtree(item["folder"])
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Couldn't delete it:\n\n{e}")
        self.refresh_library()

    def unload_song(self):
        self.mixer.stop()
        self.mixer.close()
        self.close_video()
        for w in list(self.tab_windows.values()):
            w.close()
        self.tab_windows = {}
        if self.lyrics_win is not None:
            self.lyrics_win.close()
            self.lyrics_win = None
        self.current = None
        self.lib.select(None)
        self._set_song_visible(False)
        self._share_song()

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
        self._share_state()
        self.root.after(80, self._poll)

    def _handle(self, ev):
        kind = ev[0]
        if kind == "engine":
            self.separator = ev[1]
            gpu = self.separator.device in ("cuda", "mps")
            short = self.separator.device_label.replace("NVIDIA GeForce ", "").replace("NVIDIA ", "")
            if not gpu:
                short = "CPU only (no supported GPU)"
            self.device_lbl.config(text=short, fg=("#7bd88f" if gpu else "#ffb347"))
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
            self._progress(ev[1])
        elif kind == "song_done":
            self.refresh_library(select_folder=ev[1])
        elif kind == "song_error":
            messagebox.showerror(APP_NAME, f"Couldn't split \"{ev[1]}\":\n\n{ev[2]}")
        elif kind == "all_done":
            self.worker = None
            self._set_busy(False)
            self._progress(0)
            self.job_lbl.config(text=ev[1])
            self._show_library()
        elif kind == "video_ready":
            self.video_busy = False
            self._progress(0)
            self.job_lbl.config(text="Video ready.")
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self.current["video"] = ev[2]
                self._update_video_btn()
                self.show_video()
            self.refresh_library()
        elif kind == "video_error":
            self.video_busy = False
            self._progress(0)
            self._update_video_btn()
            messagebox.showerror(APP_NAME, ev[1])
        elif kind == "render_progress":
            if ev[1] == self.render_gen:
                self.render_lbl.config(text=f"Applying speed/key... {int(ev[2] * 100)}%")
        elif kind == "render_done":
            if ev[1] == self.render_gen and self.current:
                self.mixer.apply(ev[4], ev[2], ev[3])
                self.render_lbl.config(text="")
                self._share_song()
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
                self._share_song()
        elif kind == "chords_error":
            self.chord_busy_for = None
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self.lane.set_chords([], "Couldn't detect chords for this song.")
        elif kind == "lyrics_done":
            self.lyrics_busy = False
            self.lyrics_btn.set_enabled(bool(self.current))
            self._progress(0)
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self.lyrics_data = ev[2]
                self._set_lyrics_panel(ev[2])
                if self.video_win is not None:
                    self.video_win.set_lyrics_visible(True)
            self.refresh_library()
            self._share_song()
            self.job_lbl.config(text="Lyrics ready (" + ev[2].get("source", "") + ").")
        elif kind == "lyrics_error":
            self.lyrics_busy = False
            self.lyrics_btn.set_enabled(bool(self.current))
            self._progress(0)
            self.job_lbl.config(text="Ready.")
            messagebox.showerror(APP_NAME, "Couldn't get lyrics:\n\n" + ev[1])
        elif kind == "tabs_done":
            self.tabs_busy = False
            self._progress(0)
            self.job_lbl.config(text="Ready.")
            if self.current and os.path.normcase(self.current["folder"]) == os.path.normcase(ev[1]):
                self._show_tab(ev[2], ev[3], ev[4], ev[5], popout=self._tab_popout_pending)
            self._tab_popout_pending = False
        elif kind == "tabs_error":
            self.tabs_busy = False
            self._tab_popout_pending = False
            self._refresh_tabs_view()
            self._progress(0)
            messagebox.showerror(APP_NAME, "Couldn't make the tab:\n\n" + ev[1])
        elif kind == "remote":
            self._remote(ev[1])
        elif kind == "update_available":
            self.update_info = ev[1]
            self.update_btn.config(text=f"⬆  Update to {ev[1]['version']}")
            self.update_btn.pack(fill="x", pady=(10, 0))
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
            self._progress(0)
        elif kind == "export_error":
            self.export_btn.set_enabled(True)
            self._progress(0)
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

    def add_links(self, text: str) -> bool:
        links = [t for t in text.split() if online.is_link(t)]
        if not links:
            messagebox.showinfo(APP_NAME, "That doesn't look like a link.\n\n"
                                "Paste a YouTube link (youtube.com/... or youtu.be/...) "
                                "or a Spotify song link (open.spotify.com/track/...).")
            return False
        self.queue_items([{"kind": "link", "value": u} for u in links])
        return True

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

    def _progress(self, frac):
        """Show the sidebar progress bar only while something is running."""
        if frac and frac > 0:
            if not self.job_bar.winfo_ismapped():
                self.job_bar.pack(fill="x", pady=(4, 0), before=self.cancel_btn if self.cancel_btn.winfo_ismapped() else None)
            self.job_bar["value"] = int(frac * 1000)
        else:
            self.job_bar["value"] = 0
            if not self.worker:
                self.job_bar.pack_forget()

    def _set_busy(self, on):
        if on:
            self.cancel_btn.pack(anchor="e", pady=(6, 0))
        else:
            self.cancel_btn.pack_forget()

    def _run_jobs(self):
        self.cancel_event.clear()
        self._set_busy(True)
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
        pass  # the save folder is shown in Settings

    # ---------- library ----------
    def refresh_library(self, select_folder: str | None = None):
        import soundfile as sf
        self.library = list_library(self.settings["output_dir"])
        for item in self.library:
            folder = Path(item["folder"])
            bits = []
            ch = chordlib.load(item["folder"])
            if ch and ch.get("key"):
                bits.append(chordlib.key_label(ch["key"]))
                if ch.get("bpm"):
                    bits.append(f"{int(round(ch['bpm']))} BPM")
            try:
                bits.append(fmt_time(sf.info(str(folder / f"{item['stems'][0]}.wav")).duration))
            except Exception:
                pass
            badges = []
            if item.get("video") and (folder / item["video"]).is_file():
                badges.append("▶")
            if (folder / lyricslib.LRC_NAME).is_file():
                badges.append("♪")
            item["details"] = "  ·  ".join(bits) + (("    " + " ".join(badges)) if badges else "")
        self._show_library()
        if select_folder:
            for item in self.library:
                if os.path.normcase(item["folder"]) == os.path.normcase(select_folder):
                    if not (self.mixer.playing and self.current):
                        self.lib.select(item["folder"])
                        self.load_song(item)
                    break

    def _show_library(self):
        q = self.search_var.get().strip().lower() if hasattr(self, "search_var") else ""
        if q == self.SEARCH_HINT.lower():
            q = ""
        items = [i for i in self.library if q in i["title"].lower()] if q else self.library
        if not self.library:
            empty = "No songs yet. Click Add song to split your first one."
        else:
            empty = "No songs match your search."
        self.lib.set_items(items, empty)
        self.lib.select(self.current["folder"] if self.current else None)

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
        self._set_song_visible(True)
        self.lib.select(item["folder"])
        self.title_lbl.config(text=item["title"])
        self.total_lbl.config(text=fmt_time(self.mixer.duration_seconds))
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
        self.tab_choice = "bass" if "bass" in item["stems"] else "lead"
        self.tab_seg.select(self.tab_choice)
        self.tab_seg.set_enabled("bass", "bass" in item["stems"])
        for k in ("lead", "all"):
            self.tab_seg.set_enabled(k, "guitar" in item["stems"])
        self._refresh_tabs_view()
        self._build_rows()
        self._share_song()
        if self.mixer.error:
            messagebox.showwarning(APP_NAME, "No audio output device found, so playback won't work.\n"
                                   "You can still export mixes.\n\n" + self.mixer.error)

    def _build_rows(self):
        for w in self.rows_frame.winfo_children():
            w.destroy()
        self.stem_rows = []
        self.levels = [0.0] * len(self.mixer.names)
        for i, stem in enumerate(self.mixer.names):
            color = STEM_COLORS.get(stem, ACCENT)

            def on_vol(v, i=i):
                self.mixer.volumes[i] = float(v)
            strip = ChannelStrip(self.rows_frame, STEM_LABELS.get(stem, stem.title()), color, on_vol,
                                 lambda v, i=i: self._set_mute(i, v), lambda v, i=i: self._set_solo(i, v))
            strip.pack(side="left", fill="both", expand=True, padx=4)
            self.stem_rows.append({"mute": strip.mute, "solo": strip.solo, "var": strip, "pct": strip.pct,
                                   "strip": strip})

    def _set_mute(self, i, v):
        self.mixer.mutes[i] = v
        self._update_dim()

    def _set_solo(self, i, v):
        self.mixer.solos[i] = v
        self._update_dim()

    def _update_dim(self):
        g = self.mixer.gains()
        for i, r in enumerate(self.stem_rows):
            r["strip"].set_dim(g[i] == 0 and (self.mixer.mutes[i] or any(self.mixer.solos)))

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
        self._update_dim()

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
        parts = []
        d = self.chord_data
        if d and d.get("key"):
            k = d["key"]
            key = f"Key {chordlib.key_label(k)}"
            if self.key_target:
                key += f" → {chordlib.key_label(k, self.key_target)}"
            parts.append(key)
            if d.get("bpm"):
                parts.append(f"{int(round(d['bpm'] * self.speed_target))} BPM")
        if self.current:
            parts.append(f"{len(self.current['stems'])} stems")
            parts.append(fmt_time(self.mixer.duration_seconds))
        self.songkey_lbl.config(text="   ·   ".join(parts))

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

    def _fill_lyrics_menu(self, m):
        if not self.current or self.lyrics_busy:
            m.add_command(label="Working on the lyrics..." if self.lyrics_busy else "Pick a song first",
                          state="disabled")
            return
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
            self._share_song()
            self.job_lbl.config(text=f"Lyrics timing: {off:+.2f} s")

    def edit_lyrics(self):
        f = Path(self.current["folder"]) / lyricslib.LRC_NAME
        if sys.platform == "win32":
            os.startfile(str(f))
        else:
            import subprocess
            subprocess.Popen(["open", "-t", str(f)] if sys.platform == "darwin" else ["xdg-open", str(f)])
        self.job_lbl.config(text="Edit and save the lyrics file, then choose Lyrics options > Reload after editing.")

    def reload_lyrics(self):
        if self.current:
            self.lyrics_data = lyricslib.load(self.current["folder"])
            self._set_lyrics_panel(self.lyrics_data)
            self._share_song()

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
    TAB_CHOICES = {"bass": ("bass", "bass", "lead"), "lead": ("guitar", "guitar", "lead"),
                   "all": ("guitar", "guitar", "all")}

    def _tab_choice(self, key):
        self.tab_choice = key
        self.tab_seg.select(key)
        self._refresh_tabs_view()

    def _refresh_tabs_view(self):
        """Show the tab for the chosen part, or a button to find its notes."""
        import tabs as tablib
        for w in self.tab_area.winfo_children():
            w.destroy()
        self.tab_panel = None
        if not self.current:
            return
        stem, instrument, mode = self.TAB_CHOICES[self.tab_choice]
        has_stem = stem in self.current["stems"]
        cached = tablib.load_notes(self.current["folder"], stem) if has_stem else None
        for b in self.tab_btns:
            b.set_enabled(bool(cached))
        if cached and cached.get("notes"):
            from tabview import TabPanel
            self.tab_panel = TabPanel(self.tab_area, self, stem, instrument, mode, cached["notes"],
                                      self.current["title"], FONT, bg=PANEL, toolbar=False)
            self.tab_panel.pack(fill="both", expand=True)
            return
        box = tk.Frame(self.tab_area, bg=PANEL)
        box.place(relx=0.5, rely=0.45, anchor="center")
        if not has_stem:
            msg = f"This song has no {stem} stem (it was split with 4 stems)."
            tk.Label(box, text=msg, bg=PANEL, fg=MUTED, font=(FONT, 11)).pack()
            return
        if cached is not None and not cached.get("notes"):
            tk.Label(box, text=f"No {stem} notes were found in this song.", bg=PANEL, fg=MUTED,
                     font=(FONT, 11)).pack()
            return
        if self.tabs_busy:
            tk.Label(box, text=f"Finding the {stem} notes...", bg=PANEL, fg=TEXT, font=(FONT, 12, "bold")).pack()
            tk.Label(box, text="About a minute the first time.", bg=PANEL, fg=MUTED, font=(FONT, 10)).pack()
            return
        tk.Label(box, text=f"Turn the {stem} part into tab", bg=PANEL, fg=TEXT, font=(FONT, 13, "bold")).pack()
        tk.Label(box, text="The AI finds the notes in the stem and picks comfortable frets.\n"
                           "It takes about a minute the first time.", bg=PANEL, fg=MUTED, font=(FONT, 10),
                 justify="center").pack(pady=(4, 12))
        FlatButton(box, f"Find the {stem} notes", lambda: self.open_tab(stem, instrument, mode),
                   primary=True).pack()

    def open_tab(self, stem, instrument, mode, popout=False):
        if not self.current or stem not in self.current["stems"]:
            return
        key = (stem, mode)
        if popout and key in self.tab_windows and self.tab_windows[key].running:
            self.tab_windows[key].lift()
            return
        import tabs as tablib
        cached = tablib.load_notes(self.current["folder"], stem)
        if cached:
            self._show_tab(stem, instrument, mode, cached["notes"], popout=popout)
            return
        if self.tabs_busy:
            return
        self.tabs_busy = True
        self._tab_popout_pending = popout
        folder = self.current["folder"]
        self.job_lbl.config(text=f"Finding the {stem} notes (about a minute the first time)...")
        self._refresh_tabs_view()

        def work():
            try:
                notes = tablib.detect_notes(folder, stem, instrument,
                                            progress=lambda p: self.events.put(("progress", p)))
                self.events.put(("tabs_done", folder, stem, instrument, mode, notes))
            except Exception as e:
                log_error(traceback.format_exc())
                self.events.put(("tabs_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    _tab_popout_pending = False

    def _show_tab(self, stem, instrument, mode, notes, popout=False):
        self.tabs_busy = False
        self._refresh_tabs_view()
        self._share_song()
        if not notes:
            if popout:
                messagebox.showinfo(APP_NAME, f"No {stem} notes were found in this song.")
            return
        if popout:
            from tabview import TabWindow
            w = TabWindow(self.root, self, stem, instrument, mode, notes, self.current["title"], FONT)
            self.tab_windows[(stem, mode)] = w

    def _tab_popout(self):
        stem, instrument, mode = self.TAB_CHOICES[self.tab_choice]
        self.open_tab(stem, instrument, mode, popout=True)

    def _tab_export(self, kind):
        if self.tab_panel is not None:
            (self.tab_panel.export_midi if kind == "midi" else self.tab_panel.export_text)()

    # ---------- video ----------
    def _video_path(self):
        if self.current and self.current.get("video"):
            p = Path(self.current["folder"]) / self.current["video"]
            if p.is_file():
                return p
        return None

    def _update_video_btn(self):
        pass  # the video is opened from the "Show on screen" menu

    def show_video(self):
        if not self.current or self.video_busy:
            return
        if not (self._video_path() or self.current.get("video_page")):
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
        self.time_lbl.config(text=fmt_time(shown))
        self.play_btn.config(text="❚❚" if m.playing else "▶")
        self.lane.draw(shown, m.semitones, self._flats())
        self._update_meters()
        if self.lyrics_data and self.current_view == "mixer":
            k = lyricslib.karaoke_at(self.lyrics_data, shown)
            self.mix_lyric.show(k[0], k[1]) if k else self.mix_lyric.show([], 0)
        if self.lyrics_data and self.current_view == "lyrics":
            prev, _cur, n1, n2 = lyricslib.lines_around(self.lyrics_data, shown)
            for w, txt in zip((self.lyr_prev, self.lyr_n1, self.lyr_n2), (prev, n1, n2)):
                if w.cget("text") != txt:
                    w.config(text=txt)
            k = lyricslib.karaoke_at(self.lyrics_data, shown)
            if k is not None:
                self.lyr_cur_big.show(k[0], k[1])

    def _update_meters(self):
        """Level meters on the channel strips, from the audio being played."""
        import numpy as np
        m = self.mixer
        if not self.stem_rows or m.data is None:
            return
        if m.playing:
            a = min(m.pos, m.length - 1)
            block = m.data[:, a:a + 2048]
            if block.shape[1] > 0:
                rms = np.sqrt(np.mean(block ** 2, axis=(1, 2))) * m.gains() * m.master
                db = 20 * np.log10(np.maximum(rms, 1e-6))
                new = np.clip((db + 48) / 48, 0, 1)
            else:
                new = np.zeros(len(self.stem_rows))
        else:
            new = np.zeros(len(self.stem_rows))
        for i, r in enumerate(self.stem_rows):
            lv = max(float(new[i]), self.levels[i] * 0.75)
            self.levels[i] = lv
            r["strip"].set_level(lv)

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
        self.share.stop()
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
