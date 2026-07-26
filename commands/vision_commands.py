"""
commands/vision_commands.py
-----------------------------
Phase 6.2 — Atlas Vision: Gemini Vision command module.
Phase 6.3 — hides/restores Atlas's own window around the capture so
Gemini Vision analyzes Hydra's real desktop instead of Atlas itself.
Phase 6.5 — also recognizes specific questions about the current
screen ("What error am I getting?", "What website is this?", etc.)
and passes the recognized question through to VisionAnalyzer, so
Gemini answers that question instead of giving the generic
description. No new pipeline: this still reuses the exact same
capture -> analyze handoff as every other vision command.

Recognizes free-form requests to look at the screen, captures a
screenshot, and passes it to VisionAnalyzer for a natural-language
explanation from Gemini Vision.

    "analyze my screen"                  (generic — no question)
        -> hide Atlas's window (if registered via set_dashboard_window)
        -> wait briefly for Windows to redraw the desktop
        -> ScreenshotAnalyzer.capture()
        -> restore Atlas's window to exactly its previous state
        -> VisionAnalyzer.analyze(path)
        -> Gemini Vision explanation returned to the user

    "what error am i getting"            (question — Phase 6.5)
        -> same hide/capture/restore steps as above
        -> VisionAnalyzer.analyze(path, question=text)
        -> Gemini answers that specific question using the screenshot

No OCR. No object detection. Only Gemini Vision, via VisionAnalyzer.
This module stays a thin router: it owns none of the Gemini-specific
logic, only the phrase matching and the capture -> analyze handoff.

Designed to never raise: any internal error is caught and turned
into a friendly string so a single bad attempt can never take down
the chat pipeline.

Vision needs a GeminiClient to talk to Gemini Vision, but Atlas must
have exactly one GeminiClient — the instance dashboard.py already
builds. Since CommandRouter's contract requires every module to
expose a plain match(text) -> str | None function (no extra
parameters), that one client is handed in once via configure() at
startup and held in a module-level slot for match() to reuse. This
is not a second client and not a lazy/env-var fallback — it's just a
reference to the client Dashboard already owns.

Public API
----------
configure(gemini_client) -> None
    Called once by CommandRouter at startup with Dashboard's single
    GeminiClient instance (may be None if Gemini isn't configured).
set_dashboard_window(window) -> None
    Called once by dashboard.py at startup with Atlas's own
    DashboardWindow instance, so it can be hidden/restored around a
    capture (may be omitted/None; capture then behaves as in 6.2).
match(text: str) -> str | None
    Returns a natural-language screen description (or a friendly
    failure string) if `text` matches a known vision command,
    otherwise None (meaning: not a vision command, let the router
    keep checking other modules). If `text` matches a recognized
    question phrase (Phase 6.5), the returned text answers that
    question specifically rather than describing the whole screen.
"""

from __future__ import annotations

import logging
import time

from PyQt6.QtWidgets import QApplication

from vision.screenshot_analyzer import ScreenshotAnalyzer
from vision.vision_analyzer import VisionAnalyzer
from PyQt6.QtCore import Qt, QTimer

logger = logging.getLogger(__name__)

# The single GeminiClient instance owned by dashboard.py, handed in
# via configure(). Never constructed here — only ever referenced.
_gemini_client = None

# Atlas's own DashboardWindow instance, handed in via
# set_dashboard_window(). Used only to hide Atlas out of the way
# before a capture and restore it afterward — never constructed
# here, never a second window, just a reference to the one
# dashboard.py already owns. May remain None (e.g. headless/test
# use), in which case capture behaves exactly as it did in Phase 6.2.
_dashboard_window = None

# Phase 6.3 — time (seconds) given to Windows to redraw the desktop
# after Atlas hides itself and before the screenshot is taken.
_HIDE_REDRAW_DELAY_SECONDS = 0.5


def configure(gemini_client) -> None:
    """
    Register the shared GeminiClient instance for this module to use.
    Called once by CommandRouter.__init__ with the same client
    dashboard.py already created for chat.
    """
    global _gemini_client
    _gemini_client = gemini_client


def set_dashboard_window(window) -> None:
    """
    Register Atlas's own DashboardWindow instance so vision commands
    can briefly hide it before capturing the screen — otherwise
    ScreenshotAnalyzer only ever captures Atlas itself — and restore
    it to exactly its previous state afterward.

    Called once by dashboard.py at startup, independently of
    configure(): this is a UI handle, not a shared AI service, so it
    isn't threaded through CommandRouter. If this is never called
    (or is called with None), match() simply skips the hide/restore
    step, same as before Phase 6.3.
    """
    global _dashboard_window
    _dashboard_window = window


def _hide_dashboard_for_capture():
    """
    Hide Atlas's window so the upcoming capture sees the real desktop
    instead of Atlas. Returns the window's previous Qt window state
    (so it can be restored exactly), or None if no window is
    registered or hiding fails for any reason. Never raises.
    """
    window = _dashboard_window
    if window is None:
        return None
    try:
        previous_state = window.windowState()
        window.showMinimized()
        QApplication.processEvents()
        time.sleep(_HIDE_REDRAW_DELAY_SECONDS)
        return previous_state
    except Exception as exc:
        logger.warning("vision_commands: failed to hide dashboard: %s", exc)
        return None


