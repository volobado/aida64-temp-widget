"""
Command line entry point.

    aida-temps                 open the widget
    aida-temps status          every temperature AIDA64 exports, once
    aida-temps watch [N]       the same, redrawn every N seconds (default 2)
    aida-temps setup           switch AIDA64's sensor export on and hide AIDA64
      --autostart              also start AIDA64 at logon, elevated, no prompt
      --no-autostart           remove that scheduled task
      --show-aida              leave AIDA64's window and tray icon alone
    aida-temps hide            start AIDA64 if needed, then put its window away
    aida-temps doctor          check every assumption and report what drifted
    aida-temps version
"""

from __future__ import annotations

import sys
import time

from . import VERIFIED_AIDA_VERSION, __version__


def _can_print(text: str) -> bool:
    """Whether this console can render a glyph — cp1251 cannot render a block."""
    encoding = getattr(sys.stdout, "encoding", None) or "ascii"
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


_BLOCKS = ("█", "·") if _can_print("█·") else ("#", ".")


def _bar(fraction: float, width: int = 22) -> str:
    filled = round(max(0.0, min(1.0, fraction)) * width)
    return _BLOCKS[0] * filled + _BLOCKS[1] * (width - filled)


def _explain(error: str) -> str:
    return {
        "not_running": "AIDA64 is not running. Start it and the readings appear.",
        "export_off": "AIDA64's sensor export is off. Run `aida-temps setup`.",
        "no_data": "AIDA64 is running but publishing nothing. Run `aida-temps setup`.",
        "no_temperatures": "The export carries no temperatures. Run `aida-temps setup`.",
    }.get(error, f"No readings: {error}")


def _lines() -> tuple[list[str], int]:
    from . import sensors

    state = sensors.collect()
    if not state["ok"]:
        return [_explain(state.get("error") or "no_data")], 1

    unit = sensors.unit_symbol()
    rows = []
    for group, members in sensors.grouped(state["temperatures"]):
        rows.append(group.upper())
        for sensor in members:
            floor, warn, danger, ceiling = sensor["scale"]
            rows.append(f"  {sensor['label']:<22} {_bar(sensor['fraction'])} "
                        f"{sensors.display(sensor['value']):5.0f} {unit}   "
                        f"[{floor}–{warn}–{danger}–{ceiling}]  {sensor['heat']}")
    extras = state.get("extras") or {}
    if extras.get("SCPUCLK"):
        rows.append(f"\nCPU {extras['SCPUCLK']:.0f} MHz"
                    + (f"  ·  load {extras['SCPUUTI']:.0f}%" if "SCPUUTI" in extras else ""))
    rows.append(f"source: {state['source']}")
    return rows, 0


def _print_status() -> int:
    rows, code = _lines()
    print("\n".join(rows))
    return code


def _watch(argv: list[str]) -> int:
    period = float(argv[0]) if argv and argv[0].replace(".", "", 1).isdigit() else 2.0
    try:
        while True:
            rows, _code = _lines()
            print("\033[2J\033[H" + "\n".join(rows), flush=True)
            time.sleep(period)
    except KeyboardInterrupt:
        return 0


def _setup(argv: list[str]) -> int:
    from . import aida

    if "--no-autostart" in argv:
        result = aida.remove_autostart()
        print("Autostart task removed." if result["ok"]
              else f"Could not remove it: {result.get('error', result['reason'])}")
        return 0 if result["ok"] else 1

    exe = aida.exe_path()
    if not exe:
        print("AIDA64 was not found. Set \"aida_exe\" in ~/.aida-temps/config.json.")
        return 1
    print(f"AIDA64: {exe}")

    result = aida.enable_export(quiet="--show-aida" not in argv)
    if not result["ok"]:
        if result["reason"] == "running":
            print("AIDA64 is running, and " + ", ".join(result["pending"])
                  + " still need setting.\nClose it first: it rewrites aida64.ini on "
                    "exit,\nwhich would undo these settings the moment it quits.")
        else:
            print(f"Could not write aida64.ini: {result.get('error', result['reason'])}")
    elif result["changed"]:
        print("Enabled in aida64.ini: " + ", ".join(result["changed"]))
        print(f"Backup: {result.get('backup')}")
    else:
        print("The export was already configured.")

    if "--show-aida" not in argv:
        hidden = aida.hide_tray_icon()
        print("AIDA64's tray icon moved under the chevron."
              if hidden["ok"] and hidden["entries"]
              else "AIDA64 has no tray icon on record yet; it will appear under the\n"
                   "chevron by default anyway.")

    # Independent of the ini: asked for, so done, whatever the settings did.
    if "--autostart" in argv:
        task = aida.install_autostart()
        print(f"Autostart task \"{aida.TASK_NAME}\" created." if task["ok"]
              else f"Could not create the task: {task.get('error', task['reason'])}")
        if not task["ok"]:
            return 1
    if not aida.is_running():
        print("Start AIDA64 and the widget fills itself in.")
    return 0 if result["ok"] else 1


def _doctor() -> int:
    from . import aida, config, sensors

    def mark(ok: bool | None) -> str:
        return {True: "ok  ", False: "FAIL", None: "--  "}[ok]

    exe = aida.exe_path()
    print(f"aida-temps {__version__} (verified against AIDA64 {VERIFIED_AIDA_VERSION})")
    print(f"[{mark(bool(exe))}] AIDA64 installed          {exe or 'not found'}")
    running = aida.is_running()
    print(f"[{mark(running)}] AIDA64 running")

    state = aida.export_state()
    print(f"[{mark(state['readable'])}] aida64.ini readable       {state['ini'] or '-'}")
    print(f"[{mark(state['shared_memory'])}] shared memory export")
    print(f"[{mark(state['registry'])}] registry export")
    print(f"[{mark(bool(state['temperatures']))}] temperatures exported     "
          f"{len(state['temperatures'])} of {len(state['items'])} items")

    payload = sensors.read_shared_memory()
    print(f"[{mark(payload is not None)}] shared memory readable    "
          f"{len(payload or '')} bytes as {config.get('shared_memory')}")
    registry = sensors.read_registry()
    print(f"[{mark(registry is not None)}] registry readable         "
          f"{len(registry or [])} values")

    readings = sensors.collect()
    print(f"[{mark(readings['ok'])}] readings                  "
          f"{len(readings['temperatures'])} temperatures"
          + (f" ({readings['error']})" if readings.get("error") else ""))
    print(f"[{mark(aida.autostart_installed())}] AIDA64 autostart task     "
          f"\"{aida.TASK_NAME}\"")
    return 0 if readings["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    command = argv[0] if argv else "widget"

    if command in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if command in ("-V", "--version", "version"):
        print(f"aida-temps {__version__} "
              f"(verified against AIDA64 {VERIFIED_AIDA_VERSION})")
        return 0
    if command == "status":
        return _print_status()
    if command == "watch":
        return _watch(argv[1:])
    if command == "setup":
        return _setup(argv[1:])
    if command == "hide":
        from . import aida
        aida.launch(hidden=False)
        print("AIDA64 put away." if aida.tuck_away()
              else "AIDA64 did not show a window to put away.")
        return 0
    if command == "doctor":
        return _doctor()
    if command == "widget":
        from . import ui
        return ui.main()

    print(f"unknown command: {command}\n", file=sys.stderr)
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
