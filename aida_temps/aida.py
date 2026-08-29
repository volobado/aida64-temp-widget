"""
The AIDA64 side of the arrangement: find it, check it, switch its export on.

AIDA64 keeps every reading to itself unless *External Applications* is enabled
in Preferences → Hardware Monitoring. That page writes three settings into
`aida64.ini` next to the executable, and the widget is useless until they are
set — so the same three can be set from here, and `aida-temps doctor` says
which of them is missing rather than showing an empty window.

Two rules the ini imposes:

  * AIDA64 rewrites `aida64.ini` when it exits, from the settings it loaded at
    startup. Editing the file underneath a running AIDA64 therefore *looks*
    like it worked and is silently undone on the next exit. Every write here
    refuses to run while the process is alive.
  * Only the sensors listed in `HWMonExtAppItems` are exported, whatever the
    Sensor page shows. Identifiers AIDA64 does not have on this machine are
    ignored, so the list can be generous.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes

from . import config

# Every temperature identifier AIDA64 6.x publishes, plus the handful of
# non-temperature readings the widget shows in its footer. Unknown ones cost
# nothing: AIDA64 drops the ones this machine has no sensor for.
TEMPERATURE_IDS = (
    "TCPU", "TCPUDIO", "TCPUPKG", "TCC-1-1", "TCC-1-2",
    "TMOBO", "TPCH", "TVRM", "TCHIP", "TAMBIENT", "TPWRSUP",
    "TGPU1", "TGPU1DIO", "TGPU1HOT", "TGPU1MEM", "TGPU1VRM",
    "TGPU2", "TGPU2DIO", "TGPU2HOT", "TGPU2MEM",
    "THDD1", "THDD2", "THDD3", "THDD4", "THDD5", "THDD6",
)
EXTRA_IDS = ("FCPU", "FGPU1", "SCPUCLK", "SCPUUTI", "SGPU1CLK", "SGPU1UTI")

INI_SHARED_MEMORY = "HWMonEnableSharedMem"
INI_REGISTRY = "HWMonEnableRegistry"
INI_ITEMS = "HWMonExtAppItems"

# Getting AIDA64 out of sight. Nobody wants a full hardware-analysis suite on
# their desktop; they want the seven numbers it measures, which is what this
# widget is. Started minimised, with these three, AIDA64 leaves no splash, no
# window and no taskbar button behind — only a tray icon, which Windows itself
# can tuck under the chevron.
INI_QUIET = {
    "SplashScreen": "0",     # no logo at logon
    "MinimizeToTray": "1",   # minimising leaves no taskbar button
    "CloseToTray": "1",      # and the close button does not stop the sensors
}

SEARCH_PATHS = (
    r"C:\Program Files (x86)\AIDA64",
    r"C:\Program Files\AIDA64",
    r"C:\Program Files (x86)\FinalWire\AIDA64",
    r"C:\Program Files\FinalWire\AIDA64",
)
EXE_NAMES = ("aida64.exe", "aida64extreme.exe", "aida64engineer.exe",
             "aida64business.exe")


# ─── where it lives ─────────────────────────────────────────────────────────
def exe_path() -> str | None:
    """The AIDA64 executable, or None when it is not installed here."""
    configured = str(config.get("aida_exe") or "").strip()
    if configured:
        return configured if os.path.isfile(configured) else None

    roots = list(SEARCH_PATHS)
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            roots.extend((os.path.join(base, "AIDA64"),
                          os.path.join(base, "FinalWire", "AIDA64")))
    for root in roots:
        for name in EXE_NAMES:
            candidate = os.path.join(root, name)
            if os.path.isfile(candidate):
                return candidate
    return None


def ini_path() -> str | None:
    """`aida64.ini`, which AIDA64 keeps beside its executable."""
    exe = exe_path()
    if not exe:
        return None
    folder = os.path.dirname(exe)
    for name in ("aida64.ini", os.path.splitext(os.path.basename(exe))[0] + ".ini"):
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate):
            return candidate
    return None


# ─── is it running ──────────────────────────────────────────────────────────
class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def process_names() -> dict[int, str]:
    """Process id to lower-cased executable name, for every process visible here."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE,
                                         ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE,
                                        ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, -1, ctypes.c_void_p(-1).value):
        return {}
    names: dict[int, str] = {}
    entry = _PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
    try:
        if kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                names[int(entry.th32ProcessID)] = entry.szExeFile.lower()
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snapshot)
    return names


