"""
commands/application_commands.py
-----------------------------------
Phase 5.3 — Application Launcher: open/close common desktop apps,
built-in Windows utilities, and user folders.

Supported patterns
-------------------
Open (verb is any of open/launch/start/run):
    open vs code / discord / spotify / steam
    open calculator / notepad / paint
    open task manager / file explorer / command prompt / powershell
    open windows settings
    open downloads / documents / desktop / pictures / videos / music

Close (verb is any of close/quit/exit/stop):
    close chrome / discord / vs code / spotify / steam
    close notepad / calculator / paint

Design notes
------------
This module follows the same fail-safe style as system_commands.py:
- Built-in Windows apps (calc, notepad, mspaint, taskmgr, explorer,
  cmd, powershell) are launched by their well-known executable name,
  resolved via PATH — exactly like typing them into the Run dialog.
- Third-party apps (VS Code, Discord, Spotify, Steam) have no
  guaranteed install location, so each is tried multiple ways in
  order (a bare command relying on PATH, then a couple of common
  install paths) before giving up with a friendly message.
- Closing an app uses Windows' `taskkill`, which is Windows-only —
  guarded the same way system_commands.py guards LockWorkStation.
- Every public entry point (`match`) and every private launch/close
  helper is wrapped in try/except; nothing here ever raises out to
  CommandRouter. Failures are logged and turned into a friendly
  spoken response instead.
"""

from __future__ import annotations

import logging
import os
import platform
import re
import subprocess
from functools import partial
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

_IS_WINDOWS = platform.system() == "Windows"

# Windows-only: suppress the console window that would otherwise
# briefly flash when subprocess launches a console-based helper.
_CREATE_NO_WINDOW = 0x08000000 if _IS_WINDOWS else 0

_OPEN_VERB = r"(?:open|launch|start|run)"
_CLOSE_VERB = r"(?:close|quit|exit|stop)"


# ---------------------------------------------------------------------
# OPEN — built-in Windows apps, launched by their well-known exe name.
# ---------------------------------------------------------------------
_BUILTIN_APP_COMMANDS = {
    "calculator": "calc",
    "notepad": "notepad",
    "paint": "mspaint",
    "task manager": "taskmgr",
    "file explorer": "explorer",
}

# OPEN — console apps, launched via "start" so they get their own
# visible window instead of attaching to (and blocking on) ours.
_CONSOLE_APP_COMMANDS = {
    "command prompt": "cmd",
    "powershell": "powershell",
}

# Explicit label overrides for phrases where .title() would produce an
# awkward result (e.g. "powershell".title() -> "Powershell").
_LABEL_OVERRIDES = {
    "powershell": "PowerShell",
}


def _label_for(phrase: str) -> str:
    return _LABEL_OVERRIDES.get(phrase, phrase.title())

# OPEN — user folders, resolved relative to the home directory.
_USER_FOLDERS = {
    "downloads": "Downloads",
    "documents": "Documents",
    "desktop": "Desktop",
    "pictures": "Pictures",
    "videos": "Videos",
    "music": "Music",
}

