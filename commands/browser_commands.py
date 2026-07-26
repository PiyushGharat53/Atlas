"""
commands/browser_commands.py
-----------------------------
Phase 5.2 — Browser commands: real actions via webbrowser.open().

Supported patterns
-------------------
    open/launch/start/run chrome
    open/launch/start/run chatgpt
    open/launch/start/run gmail
    open/launch/start/run youtube
    open/launch/start/run github
    search google for <query>
    search youtube for <query>

Every entry point is wrapped so a broken browser registration, a
headless environment, or any other webbrowser-module failure returns
a friendly string instead of raising — CommandRouter, and therefore
the whole chat pipeline, must never see an exception from here.
"""

from __future__ import annotations

import logging
import re
import webbrowser
from urllib.parse import quote_plus

logger = logging.getLogger(__name__)

# Same verb set for every destination — "open chrome", "launch chrome",
# "start chrome", and "run chrome" all resolve identically. This is a
# deliberate superset of the minimum spec (which only required a
# couple of verbs per target) so command phrasing is uniform and
# predictable across the whole browser_commands module.
_VERB = r"(?:open|launch|start|run)"

# target keyword -> (url, spoken label)
_TARGETS: dict[str, tuple[str, str]] = {
    "chrome":  ("https://www.google.com",   "Chrome"),
    "chatgpt": ("https://chat.openai.com",  "ChatGPT"),
    "gmail":   ("https://mail.google.com",  "Gmail"),
    "youtube": ("https://www.youtube.com",  "YouTube"),
    "github":  ("https://www.github.com",   "GitHub"),
}

_TARGET_PATTERNS: dict[str, re.Pattern] = {
    name: re.compile(rf"^{_VERB} {name}$") for name in _TARGETS
}

_GOOGLE_SEARCH_RE = re.compile(r"^search google for (.+)$")
_YOUTUBE_SEARCH_RE = re.compile(r"^search youtube for (.+)$")


def _open_url(url: str, success_message: str) -> str:
    """
    Attempt to open `url` in the system's default browser. Returns
    `success_message` on success, or a friendly fallback string on
    any failure. Never raises.
    """
    try:
        opened = webbrowser.open(url)
    except Exception as exc:
        logger.warning("browser_commands: webbrowser.open(%s) raised: %s", url, exc)
        return "I couldn't open that in your browser."

    if not opened:
        logger.warning("browser_commands: webbrowser.open(%s) reported failure.", url)
        return "I couldn't open that in your browser."

    return success_message


def match(text: str) -> str | None:
    """
    `text` arrives already stripped + lowercased by CommandRouter.
    Returns a spoken confirmation (or friendly failure message) if a
    browser command matched, else None. Never raises.
    """
    try:
        for name, pattern in _TARGET_PATTERNS.items():
            if pattern.match(text):
                url, label = _TARGETS[name]
                return _open_url(url, f"Opening {label}.")

        m = _GOOGLE_SEARCH_RE.match(text)
        if m:
            query = m.group(1).strip()
            if query:
                url = f"https://www.google.com/search?q={quote_plus(query)}"
                return _open_url(url, f"Searching Google for {query}.")

        m = _YOUTUBE_SEARCH_RE.match(text)
        if m:
            query = m.group(1).strip()
            if query:
                url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
                return _open_url(url, f"Searching YouTube for {query}.")
    except Exception as exc:
        logger.warning("browser_commands: match() failed: %s", exc)
        return "I couldn't process that browser command."

    return None