def aida_pids() -> set[int]:
    wanted = {name.lower() for name in EXE_NAMES}
    return {pid for pid, name in process_names().items() if name in wanted}


def is_running() -> bool:
    return bool(aida_pids())


# ─── keeping it out of sight ────────────────────────────────────────────────
WM_SYSCOMMAND = 0x0112
SC_MINIMIZE = 0xF020


GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080


def _windows_of(pids: set[int]) -> list[int]:
    """
    Top-level windows of those processes that a person can actually see.

    Three things have to be filtered out, and missing any of them makes AIDA64
    look permanently un-hideable:

      * `IsWindowVisible` is true for a *minimised* window as well, so it is not
        by itself an answer to "is this on screen";
      * Delphi applications — AIDA64 is one — keep a `TApplication` proxy window
        alive for the taskbar button, iconic and 160 pixels wide;
      * that proxy is a tool window, and tool windows have no taskbar button at
        all, so it is nothing anybody can see even when it is not iconic.
    """
    if not pids:
        return []
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                ctypes.POINTER(wintypes.DWORD)]
    found: list[int] = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in pids:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(proto(visit), 0)
    return found


def tuck_away(timeout: float = 40.0) -> bool:
    """
    Send AIDA64's window away, once it has one.

    `ShellExecute` with a minimised show command is not enough: AIDA64 restores
    itself while it starts up, and a window asked to be small before it exists
    ignores the request. So the window is waited for and then minimised the way
    a person would — which, with `MinimizeToTray` set, drops it to the tray and
    takes its taskbar button with it.

    Nothing here fights the person later: this runs at startup and returns.
    Open AIDA64 by hand afterwards and it stays open.
    """
    deadline = time.monotonic() + timeout
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                    wintypes.WPARAM, wintypes.LPARAM]
    seen = False
    quiet_since: float | None = None
    while time.monotonic() < deadline:
        windows = _windows_of(aida_pids()) if is_running() else []
        if windows:
            seen, quiet_since = True, None
            for hwnd in windows:
                user32.PostMessageW(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
        elif is_running():
            now = time.monotonic()
            quiet_since = now if quiet_since is None else quiet_since
            # A window that has not appeared yet looks exactly like one that has
            # been put away, so an AIDA64 still starting up gets the longer
            # benefit of the doubt before this reports success.
            if now - quiet_since >= (3.0 if seen else 15.0):
                return True
        time.sleep(1.0)
    return not _windows_of(aida_pids())


def launch(hidden: bool = True) -> bool:
    """
    Start AIDA64, and put it away if asked.

    Its manifest asks for the highest token available, so an administrator gets
    a UAC prompt here. That prompt is the whole reason `install_autostart`
    exists: a scheduled task registered with the highest available privileges
    starts it at logon without one.
    """
    exe = exe_path()
    if not exe and not is_running():
        return False
    if exe and not is_running():
        try:
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            shell32.ShellExecuteW.restype = wintypes.HINSTANCE
            result = shell32.ShellExecuteW(None, "open", exe, None,
                                           os.path.dirname(exe), 7)  # SW_SHOWMINNOACTIVE
            if int(result) <= 32:
                return False
        except OSError:
            return False
    if hidden:
        threading.Thread(target=tuck_away, daemon=True,
                         name="aida-tuck-away").start()
    return True


# ─── the export switches ────────────────────────────────────────────────────
def _read_ini() -> tuple[str | None, bytes]:
    path = ini_path()
    if not path:
        return None, b""
    try:
        with open(path, "rb") as fh:
            return path, fh.read()
    except OSError:
        return path, b""


def _ini_value(raw: bytes, key: str) -> str | None:
    """
    The value of one key, read from the raw bytes.

    `aida64.ini` is not UTF-8 — it carries a degree sign in the machine's ANSI
    code page — so it is handled as bytes throughout and only the keys the
    widget cares about, all of them ASCII, are decoded.
    """
    needle = b"\n" + key.encode("ascii") + b"="
    start = raw.find(needle)
    if start < 0:
        return None
    start += len(needle)
    end = raw.find(b"\r\n", start)
    if end < 0:
        end = raw.find(b"\n", start)
    line = raw[start:end if end >= 0 else len(raw)]
    return line.decode("ascii", "replace").strip()


def export_state() -> dict:
    """What AIDA64 is currently configured to publish, straight from the ini."""
    path, raw = _read_ini()
    if not path or not raw:
        return {"ini": path, "readable": False, "shared_memory": None,
                "registry": None, "items": [], "temperatures": []}
    items = (_ini_value(raw, INI_ITEMS) or "").split()
    return {
        "ini": path,
        "readable": True,
        "shared_memory": _ini_value(raw, INI_SHARED_MEMORY) == "1",
        "registry": _ini_value(raw, INI_REGISTRY) == "1",
        "items": items,
        "temperatures": [item for item in items if item.startswith("T")],
    }


def _replace_ini_value(raw: bytes, key: str, value: str) -> tuple[bytes, bool]:
    needle = b"\n" + key.encode("ascii") + b"="
    start = raw.find(needle)
    if start < 0:
        return raw, False
    line_start = start + 1
    end = raw.find(b"\r\n", line_start)
    if end < 0:
        end = raw.find(b"\n", line_start)
    if end < 0:
        end = len(raw)
    replacement = key.encode("ascii") + b"=" + value.encode("ascii")
    if raw[line_start:end] == replacement:
        return raw, False
    return raw[:line_start] + replacement + raw[end:], True


TRAY_SETTINGS_KEY = r"Control Panel\NotifyIconSettings"


def hide_tray_icon(hide: bool = True) -> dict:
    """
    Push AIDA64's own tray icon under the notification-area chevron.

    Windows 11 records a promotion flag per executable; clearing it is exactly
    what dragging the icon off the taskbar does by hand. The icon still exists,
    so AIDA64 is still one click away — it just stops taking a slot next to the
    clock for a program the person never wanted to look at.
    """
    import winreg

    marker = os.path.basename(exe_path() or "aida64.exe").lower()
    touched = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TRAY_SETTINGS_KEY) as root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                name = winreg.EnumKey(root, index)
                with winreg.OpenKey(root, name, 0,
                                    winreg.KEY_READ | winreg.KEY_SET_VALUE) as item:
                    try:
                        path, _kind = winreg.QueryValueEx(item, "ExecutablePath")
                    except FileNotFoundError:
                        continue
                    if not str(path).lower().endswith(marker):
                        continue
                    winreg.SetValueEx(item, "IsPromoted", 0, winreg.REG_DWORD,
                                      0 if hide else 1)
                    touched.append(name)
    except OSError as exc:
        return {"ok": False, "reason": "registry", "error": str(exc)}
    return {"ok": True, "entries": touched}


