"""
Reusable widgets and dialogs for the Stem Splitter window.
"""
from __future__ import annotations

import tkinter as tk

import chords as chordlib
from theme import (ACCENT, ACCENT_HOVER, BG, DANGER, DIM, FONT, LINE, MUTED, ON_ACCENT, PANEL,
                   PANEL2, SIDEBAR, TEXT)


# ---------------------------------------------------------------- buttons
class FlatButton(tk.Label):
    """Flat button. primary=True for the one main action on a screen."""

    def __init__(self, master, text, command, primary=False, small=False, bg=None, **kw):
        self.normal_bg = ACCENT if primary else (bg or PANEL2)
        self.hover_bg = ACCENT_HOVER if primary else LINE
        self.fg_on = ON_ACCENT if primary else TEXT
        size = 9 if small else 10
        super().__init__(master, text=text, bg=self.normal_bg, fg=self.fg_on,
                         font=(FONT, size, "bold" if primary else "normal"),
                         cursor="hand2", padx=10 if small else 14, pady=3 if small else 6, **kw)
        self.command = command
        self.enabled = True
        self.bind("<Button-1>", lambda e: self.enabled and self.command and self.command())
        self.bind("<Enter>", lambda e: self.enabled and self.config(bg=self.hover_bg))
        self.bind("<Leave>", lambda e: self.config(bg=self.normal_bg))

    def set_enabled(self, on: bool):
        self.enabled = on
        self.config(fg=self.fg_on if on else DIM, cursor="hand2" if on else "arrow")


class MenuButton(FlatButton):
    """Button that opens a dropdown menu built fresh each time (so items reflect the current song)."""

    def __init__(self, master, text, build_menu, **kw):
        super().__init__(master, text + "  ▾", self._open, **kw)
        self.build_menu = build_menu

    def _open(self):
        m = make_menu(self)
        self.build_menu(m)
        m.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height())


def make_menu(parent) -> tk.Menu:
    return tk.Menu(parent, tearoff=0, bg=PANEL2, fg=TEXT, activebackground=ACCENT,
                   activeforeground=ON_ACCENT, disabledforeground=DIM, font=(FONT, 10), bd=0)


