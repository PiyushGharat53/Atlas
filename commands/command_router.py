"""
commands/command_router.py
---------------------------
Phase 5.1 — Command Architecture: detection + routing only.

CommandRouter inspects free-form user text and, if it matches a known
command pattern, returns a canned confirmation string. No actual OS
action is taken in this phase — every command module below just maps
text to a response string, ready for a later phase to wire up real
actions (subprocess calls, etc.) behind the same `match()` functions
without touching this router or dashboard.py again.

stdlib only. Designed to never raise: any internal matching error is
caught and treated as "not a command" (route() returns None) so a
single bad pattern can never take down the chat pipeline.

Public API
----------
CommandRouter(gemini_client=None)
    `gemini_client` is Atlas's single GeminiClient instance (the one
    dashboard.py builds). It is forwarded to vision_commands so
    vision analysis reuses it instead of creating its own — no other
    module currently needs it. Passing None is fine; vision commands
    just degrade gracefully.
CommandRouter.route(text: str) -> str | None
    Returns a response string if `text` matches a known command,
    otherwise None (meaning: not a command, fall through to the
    normal Gemini/memory pipeline).
"""

from __future__ import annotations

import logging

from commands import (
    browser_commands,
    system_commands,
    file_commands,
    vision_commands,
    filesystem_commands,
    media_commands,
    application_commands,
    productivity_commands,
    utility_commands,
)

logger = logging.getLogger(__name__)


class CommandRouter:
    """
    Tries each command module in turn against the normalized input
    text. The first module that returns a non-None response wins.
    Order is fixed and deliberate (browser → system → file → vision →
    filesystem → media → application → productivity → utility) so
    that if two phases from now a pattern collision is ever
    introduced, behaviour stays predictable rather than depending on
    dict-ordering or import order.
    """

    def __init__(self, gemini_client=None) -> None:
        self._modules = (
            browser_commands,
            system_commands,
            file_commands,
            vision_commands,
            filesystem_commands,
            media_commands,
            application_commands,
            productivity_commands,
            utility_commands,
        )

        # Vision needs Atlas's one GeminiClient to talk to Gemini
        # Vision. Handing it off here — rather than letting
        # vision_commands build/find its own — keeps CommandRouter as
        # the single place that wires dependencies into command
        # modules, while match() signatures stay uniform. Never
        # raises: a bad client (e.g. None) just means vision commands
        # degrade to a friendly failure string, same as any other
        # unavailable dependency.
        try:
            vision_commands.configure(gemini_client)
        except Exception as exc:
            logger.warning("CommandRouter: vision_commands.configure() failed: %s", exc)

        logger.info("CommandRouter ready (%d command modules).", len(self._modules))

    def route(self, text: str) -> str | None:
        """
        Check `text` against every registered command module. Returns
        the first non-None response, or None if nothing matched (or
        on any internal error). Never raises.
        """
        if not text or not str(text).strip():
            return None

        try:
            # Collapse internal whitespace too (not just strip), so
            # stray double-spaces from voice transcription don't
            # silently miss an otherwise-exact command match.
            normalized = " ".join(str(text).strip().lower().split())
        except Exception as exc:
            logger.warning("CommandRouter: failed to normalize text: %s", exc)
            return None

        for module in self._modules:
            try:
                response = module.match(normalized)
            except Exception as exc:
                logger.warning(
                    "CommandRouter: %s.match() failed: %s", module.__name__, exc
                )
                continue
            if response:
                return response

        return None