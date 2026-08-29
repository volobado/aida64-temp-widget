"""
The widget: a compact always-on-top Tkinter window for AIDA64's temperatures.

The whole interface is drawn with Tk primitives — no images, no dependencies —
and the readings come straight out of AIDA64's shared memory, which is a
memcpy: no thread, no queue, no watchdog. Its siblings for Antigravity CLI and
Claude Code poll a network API and need all three; pretending to here would be
scaffolding around nothing.

Two deliberate differences from those siblings. Every meter is scaled to what
that particular sensor can stand rather than to a common percentage, because
60 °C is fine on a processor and a warning on an SSD; and the colour of a row
*is* the reading, so the widget is legible from across the room without any
number being read at all.
"""

from __future__ import annotations

import contextlib
import queue
import random
import socket
import subprocess
import threading
import time
import tkinter as tk
from collections import deque

from . import aida, chrome, config, screens, sensors
from . import tray as tray_module
from .i18n import sensor_name, t

# ─── palette ────────────────────────────────────────────────────────────────
#
# Red, and red on purpose. Its siblings are a warm orange-black (Claude Code)
# and a cold blue-black (Antigravity); this one is the colour of the thing it
# measures, and a machine in trouble should look it from the other side of the
# room. Only genuinely cold sensors are drawn in steel, so the eye goes
# straight to whatever is not.
VOID = "#0a0406"
BG = "#0f0709"
CARD = "#170a0e"
CARD_ACTIVE = "#210d12"
BORDER = "#331319"
GRID = "#3a161d"
TRACK = "#150709"

TEXT = "#f7e9ea"
MUTED = "#b09199"
DIM = "#77555e"

# The ramp, cold to critical. Read in order, these are the scale itself.
STEEL = "#6b7688"         # idle: deliberately quiet
ROSE = "#ff9a7a"
CORAL = "#ff6a4d"
RED = "#ff3b41"
BLAZE = "#ff1030"

ACCENT = "#ff3b41"        # window chrome: title, buttons, scan line
GOOD = ROSE               # the pin, and anything that means "fine"
CRIT = BLAZE
STAR = "#3b1b22"

F_BRAND = ("Consolas", 10, "bold")
F_GROUP = ("Segoe UI Semibold", 8)
F_MAIN = ("Segoe UI", 9)
F_SMALL = ("Segoe UI", 8)
F_TINY = ("Segoe UI", 7)
F_VALUE = ("Consolas", 12, "bold")
F_MONO = ("Consolas", 8)

SINGLETON_PORT = 52721    # one past the Claude widget's, which owns 52720

MIN_WIDTH = 296
# How much of a sensor name a row will spend on, in characters.
LABEL_CHARS = 16
LABEL_CHARS_TIGHT = 12
COMPACT_WIDTH = 236
COMPACT_MIN = (188, 78)
GRIP = 6
CORNER_RADIUS = 14


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def mix(first: str, second: str, amount: float) -> str:
    amount = max(0.0, min(1.0, amount))
    channels = (round(x + (y - x) * amount)
                for x, y in zip(_rgb(first), _rgb(second), strict=True))
    return "#" + "".join(f"{value:02x}" for value in channels)


def heat_color(sensor: dict) -> str:
    """
    The colour of one reading, on that sensor's own scale.

    Continuous rather than three buckets: a processor climbing through the
    seventies should be visibly changing colour while it climbs, not sitting on
    one shade until it crosses a line. The ramp spends four fifths of itself in
    the reds, because that is the half of the range worth looking at; the steel
    end only says "nothing happening here".
    """
    floor, warn, danger, ceiling = sensor["scale"]
    value = sensor["value"]
    if value <= floor:
        return STEEL
    if value <= warn:
        position = (value - floor) / max(warn - floor, 1)
        return (mix(STEEL, ROSE, position / 0.45) if position < 0.45
                else mix(ROSE, CORAL, (position - 0.45) / 0.55))
    if value <= danger:
        return mix(CORAL, RED, (value - warn) / max(danger - warn, 1))
    return mix(RED, BLAZE, min((value - danger) / max(ceiling - danger, 1), 1.0))


def display_name(sensor: dict) -> str:
    """
    What to call a sensor here.

    AIDA64's own name, translated where there is a translation, unless the
    person has renamed it in `"labels"` — which is how "Lexar SSD NM620 1TB"
    becomes "Lexar" on a widget three drives wide.
    """
    custom = (config.get("labels") or {}).get(sensor["id"])
    return str(custom) if custom else sensor_name(sensor["label"])


def effects_on() -> bool:
    return bool(config.get("effects"))


