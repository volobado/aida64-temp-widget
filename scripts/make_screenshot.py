"""
Render the widget with fabricated readings and capture the docs screenshots.

Documentation must never carry somebody's real machine — a screenshot from a
live install names their drives — and a picture taken at a random moment shows
a cold, idle computer where every bar is the same colour. Fabricated readings
fix both: the drives are generic, and the machine in the picture is under load,
which is the state the widget exists for.

    python scripts/make_screenshot.py             docs/screenshot.png
    python scripts/make_screenshot.py --compact   docs/screenshot-compact.png
    python scripts/make_screenshot.py --offline   docs/screenshot-offline.png

`--lang ru` renders the same picture in Russian. The default is English
whatever the machine's display language is: these end up in a README.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
import time
import zlib
from ctypes import wintypes

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

OUTPUT = os.path.join(REPO, "docs", "screenshot.png")
COMPACT_OUTPUT = os.path.join(REPO, "docs", "screenshot-compact.png")
OFFLINE_OUTPUT = os.path.join(REPO, "docs", "screenshot-offline.png")
WINDOW_X, WINDOW_Y = 120, 120

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
_user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
PW_RENDERFULLCONTENT = 2


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _png(width: int, height: int, rows: list[bytes], path: str) -> None:
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n"
                 + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(raw, 9))
                 + chunk(b"IEND", b""))


def capture(hwnd: int, path: str) -> tuple[int, int]:
    """
    PrintWindow into a DIB, written out as a PNG by hand.

    Not a screen grab: the window asks itself to paint, so the picture is right
    whatever is on top of it, and the coordinates come from the same process as
    the window — which is what keeps the frame correct above 100 % scaling.
    """
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width < 100 or height < 60:
        raise RuntimeError(f"window not ready: {width}x{height}")

    info = _BITMAPINFO()
    info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    info.bmiHeader.biWidth = width
    info.bmiHeader.biHeight = -height  # top-down
    info.bmiHeader.biPlanes = 1
    info.bmiHeader.biBitCount = 32

    screen = _user32.GetDC(hwnd)
    memory = _gdi32.CreateCompatibleDC(screen)
    bits = ctypes.c_void_p()
    bitmap = _gdi32.CreateDIBSection(screen, ctypes.byref(info), 0,
                                     ctypes.byref(bits), None, 0)
    _gdi32.SelectObject(memory, bitmap)
    if not _user32.PrintWindow(hwnd, memory, PW_RENDERFULLCONTENT):
        raise RuntimeError("PrintWindow failed")

    buffer = (ctypes.c_char * (width * height * 4)).from_address(bits.value)
    rows = []
    for y in range(height):
        line = buffer[y * width * 4:(y + 1) * width * 4]
        rows.append(bytes(b for x in range(width)
                          for b in (line[x * 4 + 2], line[x * 4 + 1], line[x * 4])))
    _png(width, height, rows, path)

    _gdi32.DeleteObject(bitmap)
    _gdi32.DeleteDC(memory)
    _user32.ReleaseDC(hwnd, screen)
    return width, height


# A machine an hour into something demanding: the processor near its warning,
# the graphics card working, one drive warm and one cool.
READINGS = [
    ("TCPU", "CPU", 78.0, 91.0),
    ("TCPUDIO", "CPU Diode", 77.0, 90.0),
    ("TGPU1", "GPU1", 71.0, 74.0),
    ("TGPU1HOT", "GPU1 Hotspot", 83.0, 88.0),
    ("TGPU2", "GPU2", 46.0, 52.0),
    ("THDD1", "Example NVMe 1TB", 52.0, 58.0),
    ("THDD2", "Example SSD 2TB", 34.0, 36.0),
]


def state() -> dict:
    from aida_temps import sensors

    temperatures = []
    for sensor_id, label, value, _peak in READINGS:
        temperatures.append({
            "id": sensor_id, "label": label, "value": value,
            "family": sensors.family(sensor_id),
            "fraction": sensors.fraction(sensor_id, value),
            "heat": sensors.heat(sensor_id, value),
            "scale": sensors.scale(sensor_id),
        })
    return {"ok": True, "error": None, "source": "shm",
            "temperatures": temperatures,
            "extras": {"SCPUCLK": 4425.0, "SCPUUTI": 96.0}}


def main(argv: list[str] | None = None) -> int:
    from aida_temps import aida, config, i18n, sensors, ui

    argv = argv if argv is not None else sys.argv[1:]
    compact = "--compact" in argv
    offline = "--offline" in argv
    output = (OFFLINE_OUTPUT if offline
              else COMPACT_OUTPUT if compact else OUTPUT)
    language = argv[argv.index("--lang") + 1] if "--lang" in argv else "en"

    # Isolated from a real install: no shared singleton port, no writing the
    # fabricated layout into the user's ui.json, and no reading of this
    # machine's actual sensors — the poll itself is what gets replaced.
    #
    # The settings are reset to their defaults too, and that is not tidiness:
    # `labels` renames sensors, and a maintainer's own renaming would put the
    # model number of their drive into the project's README.
    config._cache = dict(config.DEFAULTS)
    i18n._lang = language
    ui.SINGLETON_PORT = 52799
    sensors.collect = (lambda: {"ok": False, "error": "not_running", "source": None,
                                "temperatures": [], "extras": {}}) if offline else state
    if offline:
        aida.is_running = lambda: False
    config.write_json = lambda *args, **kwargs: None
    real_read_json = config.read_json
    config.read_json = lambda path, fallback=None: (
        {"geometry": f"+{WINDOW_X}+{WINDOW_Y}", "pinned": True, "compact": compact,
         "tray_hint_shown": True}
        if path == config.UI_FILE else real_read_json(path, fallback))

    widget = ui.Widget()
    # The peaks are a session's memory, and a fresh process has none; the
    # picture is of a widget that has been open a while, so it gets some.
    widget.peaks = {sensor_id: peak for sensor_id, _label, _value, peak in READINGS}
    widget._poll()  # re-reads the fabricated state, now with those peaks in hand
    for _ in range(5):
        widget.root.update()
        time.sleep(0.15)

    os.makedirs(os.path.dirname(output), exist_ok=True)
    try:
        size = capture(int(widget.root.winfo_id()), output)
    except (RuntimeError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        widget._close()  # takes the temporary tray icon down with it

    print(f"saved {output} ({size[0]}x{size[1]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
