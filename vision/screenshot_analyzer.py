"""
vision/screenshot_analyzer.py
------------------------------
Phase 6.1 — Atlas Vision: screenshot capture architecture only.

ScreenshotAnalyzer is a pure backend class responsible for capturing
the current screen and saving it to disk. This phase ONLY captures
screenshots — no analysis, no Gemini Vision, no OCR. Those are wired
up in later phases on top of this same capture() method, so the
public API is kept intentionally small and stable.

Windows-first implementation. Designed to never raise: any internal
capture error is caught and treated as "capture failed" (capture()
returns None) so a single bad screenshot attempt can never take down
the assistant.

Public API
----------
ScreenshotAnalyzer()
ScreenshotAnalyzer.capture() -> Path | None
    Captures the current screen, saves it under
    storage/screenshots/, and returns the saved file's Path.
    Returns None if capture fails for any reason.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# Screenshots are stored relative to the project root, alongside any
# other persisted assistant data (memory, logs, etc.).
SCREENSHOT_DIR = Path("storage") / "screenshots"


class ScreenshotAnalyzer:
    """
    Captures the current screen and saves it to storage/screenshots/.

    No PyQt. No UI. No Gemini. Pure backend — later phases (Gemini
    Vision, OCR) build on top of capture() without modifying it.
    """

    def __init__(self) -> None:
        self._ensure_screenshot_dir()

    def _ensure_screenshot_dir(self) -> None:
        """Create storage/screenshots/ if it doesn't already exist."""
        try:
            SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            logger.warning(
                "ScreenshotAnalyzer: failed to create screenshot dir: %s", exc
            )

    def _build_filename(self) -> str:
        """Return a timestamped filename: vision_YYYY-MM-DD_HH-MM-SS.png"""
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        return f"vision_{timestamp}.png"

    def capture(self) -> Path | None:
        """
        Capture the current screen and save it as a PNG inside
        storage/screenshots/. Returns the saved Path on success, or
        None if anything goes wrong (missing dependency, capture
        failure, disk error, etc.). Never raises.
        """
        try:
            # Imported lazily so a missing/broken Pillow install can
            # never prevent the rest of Atlas from starting up.
            from PIL import ImageGrab
        except Exception as exc:
            logger.warning(
                "ScreenshotAnalyzer: Pillow ImageGrab unavailable: %s", exc
            )
            return None

        try:
            self._ensure_screenshot_dir()
            filename = self._build_filename()
            filepath = SCREENSHOT_DIR / filename

            image = ImageGrab.grab()
            image.save(filepath, "PNG")

            logger.info("ScreenshotAnalyzer: captured screen to %s", filepath)
            return filepath
        except Exception as exc:
            logger.warning("ScreenshotAnalyzer: capture failed: %s", exc)
            return None