def enable_export(extra_items: bool = True, quiet: bool = True) -> dict:
    """
    Tick shared memory, the registry mirror, the temperature list and, unless
    asked otherwise, the three settings that keep AIDA64 out of sight.

    Returns a report rather than raising: the caller is either a CLI printing
    it or a widget showing it, and "AIDA64 is running, close it first" is an
    outcome to explain, not an error to trace.
    """
    path, raw = _read_ini()
    if not path:
        return {"ok": False, "reason": "not_installed"}
    if not raw:
        return {"ok": False, "reason": "unreadable", "ini": path}

    changed: list[str] = []
    wanted_flags = {INI_SHARED_MEMORY: "1", INI_REGISTRY: "1"}
    if quiet:
        wanted_flags.update(INI_QUIET)
    for key, value in wanted_flags.items():
        raw, did = _replace_ini_value(raw, key, value)
        if did:
            changed.append(key)

    wanted = list(TEMPERATURE_IDS) + (list(EXTRA_IDS) if extra_items else [])
    current = (_ini_value(raw, INI_ITEMS) or "").split()
    merged = list(dict.fromkeys(current + wanted))  # keep the user's order first
    if merged != current:
        raw, did = _replace_ini_value(raw, INI_ITEMS, " ".join(merged))
        if did:
            changed.append(INI_ITEMS)

    if not changed:
        return {"ok": True, "changed": [], "ini": path}

    # Only now does it matter that AIDA64 is running: with nothing to change
    # there was nothing to lose, and refusing would have been a lie about the
    # state of the settings.
    if is_running():
        return {"ok": False, "reason": "running", "ini": path, "pending": changed}

    backup = path + ".aida-temps.bak"
    try:
        if not os.path.exists(backup):
            with open(path, "rb") as source, open(backup, "wb") as target:
                target.write(source.read())
        with open(path, "wb") as fh:
            fh.write(raw)
    except OSError as exc:
        return {"ok": False, "reason": "denied", "ini": path, "error": str(exc)}
    return {"ok": True, "changed": changed, "ini": path, "backup": backup}


