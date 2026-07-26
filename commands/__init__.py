"""
commands/
---------
Phase 5.1 — Command Architecture.

A stdlib-only package that detects imperative commands ("open chrome",
"shutdown computer", "take screenshot", ...) in free-form user text
and routes them to a canned confirmation response. This phase is
detection + routing ONLY — no subprocess calls, no real OS actions.
Those land in a later phase once this architecture is proven stable.

Each *_commands.py module exposes a single function:

    match(text: str) -> str | None

`text` arrives already stripped + lowercased by CommandRouter. A
module returns a response string on a match, or None otherwise, and
must never raise — CommandRouter treats any exception as "no match"
and moves on to the next module.
"""

from __future__ import annotations

from commands.command_router import CommandRouter

__all__ = ["CommandRouter"]