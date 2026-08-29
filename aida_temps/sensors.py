"""
Reading AIDA64's sensor export.

AIDA64 publishes the readings it has already taken in two places, and this
module prefers the first:

  * a named shared-memory block (`AIDA64_SensorValues` by default) holding one
    flat XML-ish string — microseconds to read, no disk, no registry;
  * `HKCU\\Software\\FinalWire\\AIDA64\\SensorValues`, the same values as
    `Label.<ID>` / `Value.<ID>` pairs, used when the block is missing.

Both exist only while AIDA64 is running, which is the honest way to tell the
difference between "the machine is cool" and "nobody is measuring": no block,
no numbers, and the widget says so instead of showing a stale 38 °C.

The payload looks like this, all on one line:

    <sys><id>SCPUCLK</id><label>CPU Clock</label><value>3148</value></sys>
    <temp><id>TCPU</id><label>CPU</label><value>60</value></temp>
    <temp><id>THDD1</id><label>PNY CS3030 1TB SSD</label><value>28</value></temp>
"""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes

from . import config

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenFileMappingW.restype = wintypes.HANDLE
_kernel32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.MapViewOfFile.restype = ctypes.c_void_p
_kernel32.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                    wintypes.DWORD, ctypes.c_size_t]
_kernel32.UnmapViewOfFile.restype = wintypes.BOOL
_kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

FILE_MAP_READ = 0x0004


class _MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


_kernel32.VirtualQuery.restype = ctypes.c_size_t
_kernel32.VirtualQuery.argtypes = [ctypes.c_void_p,
                                   ctypes.POINTER(_MEMORY_BASIC_INFORMATION),
                                   ctypes.c_size_t]

ENTRY = re.compile(
    r"<(?P<kind>sys|temp|fan|duty|volt|curr|pwr)>"
    r"<id>(?P<id>[^<]*)</id>"
    r"<label>(?P<label>[^<]*)</label>"
    r"<value>(?P<value>[^<]*)</value>"
    r"</(?P=kind)>")


# ─── the scales a reading is judged against ─────────────────────────────────
#
# floor, warn, danger, ceiling — all °C. The floor is where the meter starts
# filling: a bar that begins at 0 °C spends its first third on temperatures no
# computer ever reaches, and every sensor then looks identical and cold.
SCALES: dict[str, tuple[int, int, int, int]] = {
    "cpu":   (30, 75, 90, 100),
    "gpu":   (30, 80, 92, 105),
    "drive": (25, 55, 65, 80),
    "board": (25, 60, 75, 90),
    "other": (25, 60, 75, 90),
}

# Which scale an identifier belongs to. Order matters: the first prefix that
# matches wins, so TCPUPKG is a CPU before T is anything.
FAMILIES: tuple[tuple[str, str], ...] = (
    ("TCPU", "cpu"), ("TCC-", "cpu"),
    ("TGPU", "gpu"),
    ("THDD", "drive"), ("TSSD", "drive"), ("TNVME", "drive"),
    ("TMOBO", "board"), ("TPCH", "board"), ("TVRM", "board"),
    ("TCHIP", "board"), ("TAMBIENT", "board"), ("TPWRSUP", "board"),
)


def family(sensor_id: str) -> str:
    for prefix, name in FAMILIES:
        if sensor_id.startswith(prefix):
            return name
    return "other"


def scale(sensor_id: str) -> tuple[int, int, int, int]:
    """The scale for one sensor: a per-id override, else its family's."""
    override = (config.get("scales") or {}).get(sensor_id)
    if isinstance(override, (list, tuple)) and len(override) == 4:
        try:
            return tuple(int(value) for value in override)  # type: ignore[return-value]
        except (TypeError, ValueError):
            pass
    return SCALES.get(family(sensor_id), SCALES["other"])


def fraction(sensor_id: str, celsius: float) -> float:
    floor, _warn, _danger, ceiling = scale(sensor_id)
    if ceiling <= floor:
        return 0.0
    return max(0.0, min(1.0, (celsius - floor) / (ceiling - floor)))


def heat(sensor_id: str, celsius: float) -> str:
    """How alarming this reading is: "cool", "warm", "hot" or "critical"."""
    floor, warn, danger, _ceiling = scale(sensor_id)
    if celsius >= danger:
        return "critical"
    if celsius >= warn:
        return "hot"
    if celsius >= (floor + warn) / 2:
        return "warm"
    return "cool"


# ─── reading the export ─────────────────────────────────────────────────────
def read_shared_memory() -> str | None:
    """The raw payload, or None when AIDA64 is not publishing one."""
    name = str(config.get("shared_memory") or "AIDA64_SensorValues")
    handle = _kernel32.OpenFileMappingW(FILE_MAP_READ, False, name)
    if not handle:
        return None
    address = None
    try:
        address = _kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, 0)
        if not address:
            return None
        # The block is exactly as big as AIDA64 made it — reading a fixed
        # 64 KB past its end is an access violation, not a short read.
        info = _MEMORY_BASIC_INFORMATION()
        if not _kernel32.VirtualQuery(ctypes.c_void_p(address), ctypes.byref(info),
                                      ctypes.sizeof(info)):
            return None
        raw = ctypes.string_at(address, info.RegionSize)
        return raw.split(b"\x00", 1)[0].decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        if address:
            _kernel32.UnmapViewOfFile(ctypes.c_void_p(address))
        _kernel32.CloseHandle(handle)


