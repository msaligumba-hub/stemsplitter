"""
Scrolling tab window that follows the mixer (like the video window, it can
be dragged to another screen). Click anywhere on the tab to jump there.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox

import tabs

BG = "#14161b"
LANE = "#1d2028"
LINE = "#3a4154"
TEXT = "#e8eaf0"
MUTED = "#8b91a3"
ACCENT = "#6d8dff"


class TabPanel(tk.Frame):
    """The scrolling tab itself, used inside the main window and in the pop-out window."""
    PX_PER_SEC = 120

    def __init__(self, master, app, stem: str, instrument: str, mode: str, notes: list, title: str,
                 font: str = "Segoe UI", bg: str = BG, toolbar: bool = True):
        super().__init__(master, bg=bg)
        self.app = app
        self.mixer = app.mixer
        self.stem, self.instrument, self.mode = stem, instrument, mode
        self.raw = notes
        self.notes = tabs.lead_line(notes, "low" if instrument == "bass" else "high") if mode == "lead" \
            else tabs.remove_overtones(notes)
        self.title = title
        self.font = font
        self._fingered = {}
        self.names = tabs.INSTRUMENTS[instrument][0]
        self.running = True

        self.label = "Bass tab" if instrument == "bass" else ("Guitar tab (lead line)" if mode == "lead" else "Guitar tab (all notes)")
        self.info = tk.Label(self, text="", bg=bg, fg=MUTED, font=(font, 9))
        if toolbar:
            bar = tk.Frame(self, bg=bg)
            bar.pack(fill="x", padx=12, pady=(10, 4))
            tk.Label(bar, text=self.label, bg=bg, fg=TEXT, font=(font, 12, "bold")).pack(side="left")
            self.info.pack(in_=bar, side="left", padx=10)
            for text, cmd in (("Export text tab...", self.export_text), ("Export MIDI...", self.export_midi)):
                b = tk.Label(bar, text=text, bg="#252935", fg=TEXT, font=(font, 10), padx=12, pady=5, cursor="hand2")
                b.pack(side="right", padx=4)
                b.bind("<Button-1>", lambda e, c=cmd: c())
        self.canvas = tk.Canvas(self, bg=LANE, highlightthickness=0, height=40 + 34 * len(self.names))
        self.canvas.pack(fill="both", expand=True, padx=12 if toolbar else 0, pady=(6, 12) if toolbar else 0)
        self.canvas.bind("<Button-1>", self._click)
        self.bind("<Destroy>", lambda e: setattr(self, "running", False) if e.widget is self else None)
        self.top = self.winfo_toplevel()
        self._tick()

    # ---------- data ----------
    def fingered(self):
        semis = self.mixer.semitones
        if semis not in self._fingered:
            self._fingered[semis] = tabs.fingering(self.notes, self.instrument, semis)
        return self._fingered[semis]

    def _bpm(self):
        d = getattr(self.app, "chord_data", None) or {}
        return float(d.get("bpm") or 100.0) * 1.0

    # ---------- drawing ----------
    def _tick(self):
        if not self.running:
            return
        try:
            if self.winfo_ismapped():
                self.draw(self.mixer.position_seconds)
        except tk.TclError:
            return
        self.after(40, self._tick)

    def _head(self):
        return int(self.canvas.winfo_width() * 0.25)

    def draw(self, now: float):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        n = len(self.names)
        top, gap = 34, max(24, min(40, (h - 50) // n))
        px, head = self.PX_PER_SEC, self._head()
        t_lo, t_hi = now - head / px, now + (w - head) / px
        # chord names above the strings
        d = getattr(self.app, "chord_data", None)
        if d:
            import chords as chordlib

            flats = chordlib.uses_flats(d.get("key"), self.mixer.semitones) if d.get("key") else False
            for a, b, root, q in d["chords"]:
                if b < t_lo or a > t_hi or q == "N":
                    continue
                x = head + (max(a, t_lo) - now) * px
                c.create_text(x + 4, 14, text=chordlib.chord_label(root, q, self.mixer.semitones, flats),
                              anchor="w", fill=MUTED, font=(self.font, 10, "bold"))
        # strings
        for i, name in enumerate(self.names):
            y = top + i * gap
            c.create_line(30, y, w, y, fill=LINE)
            c.create_text(14, y, text=name, fill=MUTED, font=(self.font, 10, "bold"))
        # notes
        for s, e, m, string, fret in self.fingered():
            if e < t_lo or s > t_hi:
                continue
            row = n - 1 - string
            y = top + row * gap
            x0, x1 = head + (s - now) * px, head + (e - now) * px
            active = s <= now < e
            c.create_line(x0, y, max(x0 + 4, x1), y, fill=ACCENT if active else "#4d5a85", width=4)
            r = 11
            c.create_oval(x0 - r, y - r, x0 + r, y + r, fill=ACCENT if active else "#2b3245",
                          outline=ACCENT, width=1)
            c.create_text(x0, y, text=str(fret), fill="#0d1020" if active else TEXT,
                          font=(self.font, 10, "bold"))
        c.create_line(head, 0, head, h, fill=TEXT, width=2)
        semis = self.mixer.semitones
        self.info.config(text=(f"{len(self.notes)} notes" + (f"  ·  key {semis:+d}" if semis else "")))

    def _click(self, e):
        t = self.mixer.position_seconds + (e.x - self._head()) / self.PX_PER_SEC
        self.mixer.seek_seconds(max(0.0, t))

    # ---------- export ----------
    def _suffix(self):
        s = self.mixer.semitones
        return f" (key {s:+d})" if s else ""

    def export_midi(self):
        path = filedialog.asksaveasfilename(
            parent=self.top, title="Export MIDI", defaultextension=".mid",
            initialfile=f"{self.title} - {self.stem}{self._suffix()}.mid", filetypes=[("MIDI", "*.mid")])
        if path:
            try:
                tabs.export_midi(self.notes, path, self.instrument, self.mixer.semitones, self._bpm())
                messagebox.showinfo("Stem Splitter", "MIDI saved. Open it in Guitar Pro, MuseScore or "
                                    "Songsterr to see it as notation and tab.", parent=self.top)
            except Exception as ex:
                messagebox.showerror("Stem Splitter", f"Couldn't save the MIDI file:\n\n{ex}", parent=self.top)

    def export_text(self):
        path = filedialog.asksaveasfilename(
            parent=self.top, title="Export tab", defaultextension=".txt",
            initialfile=f"{self.title} - {self.stem} tab{self._suffix()}.txt", filetypes=[("Text", "*.txt")])
        if path:
            try:
                tabs.export_text_tab(self.fingered(), path, self.instrument, self._bpm(), self.title)
            except Exception as ex:
                messagebox.showerror("Stem Splitter", f"Couldn't save the tab:\n\n{ex}", parent=self.top)

    def close(self):
        self.running = False
        try:
            self.destroy()
        except Exception:
            pass


class TabWindow:
    """Pop-out window with the tab, for a second screen."""

    def __init__(self, root, app, stem, instrument, mode, notes, title, font="Segoe UI"):
        self.top = tk.Toplevel(root)
        self.top.configure(bg=BG)
        n = len(tabs.INSTRUMENTS[instrument][0])
        h = 130 + 34 * n
        self.top.geometry(f"1000x{h}")
        self.top.minsize(500, h)
        self.panel = TabPanel(self.top, app, stem, instrument, mode, notes, title, font)
        self.panel.pack(fill="both", expand=True)
        self.top.title(f"{self.panel.label} - {title}")
        tk.Label(self.top, text="Made by AI from the stem: check tricky parts by ear. Click the tab to jump there.",
                 bg=BG, fg=MUTED, font=(font, 9)).pack(anchor="w", padx=12, pady=(0, 8))
        for key, fn in (("<space>", app.toggle_play), ("<Left>", lambda: app.skip(-5)), ("<Right>", lambda: app.skip(5))):
            self.top.bind(key, lambda e, fn=fn: fn())
        self.top.protocol("WM_DELETE_WINDOW", self.close)

    @property
    def running(self):
        return self.panel.running

    def lift(self):
        self.top.deiconify()
        self.top.lift()

    def close(self):
        self.panel.running = False
        try:
            self.top.destroy()
        except Exception:
            pass