def human_age(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 90:
        return t("seconds_short", seconds=seconds)
    if seconds < 3600:
        return t("minutes_short", minutes=seconds // 60)
    return t("hours_short", hours=seconds // 3600, minutes=seconds % 3600 // 60)


def reading(value: float) -> str:
    return f"{sensors.display(value):.0f}°"


class Singleton:
    """A lock held on a loopback port, so a second launch raises the first."""

    def __init__(self, on_raise=None):
        self.on_raise = on_raise
        self._sock: socket.socket | None = None

    def acquire(self) -> bool:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", SINGLETON_PORT))
        except OSError:
            sock.close()
            return False
        sock.listen(4)
        self._sock = sock
        threading.Thread(target=self._serve, daemon=True).start()
        return True

    def _serve(self):
        while True:
            try:
                conn, _ = self._sock.accept()
                conn.close()
                if self.on_raise:
                    self.on_raise()
            except OSError:
                return

    @staticmethod
    def poke() -> None:
        with contextlib.suppress(OSError), socket.create_connection(
                ("127.0.0.1", SINGLETON_PORT), timeout=2):
            pass


class Tooltip:
    """Hover label. The text may be a callable, for tips that change."""

    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        self.window: tk.Toplevel | None = None
        self.timer: str | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Button-1>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self.timer = self.widget.after(450, self._show)

    def _cancel(self):
        if self.timer:
            with contextlib.suppress(tk.TclError):
                self.widget.after_cancel(self.timer)
            self.timer = None

    def _show(self):
        if self.window or not self.widget.winfo_viewable():
            return
        text = self.text() if callable(self.text) else self.text
        if not text:
            return
        self.window = tk.Toplevel(self.widget)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        tk.Label(self.window, text=text, bg=CARD_ACTIVE, fg=TEXT, font=F_TINY,
                 padx=6, pady=3, justify="left",
                 highlightbackground=ACCENT, highlightthickness=1).pack()
        x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.window.update_idletasks()
        self.window.geometry(f"+{x - self.window.winfo_reqwidth() // 2}+{y}")

    def _hide(self, _event=None):
        self._cancel()
        if self.window:
            with contextlib.suppress(tk.TclError):
                self.window.destroy()
            self.window = None


class Starfield(tk.Canvas):
    """The title bar's backdrop: a slow star field crossed by a scan line."""

    STARS = 26
    BREATH_MS = 1500
    SWEEP_EVERY_MS = 12000
    SWEEP_STEP_MS = 40

    def __init__(self, master, height: int = 32, title: str = "",
                 subtitle: tuple[str, ...] = ()):
        # width=1: an empty Tk canvas asks for 378 pixels, which would set the
        # floor for the whole window and make compact mode anything but.
        super().__init__(master, bg=VOID, width=1, height=height,
                         highlightthickness=0, bd=0)
        self._title = title
        self._subtitle = subtitle
        self._stars: list[tuple[int, float]] = []
        self._sweep: list[int] = []
        self._timers: list[str] = []
        self.bind("<Configure>", lambda _e: self._paint())
        if effects_on():
            self._later(self.BREATH_MS, self._breathe)
            self._later(self.SWEEP_EVERY_MS, self._sweep_once)

    def _later(self, delay: int, call):
        with contextlib.suppress(tk.TclError):
            self._timers.append(self.after(delay, call))

    def _paint(self):
        with contextlib.suppress(tk.TclError):
            self.delete("star")
            self.delete("brand")
            width = max(self.winfo_width(), 1)
            height = max(self.winfo_height(), 1)
            self._stars.clear()
            rng = random.Random(0xA1DA)  # same sky every launch — no twitching
            for _ in range(self.STARS):
                x = rng.randrange(2, max(3, width - 2))
                y = rng.randrange(2, max(3, height - 2))
                weight = rng.random()
                size = 1 if weight < 0.75 else 2
                item = self.create_oval(x, y, x + size, y + size, outline="",
                                        fill=mix(VOID, STAR, 0.35 + weight * 0.65),
                                        tags="star")
                self._stars.append((item, weight))

            if not self._title:
                return
            middle = height // 2
            self.create_text(13, middle + 1, text=self._title, anchor="w",
                             fill=mix(VOID, ACCENT, 0.7), font=F_BRAND, tags="brand")
            mark = self.create_text(12, middle, text=self._title, anchor="w",
                                    fill=TEXT, font=F_BRAND, tags="brand")
            start = self.bbox(mark)[2] + 9
            for text in self._subtitle:
                item = self.create_text(start, middle + 1, text=text, anchor="w",
                                        fill=mix(VOID, MUTED, 0.85), font=F_TINY,
                                        tags="brand")
                if self.bbox(item)[2] <= width - 6:
                    break
                self.delete(item)

    def _breathe(self):
        if not self.winfo_exists():
            return
        rng = random.Random()
        for item, weight in rng.sample(self._stars, min(6, len(self._stars))):
            shade = 0.3 + weight * 0.7 * rng.uniform(0.5, 1.15)
            with contextlib.suppress(tk.TclError):
                self.itemconfigure(item, fill=mix(VOID, STAR, min(shade, 1.0)))
        self._later(self.BREATH_MS, self._breathe)

    def _sweep_once(self, x: int | None = None):
        if not self.winfo_exists():
            return
        width = max(self.winfo_width(), 1)
        height = max(self.winfo_height(), 1)
        if x is None:
            x = -30
            for item in self._sweep:
                with contextlib.suppress(tk.TclError):
                    self.delete(item)
            self._sweep = [
                self.create_line(0, 0, 0, height, width=6,
                                 fill=mix(VOID, ACCENT, 0.05 + 0.10 * i))
                for i in range(4)]
        if x > width + 30:
            for item in self._sweep:
                with contextlib.suppress(tk.TclError):
                    self.delete(item)
            self._sweep = []
            self._later(self.SWEEP_EVERY_MS, self._sweep_once)
            return
        for index, item in enumerate(self._sweep):
            position = x - index * 6
            with contextlib.suppress(tk.TclError):
                self.coords(item, position, 0, position, height)
        self._later(self.SWEEP_STEP_MS, lambda: self._sweep_once(x + 9))

    def stop(self):
        for timer in self._timers:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(timer)
        self._timers.clear()


class Horizon(tk.Canvas):
    """
    The hairline under the title bar: the temperature ramp, left to right.

    Its siblings pulse this line when fresh figures land. Here figures land
    every second, and a widget that blinks once a second is a widget nobody can
    sit next to, so it stays a still key to the colours below.
    """

    def __init__(self, master, height: int = 2):
        super().__init__(master, bg=VOID, width=1, height=height,
                         highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda _e: self._paint())

    def _paint(self):
        with contextlib.suppress(tk.TclError):
            self.delete("all")
            width = max(self.winfo_width(), 1)
            height = max(self.winfo_height(), 1)
            stops = (STEEL, ROSE, CORAL, RED, BLAZE)
            steps = max(width // 4, 8)
            for index in range(steps):
                position = index / (steps - 1 or 1) * (len(stops) - 1)
                low = min(int(position), len(stops) - 2)
                hue = mix(stops[low], stops[low + 1], position - low)
                x0 = round(index / steps * width)
                x1 = round((index + 1) / steps * width) + 1
                self.create_rectangle(x0, 0, x1, height, outline="",
                                      fill=mix(VOID, hue, 0.42))


class Bar(tk.Canvas):
    """
    One temperature, as a meter on that sensor's own scale.

    The peak of the session is a tick left standing where the reading has been:
    a widget watched for five seconds says nothing about the game that ended an
    hour ago, and the mark is the cheapest possible memory of it.
    """

    def __init__(self, master, width=110, height=8, bg=CARD):
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0)
        self._width, self._height = width, height
        self._fraction: float | None = None
        self._peak: float | None = None
        self._color = GOOD
        self.bind("<Configure>", lambda _e: self._paint())
        self._paint()

    def set(self, fraction: float | None, color: str, peak: float | None = None):
        self._fraction = fraction
        self._color = color
        self._peak = peak
        self._paint()

    def _paint(self):
        with contextlib.suppress(tk.TclError):
            self.delete("all")
            height = self.winfo_height() if self.winfo_height() > 1 else self._height
            width = self.winfo_width() if self.winfo_width() > 1 else self._width
            self.create_rectangle(0, 0, width, height, fill=TRACK, outline="")
            for x in range(0, width, 11):
                self.create_line(x, 1, x, height - 1, fill=GRID)

            fraction = self._fraction
            if fraction is None:
                return
            filled = round(width * max(0.0, min(1.0, fraction)))
            if filled >= 2:
                tip = mix(self._color, "#ffffff", 0.45)
                steps = max(filled // 3, 6)
                for index in range(steps):
                    x0 = round(index / steps * filled)
                    x1 = round((index + 1) / steps * filled) + 1
                    self.create_rectangle(x0, 0, x1, height, outline="",
                                          fill=mix(self._color, tip,
                                                   index / (steps - 1 or 1)))
                self.create_rectangle(max(filled - 2, 0), 0, filled, height,
                                      outline="", fill=mix(tip, "#ffffff", 0.35))

            if self._peak is not None and self._peak > fraction + 0.02:
                x = round(width * max(0.0, min(1.0, self._peak)))
                self.create_line(x, 0, x, height, fill=mix(self._color, "#ffffff", 0.6))


class Widget:
    def __init__(self):
        self.ui_state = config.read_json(config.UI_FILE, {}) or {}
        self.state: dict = {"ok": False, "error": None, "temperatures": [],
                            "extras": {}, "source": None}
        self.peaks: dict[str, float] = {}
        self.trails: dict[str, deque] = {}
        self.started = time.time()
        self.compact = bool(self.ui_state.get("compact", False))
        self.compact_size = self._saved_compact_size()
        self.hidden = False
        self.busy_text: str | None = t("loading")
        self.note: str | None = None
        self._width = MIN_WIDTH
        self._shape = (0, 0)
        self._scrollable = False
        self._restored = False
        self._resize_axis = ""
        self._resize_from = (0, 0)
        self._resize_size = (0, 0)
        self._signature: tuple = ()
        self._label_width = LABEL_CHARS
        self._stop = threading.Event()
        self._timers: dict[str, str] = {}
        # The tray and the singleton listener live on their own threads, and Tk
        # belongs to exactly one. They post names here; `_drain` acts on them.
        self.events: queue.Queue = queue.Queue()

        self.period_ms = max(200, int(float(config.get("refresh_seconds")) * 1000))
        self.trail_length = max(10, int(float(config.get("history_minutes")) * 60
                                        * 1000 / self.period_ms))

        self.tray = self._start_tray()
        self._build()
        self._poll()
        self._drain()

    # ── window ──────────────────────────────────────────────────────────────
    def _build(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(t("product"))
        self.root.configure(bg=VOID)
        self.root.overrideredirect(True)
        self.root.geometry(self.ui_state.get("geometry") or "+60+60")
        self.root.attributes("-topmost", bool(self.ui_state.get("pinned", True)))

        outer = tk.Frame(self.root, bg=BORDER, padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        shell = tk.Frame(outer, bg=BG)
        shell.pack(fill="both", expand=True)

        titlebar = tk.Frame(shell, bg=VOID, height=32)
        titlebar.pack(fill="x")
        titlebar.pack_propagate(False)

        self.sky = Starfield(titlebar, height=32, title=t("title"),
                             subtitle=(t("subtitle"), t("subtitle_short")))
        self.sky.pack(side="left", fill="both", expand=True)

        buttons = [("✕", self._close, "close", t("tip_close"), BLAZE)]
        if self.tray:
            buttons.append(("▁", self._hide_to_tray, "tray", t("tip_tray"), ACCENT))
        buttons.append(("▭", self._toggle_compact, "compact", t("tip_compact"), ACCENT))
        buttons.append(("📌", self._toggle_pin, "pin", t("tip_pin"), GOOD))

        for text, command, name, tip, hot in buttons:
            button = tk.Label(titlebar, text=text, bg=VOID, fg=MUTED, font=F_MAIN,
                              cursor="hand2", padx=8)
            button.pack(side="right", fill="y")
            button.bind("<Button-1>", lambda _e, c=command: c())
            button.bind("<Enter>", lambda e, c=hot: e.widget.configure(fg=c))
            button.bind("<Leave>", lambda e, n=name: self._cool_button(e.widget, n))
            hint = Tooltip(button, tip)
            if name == "pin":
                self.pin_button = button
            elif name == "compact":
                self.compact_button, self.compact_tip = button, hint

        for widget in (titlebar, self.sky):
            widget.bind("<Button-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)

        self.horizon = Horizon(shell)
        self.horizon.pack(fill="x")

        self.body = tk.Frame(shell, bg=BG)
        self.body.pack(fill="both", expand=True)
        self.viewport = tk.Canvas(self.body, bg=BG, highlightthickness=0, bd=0,
                                  width=1, height=1)
        self.viewport.pack(fill="both", expand=True, padx=8, pady=(4, 0))
        self.content = tk.Frame(self.viewport, bg=BG)
        self._content_id = self.viewport.create_window((0, 0), window=self.content,
                                                       anchor="nw")
        self.viewport.bind(
            "<Configure>",
            lambda e: self.viewport.itemconfigure(self._content_id, width=e.width))
        self.root.bind("<MouseWheel>", self._on_wheel)

        self.footer = tk.Frame(self.body, bg=BG, height=26)
        self.footer.pack(fill="x", padx=8, pady=(4, 8))
        self.status = tk.Label(self.footer, text="", bg=BG, fg=DIM, font=F_TINY)
        self.status.pack(side="right", padx=(0, 4))
        peaks = tk.Label(self.footer, text="⟲", bg=BG, fg=MUTED, font=F_MAIN,
                         cursor="hand2", padx=6)
        peaks.pack(side="right")
        peaks.bind("<Button-1>", lambda _e: self._reset_peaks())
        peaks.bind("<Enter>", lambda e: e.widget.configure(fg=ACCENT))
        peaks.bind("<Leave>", lambda e: e.widget.configure(fg=MUTED))
        Tooltip(peaks, t("tip_peaks"))
        self.extras_label = tk.Label(self.footer, text="", bg=BG, fg=DIM, font=F_MONO)
        self.extras_label.pack(side="left")

        self._build_grips()
        self._sync_pin()
        self._sync_compact()
        self.root.minsize(COMPACT_MIN[0], 32)
        self.root.deiconify()
        self.root.update_idletasks()
        chrome.prefer_round_corners(self.root.winfo_id())
        self._pull_on_screen()

    # ── resizing ────────────────────────────────────────────────────────────
    def _build_grips(self):
        self.grips = []
        for axis, options in (
            ("x", {"relx": 1.0, "rely": 0.0, "y": 34, "anchor": "ne", "width": GRIP,
                   "relheight": 1.0, "height": -34}),
            ("y", {"relx": 0.0, "rely": 1.0, "anchor": "sw", "height": GRIP,
                   "relwidth": 1.0}),
            ("xy", {"relx": 1.0, "rely": 1.0, "anchor": "se", "width": 13,
                    "height": 13}),
        ):
            cursor = {"x": "sb_h_double_arrow", "y": "sb_v_double_arrow",
                      "xy": "sizing"}[axis]
            if axis == "xy":
                grip = tk.Canvas(self.root, bg=BG, cursor=cursor, width=13, height=13,
                                 highlightthickness=0, bd=0)
                for offset in (2, 6, 10):
                    grip.create_line(12 - offset, 12, 12, 12 - offset,
                                     fill=mix(BG, ACCENT, 0.45))
            else:
                grip = tk.Frame(self.root, bg=VOID, cursor=cursor)
            grip.bind("<Button-1>", lambda e, a=axis: self._resize_start(e, a))
            grip.bind("<B1-Motion>", self._resize_move)
            grip.bind("<ButtonRelease-1>", lambda _e: self._resize_end())
            self.grips.append((grip, options))

    def _sync_grips(self):
        for grip, options in self.grips:
            if self.compact:
                grip.place(**options)
                tk.Misc.lift(grip)
            else:
                grip.place_forget()

    def _resize_start(self, event, axis: str):
        self._resize_axis = axis
        self._resize_from = (event.x_root, event.y_root)
        self._resize_size = (self.root.winfo_width(), self.root.winfo_height())

    def _resize_move(self, event):
        if not self.compact:
            return
        width, height = self._resize_size
        if "x" in self._resize_axis:
            width += event.x_root - self._resize_from[0]
        if "y" in self._resize_axis:
            height += event.y_root - self._resize_from[1]
        try:
            left, top, right, bottom = screens.work_area(
                self.root.winfo_x(), self.root.winfo_y(), width, height)
            ceiling = (right - left, bottom - top)
        except OSError:
            ceiling = (2000, 2000)
        width = max(COMPACT_MIN[0], min(width, ceiling[0]))
        height = max(COMPACT_MIN[1], min(height, ceiling[1]))
        self.compact_size = (width, height)
        self.root.geometry(
            f"{width}x{height}+{self.root.winfo_x()}+{self.root.winfo_y()}")
        self._shape = (width, height)
        chrome.round_window(self.root.winfo_id(), width, height, CORNER_RADIUS)

    def _resize_end(self):
        if not self.compact or not self.compact_size:
            return
        self.ui_state["compact_size"] = "{}x{}".format(*self.compact_size)
        self._save_ui()
        self._render(force=True)

    def _cool_button(self, widget, name: str):
        if name == "pin":
            self._sync_pin()
        elif name == "compact":
            widget.configure(fg=ACCENT if self.compact else MUTED)
        else:
            widget.configure(fg=MUTED)

    def _button(self, master, text, command, primary=False, small=True):
        background = ACCENT if primary else CARD
        fg = "#1a0407" if primary else TEXT
        button = tk.Label(master, text=text, bg=background, fg=fg,
                          font=F_SMALL if small else F_MAIN,
                          padx=8 if small else 12, pady=3 if small else 5,
                          cursor="hand2")
        hover = mix(background, "#ffffff", 0.25)
        button.bind("<Button-1>", lambda _e: command())
        button.bind("<Enter>", lambda e: e.widget.configure(bg=hover))
        button.bind("<Leave>", lambda e: e.widget.configure(bg=background))
        return button

    def _drag_start(self, event):
        self._drag_from = (event.x_root, event.y_root)
        self._win_from = (self.root.winfo_x(), self.root.winfo_y())

    def _drag_move(self, event):
        self.root.geometry(
            f"+{self._win_from[0] + event.x_root - self._drag_from[0]}"
            f"+{self._win_from[1] + event.y_root - self._drag_from[1]}")

    def _toggle_pin(self):
        pinned = not bool(self.root.attributes("-topmost"))
        self.root.attributes("-topmost", pinned)
        self.ui_state["pinned"] = pinned
        self._sync_pin()
        self._save_ui()

    def _sync_pin(self):
        pinned = bool(self.root.attributes("-topmost"))
        self.pin_button.configure(fg=GOOD if pinned else DIM)
        if self.tray:
            self.tray.set_pinned(pinned)

    def _saved_compact_size(self) -> tuple[int, int] | None:
        raw = str(self.ui_state.get("compact_size") or "")
        try:
            width, height = (int(part) for part in raw.split("x", 1))
        except ValueError:
            return None
        return max(width, COMPACT_MIN[0]), max(height, COMPACT_MIN[1])

    def _toggle_compact(self):
        self._remember_position()
        self.compact = not self.compact
        self.ui_state["compact"] = self.compact
        self._sync_compact()
        remembered = self.ui_state.get(self._position_key())
        if remembered:
            self.root.geometry(remembered)
            self._restored = True
        self._save_ui()
        self._render(force=True)

    def _sync_compact(self):
        self.compact_button.configure(text="▤" if self.compact else "▭",
                                      fg=ACCENT if self.compact else MUTED)
        self.compact_tip.text = t("tip_expand") if self.compact else t("tip_compact")
        if self.compact:
            self.footer.pack_forget()
            self._width = MIN_WIDTH
        else:
            self.footer.pack(fill="x", padx=8, pady=(4, 8))
        self._sync_grips()

    def _position_key(self) -> str:
        return "geometry_compact" if self.compact else "geometry_full"

    def _remember_position(self):
        position = f"+{self.root.winfo_x()}+{self.root.winfo_y()}"
        self.ui_state[self._position_key()] = position
        self.ui_state["geometry"] = position

    def _save_ui(self):
        self._remember_position()
        with contextlib.suppress(OSError):
            config.write_json(config.UI_FILE, self.ui_state)

    def _pull_on_screen(self):
        self.root.update_idletasks()
        x, y = self.root.winfo_x(), self.root.winfo_y()
        width = self.root.winfo_width() or MIN_WIDTH
        height = self.root.winfo_height() or 120
        moved_x, moved_y = screens.on_screen(x, y, width, height)
        if (moved_x, moved_y) != (x, y):
            self.root.geometry(f"+{moved_x}+{moved_y}")
            self.ui_state["geometry"] = f"+{moved_x}+{moved_y}"

    # ── tray ────────────────────────────────────────────────────────────────
    def _start_tray(self):
        labels = {"show": t("tray_show"), "pin": t("tray_pin"),
                  "refresh": t("tray_refresh"), "restart": t("tray_restart"),
                  "quit": t("tray_quit")}
        icon = tray_module.Tray(self.events.put, labels)
        icon.set_pinned(bool(self.ui_state.get("pinned", True)))
        return icon if icon.start() else None

    def _hide_to_tray(self):
        if not self.tray:
            return
        first_time = not self.ui_state.get("tray_hint_shown")
        self.ui_state["tray_hint_shown"] = True
        self._save_ui()
        self.hidden = True
        self.root.withdraw()
        if first_time:
            self.tray.notify(t("product"), t("tray_hint"))

    def _on_tray(self, name: str):
        if name == "show":
            self._show_window()
        elif name == "pin":
            self._toggle_pin()
        elif name == "refresh":
            self._reset_peaks()
        elif name == "restart":
            self._restart_process()
        elif name == "quit":
            self._close()

    def _sync_tray(self):
        """The icon is a gauge of whichever sensor is nearest its own ceiling."""
        if not self.tray:
            return
        temperatures = self.state.get("temperatures") or []
        if not temperatures:
            self.tray.update(0.0, MUTED, f"{t('product')} — {self._error_headline()}")
            return
        lead = sensors.hottest(temperatures)
        lines = [f"{display_name(sensor)}: {reading(sensor['value'])}"
                 for sensor in temperatures]
        self.tray.update(lead["fraction"], heat_color(lead), "\n".join(lines)[:127])

    def _error_headline(self) -> str:
        error = self.state.get("error")
        return t(error).splitlines()[0] if error else ""

    def _show_window(self):
        self.hidden = False
        self.root.deiconify()
        self.root.update_idletasks()
        self.root.geometry(self.ui_state.get("geometry")
                           or f"+{self.root.winfo_x()}+{self.root.winfo_y()}")
        self._pull_on_screen()
        self.root.lift()
        self.root.attributes("-topmost", True)
        with contextlib.suppress(tk.TclError):
            self.root.focus_force()
        if not self.ui_state.get("pinned", True):
            self.root.after(4000, lambda: self.root.attributes("-topmost", False))

    def raise_window(self):
        self.events.put("show")

    def _drain(self):
        """Whatever the tray and the singleton listener asked for, on Tk's thread."""
        try:
            while True:
                self._on_tray(self.events.get_nowait())
        except queue.Empty:
            pass
        if not self._stop.is_set():
            self._timers["drain"] = self.root.after(150, self._drain)

    def _close(self):
        self._save_ui()
        self._stop.set()
        for timer in self._timers.values():
            with contextlib.suppress(tk.TclError):
                self.root.after_cancel(timer)
        self._timers.clear()
        with contextlib.suppress(tk.TclError, AttributeError):
            self.sky.stop()
        if self.tray:
            self.tray.stop()
        self.root.destroy()

    def _restart_process(self):
        try:
            subprocess.Popen(aida.restart_widget_command(), close_fds=True,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        except OSError:
            return
        self._close()

    # ── the readings ────────────────────────────────────────────────────────
    def _poll(self):
        """
        One frame: read the block, remember the peaks, redraw if anything moved.

        Reading shared memory is a memcpy of a couple of kilobytes, so this runs
        on the Tk thread — a worker would add a queue, a watchdog and two failure
        modes to save nothing measurable.
        """
        if self._stop.is_set():
            return
        try:
            state = sensors.collect()
        except Exception as exc:  # a blip must not take the widget with it
            state = {"ok": False, "error": "no_data", "temperatures": [],
                     "extras": {}, "source": None, "detail": str(exc)[:120]}

        now = time.time()
        for sensor in state.get("temperatures") or []:
            key = sensor["id"]
            previous = self.peaks.get(key)
            if previous is None or sensor["value"] > previous:
                self.peaks[key] = sensor["value"]
            sensor["peak"] = self.peaks[key]
            sensor["peak_fraction"] = sensors.fraction(key, self.peaks[key])
            trail = self.trails.setdefault(key, deque(maxlen=self.trail_length))
            trail.append((now, sensor["value"]))

        self.state = state
        self.busy_text = None
        self._render()
        self._sync_tray()
        self._timers["poll"] = self.root.after(self.period_ms, self._poll)

    def _reset_peaks(self):
        self.peaks.clear()
        self.trails.clear()
        self.started = time.time()
        self._render(force=True)

    def _row_tip(self, sensor_id: str, full_name: str) -> str:
        """What a row cannot fit: its full name, and where it has been."""
        summary = self._trail_summary(sensor_id)
        return f"{full_name}\n{summary}" if summary else full_name

    def _trail_summary(self, sensor_id: str) -> str:
        trail = self.trails.get(sensor_id)
        if not trail or len(trail) < 2:
            return ""
        values = [value for _ts, value in trail]
        span = trail[-1][0] - trail[0][0]
        return (f"min {sensors.display(min(values)):.0f}°  "
                f"avg {sensors.display(sum(values) / len(values)):.0f}°  "
                f"max {sensors.display(max(values)):.0f}°"
                f"   ·   {human_age(span)}")

    # ── rendering ───────────────────────────────────────────────────────────
    def _signature_of(self) -> tuple:
        """
        What the window currently shows, as a value.

        Polling once a second and rebuilding every widget each time would make
        tooltips flicker and hover states drop; nothing is rebuilt unless a
        reading, a peak or the error state actually changed.
        """
        return (self.state.get("error"), self.compact, self.busy_text,
                tuple((sensor["id"], round(sensor["value"], 1),
                       round(sensor.get("peak", 0), 1))
                      for sensor in self.state.get("temperatures") or []))

    def _render(self, force: bool = False):
        signature = self._signature_of()
        if not force and signature == self._signature:
            self._refresh_extras()
            return
        self._signature = signature

        for child in self.content.winfo_children():
            child.destroy()

        temperatures = self.state.get("temperatures") or []
        if not temperatures:
            self._render_problem()
            self._refresh_extras()
            self._fit()
            return

        # One column width for every row, so the meters line up whatever mix of
        # short and long names this machine reports.
        self._label_width = max(len(display_name(sensor))
                                for sensor in temperatures)

        if self.compact:
            self._render_compact(temperatures)
        else:
            for group, members in sensors.grouped(temperatures):
                self._render_group(group, members)
        self._refresh_extras()
        self._fit()

    def _render_problem(self):
        if self.busy_text:
            tk.Label(self.content, text=self.busy_text, bg=BG, fg=MUTED,
                     font=F_MAIN, pady=18).pack()
            return
        error = self.state.get("error") or "no_data"
        installed = aida.exe_path() is not None
        message = t("not_installed") if not installed else t(error)

        outer, box = self._card(self.content, CARD, BORDER, CORAL)
        outer.pack(fill="x", pady=6)
        tk.Label(box, text=message, bg=CARD, fg=MUTED, font=F_SMALL, justify="left",
                 wraplength=252, padx=12, pady=12).pack(anchor="w")
        if self.note:
            tk.Label(box, text=self.note, bg=CARD, fg=CORAL, font=F_TINY,
                     justify="left", wraplength=252, padx=12).pack(anchor="w")

        if not installed:
            return
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", padx=12, pady=(2, 12))
        if error == "not_running":
            self._button(row, t("start_aida"), self._start_aida,
                         primary=True).pack(side="left")
        elif error in ("export_off", "no_data", "no_temperatures"):
            self._button(row, t("fix_export"), self._fix_export,
                         primary=True).pack(side="left")

    def _start_aida(self):
        aida.launch()
        self.note = None
        self._render(force=True)

    def _fix_export(self):
        result = aida.enable_export()
        if result.get("ok"):
            self.note = t("fix_done")
        elif result.get("reason") == "running":
            self.note = t("fix_needs_close")
        else:
            self.note = t("fix_failed", error=result.get("error")
                          or result.get("reason", ""))
        self._render(force=True)

    def _card(self, master, bg: str, border: str, accent: str | None = None):
        frame = tk.Frame(master, bg=bg, highlightbackground=border,
                         highlightthickness=1)
        if accent:
            tk.Frame(frame, bg=accent, width=2).pack(side="left", fill="y")
        inner = tk.Frame(frame, bg=bg)
        inner.pack(side="left", fill="both", expand=True)
        return frame, inner

    def _render_group(self, group: str, members: list[dict]):
        lead = max(members, key=lambda sensor: sensor["fraction"])
        outer, card = self._card(self.content, CARD, BORDER, heat_color(lead))
        outer.pack(fill="x", pady=3)

        header = tk.Frame(card, bg=CARD)
        header.pack(fill="x", padx=10, pady=(6, 2))
        tk.Label(header, text=t(group).upper(), bg=CARD, fg=DIM,
                 font=F_GROUP).pack(side="left")

        for sensor in members:
            self._render_row(card, sensor, CARD)
        tk.Frame(card, bg=CARD, height=6).pack()

    def _render_row(self, master, sensor: dict, bg: str, tight: bool = False):
        line = tk.Frame(master, bg=bg)
        line.pack(fill="x", padx=10 if not tight else 8, pady=1)

        # A drive's name is its model — "Lexar SSD NM620 1TB" — and letting it
        # set the column width would push the meters off a narrow widget. The
        # column is as wide as the longest name that fits the cap; anything
        # longer is cut, and the hover tip carries it in full.
        full = display_name(sensor)
        cap = LABEL_CHARS_TIGHT if tight else LABEL_CHARS
        shown = full if len(full) <= cap else full[:cap - 1] + "…"
        name = tk.Label(line, text=shown, bg=bg, fg=MUTED,
                        font=F_TINY if tight else F_SMALL,
                        width=min(self._label_width, cap), anchor="w")
        name.pack(side="left")
        Tooltip(name, lambda key=sensor["id"], text=full: self._row_tip(key, text))

        colour = heat_color(sensor)
        value = tk.Label(line, text=reading(sensor["value"]), bg=bg, fg=colour,
                         font=F_MONO if tight else F_VALUE, width=5, anchor="e")
        value.pack(side="right")

        bar = Bar(line, width=50 if tight else 90, height=7 if tight else 8, bg=bg)
        bar.pack(side="left", fill="x", expand=True, padx=(0, 7))
        bar.set(sensor["fraction"], colour,
                sensor.get("peak_fraction") if config.get("track_peaks") else None)

    def _refresh_extras(self):
        """The footer line: where the numbers come from, and what else is in the block."""
        if self.compact:
            return
        extras = self.state.get("extras") or {}
        parts = []
        if "SCPUCLK" in extras:
            parts.append(f"{extras['SCPUCLK']:.0f} MHz")
        if "SCPUUTI" in extras:
            parts.append(f"{extras['SCPUUTI']:.0f}%")
        if "FCPU" in extras:
            parts.append(f"{extras['FCPU']:.0f} RPM")
        with contextlib.suppress(tk.TclError):
            self.extras_label.configure(text="  ·  ".join(parts))
            source = self.state.get("source")
            label = {"shm": t("source_shm"), "registry": t("source_registry")}.get(source)
            self.status.configure(text=label or "")

    # ── compact ─────────────────────────────────────────────────────────────
    def _render_compact(self, temperatures: list[dict]):
        outer, box = self._card(self.content, CARD_ACTIVE,
                                mix(BORDER, ACCENT, 0.4), ACCENT)
        outer.pack(fill="both", expand=True, pady=(2, 2))
        tk.Frame(box, bg=CARD_ACTIVE, height=4).pack()
        for sensor in temperatures:
            self._render_row(box, sensor, CARD_ACTIVE, tight=True)
        tk.Frame(box, bg=CARD_ACTIVE, height=4).pack()

        back = tk.Label(box, text=t("expand_all"), bg=CARD_ACTIVE, fg=DIM,
                        font=F_TINY, cursor="hand2")
        back.pack(anchor="e", padx=8, pady=(0, 4))
        back.bind("<Button-1>", lambda _e: self._toggle_compact())
        back.bind("<Enter>", lambda e: e.widget.configure(fg=ACCENT))
        back.bind("<Leave>", lambda e: e.widget.configure(fg=DIM))

    # ── geometry ────────────────────────────────────────────────────────────
    def _fit(self):
        self.root.update_idletasks()
        x, y = self.root.winfo_x(), self.root.winfo_y()
        wanted = self.content.winfo_reqwidth() + 16
        chosen = self.compact_size if self.compact else None
        if chosen:
            width = chosen[0]
        elif self.compact:
            width = max(self.root.winfo_reqwidth(), wanted, COMPACT_WIDTH)
        else:
            width = max(self.root.winfo_reqwidth(), wanted, MIN_WIDTH, self._width)
            self._width = width

        self.viewport.configure(height=1)
        self.root.update_idletasks()
        furniture = self.root.winfo_reqheight() - 1
        listing = self.content.winfo_reqheight()
        try:
            _left, top, _right, bottom = screens.work_area(x, y, width,
                                                           listing + furniture)
            room = bottom - top - 16
        except OSError:
            room = listing + furniture

        visible = (max(chosen[1] - furniture, 40) if chosen
                   else max(min(listing, room - furniture), 60))
        self._scrollable = visible < listing
        self.viewport.configure(height=visible, scrollregion=(0, 0, width, listing))
        if not self._scrollable:
            self.viewport.yview_moveto(0)
        self.root.update_idletasks()
        self._draw_thumb()
        height = furniture + visible

        resized = (width, height) != self._shape
        if resized:
            if self._shape != (0, 0) and not self._restored:
                x, y = screens.anchored(x, y, *self._shape, width, height)
            x, y = screens.fit(x, y, width, height)
            self._restored = False
            self.ui_state[self._position_key()] = f"+{x}+{y}"
            self.ui_state["geometry"] = f"+{x}+{y}"

        self.root.geometry(f"{width}x{height}+{x}+{y}")
        if resized:
            self._shape = (width, height)
            self.root.update_idletasks()
            chrome.round_window(self.root.winfo_id(), width, height, CORNER_RADIUS)

    def _on_wheel(self, event):
        if not self._scrollable:
            return
        with contextlib.suppress(tk.TclError):
            self.viewport.yview_scroll(-1 if event.delta > 0 else 1, "units")
            self._draw_thumb()

    def _draw_thumb(self):
        with contextlib.suppress(tk.TclError):
            self.viewport.delete("thumb")
            if not self._scrollable:
                return
            first, last = self.viewport.yview()
            height = self.viewport.winfo_height()
            width = self.viewport.winfo_width()
            self.viewport.create_rectangle(width - 3, round(first * height) + 1,
                                           width - 1, round(last * height) - 1,
                                           fill=mix(BG, ACCENT, 0.45), outline="",
                                           tags="thumb")

    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.mainloop()


def main() -> int:
    lock = Singleton()
    if not lock.acquire():
        Singleton.poke()  # already running — surface that window instead
        return 0
    widget = Widget()
    lock.on_raise = widget.raise_window
    widget.run()
    return 0
