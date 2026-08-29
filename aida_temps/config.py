"""
Paths, defaults and user overrides.

Everything AIDA64 could plausibly rename — the shared-memory block, the
registry key, the sensor identifiers — lives here and can be overridden in
`~/.aida-temps/config.json` without touching code.

Example `~/.aida-temps/config.json`:

    {
      "refresh_seconds": 1,
      "language": "en",
      "hide": ["TCPUDIO"],
      "scales": {"TGPU1": [30, 75, 88, 100]}
    }
"""

from __future__ import annotations

import contextlib
import json
import os
from typing import Any

DATA_DIR = os.path.join(os.path.expanduser("~"), ".aida-temps")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
UI_FILE = os.path.join(DATA_DIR, "ui.json")

DEFAULTS: dict[str, Any] = {
    # Where AIDA64 publishes its readings. Both are switched on in AIDA64's
    # Preferences → Hardware Monitoring → External Applications; `aida-temps
    # setup` can tick them without opening the window.
    "shared_memory": "AIDA64_SensorValues",
    "registry_key": r"Software\FinalWire\AIDA64\SensorValues",
    "aida_exe": "",              # empty: look in the usual places

    # AIDA64 refreshes the export once a second by default, so asking more
    # often than that only re-reads the same bytes.
    "refresh_seconds": 1.0,

    # Sensors. Empty `show` means every temperature AIDA64 exports, in AIDA64's
    # own order; `hide` drops individual identifiers out of that.
    "show": [],
    "hide": [],
    "unit": "C",                 # "C" or "F"

    # Renaming, by sensor id: {"THDD1": "PNY"}. A drive reports its model, and
    # a model number is longer than a row of a widget this size.
    "labels": {},

    # Per-sensor scale overrides: [floor, warn, danger, ceiling] in °C. The
    # built-in scales are in `sensors.py` and cover CPU, GPU and drives.
    "scales": {},

    # A row remembers the highest reading of this session and marks it on the
    # meter — the number a temperature widget is usually bought for.
    "track_peaks": True,
    "history_minutes": 30,

    # UI. Empty language follows the Windows display language.
    "language": "",
    "effects": True,
}

_cache: dict[str, Any] | None = None


def ensure_data_dir() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)


def read_json(path: str, fallback: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return fallback


def write_json(path: str, payload: Any) -> None:
    ensure_data_dir()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    with contextlib.suppress(OSError):
        os.replace(tmp, path)


def load() -> dict[str, Any]:
    """Defaults merged with the user's overrides. Cached for the process."""
    global _cache
    if _cache is not None:
        return _cache
    values = dict(DEFAULTS)
    stored = read_json(CONFIG_FILE)
    if isinstance(stored, dict):
        values.update(stored)
    _cache = values
    return values


def get(key: str, default: Any = None) -> Any:
    return load().get(key, DEFAULTS.get(key, default))


def set_values(**changes: Any) -> dict[str, Any]:
    """Write overrides to `config.json`, keeping whatever else is in there."""
    stored = read_json(CONFIG_FILE)
    stored = dict(stored) if isinstance(stored, dict) else {}
    stored.update(changes)
    write_json(CONFIG_FILE, stored)
    global _cache
    _cache = None
    return stored