# OPEN — third-party apps with no guaranteed install location. Each
# is tried as a bare command (relies on PATH) first, then as a
# handful of common install paths (env vars expanded at call time).
_THIRDPARTY_APPS = {
    "vs code": {
        "label": "VS Code",
        "commands": ["code"],
        "paths": [r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"],
        "extra_args": [],
    },
    "discord": {
        "label": "Discord",
        "commands": [],
        "paths": [r"%LOCALAPPDATA%\Discord\Update.exe"],
        "extra_args": ["--processStart", "Discord.exe"],
    },
    "spotify": {
        "label": "Spotify",
        "commands": ["spotify"],
        "paths": [r"%APPDATA%\Spotify\Spotify.exe"],
        "extra_args": [],
    },
    "steam": {
        "label": "Steam",
        "commands": [],
        "paths": [
            r"%PROGRAMFILES(X86)%\Steam\steam.exe",
            r"%PROGRAMFILES%\Steam\steam.exe",
        ],
        "extra_args": [],
    },
}

# CLOSE — phrase -> (spoken label, candidate process image names to
# taskkill). Several image names are tried per app since some ship
# under different names across OS/app versions (e.g. modern Windows
# Calculator vs. legacy calc.exe).
_CLOSE_TARGETS: dict[str, tuple[str, list[str]]] = {
    "chrome":     ("Chrome",     ["chrome.exe"]),
    "discord":    ("Discord",    ["Discord.exe"]),
    "vs code":    ("VS Code",    ["Code.exe"]),
    "spotify":    ("Spotify",    ["Spotify.exe"]),
    "steam":      ("Steam",      ["steam.exe"]),
    "notepad":    ("Notepad",    ["notepad.exe"]),
    "calculator": ("Calculator", ["CalculatorApp.exe", "Calculator.exe", "calc.exe"]),
    "paint":      ("Paint",      ["mspaint.exe", "PaintApp.exe"]),
}


# ------------------------------------------------------------------
# Low-level launch helpers — all fail-safe, all return bool/str
# instead of raising.
# ------------------------------------------------------------------

def _try_launch(args: list[str]) -> bool:
    """Attempt to spawn `args` as a detached process. Never raises."""
    try:
        kwargs = {"creationflags": _CREATE_NO_WINDOW} if _IS_WINDOWS else {}
        subprocess.Popen(args, **kwargs)
        return True
    except Exception as exc:
        logger.info("application_commands: launch attempt failed for %s: %s", args, exc)
        return False


def _open_builtin(command: str, label: str) -> str:
    if _try_launch([command]):
        return f"Opening {label}."
    logger.warning("application_commands: failed to launch builtin '%s'.", command)
    return f"I couldn't open {label}."


def _open_console_app(command: str, label: str) -> str:
    try:
        subprocess.Popen(
            ["cmd", "/c", "start", "", command],
            creationflags=_CREATE_NO_WINDOW if _IS_WINDOWS else 0,
        )
        return f"Opening {label}."
    except Exception as exc:
        logger.warning("application_commands: failed to open console app '%s': %s",
                        command, exc)
        return f"I couldn't open {label}."


def _open_settings() -> str:
    try:
        if not hasattr(os, "startfile"):
            return "Windows Settings is only supported on Windows."
        os.startfile("ms-settings:")  # type: ignore[attr-defined]
        return "Opening Windows Settings."
    except Exception as exc:
        logger.warning("application_commands: failed to open Windows Settings: %s", exc)
        return "I couldn't open Windows Settings."


def _open_folder(subfolder: str, label: str) -> str:
    try:
        path = Path.home() / subfolder
        if not path.exists():
            logger.warning("application_commands: folder not found: %s", path)
            return f"I couldn't find your {label} folder."

        if hasattr(os, "startfile"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            opener = "open" if platform.system() == "Darwin" else "xdg-open"
            subprocess.Popen([opener, str(path)])
        return f"Opening {label}."
    except Exception as exc:
        logger.warning("application_commands: failed to open folder '%s': %s", subfolder, exc)
        return f"I couldn't open your {label} folder."


def _open_thirdparty(phrase: str) -> str:
    info = _THIRDPARTY_APPS[phrase]
    label = info["label"]
    extra_args = info.get("extra_args", [])

    for cmd in info.get("commands", []):
        if _try_launch([cmd] + extra_args):
            return f"Opening {label}."

    for raw_path in info.get("paths", []):
        try:
            expanded = os.path.expandvars(raw_path)
            if Path(expanded).exists() and _try_launch([expanded] + extra_args):
                return f"Opening {label}."
        except Exception as exc:
            logger.info("application_commands: path attempt failed for %s: %s",
                        raw_path, exc)

    logger.warning("application_commands: could not locate %s.", label)
    return f"I couldn't find {label} on this system."


def _close_app(label: str, image_names: list[str]) -> str:
    if not _IS_WINDOWS:
        return "Closing applications is only supported on Windows."

    closed_any = False
    for image in image_names:
        try:
            result = subprocess.run(
                ["taskkill", "/IM", image, "/F"],
                capture_output=True,
                text=True,
                creationflags=_CREATE_NO_WINDOW,
            )
            if result.returncode == 0:
                closed_any = True
        except Exception as exc:
            logger.warning("application_commands: taskkill failed for '%s': %s", image, exc)

    if closed_any:
        return f"Closing {label}."
    return f"{label} doesn't appear to be running."


# ------------------------------------------------------------------
# Handler registries — built once at import time. Each phrase maps
# to a zero-arg callable returning the spoken response.
# ------------------------------------------------------------------

def _build_open_handlers() -> dict[str, Callable[[], str]]:
    handlers: dict[str, Callable[[], str]] = {}

    for phrase, cmd in _BUILTIN_APP_COMMANDS.items():
        handlers[phrase] = partial(_open_builtin, cmd, _label_for(phrase))

    for phrase, cmd in _CONSOLE_APP_COMMANDS.items():
        handlers[phrase] = partial(_open_console_app, cmd, _label_for(phrase))

    handlers["windows settings"] = _open_settings

    for phrase, subfolder in _USER_FOLDERS.items():
        handlers[phrase] = partial(_open_folder, subfolder, _label_for(phrase))

    for phrase in _THIRDPARTY_APPS:
        handlers[phrase] = partial(_open_thirdparty, phrase)

    return handlers


def _build_close_handlers() -> dict[str, Callable[[], str]]:
    return {
        phrase: partial(_close_app, label, images)
        for phrase, (label, images) in _CLOSE_TARGETS.items()
    }


_OPEN_HANDLERS = _build_open_handlers()
_CLOSE_HANDLERS = _build_close_handlers()

_OPEN_PATTERNS = {
    phrase: re.compile(rf"^{_OPEN_VERB} {re.escape(phrase)}$")
    for phrase in _OPEN_HANDLERS
}
_CLOSE_PATTERNS = {
    phrase: re.compile(rf"^{_CLOSE_VERB} {re.escape(phrase)}$")
    for phrase in _CLOSE_HANDLERS
}


def match(text: str) -> str | None:
    """
    `text` arrives already stripped + lowercased by CommandRouter.
    Returns a spoken confirmation (or friendly failure message) if an
    application open/close command matched, else None. Never raises.
    """
    try:
        for phrase, pattern in _OPEN_PATTERNS.items():
            if pattern.match(text):
                return _OPEN_HANDLERS[phrase]()

        for phrase, pattern in _CLOSE_PATTERNS.items():
            if pattern.match(text):
                return _CLOSE_HANDLERS[phrase]()
    except Exception as exc:
        logger.warning("application_commands: match() failed: %s", exc)
        return "I couldn't process that application command."

    return None