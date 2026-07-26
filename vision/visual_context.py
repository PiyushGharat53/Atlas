"""
vision/visual_context.py
---------------------------
Phase 6.4 — Atlas Vision: Visual Context Memory.

Holds a single, in-memory snapshot of the most recent successful
screen analysis so other parts of Atlas (today or in future phases)
can ask "what was Atlas last looking at?" without re-running Gemini
Vision or reaching into vision_analyzer.py directly.

This is deliberately NOT persistence:
    - Nothing here is written to disk.
    - Nothing here touches Atlas Memory.
    - Nothing here survives a restart — it's a plain module-level
      variable, cleared whenever the process restarts (or whenever
      clear() is called explicitly).

Only the latest analysis is kept. Every update() call replaces the
previous snapshot entirely rather than merging into it, so callers
never have to worry about stale fields lingering from an older,
unrelated screenshot.

No OCR. No OpenCV. No object detection. No automation. This module
only stores whatever VisionAnalyzer already produced — it never
inspects the screenshot itself.

Public API
----------
update(...) -> None
    Replace the stored context with a new snapshot. All fields are
    optional keyword arguments; omitted fields fall back to their
    empty defaults (see VisualContext below). Never raises.
get() -> VisualContext | None
    Return the current snapshot, or None if nothing has been stored
    yet (or it was cleared).
clear() -> None
    Discard the current snapshot. Never raises.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Optional

logger = logging.getLogger(__name__)


@dataclass
class VisualContext:
    """
    A single snapshot of "what Atlas last saw" on screen.

    Every field is optional because a given screenshot may not have
    all of these things — e.g. a plain webpage has no terminal_error,
    a code editor may have no webpage, etc. Fields left unset by a
    given phase simply stay at their defaults; future phases can
    start populating more of them without any change to this shape
    or to the update()/get()/clear() API.
    """

    primary_application: Optional[str] = None
    secondary_applications: List[str] = field(default_factory=list)
    webpage: Optional[str] = None
    document_name: Optional[str] = None
    terminal_error: Optional[str] = None
    summary: Optional[str] = None
    raw_response: Optional[str] = None


class VisualContextManager:
    """
    Holds the single latest VisualContext snapshot in memory.

    Atlas has exactly one of these — a module-level instance below —
    the same "one shared instance, referenced not re-constructed"
    pattern already used for GeminiClient and DashboardWindow
    elsewhere in the vision/commands modules. Callers outside this
    module should use the module-level update()/get()/clear()
    functions rather than constructing their own VisualContextManager.
    """

    def __init__(self) -> None:
        self._context: Optional[VisualContext] = None

    def update(
        self,
        primary_application: Optional[str] = None,
        secondary_applications: Optional[List[str]] = None,
        webpage: Optional[str] = None,
        document_name: Optional[str] = None,
        terminal_error: Optional[str] = None,
        summary: Optional[str] = None,
        raw_response: Optional[str] = None,
    ) -> None:
        """
        Replace the stored snapshot with a new one built from the
        given fields. This is a full replacement, not a merge — the
        previous snapshot (if any) is discarded, since only the most
        recent successful analysis should ever be kept.
        """
        try:
            self._context = VisualContext(
                primary_application=primary_application,
                secondary_applications=list(secondary_applications)
                if secondary_applications
                else [],
                webpage=webpage,
                document_name=document_name,
                terminal_error=terminal_error,
                summary=summary,
                raw_response=raw_response,
            )
        except Exception as exc:
            logger.warning("VisualContextManager: failed to update context: %s", exc)

    def get(self) -> Optional[VisualContext]:
        """Return the current snapshot, or None if none is stored."""
        return self._context

    def clear(self) -> None:
        """Discard the current snapshot, if any."""
        try:
            self._context = None
        except Exception as exc:
            logger.warning("VisualContextManager: failed to clear context: %s", exc)


# The single VisualContextManager instance for all of Atlas to share.
# Never construct a second one — use the module-level functions below.
_manager = VisualContextManager()


def update(
    primary_application: Optional[str] = None,
    secondary_applications: Optional[List[str]] = None,
    webpage: Optional[str] = None,
    document_name: Optional[str] = None,
    terminal_error: Optional[str] = None,
    summary: Optional[str] = None,
    raw_response: Optional[str] = None,
) -> None:
    """Replace the stored visual context. See VisualContextManager.update(). Never raises."""
    _manager.update(
        primary_application=primary_application,
        secondary_applications=secondary_applications,
        webpage=webpage,
        document_name=document_name,
        terminal_error=terminal_error,
        summary=summary,
        raw_response=raw_response,
    )


def get() -> Optional[VisualContext]:
    """Return the current visual context snapshot, or None if none is stored."""
    return _manager.get()


def clear() -> None:
    """Discard the current visual context snapshot, if any. Never raises."""
    _manager.clear()