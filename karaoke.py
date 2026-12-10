"""
Videoke-style lyric line: words light up as they're sung, with a smooth
sweep through the word being sung right now.
"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont


class KaraokeLine(tk.Canvas):
    def __init__(self, master, bg="#000000", base="#ffffff", lit="#4fc3ff", family="Segoe UI",
                 max_size=40, min_size=12, shadow=True, height=None):
        super().__init__(master, bg=bg, highlightthickness=0, bd=0, height=height or 40)
        self.base, self.lit, self.family = base, lit, family
        self.max_size, self.min_size = max_size, min_size
        self.shadow = shadow
        self._fonts = {}
        self._layout_key = None
        self._layout = None
        self._fixed_height = height
        self._fit_height()

    def _fit_height(self):
        """Make the canvas exactly as tall as the biggest text it may show."""
        if not self._fixed_height:
            self.config(height=self._font(self.max_size).metrics("linespace") + 8)

    def set_max_size(self, size: int):
        if size != self.max_size:
            self.max_size = size
            self._fit_height()
            self._layout_key = None

    def _font(self, size):
        if size not in self._fonts:
            self._fonts[size] = tkfont.Font(family=self.family, size=size, weight="bold")
        return self._fonts[size]

    def _make_layout(self, words, width):
        """Pick the biggest font that fits the line in one row; word x positions."""
        texts = [w for w, _a, _b in words]
        size = self.max_size
        while size > self.min_size:
            f = self._font(size)
            total = sum(f.measure(t) for t in texts) + f.measure(" ") * (len(texts) - 1)
            if total <= width - 24:
                break
            size -= 1
        f = self._font(size)
        space = f.measure(" ")
        total = sum(f.measure(t) for t in texts) + space * (len(texts) - 1)
        x = max(8, (width - total) / 2)
        xs = []
        for t in texts:
            xs.append(x)
            x += f.measure(t) + space
        return size, xs

    def show(self, words, t):
        """words: [(word, start, end)]; t: current time on the same clock."""
        self.delete("all")
        if not words:
            return
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20:
            return
        key = (tuple(x[0] for x in words), w, self.max_size)
        if key != self._layout_key:
            self._layout = self._make_layout(words, w)
            self._layout_key = key
        size, xs = self._layout
        f = self._font(size)
        y = h / 2
        for (word, a, b), x in zip(words, xs):
            if t >= b:
                lit, rest = word, ""
            elif t <= a:
                lit, rest = "", word
            else:
                k = int(round(len(word) * (t - a) / max(0.01, b - a)))
                lit, rest = word[:k], word[k:]
            if self.shadow:
                self.create_text(x + 2, y + 2, text=word, anchor="w", font=f, fill="#000000")
            if lit:
                self.create_text(x, y, text=lit, anchor="w", font=f, fill=self.lit)
            if rest:
                self.create_text(x + f.measure(lit), y, text=rest, anchor="w", font=f, fill=self.base)
