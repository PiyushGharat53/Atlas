"""
commands/media_commands.py
-----------------------------
Phase 5.2 — Media/volume commands: real key presses via
pyautogui.press().

Supported patterns
-------------------
    volume up:   volume up, increase volume, turn up volume, raise volume
    volume down: volume down, decrease volume, turn down volume, lower volume
    mute:        mute volume, mute sound, mute audio, mute

pyautogui is imported lazily, inside the function that needs it, so a
missing dependency or a headless/no-display/no-audio environment can
never break module import (and therefore CommandRouter init) — it
only affects these commands, which degrade to a friendly message.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_VOLUME_UP_PHRASES = frozenset({
    "volume up",
    "increase volume",
    "turn up volume",
    "raise volume",
})

_VOLUME_DOWN_PHRASES = frozenset({
    "volume down",
    "decrease volume",
    "turn down volume",
    "lower volume",
})

_MUTE_PHRASES = frozenset({
    "mute volume",
    "mute sound",
    "mute audio",
    "mute",
})


def _press_key(key: str, success_message: str) -> str:
    """
    Real action: press a media key via pyautogui. Returns
    `success_message` on success, or a friendly failure message on
    any error (missing pyautogui, no display, unsupported platform,
    ...). Never raises.
    """
    try:
        import pyautogui  # lazy import — see module docstring
    except Exception as exc:
        logger.warning("media_commands: pyautogui unavailable: %s", exc)
        return "Volume control isn't available on this system."

    try:
        pyautogui.press(key)
        return success_message
    except Exception as exc:
        logger.warning("media_commands: press(%s) failed: %s", key, exc)
        return "I couldn't adjust the volume."


def match(text: str) -> str | None:
    """
    `text` arrives already stripped + lowercased by CommandRouter.
    Returns a spoken confirmation (or friendly failure message) if a
    media command matched, else None. Never raises.
    """
    try:
        if text in _VOLUME_UP_PHRASES:
            return _press_key("volumeup", "Increasing volume.")

        if text in _VOLUME_DOWN_PHRASES:
            return _press_key("volumedown", "Decreasing volume.")

        if text in _MUTE_PHRASES:
            return _press_key("volumemute", "Muting volume.")
    except Exception as exc:
        logger.warning("media_commands: match() failed: %s", exc)
        return "I couldn't process that media command."

    return None