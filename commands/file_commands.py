"""
commands/file_commands.py
---------------------------
Phase 5.2 — File/filesystem commands: real screenshot capture via
pyautogui.

Supported patterns
-------------------
    take screenshot / take a screenshot / capture screenshot / screenshot

Screenshots are written to storage/screenshots/ (relative to the
project root, same convention as memory/personal_memory.py's
storage/memory.json) as:

    screenshot_YYYY-MM-DD_HH-MM-SS.png

pyautogui is imported lazily, inside the function that needs it, so
that a missing dependency or a headless/no-display environment can
never break module import (and therefore CommandRouter init) — it
only affects this one command, which degrades to a friendly message.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# storage/screenshots/  (relative to project root, same convention as
# storage/memory.json used by memory/personal_memory.py)
_STORAGE_DIR = Path(__file__).resolve().parent.parent / "storage" / "screenshots"

_SCREENSHOT_PHRASES = frozenset({
    "take screenshot",
    "take a screenshot",
    "capture screenshot",
    "screenshot",
})


def _take_screenshot() -> str:
    """
    Real action: capture the screen and save it under
    storage/screenshots/. Returns a spoken confirmation naming the
    file, or a friendly failure message on any error (missing
    pyautogui, no display, disk/permission issues, ...). Never
    raises.
    """
    try:
        import pyautogui  # lazy import — see module docstring
    except Exception as exc:
        logger.warning("file_commands: pyautogui unavailable: %s", exc)
        return "Screenshot capability isn't available on this system."

    try:
        _STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("file_commands: could not create screenshots dir: %s", exc)
        return "I couldn't create the screenshots folder."

    try:
        filename = datetime.now().strftime("screenshot_%Y-%m-%d_%H-%M-%S.png")
        path = _STORAGE_DIR / filename
        image = pyautogui.screenshot()
        image.save(str(path))
        logger.info("file_commands: screenshot saved to %s", path)
        return f"Screenshot saved as {filename}."
    except Exception as exc:
        logger.warning("file_commands: screenshot capture failed: %s", exc)
        return "I couldn't capture the screenshot."


def match(text: str) -> str | None:
    """
    `text` arrives already stripped + lowercased by CommandRouter.
    Returns a spoken confirmation (or friendly failure message) if a
    file command matched, else None. Never raises.
    """
    try:
        if text in _SCREENSHOT_PHRASES:
            return _take_screenshot()
    except Exception as exc:
        logger.warning("file_commands: match() failed: %s", exc)
        return "I couldn't process that file command."

    return None