"""
Interface strings.

The widget follows the Windows display language when it knows it, and English
when it does not; `"language": "en"` in `~/.aida-temps/config.json` pins it.
Keys missing from a translation fall back to English rather than showing a
placeholder.

Sensor names are a special case. AIDA64 exports them in English whatever its
own interface language is set to — "CPU Diode", "GPU1 Hotspot" — and a drive's
name is its model, which is not translated by anyone. So the fixed ones are
translated here and everything else is passed through untouched.
"""

from __future__ import annotations

import ctypes

from . import config

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "title": "A I D A 6 4",
        "subtitle": "temperatures",
        "subtitle_short": "temps",
        "product": "Lagrange - AIDA64 Temps",
        "cpu": "Processor",
        "gpu": "Graphics",
        "drive": "Drives",
        "board": "Board",
        "other": "Other",
        "peak": "peak",
        "loading": "reading sensors…",
        "not_running": "AIDA64 is not running.\nIts sensors stop with it, so there "
                       "is nothing to show until it is back.",
        "export_off": "AIDA64 is running, but its sensor export is off.\n"
                      "Preferences → Hardware Monitoring → External Applications → "
                      "Shared Memory.",
        "no_data": "AIDA64 is running but publishing nothing.\nCheck External "
                   "Applications in its preferences.",
        "no_temperatures": "The export carries no temperatures.\nAdd them to the "
                           "External Applications item list.",
        "not_installed": "AIDA64 was not found on this machine.",
        "start_aida": "Start AIDA64",
        "fix_export": "Switch the export on",
        "fix_needs_close": "Close AIDA64 first: it rewrites its settings on exit.",
        "fix_done": "Done. Start AIDA64 and the readings appear.",
        "fix_failed": "Could not write aida64.ini: {error}",
        "clock": "clock",
        "load": "load",
        "fan": "fan",
        "source_shm": "shared memory",
        "source_registry": "registry",
        "updated": "updated {age} ago",
        "seconds_short": "{seconds}s",
        "minutes_short": "{minutes}m",
        "hours_short": "{hours}h {minutes}m",
        "tip_pin": "Keep on top",
        "tip_compact": "Compact",
        "tip_expand": "Full view",
        "tip_tray": "Hide to tray",
        "tip_close": "Quit",
        "tip_peaks": "Reset the session peaks",
        "tray_show": "Show widget",
        "tray_pin": "Always on top",
        "tray_refresh": "Reset peaks",
        "tray_restart": "Restart widget",
        "tray_quit": "Quit",
        "tray_hint": "Still running in the tray. Click the icon to bring it back.",
        "expand_all": "▤  Full view",
    },
    "ru": {
        "title": "A I D A 6 4",
        "subtitle": "температуры",
        "subtitle_short": "темп.",
        "product": "Lagrange - AIDA64 Temps",
        "cpu": "Процессор",
        "gpu": "Видео",
        "drive": "Накопители",
        "board": "Плата",
        "other": "Прочее",
        "peak": "макс",
        "loading": "читаю датчики…",
        "not_running": "AIDA64 не запущена.\nДатчики живут только вместе с ней, "
                       "показывать нечего, пока она не поднимется.",
        "export_off": "AIDA64 работает, но экспорт датчиков выключен.\n"
                      "Настройки → Мониторинг оборудования → Внешние приложения → "
                      "Разделяемая память.",
        "no_data": "AIDA64 работает, но ничего не публикует.\nПроверь «Внешние "
                   "приложения» в её настройках.",
        "no_temperatures": "В экспорте нет температур.\nДобавь их в список датчиков "
                           "«Внешних приложений».",
        "not_installed": "AIDA64 на этой машине не найдена.",
        "start_aida": "Запустить AIDA64",
        "fix_export": "Включить экспорт",
        "fix_needs_close": "Сначала закрой AIDA64: при выходе она перезаписывает "
                           "свои настройки.",
        "fix_done": "Готово. Запусти AIDA64, и появятся показания.",
        "fix_failed": "Не удалось записать aida64.ini: {error}",
        "clock": "частота",
        "load": "загрузка",
        "fan": "кулер",
        "source_shm": "разделяемая память",
        "source_registry": "реестр",
        "updated": "обновлено {age} назад",
        "seconds_short": "{seconds} с",
        "minutes_short": "{minutes} мин",
        "hours_short": "{hours} ч {minutes} мин",
        "tip_pin": "Поверх всех окон",
        "tip_compact": "Компактно",
        "tip_expand": "Развернуть",
        "tip_tray": "Свернуть в трей",
        "tip_close": "Выход",
        "tip_peaks": "Сбросить максимумы сессии",
        "tray_show": "Показать виджет",
        "tray_pin": "Поверх всех окон",
        "tray_refresh": "Сбросить максимумы",
        "tray_restart": "Перезапустить виджет",
        "tray_quit": "Выход",
        "tray_hint": "Виджет остался в трее. Кликни по значку, чтобы вернуть окно.",
        "expand_all": "▤  Полный вид",
    },
}

# AIDA64's own English sensor names, for the ones that are not model numbers.
SENSOR_NAMES: dict[str, dict[str, str]] = {
    "ru": {
        "CPU": "ЦП",
        "CPU Diode": "ЦП диод",
        "CPU Package": "ЦП пакет",
        "CPU IA Cores": "ЦП ядра",
        "Motherboard": "Плата",
        "Chipset": "Чипсет",
        "PCH": "Чипсет",
        "VRM": "VRM",
        "Ambient": "Воздух",
        "Power Supply": "БП",
        "GPU1": "GPU1",
        "GPU2": "GPU2",
        "GPU1 Diode": "GPU1 диод",
        "GPU2 Diode": "GPU2 диод",
        "GPU1 Hotspot": "GPU1 хотспот",
        "GPU2 Hotspot": "GPU2 хотспот",
        "GPU1 Memory": "GPU1 память",
        "GPU2 Memory": "GPU2 память",
        "GPU1 VRM": "GPU1 VRM",
    },
}

DEFAULT_LANGUAGE = "en"


def _windows_language() -> str:
    """The display language, so a Russian desktop gets a Russian widget."""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        code = kernel32.GetUserDefaultUILanguage() & 0x3FF
    except (OSError, AttributeError):
        return DEFAULT_LANGUAGE
    return {0x19: "ru"}.get(code, DEFAULT_LANGUAGE)


def _detect() -> str:
    configured = (config.get("language") or "").strip().lower()
    if configured in STRINGS:
        return configured
    return _windows_language()


_lang = _detect()


def t(key: str, **params) -> str:
    template = STRINGS.get(_lang, {}).get(key) or STRINGS["en"][key]
    return template.format(**params) if params else template


def sensor_name(label: str) -> str:
    """
    A sensor's name in the widget's language.

    Only AIDA64's fixed names are translated. `PNY CS3030 1TB SSD` is a product
    and stays exactly as the drive reports it — translating a model number is
    how a widget starts lying about which disk is warm.
    """
    return SENSOR_NAMES.get(_lang, {}).get(label, label)


def language() -> str:
    return _lang
