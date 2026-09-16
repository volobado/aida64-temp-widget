<div align="center">

# Lagrange - AIDA64 Temps

**The temperatures, not the toolbox.**

A Windows desktop widget showing the **CPU, GPU and drive temperatures that
AIDA64 already measures**, without AIDA64's window anywhere on screen. It sits
on top of your work, shrinks to a strip when you want it out of the way, and
folds into the tray as a gauge you can read at a glance. Every meter is scaled
to what that particular sensor can stand, and the colour of a row *is* the
reading, so an overheating machine looks overheated from across the room.

![Lagrange - AIDA64 Temps](docs/screenshot.png)

</div>

<div align="center">
<sub>

CPU temperature · GPU temperature · SSD temperature · AIDA64 shared memory ·
hardware monitoring · desktop widget · tray gauge · Windows

</sub>
</div>

---

## Why

AIDA64 is an excellent sensor stack wrapped in a hardware-analysis suite. If
all you want is to keep an eye on seven numbers, your options are its
SensorPanel, which is a skinning project, or its main window, which is a
tree view of your entire machine parked in the taskbar.

Meanwhile, the widgets that do exist read the hardware themselves. That is the
part worth avoiding: two programs taking an SMBus or a drive's SMART page in
turns is how monitoring tools produce readings that flicker, or stalls that
don't.

So this reads AIDA64's own export instead:

- **AIDA64 publishes what it has already measured.** With *External
  Applications* switched on it writes the selected sensors, once a second, into
  a named shared-memory block. Reading it is a `memcpy` of about a kilobyte.
  Nothing here touches your hardware.
- **The numbers are AIDA64's, exactly.** Same sensors, same calibration, same
  drive names. If the widget and the Sensor page ever disagree, that is a bug
  here, not a second opinion.
- **When AIDA64 is not running, it says so.** The block exists only while
  AIDA64 does. A monitor showing an hour-old 38 °C in the same font as a live
  one is worse than a monitor showing nothing.

## What you get

| | |
|---|---|
| **Its own scale per sensor** | 60 °C is an idle afternoon for a processor and a warning for an SSD. Meters fill against `[floor, warn, danger, ceiling]` for that sensor, not against a shared percentage. |
| **Colour as the reading** | A continuous ramp — steel, rose, red, blaze — so a processor climbing through the seventies is visibly climbing, not sitting on one shade until it crosses a line. |
| **Session peaks** | A tick left standing at the highest reading since the widget opened. The game that ended an hour ago is still on the meter. |
| **Hover for the rest** | Full sensor name, and min / avg / max over the last half hour. |
| **Tray gauge** | A ring filled by whichever sensor is nearest *its own* ceiling, coloured by how hot that is. A drive at 60 °C outranks a CPU at 70 °C, because it should. |
| **Compact mode** | The same rows, tighter and resizable, with its own remembered position. |
| **AIDA64 out of sight** | No splash, no window, no taskbar button, tray icon under the chevron. See below. |

<div align="center">

![Compact](docs/screenshot-compact.png)
&nbsp;&nbsp;
![AIDA64 not running](docs/screenshot-offline.png)

<sub>Compact mode, and what it says when the sensors have stopped.</sub>

</div>

The interface follows your Windows display language (English and Russian ship
in the box) and can be pinned with `"language"`.

## Requirements

- **Windows 10 or 11.** The window shaping, the tray icon and the shared-memory
  read are all Win32.
- **AIDA64 Extreme, Engineer or Business**, running. *External Applications* is
  an Extreme-and-up feature; AIDA64 Free does not have the page. Developed
  against 6.85, and the format it writes has been stable for years.
- **Python 3.10+**, standard library only. No third-party packages, on purpose:
  a monitor that breaks because of somebody else's release is not doing its job.

## Install

```bash
git clone https://github.com/volobado/aida64-temp-widget
cd aida64-temp-widget

python -m aida_temps setup --autostart   # AIDA64: export on, window hidden, starts at logon
python -m aida_temps widget              # or: pythonw scripts\widget_entry.py
```

