# When AIDA64 changes

Everything this widget depends on — the shared-memory name, the registry path,
the ini keys, the sensor identifiers — is a constant that can be overridden in
`~/.aida-temps/config.json` without touching code. This file is the map from
what `aida-temps doctor` prints to what to do about it.

Run it first:

```
aida-temps doctor
```

Every line is one link in the chain, in order. The first `FAIL` is the one that
matters; the ones after it are usually consequences.

---

## `[FAIL] AIDA64 installed — not found`

The executable was not found in any of the usual places (`Program Files`,
`Program Files (x86)`, with or without a `FinalWire` level, under the names
`aida64.exe`, `aida64extreme.exe`, `aida64engineer.exe`, `aida64business.exe`).

Point at it directly:

```json
{ "aida_exe": "D:\\Portable\\AIDA64\\aida64.exe" }
```

A portable copy is fine. The widget only needs the executable to find
`aida64.ini` beside it and to be able to start it.

---

## `[FAIL] AIDA64 running`

Nothing is publishing. Start it, or let the widget do it — the card in the
window has a **Start AIDA64** button, and `aida-temps setup --autostart` makes
Windows do it at every logon.

If it *is* running but this says otherwise, the process is running as a
different user or in another session, where this account cannot see it. That
also means the shared-memory block is in another session's namespace and cannot
be read; run both as the same user.

---

## `[FAIL] aida64.ini readable`

The file is not beside the executable, or not readable. AIDA64 keeps it next to
`aida64.exe`, which for a default install means `Program Files (x86)` — writable
by administrators only.

The widget only needs this file for `setup` and for `doctor`'s report. Readings
do not go through it: if the export is already on, everything else works with
the ini unreadable.

---

## `[FAIL] shared memory export` / `[FAIL] registry export`

`HWMonEnableSharedMem` or `HWMonEnableRegistry` is `0` in `aida64.ini`.

```
aida-temps setup
```

with AIDA64 **closed**, or tick them by hand in Preferences → Hardware
Monitoring → External Applications. Either one is enough; shared memory is
preferred and the registry is the fallback.

If `setup` says AIDA64 is running and lists what is still missing, that is not
stubbornness: AIDA64 rewrites the file from memory when it exits, so a write now
would be undone within the hour and the failure would be impossible to explain.

---

## `[FAIL] temperatures exported — 0 of N items`

The export is on, but `HWMonExtAppItems` lists no `T*` identifiers. `setup` adds
every temperature id AIDA64 6.x knows; ids this machine has no sensor for are
ignored by AIDA64 itself.

To add one by hand, the identifiers follow AIDA64's own scheme: `TCPU`,
`TCPUDIO`, `TCPUPKG`, `TMOBO`, `TPCH`, `TVRM`, `TGPU1`, `TGPU1HOT`, `TGPU1MEM`,
`TGPU2`, `THDD1`…`THDD6`, `TAMBIENT`.

---

## `[FAIL] shared memory readable — 0 bytes as AIDA64_SensorValues`

AIDA64 is running with the export on, but the block cannot be opened under that
name. Either it has been renamed — `HWMonSharedMemName` in `aida64.ini` — or a
future version has changed the default.

```json
{ "shared_memory": "AIDA64_SensorValues" }
```

Whatever `HWMonSharedMemName` says, put it here. The registry mirror keeps the
widget working meanwhile.

---

## `[FAIL] registry readable — 0 values`

The mirror is off, or has moved from
`HKCU\Software\FinalWire\AIDA64\SensorValues`:

```json
{ "registry_key": "Software\\FinalWire\\AIDA64\\SensorValues" }
```

Only a problem when shared memory has failed too.

---

## `[FAIL] readings — 0 temperatures (no_temperatures)`

The block was read and parsed, but nothing in it was a temperature. Two
possibilities:

- **Nothing is selected.** See `temperatures exported` above.
- **The format changed.** The parser expects
  `<temp><id>…</id><label>…</label><value>…</value></temp>`. If a future AIDA64
  writes something else, `aida-temps doctor` will still show a healthy byte
  count with zero readings — that combination is the signature. Please open an
  issue with the first 200 characters of the block; `python -c "from aida_temps
  import sensors; print(sensors.read_shared_memory()[:200])"` prints them.

---

## `[FAIL] readings — (no_data)` with everything above `ok`

The block exists, is readable, and contains only non-temperature entries — or
your `show` / `hide` filters removed everything:

```json
{ "show": [], "hide": [] }
```

resets that.

---

## `[FAIL] AIDA64 autostart task`

Only a report, never a cause: the widget works fine without the task, as long as
AIDA64 is started some other way. `aida-temps setup --autostart` creates it,
`--no-autostart` removes it.

If creating it fails, the message is `schtasks`' own. The usual reason is a
policy that forbids tasks running with the highest available privileges, in
which case start AIDA64 from `shell:startup` and accept the UAC prompt, or turn
on its own "start with Windows" option.

---

## AIDA64 keeps showing its window

`setup` sets `SplashScreen=0`, `MinimizeToTray=1` and `CloseToTray=1`, and the
autostart task minimises the window once it appears. If the window is still
there:

- **The ini settings did not stick.** AIDA64 was running when they were written.
  Close it, run `aida-temps setup` again, start it.
- **It was opened by hand.** Nothing here fights the person: `hide` runs once
  and returns. Run `aida-temps hide` to put it away again.

---

## Version drift

`doctor` prints the AIDA64 build this release was verified against
(**6.85.6300**). A different version is not a warning in itself — the export
format has been stable for years — but if something here breaks, the version
pair is the first thing to include in a report.

## Reporting a break

Please include:

- `aida-temps doctor` output, whole;
- your AIDA64 edition and version (Help → About);
- Windows version;
- anything non-default in `~/.aida-temps/config.json`.

That is usually the entire diagnosis.

## For maintainers

The values most likely to need changing, and where they live:

| What | Where |
|---|---|
| Shared-memory name, registry path, executable | `config.DEFAULTS` |
| Ini keys, quiet-mode settings, sensor id superset | `aida.py` top |
| Per-family scales and id prefixes | `sensors.SCALES`, `sensors.FAMILIES` |
| Verified AIDA64 version | `aida_temps/__init__.py` |
