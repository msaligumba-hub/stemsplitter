"""
"Add song" and "Settings" windows.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from theme import ACCENT, BG, DIM, FONT, LINE, MUTED, PANEL, PANEL2, SUCCESS, TEXT, WARNING
from ui import FlatButton, Segmented, ToggleButton


def _dialog(app, title, w, h):
    top = tk.Toplevel(app.root)
    top.title(title)
    top.configure(bg=BG)
    top.transient(app.root)
    top.resizable(False, False)
    app.root.update_idletasks()
    x = app.root.winfo_rootx() + (app.root.winfo_width() - w) // 2
    y = app.root.winfo_rooty() + (app.root.winfo_height() - h) // 3
    top.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
    top.bind("<Escape>", lambda e: top.destroy())
    return top


class AddSongDialog:
    """Add songs from files (browse or drag-and-drop) or from a YouTube / Spotify link."""

    def __init__(self, app):
        self.app = app
        f = app.scale
        self.top = _dialog(app, "Add song", int(560 * f), int(430 * f))
        pad = dict(padx=24)

        tk.Label(self.top, text="Add songs", bg=BG, fg=TEXT, font=(FONT, 15, "bold")).pack(anchor="w", pady=(20, 2), **pad)
        tk.Label(self.top, text="They're split one after another; progress shows in the library.",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor="w", **pad)

        # drop zone
        zone = tk.Frame(self.top, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        zone.pack(fill="x", pady=(16, 0), ipady=18, **pad)
        tk.Label(zone, text="♫", bg=PANEL, fg=ACCENT, font=(FONT, 22)).pack(pady=(6, 0))
        tk.Label(zone, text="Drop audio files here" if app.has_dnd else "Choose audio files from your computer",
                 bg=PANEL, fg=TEXT, font=(FONT, 11, "bold")).pack()
        tk.Label(zone, text="MP3, WAV, FLAC, M4A and more", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(pady=(0, 8))
        FlatButton(zone, "Browse files...", self.browse, primary=True).pack()
        if app.has_dnd:
            from tkinterdnd2 import DND_FILES

            for w in [zone] + list(zone.winfo_children()):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self.drop)
                except Exception:
                    pass

        # link
        tk.Label(self.top, text="Or paste a YouTube or Spotify link (song or playlist)",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor="w", pady=(18, 4), **pad)
        row = tk.Frame(self.top, bg=BG)
        row.pack(fill="x", **pad)
        self.link = tk.Entry(row, bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat", font=(FONT, 10),
                             highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT)
        self.link.pack(side="left", fill="x", expand=True, ipady=6)
        self.link.bind("<Return>", lambda e: self.add_link())
        FlatButton(row, "Add link", self.add_link).pack(side="left", padx=(8, 0))

        opt = tk.Frame(self.top, bg=BG)
        opt.pack(fill="x", pady=(10, 0), **pad)
        self.video = ToggleButton(opt, "✓  Also download the video", ACCENT, self._video, width=24, bg=PANEL2)
        self.video.pack(side="left")
        self.video.set(bool(app.settings.get("video", True)))
        self._video(self.video.value, save=False)

        foot = tk.Frame(self.top, bg=BG)
        foot.pack(fill="x", side="bottom", pady=(0, 18), **pad)
        tk.Label(foot, text=f"Splitting with: {app.model_short()}  ·  change in Settings",
                 bg=BG, fg=DIM, font=(FONT, 9)).pack(side="left")
        FlatButton(foot, "Close", self.top.destroy).pack(side="right")
        self.link.focus_set()

    def _video(self, on, save=True):
        self.video.config(text=("✓  Also download the video" if on else "    Also download the video"))
        if save:
            self.app.settings["video"] = on
            self.app.save_settings()

    def browse(self):
        self.top.destroy()
        self.app.add_songs()

    def drop(self, event):
        self.top.destroy()
        self.app.on_drop(event)

    def add_link(self):
        text = self.link.get().strip()
        if not text:
            self.link.focus_set()
            return
        if self.app.add_links(text):
            self.top.destroy()


class SettingsDialog:
    def __init__(self, app):
        self.app = app
        f = app.scale
        self.top = _dialog(app, "Settings", int(560 * f), int(520 * f))
        pad = dict(padx=24)
        tk.Label(self.top, text="Settings", bg=BG, fg=TEXT, font=(FONT, 15, "bold")).pack(anchor="w", pady=(20, 10), **pad)

        def section(title, hint=""):
            tk.Label(self.top, text=title, bg=BG, fg=TEXT, font=(FONT, 10, "bold")).pack(anchor="w", pady=(14, 0), **pad)
            if hint:
                tk.Label(self.top, text=hint, bg=BG, fg=MUTED, font=(FONT, 9), justify="left",
                         wraplength=int(500 * f)).pack(anchor="w", **pad)

        from separator import MODELS, QUALITY

        dev = app.separator.device_label if app.separator else "starting the AI engine..."
        section("Splitting", "Best is cleanest and needs a graphics card to be quick. Fast works well on any "
                             f"computer. This computer: {dev}.")
        models = list(MODELS)
        labels = {models[0]: "Best (6 stems)", models[1]: "Fast (6 stems)", models[2]: "Fast (4 stems)"}
        self.model = Segmented(self.top, [(m, labels.get(m, m)) for m in models], self._model,
                               value=app.model_var.get())
        self.model.pack(anchor="w", pady=(6, 0), **pad)

        section("Quality", "Max is a little smoother but takes 2 to 3 times longer.")
        self.quality = Segmented(self.top, [(q, q.split(" (")[0]) for q in QUALITY], self._quality,
                                 value=app.quality_var.get())
        self.quality.pack(anchor="w", pady=(6, 0), **pad)

        section("Save songs in")
        row = tk.Frame(self.top, bg=BG)
        row.pack(fill="x", pady=(4, 0), **pad)
        self.out = tk.Label(row, text=app.settings["output_dir"], bg=PANEL2, fg=TEXT, font=(FONT, 9),
                            anchor="w", padx=8, pady=6)
        self.out.pack(side="left", fill="x", expand=True)
        FlatButton(row, "Change...", self._choose).pack(side="left", padx=(8, 0))

        section("Links")
        self.video = ToggleButton(self.top, "", ACCENT, self._video, width=36, bg=PANEL2)
        self.video.pack(anchor="w", pady=(6, 0), **pad)
        self.video.set(bool(app.settings.get("video", True)))
        self._video(self.video.value, save=False)

        foot = tk.Frame(self.top, bg=BG)
        foot.pack(fill="x", side="bottom", pady=(0, 18), **pad)
        tk.Label(foot, text=f"Version {app.version}", bg=BG, fg=DIM, font=(FONT, 9)).pack(side="left")
        FlatButton(foot, "Done", self.top.destroy, primary=True).pack(side="right")
        FlatButton(foot, "Check for updates", self._updates).pack(side="right", padx=8)

    def _model(self, value):
        self.app.model_var.set(value)
        self.app.save_choice()

    def _quality(self, value):
        self.app.quality_var.set(value)
        self.app.save_choice()

    def _video(self, on, save=True):
        self.video.config(text=("✓  Download the video for YouTube links" if on
                                else "    Download the video for YouTube links"))
        if save:
            self.app.settings["video"] = on
            self.app.save_settings()

    def _choose(self):
        self.app.choose_output()
        self.out.config(text=self.app.settings["output_dir"])
        self.top.lift()

    def _updates(self):
        self.app.check_updates_now(self.top)


class ShareDialog:
    """Start/stop sharing on Wi-Fi; shows the address, a QR code and the remote PIN."""

    def __init__(self, app):
        self.app = app
        f = app.scale
        self.top = _dialog(app, "Phones and tablets", int(520 * f), int(560 * f))
        self.top.resizable(False, False)
        pad = dict(padx=24)
        tk.Label(self.top, text="Phones and tablets", bg=BG, fg=TEXT, font=(FONT, 15, "bold")).pack(anchor="w", pady=(20, 2), **pad)
        tk.Label(self.top, text="Anyone on the same Wi-Fi can open the lyrics, chords and tab on their phone, "
                                "in sync with this laptop. With the PIN, a phone or tablet also works as a remote.",
                 bg=BG, fg=MUTED, font=(FONT, 9), justify="left", wraplength=int(470 * f)).pack(anchor="w", **pad)
        self.body = tk.Frame(self.top, bg=BG)
        self.body.pack(fill="both", expand=True, pady=(12, 0), **pad)
        foot = tk.Frame(self.top, bg=BG)
        foot.pack(fill="x", side="bottom", pady=(0, 18), **pad)
        self.toggle = FlatButton(foot, "", self._toggle, primary=True)
        self.toggle.pack(side="right")
        FlatButton(foot, "Close", self.top.destroy).pack(side="right", padx=8)
        self.count = tk.Label(foot, text="", bg=BG, fg=DIM, font=(FONT, 9))
        self.count.pack(side="left")
        self._qr = None
        self._render()
        self._tick()

    def _toggle(self):
        try:
            if self.app.share.running:
                self.app.stop_share()
            else:
                self.app.start_share()
        except Exception as e:
            messagebox.showerror("Stem Splitter", str(e), parent=self.top)
        self._render()

    def _render(self):
        for w in self.body.winfo_children():
            w.destroy()
        share = self.app.share
        if not share.running:
            self.toggle.config(text="Start sharing")
            tk.Label(self.body, text="Sharing is off.", bg=BG, fg=TEXT, font=(FONT, 12, "bold")).pack(pady=(40, 4))
            tk.Label(self.body, text="Click Start sharing. The first time, Windows may ask whether to allow\n"
                                     "network access: choose Private networks and click Allow.",
                     bg=BG, fg=MUTED, font=(FONT, 9), justify="center").pack()
            return
        self.toggle.config(text="Stop sharing")
        url = share.url
        tk.Label(self.body, text="On the phone, open:", bg=BG, fg=MUTED, font=(FONT, 9)).pack()
        tk.Label(self.body, text=url, bg=BG, fg=TEXT, font=(FONT, 16, "bold")).pack(pady=(0, 8))
        try:
            import qrcode
            from PIL import ImageTk

            img = qrcode.make(url, border=2).convert("RGB").resize((int(220 * self.app.scale),) * 2)
            self._qr = ImageTk.PhotoImage(img)
            tk.Label(self.body, image=self._qr, bg=BG).pack()
            tk.Label(self.body, text="or scan this with the phone's camera", bg=BG, fg=DIM, font=(FONT, 9)).pack(pady=(4, 0))
        except Exception:
            pass
        row = tk.Frame(self.body, bg=BG)
        row.pack(pady=(14, 0))
        tk.Label(row, text="Remote PIN", bg=BG, fg=MUTED, font=(FONT, 10)).pack(side="left", padx=(0, 10))
        tk.Label(row, text=share.pin, bg=PANEL2, fg=TEXT, font=(FONT, 18, "bold"), padx=12).pack(side="left")

    def _tick(self):
        try:
            if not self.top.winfo_exists():
                return
        except tk.TclError:
            return
        n = self.app.share.client_count if self.app.share.running else 0
        self.count.config(text=(f"{n} device(s) connected" if n else ("Waiting for devices..." if self.app.share.running else "")))
        self.top.after(1000, self._tick)