`setup` needs AIDA64 closed for the settings it writes (see below); it tells you
if it is not. `pip install -e .` adds the `aida-temps` and `aida-temps-widget`
commands, but nothing needs installing for the widget itself — `pythonw
scripts\widget_entry.py` is the whole thing.

To put the widget on the desktop and into `shell:startup`, with the tray icon
as its icon:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_shortcuts.ps1
```

`-NoStartup` makes the desktop shortcut only, `-Python` points at a particular
`pythonw.exe`.

### Building an executable yourself

```bash
pip install pyinstaller
python scripts/build_exe.py            # one file:  dist/AIDA64 Temps.exe
python scripts/build_exe.py --onedir   # a folder, which starts faster
```

PyInstaller is a build-time tool only — the widget still imports nothing but
the standard library. The single file is one download that runs from anywhere
but unpacks itself into `%TEMP%` on every start, which costs about a second;
the folder build has nothing to unpack. On a machine that has Python already,
running from source is faster than either.

## Use

- **Drag** the title bar to move it. **📌** keeps it above other windows.
- **▭** switches to compact mode; drag its edges to resize. Full and compact
  remember separate positions, so switching back and forth does not walk the
  window across the desk.
- **▁** hides it to the tray. Click the tray icon to bring it back, right-click
  for the menu.
- **⟲** in the footer forgets the session peaks and starts collecting them
  again.
- **Hover a sensor name** for its full name and its min / avg / max.

### Command line

```
aida-temps                 open the widget
aida-temps status          every temperature AIDA64 exports, once
aida-temps watch [N]       the same, redrawn every N seconds (default 2)
aida-temps setup           switch the export on, and get AIDA64 out of sight
                             --autostart      start AIDA64 at logon, elevated, no prompt
                             --no-autostart   remove that scheduled task
                             --show-aida      leave AIDA64's window and icon alone
