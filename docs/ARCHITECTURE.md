# Architecture

What this widget knows about AIDA64, how it is put together, and which Win32
details cost a day each. Most of this is not written down anywhere else, which
is the reason for the file.

## What was found in AIDA64

Verified against **AIDA64 Extreme 6.85.6300** on Windows 11.

### The readings are published, not measured again

AIDA64 has a page — Preferences → Hardware Monitoring → **External
Applications** — that makes it write its current readings out for other
programs. Three settings in `aida64.ini`, next to the executable:

```ini
HWMonEnableSharedMem=1
HWMonEnableRegistry=1
HWMonExtAppItems=TCPU TCPUDIO TGPU1 TGPU1HOT TGPU2 THDD1 THDD2 ...
HWMonUpdateFreqExtApp=1000
HWMonSharedMemName=AIDA64_SensorValues
```

With those set, AIDA64 writes the listed sensors once a second into a named
shared-memory block and into `HKCU\Software\FinalWire\AIDA64\SensorValues`.
Reading either is free and touches no hardware, which is the entire reason this
widget exists rather than another SMBus client.

Both go away with the process. There is no cached last-known file anywhere, and
that is a feature: no AIDA64, no numbers, and the widget says exactly that.

### The block is one flat string

```xml
<sys><id>SCPUCLK</id><label>CPU Clock</label><value>3148</value></sys>
<sys><id>SCPUUTI</id><label>CPU Utilization</label><value>6</value></sys>
<temp><id>TCPU</id><label>CPU</label><value>60</value></temp>
<temp><id>TGPU1HOT</id><label>GPU1 Hotspot</label><value>54</value></temp>
<temp><id>THDD1</id><label>Example NVMe 1TB</label><value>28</value></temp>
<volt><id>VCPUVDD</id><label>CPU VDD</label><value>1.400</value></volt>
<pwr><id>PCPUPKG</id><label>CPU Package</label><value>13.55</value></pwr>
```

No root element, no newlines, NUL-terminated. The tags are the categories:
`sys`, `temp`, `fan`, `duty`, `volt`, `curr`, `pwr`. A regular expression is the
right tool here; an XML parser is not, because this is not a document.

Identifiers are stable and prefix-coded: `T` temperature, `F` fan, `D` duty,
`V` voltage, `C` current, `P` power, `S` everything else. That is what makes
the registry mirror usable, since it carries no categories at all — only
`Label.<ID>` and `Value.<ID>` pairs.

### The block's size has to be asked for

`MapViewOfFile(handle, FILE_MAP_READ, 0, 0, 0)` maps the whole section, and the
section is exactly as large as AIDA64 made it — 4 KB on the machine this was
written on. Reading a comfortable fixed 64 KB out of it is an access violation,
not a short read: the pages past the end are not mapped.

So the size comes from `VirtualQuery` on the mapped address, and the payload is
everything up to the first NUL:

```python
info = MEMORY_BASIC_INFORMATION()
kernel32.VirtualQuery(address, byref(info), sizeof(info))
raw = string_at(address, info.RegionSize).split(b"\x00", 1)[0]
```

### Only the listed sensors are exported

`HWMonExtAppItems` is the whole contract. Whatever the Sensor page shows, a
sensor that is not on that line does not appear in the block. Identifiers the
machine has no sensor for are silently dropped, so `aida-temps setup` writes a
generous superset (every temperature id AIDA64 6.x knows) and lets AIDA64 keep
the ones that mean something.

### AIDA64 rewrites its ini on exit

`aida64.ini` is written when AIDA64 quits, from the settings it loaded at
startup. Editing it under a running AIDA64 therefore appears to work — the file
on disk is right, `doctor` is happy — and is silently reverted the moment the
program is closed. Every write here refuses while the process is alive, and
only then, because with nothing to change there is nothing to lose.

The file is not UTF-8 either: it carries a degree sign in the machine's ANSI
code page, and several `HWMonSPItem` lines are XML fragments containing it. It
is read and written as bytes, and only the ASCII keys this widget cares about
are ever decoded.

### AIDA64 will not start minimised

`ShellExecuteW(..., SW_SHOWMINNOACTIVE)` is ignored: AIDA64 restores its own
window during startup, after the show command has been applied. A scheduled
task cannot express a window state at all. So the window is waited for and then
minimised the way a person would, with `WM_SYSCOMMAND` / `SC_MINIMIZE`; with
`MinimizeToTray=1` set, that drops it to the tray and takes its taskbar button
with it.

Checking whether it worked has two traps. `IsWindowVisible` is **true for a
minimised window**, so it is not on its own an answer to "is this on screen".
And AIDA64 is a Delphi application, which means a `TApplication` proxy window
stays alive for the taskbar button: visible, iconic, 160 pixels wide, and
carrying `WS_EX_TOOLWINDOW` — which is exactly the style that means "no taskbar
button". All three have to be filtered before the answer is right.

