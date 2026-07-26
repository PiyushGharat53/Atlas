"""
commands/system_commands.py
-----------------------------
Phase 5.2 — System commands.

    lock computer / lock pc / lock system
        -> REAL ACTION: ctypes.windll.user32.LockWorkStation() (Windows
           only). On any other platform, or on failure, a friendly
           message is returned instead — the lock is never assumed to
           have happened.

    shutdown / restart (any phrasing below)
        -> NOT executed yet, intentionally. Returns a fixed
           "Confirmation system not implemented yet." message so a
           destructive action can never be triggered by an offhand
           phrase until a real confirmation flow exists.

Natural phrasing supported
---------------------------
    lock:     lock computer, lock pc, lock system
    shutdown: shutdown computer, shut down system, turn off pc,
              shutdown system, turn off computer
    restart:  restart computer, reboot system, restart system,
              reboot computer
"""

from __future__ import annotations

import logging
import platform

logger = logging.getLogger(__name__)

_LOCK_PHRASES = frozenset({
    "lock computer",
    "lock pc",
    "lock system",
})

_SHUTDOWN_PHRASES = frozenset({
    "shutdown computer",
    "shut down computer",
    "shut down system",
    "shutdown system",
    "turn off pc",
    "turn off computer",
})

_RESTART_PHRASES = frozenset({
    "restart computer",
    "restart system",
    "reboot computer",
    "reboot system",
})

_DEFERRED_MESSAGE = "Shutdown requested. Confirmation system not implemented yet."


def _lock_computer() -> str:
    """
    Real action: lock the workstation on Windows via ctypes. On any
    other OS, or if the call fails for any reason, returns a friendly
    message instead of raising. Never raises.
    """
    if platform.system() != "Windows":
        logger.info("system_commands: lock requested on non-Windows platform (%s).",
                    platform.system())
        return "Lock command is only supported on Windows."

    try:
        import ctypes
        ctypes.windll.user32.LockWorkStation()  # type: ignore[attr-defined]
        return "Locking computer."
    except Exception as exc:
        logger.warning("system_commands: lock failed: %s", exc)
        return "I couldn't lock the computer."


def match(text: str) -> str | None:
    """
    `text` arrives already stripped + lowercased by CommandRouter.
    Returns a spoken confirmation (or friendly failure message) if a
    system command matched, else None. Never raises.
    """
    try:
        if text in _LOCK_PHRASES:
            return _lock_computer()

        if text in _SHUTDOWN_PHRASES or text in _RESTART_PHRASES:
            # Deliberately not executed yet — see module docstring.
            return _DEFERRED_MESSAGE
    except Exception as exc:
        logger.warning("system_commands: match() failed: %s", exc)
        return "I couldn't process that system command."

    return None