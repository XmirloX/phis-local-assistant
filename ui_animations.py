# -*- coding: utf-8 -*-
"""Micro-animazioni fluide per la UI di Phis.

Scheduler centralizzato basato su after() (~60 fps) con delta-time
(time.perf_counter) ed easing. Le tween sono interrompibili: avviare una
tween con lo stesso nome cancella la precedente. Le animazioni continue
(usate per il microfono) sono guidate da un frame_callback che restituisce
True finché deve restare attiva, così il loop si ferma da solo a riposo.

Regole rispettate:
- niente time.sleep(), niente update()/update_idletasks() in loop;
- niente ridisegno di container: si animano solo coords()/itemconfig() di un
  Canvas nativo e fg_color/text_color di singoli widget.
"""
from __future__ import annotations

import math
import time
import tkinter as tk

FRAME_MS = 16  # ~60 fps


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def lerp_color(color_a: str, color_b: str, t: float) -> str:
    """Interpiola due colori #rrggbb e restituisce #rrggbb."""
    t = max(0.0, min(1.0, t))
    ra, ga, ba = _hex_to_rgb(color_a)
    rb, gb, bb = _hex_to_rgb(color_b)
    return "#{:02x}{:02x}{:02x}".format(
        int(lerp(ra, rb, t)), int(lerp(ga, gb, t)), int(lerp(ba, bb, t)))


class Scheduler:
    """Un solo loop after() per tutte le micro-animazioni della finestra."""

    def __init__(self, root: tk.Misc) -> None:
        self._root = root
        self._tweens: dict[str, dict] = {}
        self._after: str | None = None
        self._last: float | None = None
        # callback continuo: dt secondi -> True se deve continuare a girare
        self.frame_callback = None

    @property
    def running(self) -> bool:
        return self._after is not None

    def ensure(self) -> None:
        if self._after is None:
            self._last = time.perf_counter()
            self._after = self._root.after(FRAME_MS, self._tick)

    def stop(self) -> None:
        if self._after is not None:
            try:
                self._root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        self._last = None
        self._tweens.clear()

    def tween(self, name: str, duration: float, update, *,
              done=None, ease=ease_out_cubic) -> None:
        """Avvia (o sostituisce) una tween. update(t) riceve t in [0,1] easato."""
        self._tweens[name] = {
            "elapsed": 0.0,
            "duration": max(0.001, float(duration)),
            "update": update,
            "done": done,
            "ease": ease,
        }
        self.ensure()

    def cancel(self, name: str) -> None:
        self._tweens.pop(name, None)

    def _tick(self) -> None:
        self._after = None
        now = time.perf_counter()
        dt = min(0.1, now - self._last) if self._last else FRAME_MS / 1000.0
        self._last = now

        finished = []
        for name, tw in self._tweens.items():
            tw["elapsed"] += dt
            progress = min(1.0, tw["elapsed"] / tw["duration"])
            try:
                tw["update"](tw["ease"](progress))
            except tk.TclError:
                finished.append(name)
                continue
            if progress >= 1.0:
                finished.append(name)
        for name in finished:
            tw = self._tweens.pop(name, None)
            if tw and tw["done"] is not None:
                try:
                    tw["done"]()
                except tk.TclError:
                    pass

        keep_running = bool(self._tweens)
        if self.frame_callback is not None:
            try:
                keep_running = keep_running or bool(self.frame_callback(dt))
            except tk.TclError:
                keep_running = bool(self._tweens)
        if keep_running:
            self._after = self._root.after(FRAME_MS, self._tick)
        else:
            self._last = None


class MicIndicator:
    """Indicatore microfono su Canvas nativo: disegna una volta, poi usa
    solo coords()/itemconfig() — mai delete("all") o ricreazione oggetti."""

    MODES = ("idle", "pulse", "wave", "speak", "spin")

    def __init__(self, parent: tk.Misc, *, size: int = 46,
                 bg: str = "#211D42", accent: str = "#A98AFF") -> None:
        self._size = size
        self._c = size / 2.0
        self._bar_w = 4
        self._bar_gap = 5
        total = 5 * self._bar_w + 4 * self._bar_gap
        x0 = (size - total) / 2.0
        self._bar_x = [x0 + i * (self._bar_w + self._bar_gap) for i in range(5)]
        self._mode = "idle"
        self._t = 0.0
        self._spin_acc = 0.0
        self._spin_idx = 0
        self.color = accent

        self.canvas = tk.Canvas(parent, width=size, height=size, bg=bg,
                                highlightthickness=0, bd=0)
        self.canvas.place(relx=0.5, rely=0.5, anchor="center")
        c = self._c
        r = size * 0.36
        self._ring = self.canvas.create_oval(
            c - r, c - r, c + r, c + r, outline=accent, width=2, state="hidden")
        self._dot = self.canvas.create_oval(
            c - 5, c - 5, c + 5, c + 5, fill=accent, outline="", state="hidden")
        self._spin = self.canvas.create_text(
            c, c, text="◐", font=("Segoe UI", 15, "bold"), fill=accent,
            state="hidden")
        self._bars = []
        for x in self._bar_x:
            item = self.canvas.create_rectangle(
                x, c - 11, x + self._bar_w, c + 11,
                fill=accent, outline="", state="hidden")
            self._bars.append(item)
        self.set_mode("idle")

    def set_mode(self, mode: str, color: str | None = None) -> None:
        if mode not in self.MODES:
            mode = "idle"
        if color is not None:
            self.color = color
        if mode == self._mode and color is None:
            return
        self._mode = mode
        self._t = 0.0
        self._spin_acc = 0.0
        for item in (self._ring, self._dot, self._spin, *self._bars):
            self.canvas.itemconfigure(item, state="hidden")
        if mode == "idle":
            self.canvas.itemconfigure(self._dot, state="normal", fill=self.color)
        elif mode == "pulse":
            self.canvas.itemconfigure(self._ring, state="normal",
                                      outline=self.color)
        elif mode in ("wave", "speak"):
            for item in self._bars:
                self.canvas.itemconfigure(item, state="normal", fill=self.color)
        elif mode == "spin":
            self.canvas.itemconfigure(self._spin, state="normal",
                                      fill=self.color, text="◐")

    def tick(self, dt: float) -> None:
        if self._mode == "idle":
            return
        self._t += dt
        t = self._t
        c = self._c
        if self._mode == "pulse":
            r = 14.0 + 3.0 * math.sin(t * 2.4)
            self.canvas.coords(self._ring, c - r, c - r, c + r, c + r)
        elif self._mode in ("wave", "speak"):
            speed = 4.2 if self._mode == "wave" else 5.8
            amp = 11.5 if self._mode == "wave" else 14.0
            for item, x in zip(self._bars, self._bar_x):
                h = 4.0 + amp * abs(math.sin(t * speed + (x * 0.35)))
                self.canvas.coords(item, x, c - h / 2.0, x + self._bar_w, c + h / 2.0)
        elif self._mode == "spin":
            self._spin_acc += dt
            if self._spin_acc >= 0.12:
                self._spin_acc = 0.0
                self._spin_idx = (self._spin_idx + 1) % 4
                self.canvas.itemconfigure(
                    self._spin, text="◐◓◑◒"[self._spin_idx])