def read_registry() -> list[dict] | None:
    """
    The registry mirror, for when shared memory is off but this one is on.

    It carries no categories — only `Label.<ID>` and `Value.<ID>` — so the kind
    is taken from the identifier's first letter, the same way AIDA64 names them.
    """
    import winreg

    key_path = str(config.get("registry_key"))
    letters = {"T": "temp", "F": "fan", "D": "duty", "V": "volt", "C": "curr",
               "P": "pwr", "S": "sys"}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            count = winreg.QueryInfoKey(key)[1]
            values: dict[str, str] = {}
            for index in range(count):
                name, value, _kind = winreg.EnumValue(key, index)
                values[name] = str(value)
    except OSError:
        return None
    if not values:
        return None

    entries = []
    for name, value in values.items():
        if not name.startswith("Value."):
            continue
        sensor_id = name[len("Value."):]
        entries.append({
            "kind": letters.get(sensor_id[:1], "sys"),
            "id": sensor_id,
            "label": values.get("Label." + sensor_id, sensor_id),
            "raw": value,
        })
    return entries


def parse(payload: str) -> list[dict]:
    return [{"kind": match["kind"], "id": match["id"], "label": match["label"],
             "raw": match["value"]}
            for match in ENTRY.finditer(payload)]


def _number(raw: str) -> float | None:
    try:
        return float(raw.strip().replace(",", "."))
    except (AttributeError, ValueError):
        return None


def _selected(sensor_id: str) -> bool:
    show = [str(item).upper() for item in (config.get("show") or [])]
    hide = [str(item).upper() for item in (config.get("hide") or [])]
    upper = sensor_id.upper()
    if upper in hide:
        return False
    return not show or upper in show


def collect() -> dict:
    """
    Everything the widget needs for one frame.

    Never raises: a monitor that disappears when the thing it monitors hiccups
    is worse than one that says "AIDA64 is not running".

        {"ok": bool, "error": str|None, "source": "shm"|"registry"|None,
         "temperatures": [{"id", "label", "value", "family", ...}],
         "extras": {"SCPUCLK": 3148.0, ...}}
    """
    source = None
    entries: list[dict] | None = None

    payload = read_shared_memory()
    if payload:
        entries, source = parse(payload), "shm"
    if not entries:
        entries = read_registry()
        source = "registry" if entries else None

    if not entries:
        from . import aida
        if not aida.is_running():
            return _empty("not_running")
        state = aida.export_state()
        if state.get("readable") and not (state.get("shared_memory")
                                          or state.get("registry")):
            return _empty("export_off")
        return _empty("no_data")

    temperatures = []
    extras: dict[str, float] = {}
    for entry in entries:
        value = _number(entry["raw"])
        if value is None:
            continue
        if entry["kind"] == "temp":
            if not _selected(entry["id"]):
                continue
            temperatures.append({
                "id": entry["id"],
                "label": entry["label"],
                "value": value,
                "family": family(entry["id"]),
                "fraction": fraction(entry["id"], value),
                "heat": heat(entry["id"], value),
                "scale": scale(entry["id"]),
            })
        else:
            extras[entry["id"]] = value

    if not temperatures:
        return {"ok": False, "error": "no_temperatures", "source": source,
                "temperatures": [], "extras": extras}
    return {"ok": True, "error": None, "source": source,
            "temperatures": temperatures, "extras": extras}


def _empty(error: str) -> dict:
    return {"ok": False, "error": error, "source": None,
            "temperatures": [], "extras": {}}


# ─── presentation helpers ───────────────────────────────────────────────────
def fahrenheit() -> bool:
    return str(config.get("unit") or "C").upper().startswith("F")


def display(celsius: float) -> float:
    return celsius * 9 / 5 + 32 if fahrenheit() else celsius


def unit_symbol() -> str:
    return "°F" if fahrenheit() else "°C"


FAMILY_ORDER = ("cpu", "gpu", "board", "drive", "other")


def grouped(temperatures: list[dict]) -> list[tuple[str, list[dict]]]:
    """AIDA64's own order, gathered into families and kept stable."""
    buckets: dict[str, list[dict]] = {}
    for sensor in temperatures:
        buckets.setdefault(sensor["family"], []).append(sensor)
    return [(name, buckets[name]) for name in FAMILY_ORDER if name in buckets]


def hottest(temperatures: list[dict]) -> dict | None:
    """The sensor closest to its own ceiling — not the highest number.

    A drive at 60 °C is in more trouble than a CPU at 70 °C, and a widget that
    ranks by the raw reading would put the CPU in the tray icon every time.
    """
    return max(temperatures, key=lambda sensor: sensor["fraction"], default=None)