class ToggleButton(tk.Label):
    """Small flat on/off button (Mute, Solo, Loop...)."""

    def __init__(self, master, text, on_color, command=None, width=6, bg=None):
        self.off_bg = bg or PANEL2
        super().__init__(master, text=text, width=width, bg=self.off_bg, fg=MUTED,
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
            self.config(bg=self.off_bg, fg=MUTED)


class Segmented(tk.Frame):
    """A row of options where one is selected (view switcher, choices in Settings)."""

    def __init__(self, master, options: list[tuple[str, str]], command=None, value=None, bg=PANEL2,
                 font_size=10):
        super().__init__(master, bg=bg, padx=3, pady=3)
        self.command = command
        self.items = {}
        self.font_size = font_size
        self.value = value or options[0][0]
        for key, label in options:
            lbl = tk.Label(self, text=label, bg=bg, fg=MUTED, font=(FONT, font_size), padx=14, pady=4,
                           cursor="hand2")
            lbl.pack(side="left")
            lbl.bind("<Button-1>", lambda e, k=key: self.select(k, notify=True))
            self.items[key] = lbl
        self._bg = bg
        self.select(self.value)

    def select(self, key, notify=False):
        if key not in self.items:
            return
        self.value = key
        for k, lbl in self.items.items():
            if k == key:
                lbl.config(bg=LINE, fg=TEXT, font=(FONT, self.font_size, "bold"))
            else:
                lbl.config(bg=self._bg, fg=MUTED, font=(FONT, self.font_size))
        if notify and self.command:
            self.command(key)

    def set_enabled(self, key, on: bool):
        lbl = self.items.get(key)
        if lbl is not None:
            lbl.config(fg=(TEXT if key == self.value else MUTED) if on else DIM)


# ---------------------------------------------------------------- sliders / lanes
class Slider(tk.Canvas):
    """Flat, colored horizontal slider that looks the same on every system."""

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
        self.create_line(8, cy, w - 8, cy, fill=PANEL2, width=4, capstyle="round")
        if self.region:
            self.create_line(self._x(self.region[0]), cy, self._x(self.region[1]), cy,
                             fill="#3b4566", width=8)
        x = self._x(self.value)
        self.create_line(8, cy, x, cy, fill=self.color, width=4, capstyle="round")
        self.create_oval(x - 6, cy - 6, x + 6, cy + 6, fill=TEXT, outline="")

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

    def __init__(self, master, bg=PANEL2):
        super().__init__(master, height=40, bg=bg, highlightthickness=0)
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
            if q == "N" and not active:
                continue
            self.create_rectangle(x0, 5, x1, h - 5, fill=ACCENT if active else LINE, outline="")
            label = chordlib.chord_label(root, q, transpose, flats)
            if active or x1 - x0 > 30:
                self.create_text(max(x0, 0) + 8, h // 2, text=label, anchor="w",
                                 fill=ON_ACCENT if active else TEXT,
                                 font=(FONT, 14 if active else 11, "bold"))
        self.create_line(head, 0, head, h, fill=TEXT, width=2)


# ---------------------------------------------------------------- library
class LibraryList(tk.Frame):
    """Scrollable song list: title, details line, little badges; click to open,
    right-click for options."""

    def __init__(self, master, on_select, on_context=None, bg=SIDEBAR):
        super().__init__(master, bg=bg)
        self.bg = bg
        self.on_select, self.on_context = on_select, on_context
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.canvas.pack(fill="both", expand=True)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.bind("<Enter>", lambda e: self._wheel(True))
        self.canvas.bind("<Leave>", lambda e: self._wheel(False))
        self.rows = []          # (item, frame, labels)
        self.selected = None    # folder
        self.empty = tk.Label(self.inner, text="", bg=bg, fg=MUTED, font=(FONT, 9), justify="left",
                              wraplength=200)

    def _wheel(self, on):
        if on:
            self.canvas.bind_all("<MouseWheel>", self._on_wheel)
            self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-2, "units"))
            self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(2, "units"))
        else:
            self.canvas.unbind_all("<MouseWheel>")
            self.canvas.unbind_all("<Button-4>")
            self.canvas.unbind_all("<Button-5>")

    def _on_wheel(self, e):
        step = -1 if e.delta > 0 else 1
        if abs(e.delta) >= 120:
            step *= max(1, abs(e.delta) // 120)
        self.canvas.yview_scroll(step * 2, "units")

    def set_items(self, items: list[dict], empty_text: str = ""):
        for _item, frame, _l in self.rows:
            frame.destroy()
        self.rows = []
        self.empty.pack_forget()
        if not items:
            self.empty.config(text=empty_text)
            self.empty.pack(anchor="w", padx=12, pady=10)
        for item in items:
            f = tk.Frame(self.inner, bg=self.bg, cursor="hand2")
            f.pack(fill="x", padx=6, pady=1)
            title = tk.Label(f, text=item["title"], bg=self.bg, fg=TEXT, font=(FONT, 10, "bold"),
                             anchor="w", justify="left")
            title.pack(fill="x", padx=8, pady=(6, 0))
            sub = tk.Label(f, text=item.get("details", ""), bg=self.bg, fg=MUTED, font=(FONT, 9), anchor="w")
            sub.pack(fill="x", padx=8, pady=(0, 6))
            labels = (title, sub)
            for w in (f, title, sub):
                w.bind("<Button-1>", lambda e, it=item: self._click(it))
                w.bind("<Button-3>", lambda e, it=item: self._context(e, it))
                w.bind("<Button-2>", lambda e, it=item: self._context(e, it))   # Mac right-click
                w.bind("<Enter>", lambda e, fr=f: self._hover(fr, True))
                w.bind("<Leave>", lambda e, fr=f: self._hover(fr, False))
            self.rows.append((item, f, labels))
        self._paint()

    def _hover(self, frame, on):
        for item, f, labels in self.rows:
            if f is frame and item["folder"] != self.selected:
                c = PANEL if on else self.bg
                f.config(bg=c)
                for l in labels:
                    l.config(bg=c)

    def _paint(self):
        for item, f, (title, sub) in self.rows:
            sel = item["folder"] == self.selected
            c = ACCENT if sel else self.bg
            f.config(bg=c)
            title.config(bg=c, fg=ON_ACCENT if sel else TEXT)
            sub.config(bg=c, fg=ON_ACCENT if sel else MUTED)

    def select(self, folder):
        self.selected = folder
        self._paint()

    def _click(self, item):
        self.select(item["folder"])
        self.on_select(item)

    def _context(self, e, item):
        if self.on_context:
            self.on_context(e, item)


# ---------------------------------------------------------------- mixer strip
class ChannelStrip(tk.Frame):
    """One instrument, like a strip on a mixing desk: tall fader with a level
    meter beside it, the name, and Mute / Solo buttons. Double-click the fader
    to reset it to 100%."""
    MAX = 1.5

    def __init__(self, master, name, color, on_volume, on_mute, on_solo, bg=PANEL):
        super().__init__(master, bg=bg)
        self.color, self.bg = color, bg
        self.on_volume = on_volume
        self.value, self.level, self.dim = 1.0, 0.0, False
        self.canvas = tk.Canvas(self, width=74, height=150, bg=bg, highlightthickness=0, cursor="hand2")
        self.canvas.pack(fill="both", expand=True, pady=(4, 2))
        self.pct = tk.Label(self, text="100%", bg=bg, fg=MUTED, font=(FONT, 9))
        self.pct.pack()
        tk.Label(self, text=name, bg=bg, fg=TEXT, font=(FONT, 10, "bold")).pack(pady=(2, 4))
        btns = tk.Frame(self, bg=bg)
        btns.pack(pady=(0, 6))
        self.mute = ToggleButton(btns, "M", DANGER, on_mute, width=3)
        self.mute.pack(side="left", padx=2)
        self.solo = ToggleButton(btns, "S", "#ffd34d", on_solo, width=3)
        self.solo.pack(side="left", padx=2)
        self.canvas.bind("<Configure>", lambda e: self.redraw())
        self.canvas.bind("<Button-1>", self._drag)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<Double-Button-1>", lambda e: self.set(1.0, call=True))

    # fader geometry: track runs from top+12 to bottom-12
    def _y(self, v):
        h = self.canvas.winfo_height()
        return (h - 12) - (h - 24) * (v / self.MAX)

    def _drag(self, e):
        h = self.canvas.winfo_height()
        v = (h - 12 - e.y) / max(1, h - 24) * self.MAX
        self.set(round(min(self.MAX, max(0.0, v)), 2), call=True)

    def redraw(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if h < 40:
            return
        fx = w // 2 - 6                       # fader track x
        mx = w // 2 + 12                      # meter x
        top, bot = 12, h - 12
        color = DIM if self.dim else self.color
        c.create_rectangle(fx - 3, top, fx + 3, bot, fill=PANEL2, outline="")
        y = self._y(self.value)
        c.create_rectangle(fx - 3, y, fx + 3, bot, fill=color, outline="")
        unity = self._y(1.0)
        c.create_line(fx - 10, unity, fx - 6, unity, fill=MUTED)
        c.create_rectangle(fx - 13, y - 5, fx + 13, y + 5, fill=TEXT, outline="")
        # level meter
        c.create_rectangle(mx, top, mx + 6, bot, fill=PANEL2, outline="")
        if self.level > 0.01 and not self.dim:
            ly = bot - (bot - top) * min(1.0, self.level)
            c.create_rectangle(mx, ly, mx + 6, bot, fill=self.color, outline="")

    def set(self, v, call=False):
        self.value = v
        self.pct.config(text=f"{int(round(v * 100))}%")
        self.redraw()
        if call and self.on_volume:
            self.on_volume(v)

    def get(self):
        return self.value

    def set_level(self, level: float):
        if abs(level - self.level) > 0.01:
            self.level = level
            self.redraw()

    def set_dim(self, dim: bool):
        if dim != self.dim:
            self.dim = dim
            self.redraw()
