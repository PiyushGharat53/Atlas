"""
commands/productivity_commands.py
------------------------------------
Phase 5.5 — Desktop productivity: window management, keyboard
shortcuts, browser shortcuts, and a handful of system utility panels.

Supported patterns
-------------------
Window management (pyautogui.hotkey):
    show desktop        -> Win+D
    minimize window      -> Win+Down
    maximize window       -> Win+Up
    restore window        -> Alt+Space, then R
    close window          -> Alt+F4
    switch window          -> Alt+Tab

Keyboard shortcuts (pyautogui.hotkey / press):
    copy       -> Ctrl+C
    paste      -> Ctrl+V
    cut        -> Ctrl+X
    undo       -> Ctrl+Z
    redo       -> Ctrl+Y
    save       -> Ctrl+S
    select all -> Ctrl+A
    refresh    -> F5

Browser shortcuts (pyautogui.hotkey):
    new tab    -> Ctrl+T
    close tab  -> Ctrl+W
    reopen tab -> Ctrl+Shift+T

System utilities (subprocess.Popen):
    open task manager   -> taskmgr.exe
    open control panel  -> control.exe
    open device manager -> devmgmt.msc (via os.startfile, falling
                            back to `mmc devmgmt.msc`)
    open run dialog     -> Win+R

Design notes
------------
This module follows the same fail-safe style as application_commands.py
and filesystem_commands.py:
- pyautogui is imported lazily, inside the function that needs it, so
  a missing dependency or a headless/no-display environment can never
  break module import (and therefore CommandRouter init) — it only
  affects the commands that need a keypress, which degrade to a
  friendly message.
- Every subprocess launch is wrapped in try/except and returns a
  friendly string instead of raising.
- All commands here are fixed, single-shot phrases (no free-form
  arguments), so a simple phrase -> handler dict is used, matching
  the style of system_commands.py / media_commands.py rather than
  application_commands.py's verb-flexible regex registry — there's
  no "open/launch/start" ambiguity to resolve for "copy" or "save".
- Every action fires a detached call (hotkey press or Popen) and
  returns immediately; nothing here blocks the UI thread.

Note on overlap: "open task manager" is also matched by
application_commands.py (Phase 5.3), which runs earlier in
CommandRouter's module order. That module will answer first, so this
module's own "open task manager" handler is a harmless backup that
currently never fires — both return the same friendly confirmation,
so behaviour is unaffected either way.
"""

from __future__ import annotations

import logging
import os
import platform
import subprocess
import time
from typing import Callable

logger = logging.getLogger(__name__)

_IS_WINDOWS = platform.system() == "Windows"

# Windows-only: suppress the console window that would otherwise
# briefly flash when subprocess launches a console-based helper.
_CREATE_NO_WINDOW = 0x08000000 if _IS_WINDOWS else 0


# ------------------------------------------------------------------
# Low-level helpers — all fail-safe, all return a friendly string
# instead of raising.
# ------------------------------------------------------------------

def _press_hotkey(keys: list[str], success_message: str) -> str:
    """Press a combination of keys together (e.g. Ctrl+C). Never raises."""
    try:
        import pyautogui  # lazy import — see module docstring
    except Exception as exc:
        logger.warning("productivity_commands: pyautogui unavailable: %s", exc)
        return "Keyboard shortcuts aren't available on this system."

    try:
        pyautogui.hotkey(*keys)
        return success_message
    except Exception as exc:
        logger.warning("productivity_commands: hotkey %s failed: %s", keys, exc)
        return "I couldn't perform that action."


def _press_key(key: str, success_message: str) -> str:
    """Press a single key (e.g. F5). Never raises."""
    try:
        import pyautogui  # lazy import — see module docstring
    except Exception as exc:
        logger.warning("productivity_commands: pyautogui unavailable: %s", exc)
        return "Keyboard shortcuts aren't available on this system."

    try:
        pyautogui.press(key)
        return success_message
    except Exception as exc:
        logger.warning("productivity_commands: press('%s') failed: %s", key, exc)
        return "I couldn't perform that action."


