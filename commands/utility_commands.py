"""
commands/utility_commands.py
-------------------------------
Phase 5.1 — Utility/misc command detection.

No commands are defined in this phase. This module exists as a
placeholder slot in CommandRouter's module list so future utility
commands (e.g. "what time is it", "set a timer for ...") have a
dedicated, already-wired home without touching command_router.py or
dashboard.py again.

Supported patterns
-------------------
    (none yet)
"""

from __future__ import annotations

_STATIC: dict[str, str] = {}


def match(text: str) -> str | None:
    """
    `text` arrives already stripped + lowercased by CommandRouter.
    Always returns None today — reserved for future utility commands.
    Never raises.
    """
    try:
        return _STATIC.get(text)
    except Exception:
        return None