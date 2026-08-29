# Changelog

## 1.0.0

First release.

- Reads AIDA64's *External Applications* export: the named shared-memory block
  `AIDA64_SensorValues`, falling back to
  `HKCU\Software\FinalWire\AIDA64\SensorValues`. Nothing here touches hardware.
- Every temperature AIDA64 exports, grouped by family, each on its own
  `[floor, warn, danger, ceiling]` scale in °C rather than a shared percentage.
- Continuous colour ramp, session peak marked on every meter, min / avg / max
  over the last half hour on hover.
- Tray gauge of whichever sensor is nearest its own ceiling; compact mode with
  its own remembered position and size; always-on-top toggle.
- `aida-temps setup` switches the export on and gets AIDA64 out of sight
  (`SplashScreen=0`, `MinimizeToTray=1`, `CloseToTray=1`, tray icon under the
  chevron), `--autostart` starts it at logon elevated without a UAC prompt, and
  `aida-temps hide` puts a window that has already appeared away.
- `aida-temps doctor` walks the whole chain and marks the link that broke;
  `status` and `watch` print the readings without opening a window.
- English and Russian, following the Windows display language.