### The tray icon is a Windows setting, not an AIDA64 one

Windows 11 records per-executable promotion under
`HKCU\Control Panel\NotifyIconSettings\<id>` with an `ExecutablePath` value.
Clearing `IsPromoted` on AIDA64's entry is precisely what dragging its icon off
the taskbar does by hand — the icon still exists under the chevron, so AIDA64
stays one click away.

## The pieces

| Module | |
|---|---|
| `sensors.py` | Opens the block, parses it, falls back to the registry, and turns readings into `{id, label, value, family, fraction, heat, scale}`. Owns the per-family scales. |
| `aida.py` | Finds AIDA64, reads and writes its ini, enumerates processes and windows, hides it, and installs the autostart task. |
| `ui.py` | The widget: palette, meters, rows, compact mode, the poll. |
| `tray.py` | The notification-area icon: its own thread, window class, message loop, and a supersampled ring drawn as a DIB. |
| `chrome.py` | Rounded corners for a borderless Tk window. |
| `screens.py` | Keeps the window on a monitor that currently exists. |
| `config.py` | Every constant AIDA64 could rename, overridable in `config.json`. |
| `i18n.py` | Interface strings, and the handful of AIDA64 sensor names worth translating. |

### No worker thread

Its two sibling widgets poll HTTP APIs, and both need a worker thread, a result
queue and a watchdog that replaces a poller which has stopped polling. Here a
poll is `OpenFileMapping` + `memcpy` + a regular expression over a kilobyte,
measured in tens of microseconds. It runs on the Tk thread directly. A worker
would add two failure modes and save nothing measurable.

The tray, which does need its own thread because Windows delivers its messages
to a window and a window belongs to the thread that created it, talks to the Tk
loop through a queue that the loop drains — it never touches Tk itself.

### Repainting only on change

At one poll per second, rebuilding every widget each time would make tooltips
flicker and drop hover states. `_signature_of()` reduces the visible state to a
tuple — error, mode, and every reading and peak rounded to a tenth — and the
render is skipped when it has not changed. Only the footer, which carries the
clock and the load, is refreshed unconditionally.

### Scales, not percentages

Each sensor is judged against `[floor, warn, danger, ceiling]` in °C:

| Family | |
|---|---|
| CPU | 30 / 75 / 90 / 100 |
| GPU | 30 / 80 / 92 / 105 |
| Drive | 25 / 55 / 65 / 80 |
| Board, other | 25 / 60 / 75 / 90 |

The floor matters as much as the ceiling. A bar that starts at 0 °C spends its
first third on temperatures no computer reaches, and every sensor then looks
identical and cold.

The tray gauge ranks by `fraction`, not by the raw number, so a drive at 60 °C
outranks a processor at 70 °C. That is the whole point of having scales.

## Rounded corners on a window Tk does not own

`root.winfo_id()` returns the **child** window Tk draws into, not the frame
Windows manages. `SetWindowRgn` and DWM calls on it succeed and change nothing
visible, which is a memorable hour. `chrome.top_level()` walks up with
`GetAncestor(hwnd, GA_ROOT)` first. The region is tied to the window's size, so
it is reapplied after every fit.

## The tray

The icon is drawn at runtime rather than shipped: `gauge_pixels()` supersamples
a ring into BGRA, `CreateDIBSection` + `CreateIconIndirect` turn it into a real
32-bit `HICON`, and the same function builds the `.ico` in `scripts/make_icon.py`
so the mark cannot drift between the tray and the executable.

Two things that are easy to get wrong:

- **Prototypes.** Without explicit `restype` / `argtypes`, `ctypes` assumes a C
  `int`, and a 64-bit `HBITMAP` comes back truncated: "int too long to convert",
  or worse, works until the process is unlucky with its addresses.
- **Not `HWND_MESSAGE`.** Message-only windows are skipped by the
  `TaskbarCreated` broadcast, so the icon would never come back after an
  Explorer restart. An ordinary window that is simply never shown does receive
  it.

## Where the window is allowed to be

A saved position outlives the screen it was saved on. `screens.on_screen` moves
the window only when **no** monitor shows any part of it — `MonitorFromRect`
with `MONITOR_DEFAULTTONULL`, not `IsWindowVisible`, which happily reports a
window parked past the edge of the desktop as visible. `screens.fit` pulls a
window back inside the work area when the widget resizes *itself*, and
`screens.anchored` keeps whichever corner the window was parked against, so
switching to compact mode and back does not walk it across the desk.

## Testing against a live install

`scripts/make_screenshot.py` renders the widget with fabricated readings and
captures it with `PrintWindow`, so documentation never carries a real machine's
drive models — and never a maintainer's `labels` renaming of them, which is why
it resets the configuration to defaults before building the window.

`aida-temps status` and `aida-temps watch` are the fastest way to compare
against AIDA64's own Sensor page: same identifiers, same order, same values.