def _restore_window() -> str:
    """
    Restore the active window via the system menu (Alt+Space, then R).
    Windows has no single dedicated "restore" hotkey distinct from the
    minimize/restore toggle on Win+Down, so the system-menu route is
    used instead for a deterministic action. Never raises.
    """
    try:
        import pyautogui  # lazy import — see module docstring
    except Exception as exc:
        logger.warning("productivity_commands: pyautogui unavailable: %s", exc)
        return "Keyboard shortcuts aren't available on this system."

    try:
        pyautogui.hotkey("alt", "space")
        time.sleep(0.15)
        pyautogui.press("r")
        return "Restoring window."
    except Exception as exc:
        logger.warning("productivity_commands: restore window failed: %s", exc)
        return "I couldn't restore that window."


def _launch_exe(args: list[str], success_message: str) -> str:
    """Launch a detached process via subprocess.Popen. Never raises."""
    try:
        kwargs = {"creationflags": _CREATE_NO_WINDOW} if _IS_WINDOWS else {}
        subprocess.Popen(args, **kwargs)
        return success_message
    except Exception as exc:
        logger.warning("productivity_commands: launch failed for %s: %s", args, exc)
        return "I couldn't open that."


def _open_device_manager() -> str:
    """
    Open Device Manager. devmgmt.msc is a Microsoft Management
    Console snap-in file, not a directly-executable program, so
    os.startfile (which respects the .msc file association) is tried
    first, falling back to launching it explicitly through mmc.exe.
    Never raises.
    """
    try:
        if hasattr(os, "startfile"):
            os.startfile("devmgmt.msc")  # type: ignore[attr-defined]
            return "Opening Device Manager."
    except Exception as exc:
        logger.info(
            "productivity_commands: os.startfile('devmgmt.msc') failed, "
            "falling back to mmc: %s", exc,
        )

    return _launch_exe(["mmc", "devmgmt.msc"], "Opening Device Manager.")


# ------------------------------------------------------------------
# Phrase -> handler registry. Every command in this module is a
# fixed, argument-free phrase, so a direct dict lookup is enough —
# no regex or verb-flexibility needed.
# ------------------------------------------------------------------

_HANDLERS: dict[str, Callable[[], str]] = {
    # Window management
    "show desktop": lambda: _press_hotkey(["win", "d"], "Showing desktop."),
    "minimize window": lambda: _press_hotkey(["win", "down"], "Minimizing window."),
    "maximize window": lambda: _press_hotkey(["win", "up"], "Maximizing window."),
    "restore window": _restore_window,
    "close window": lambda: _press_hotkey(["alt", "f4"], "Closing window."),
    "switch window": lambda: _press_hotkey(["alt", "tab"], "Switching window."),

    # Keyboard shortcuts
    "copy": lambda: _press_hotkey(["ctrl", "c"], "Copying."),
    "paste": lambda: _press_hotkey(["ctrl", "v"], "Pasting."),
    "cut": lambda: _press_hotkey(["ctrl", "x"], "Cutting."),
    "undo": lambda: _press_hotkey(["ctrl", "z"], "Undoing."),
    "redo": lambda: _press_hotkey(["ctrl", "y"], "Redoing."),
    "save": lambda: _press_hotkey(["ctrl", "s"], "Saving current document."),
    "select all": lambda: _press_hotkey(["ctrl", "a"], "Selecting all."),
    "refresh": lambda: _press_key("f5", "Refreshing."),

    # Browser shortcuts
    "new tab": lambda: _press_hotkey(["ctrl", "t"], "Opening new tab."),
    "close tab": lambda: _press_hotkey(["ctrl", "w"], "Closing tab."),
    "reopen tab": lambda: _press_hotkey(["ctrl", "shift", "t"], "Reopening tab."),

    # System utilities
    "open task manager": lambda: _launch_exe(["taskmgr.exe"], "Opening Task Manager."),
    "open control panel": lambda: _launch_exe(["control.exe"], "Opening Control Panel."),
    "open device manager": _open_device_manager,
    "open run dialog": lambda: _press_hotkey(["win", "r"], "Opening Run dialog."),
}


def match(text: str) -> str | None:
    """
    `text` arrives already stripped + lowercased by CommandRouter.
    Returns a spoken confirmation (or friendly failure message) if a
    productivity command matched, else None. Never raises.
    """
    try:
        handler = _HANDLERS.get(text)
        if handler is not None:
            return handler()
    except Exception as exc:
        logger.warning("productivity_commands: match() failed: %s", exc)
        return "I couldn't process that productivity command."

    return None