aida-temps hide            start AIDA64 if needed, then put its window away
aida-temps doctor          check every assumption and report what drifted
```

`doctor` is the one to run when the widget is empty. It walks the whole chain —
installed, running, ini readable, both exports enabled, temperatures selected,
block readable, readings parsed — and marks the link that broke:

```
[ok  ] AIDA64 installed          C:\Program Files (x86)\AIDA64\aida64.exe
[ok  ] AIDA64 running
[ok  ] aida64.ini readable       C:\Program Files (x86)\AIDA64\aida64.ini
[ok  ] shared memory export
[ok  ] registry export
[ok  ] temperatures exported     26 of 43 items
[ok  ] shared memory readable    1566 bytes as AIDA64_SensorValues
[ok  ] registry readable         22 values
[ok  ] readings                  7 temperatures
[ok  ] AIDA64 autostart task     "AIDA64 autostart"
```

## Where the numbers come from

AIDA64 keeps its readings to itself unless **Preferences → Hardware Monitoring →
External Applications** is switched on. With it on, it publishes the selected
sensors once a second into a named shared-memory block, and optionally mirrors
them into the registry. The block is one flat string:

```xml
<sys><id>SCPUCLK</id><label>CPU Clock</label><value>3148</value></sys>
<temp><id>TCPU</id><label>CPU</label><value>60</value></temp>
<temp><id>THDD1</id><label>Example NVMe 1TB</label><value>28</value></temp>
```

The widget reads that block, falls back to
`HKCU\Software\FinalWire\AIDA64\SensorValues` (`Label.<ID>` / `Value.<ID>`) when
only the registry mirror is on, and shows a specific message when neither is.
No elevation needed on this side: AIDA64 runs elevated and publishes; the widget
only reads.

`aida-temps setup` writes the three settings this needs into `aida64.ini`, and
adds every temperature identifier AIDA64 6.x knows to the exported item list.
Two things are worth knowing about that file:

- **AIDA64 rewrites `aida64.ini` when it exits**, from the settings it loaded at
  startup. Editing it underneath a running AIDA64 appears to work and is undone
  the moment it quits — so `setup` reports what is still missing and waits for
  AIDA64 to be closed rather than writing anyway. With nothing left to change it
  does not care either way. The original is kept as
  `aida64.ini.aida-temps.bak`.
- **Only the sensors listed in `HWMonExtAppItems` are exported**, whatever the
  Sensor page displays. Identifiers this machine has no sensor for are ignored,
  so the list can be generous.

`docs/ARCHITECTURE.md` has the full findings, including the shared-memory
gotcha that costs an access violation if you guess the block's size.

## Getting AIDA64 out of the way

Nobody wants a hardware-analysis suite on their desktop; they want the seven
numbers it measures. `setup` therefore also sets `SplashScreen=0`,
`MinimizeToTray=1` and `CloseToTray=1`, and clears the promotion flag on
AIDA64's notification-area icon, so AIDA64 ends up with no splash, no window, no
taskbar button, and an icon tucked under the chevron. `--show-aida` skips all of
it.

One part cannot be done with settings at all: **AIDA64 restores its own window
while it starts**, so asking Windows to start it minimised is ignored. So
`aida-temps hide` — which is what the autostart task runs — waits for the window
to appear and then minimises it, which with `MinimizeToTray` set drops it
straight to the tray. It runs once and returns; open AIDA64 by hand afterwards
and it stays open.

`--autostart` registers a scheduled task (logon + 20 s, interactive token,
highest available privileges) because AIDA64 needs administrator rights for its
kernel driver and a `Run` key would therefore prompt at every logon. Remove it
with `aida-temps setup --no-autostart`.

## Settings

`~/.aida-temps/config.json`, all optional:

```json
{
  "refresh_seconds": 1,
  "language": "en",
  "unit": "C",
  "hide": ["TCPUDIO"],
  "show": [],
  "labels": { "THDD1": "System", "THDD2": "Games" },
  "scales": { "TGPU1": [30, 75, 88, 100] },
  "track_peaks": true,
  "history_minutes": 30,
  "effects": false
}
```

| Key | |
|---|---|
| `show` / `hide` | Which sensor identifiers to draw. Empty `show` means all of them, in AIDA64's own order. |
| `labels` | Rename a sensor. A drive reports its model, and a model number is longer than a row of a widget this size. |
| `scales` | `[floor, warn, danger, ceiling]` in °C: where the meter starts filling, where the colour turns twice, and where it is full. Defaults are 30/75/90/100 for processors, 30/80/92/105 for graphics, 25/55/65/80 for drives. |
| `unit` | `"C"` or `"F"`. |
| `language` | `"en"`, `"ru"`, or left out to follow Windows. |
| `effects` | `false` stops the title bar animating. |
| `shared_memory`, `registry_key`, `aida_exe` | Escape hatches if AIDA64 ever renames something. |

Window position, compact mode and its size live in `~/.aida-temps/ui.json`.

## How it works

Python 3.10+, Tkinter, `ctypes`. Roughly 2 000 lines, no dependencies.

- `sensors.py` opens the shared-memory block with `OpenFileMapping` +
  `MapViewOfFile` and parses it; `aida.py` finds AIDA64, reads and writes its
  ini, and handles the hiding; `ui.py` is the widget; `tray.py` draws and serves
  the notification-area icon; `chrome.py` rounds the window; `screens.py` keeps
  it on a monitor that exists.
- The poll runs on the Tk thread. Reading shared memory is a `memcpy`, so the
  worker thread, queue and watchdog its two sibling widgets need — they poll
  network APIs — would be scaffolding around nothing here.
- Nothing is rebuilt unless a reading, a peak or the error state actually
  changed, so tooltips do not flicker and hover states do not drop once a
  second.

Full notes, including what was found in AIDA64 and the Win32 traps involved, are
in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Staying compatible

Every identifier, key and path this depends on is a constant in `config.py` or
`aida.py` and can be overridden in `config.json` without touching code.
[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) lists what `doctor` can tell you,
what each failure means, and what to change when AIDA64 moves something.

## Family

- [Lagrange - Gemini CLI (agy) Usage](https://github.com/volobado/antigravity-gemini-usage-widget)
- [Lagrange - Claude Code Usage](https://github.com/volobado/claude-code-usage-widget)

Same shape, same rule: read the numbers the tool itself reads, never estimate
them, never make the person go looking.

## Contributing

Issues and pull requests welcome. If the widget is empty, please include the
output of `aida-temps doctor` and your AIDA64 version — that is usually the
whole diagnosis.

## License

MIT.