# ─── starting AIDA64 with Windows ───────────────────────────────────────────
TASK_NAME = "AIDA64 autostart"


def _schtasks(arguments: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *arguments], capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def autostart_installed() -> bool:
    return _schtasks(["/Query", "/TN", TASK_NAME]).returncode == 0


def install_autostart() -> dict:
    """
    Start AIDA64 at logon, elevated, without a UAC prompt.

    A Run key cannot do this: AIDA64 needs administrator rights for its kernel
    driver, so it would prompt on every logon. A scheduled task registered with
    the highest available privileges runs it silently — the standard way to
    autostart a monitoring tool, and reversible with `aida-temps setup
    --no-autostart`.
    """
    exe = exe_path()
    if not exe:
        return {"ok": False, "reason": "not_installed"}

    # The task starts a four-line script rather than AIDA64 itself, because a
    # scheduled task has no way to ask for "minimised" and AIDA64 restores its
    # own window while it starts up anyway. The script starts it and then puts
    # it away, which is the whole difference between a monitoring tool and an
    # application that greets you at every logon.
    config.ensure_data_dir()
    launcher = os.path.join(config.DATA_DIR, "start-aida64-quietly.pyw")
    package_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(launcher, "w", encoding="utf-8") as fh:
        fh.write("import sys\n"
                 f"sys.path.insert(0, r\"{package_root}\")\n"
                 "from aida_temps import aida\n"
                 "aida.launch(hidden=False)\n"
                 "aida.tuck_away()\n")

    runner = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(runner):
        runner = sys.executable

    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN") or os.environ.get("COMPUTERNAME", "")
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Starts AIDA64 at logon so its sensor export is available.</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{domain}\\{user}</UserId>
      <Delay>PT20S</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{domain}\\{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{runner}</Command>
      <Arguments>"{launcher}"</Arguments>
      <WorkingDirectory>{os.path.dirname(exe)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""
    xml_file = os.path.join(config.DATA_DIR, "aida64-autostart.xml")
    with open(xml_file, "w", encoding="utf-16") as fh:
        fh.write(xml)
    result = _schtasks(["/Create", "/TN", TASK_NAME, "/XML", xml_file, "/F"])
    if result.returncode != 0:
        return {"ok": False, "reason": "schtasks",
                "error": (result.stderr or result.stdout).strip()}
    return {"ok": True, "task": TASK_NAME, "xml": xml_file}


def remove_autostart() -> dict:
    result = _schtasks(["/Delete", "/TN", TASK_NAME, "/F"])
    if result.returncode != 0:
        return {"ok": False, "reason": "schtasks",
                "error": (result.stderr or result.stdout).strip()}
    return {"ok": True}


def restart_widget_command() -> list[str]:
    """How to launch this widget again — frozen or from source."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "aida_temps", "widget"]