def _restore_dashboard(previous_state) -> None:
    """
    Restore Atlas exactly how it was before hiding.

    `setWindowState(WindowMinimized)` in _hide_dashboard_for_capture()
    doesn't add the minimized flag, it *replaces* the window's whole
    state — so by the time we get here the window is genuinely
    minimized, not just "fullscreen but hidden". Asking Qt to jump
    straight from minimized to fullscreen in one call (even with a
    processEvents() in between) is unreliable: many window managers
    (Windows' DWM in particular) only honor the fullscreen request if
    the window has already been un-minimized and given a turn of the
    event loop to settle first. Skipping that step is why Atlas was
    coming back as a normal, centered window instead of fullscreen.

    So restoration happens in two steps:
      1. Un-minimize to a normal, on-screen state right now.
      2. Defer the actual fullscreen (or prior-state) restore to the
         *next* event loop iteration via QTimer.singleShot(0, ...),
         giving the window manager time to process step 1 first.
    """

    window = _dashboard_window
    if window is None:
        return

    try:
        was_fullscreen = previous_state is not None and bool(
            previous_state & Qt.WindowState.WindowFullScreen
        )

        # Step 1: un-minimize to a normal state and get back on screen.
        window.setWindowState(Qt.WindowState.WindowNoState)
        window.show()
        QApplication.processEvents()

        def _finish_restore():
            try:
                # Step 2: now that the window manager has had a chance
                # to process the un-minimize, apply the real target
                # state.
                if was_fullscreen:
                    window.showFullScreen()
                elif previous_state is not None:
                    window.setWindowState(previous_state)
                    window.show()
                else:
                    window.show()

                window.raise_()
                window.activateWindow()
                QApplication.processEvents()
            except Exception as exc:
                logger.warning(
                    "vision_commands: failed to finish dashboard restore: %s",
                    exc,
                )

        QTimer.singleShot(0, _finish_restore)

    except Exception as exc:
        logger.warning(
            "vision_commands: failed to restore dashboard: %s",
            exc,
        )

# Phrases that should trigger a screen capture + Gemini Vision
# analysis. Text arriving here has already been lowercased and
# whitespace-collapsed by CommandRouter, so patterns are written in
# that form.
_VISION_PHRASES = (
    "analyze my screen",
    "analyze screen",
    "describe my screen",
    "look at my screen",
    "what is on my screen",
    "what's on my screen",
    "whats on my screen",
    "read my screen",
    "explain this screen",
    "capture screen",
    "take screen for analysis",
    "take screenshot for analysis",
)

# Phase 6.5 — specific questions about the current screen. Matched
# separately from _VISION_PHRASES because these carry a question
# through to VisionAnalyzer (Gemini answers the question, not the
# generic rundown) instead of triggering the plain description.
#
# Matching strips a trailing "?" or "." before comparing (Hydra may
# or may not type the punctuation), but the *original* text — not
# the stripped form — is what gets passed on as the question, so
# Gemini still sees it phrased naturally.
_VISION_QUESTION_PHRASES = (
    "what error am i getting",
    "what is this",
    "what does this code do",
    "what website is this",
    "what project am i working on",
    "what file is open",
    "summarize this page",
    "explain this traceback",
    "what should i do next",
    "what is wrong here",
    "what am i looking at",
)

_CAPTURE_FAILED_MESSAGE = "I couldn't capture the screen."
_ANALYSIS_FAILED_MESSAGE = "I couldn't analyze the screenshot."


def match(text: str) -> str | None:
    print(f"[VISION] Received: {text!r}")
    """
    Check `text` against known vision command phrases. On a match,
    captures the screen via ScreenshotAnalyzer, then sends it to
    VisionAnalyzer for a Gemini Vision explanation. Returns None if
    `text` isn't a vision command.
    """
    try:
        # Phase 6.5 — a question phrase may arrive with trailing
        # punctuation ("What error am I getting?", "Summarize this
        # page.") that CommandRouter's lowercase/whitespace-collapse
        # doesn't strip. Compare against a punctuation-stripped form,
        # but keep `text` itself as the question passed to
        # VisionAnalyzer so Gemini sees it phrased the way Hydra
        # actually typed it.
        stripped_text = text.rstrip("?.").strip()

        is_generic_command = text in _VISION_PHRASES
        is_question = stripped_text in _VISION_QUESTION_PHRASES

        if not is_generic_command and not is_question:
            return None

        question = text if is_question else None

        # Phase 6.3 — hide Atlas out of the way so the capture below
        # sees Hydra's actual desktop instead of the Atlas dashboard.
        # Restoration is guaranteed via finally, even if capture
        # raises or returns nothing.
        previous_state = _hide_dashboard_for_capture()
        try:
            screenshot_path = ScreenshotAnalyzer().capture()
        finally:
            _restore_dashboard(previous_state)

        if not screenshot_path:
            return _CAPTURE_FAILED_MESSAGE

        explanation = VisionAnalyzer(_gemini_client).analyze(
            screenshot_path, question=question
        )
        return explanation or _ANALYSIS_FAILED_MESSAGE
    except Exception as exc:
        logger.warning("vision_commands.match() failed: %s", exc)
        return _ANALYSIS_FAILED_MESSAGE