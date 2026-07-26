"""
memory/active_context.py
--------------------------
Phase 8.1 — Short-Term Active Conversation Context.

This is the "short-term memory" layer called for in the orchestration
redesign: something that sits alongside the long-term PersonalMemory
store and remembers, for the current running session only, which
facts have been *active* in the last few turns of conversation — so a
vague follow-up like "continue", "help me with it", or "what's next"
can still resolve to something concrete even when it names no noun
MemoryReasoner's semantic groups or a keyword search could latch onto.

Deliberately separate from PersonalMemory / MemoryReasoner
--------------------------------------------------------------
This module never stores a fact, never touches storage/memory.json,
and never mutates PersonalMemory. It only holds lightweight
*references* (key, value, and which turn last touched it) to memories
that already live in PersonalMemory, plus a turn counter. Losing this
state entirely (e.g. app restart) is harmless — Atlas just needs a
turn or two to reestablish what's "active" again, exactly like a human
assistant's short-term working memory would reset between sessions.

It is also intentionally kept OUT of MemoryRecall's direct-answer
path. MemoryRecall/MemoryReasoner answering a question directly (and
skipping Gemini) needs to stay conservative and precise — expanding
that path with vague continuation words risks Atlas confidently
answering "You're building Atlas" when the user actually wanted real
help, not a restated fact. ActiveContext is consulted only by
MemoryContextInjector, which only ever *adds background context* to
a prompt Gemini still has to answer — a wrong or slightly-stale guess
there is low-risk and self-corrects in conversation, unlike a wrong
direct answer would be.

Public API
----------
    ActiveContext()                          -- one instance per running session
    ActiveContext.advance_turn()             -- call once per incoming user message
    ActiveContext.note_saved_memories(list)  -- mark newly-extracted facts as active
    ActiveContext.note_recalled_memory(dict) -- mark a memory found relevant this
                                                 turn as active (keeps it fresh)
    ActiveContext.get_continuation_snippet(prompt) -- str | None natural-language
                                                 hint if `prompt` looks like a vague
                                                 continuation and something fresh is
                                                 still active

Never raises. Follows the same fail-safe philosophy as the rest of
memory/*: any internal error is logged and swallowed, degrading to
"no hint available" rather than affecting the caller.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

try:
    from .personal_memory import describe_memory
except ImportError:  # pragma: no cover - flat/test import layout
    from personal_memory import describe_memory

# How many distinct "active topics" we track at once. Small on
# purpose — this is meant to be a light nudge (what have we *just*
# been talking about), not a full conversation log.
_MAX_ACTIVE_TOPICS = 3

# A topic not touched in this many turns is considered stale and is
# no longer offered as a continuation hint.
_FRESHNESS_TURNS = 6

# Words that, on their own, signal "keep going with whatever we were
# just discussing" rather than naming something new. Deliberately a
# loose, forgiving set (same philosophy as memory_reasoner's
# SEMANTIC_GROUPS) — a false positive here just means one extra,
# harmless line of background context gets offered to Gemini, not a
# direct answer being given.
_CONTINUATION_WORDS = frozenset({
    "continue", "keep", "going", "next", "more", "further", "proceed",
    "resume", "again", "still", "it", "that", "this", "same",
})

_WORD_RE = re.compile(r"[a-zA-Z']+")


class ActiveContext:
    """
    In-memory, session-scoped tracker of recently-active memory keys.
    Never persisted to disk, never shared across sessions, and never
    itself the source of truth for a fact — PersonalMemory always is.
    """

    def __init__(self) -> None:
        self._turn = 0
        # key -> {"value": str, "last_turn": int}
        self._active: dict[str, dict] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def advance_turn(self) -> None:
        """
        Call once per incoming user message (before or after handling
        it — order doesn't matter, this just increments the turn
        counter and prunes anything that's gone stale). Never raises.
        """
        try:
            self._turn += 1
            self._prune()
        except Exception as exc:
            logger.warning("ActiveContext: advance_turn failed: %s", exc)

    def note_saved_memories(self, memories: list[dict] | None) -> None:
        """
        Call this right after MemoryExtractor/PersonalMemory saved one
        or more facts this turn — marks each as newly active so an
        immediate follow-up already resolves against it. Never raises.
        """
        try:
            for m in memories or []:
                key = m.get("key") if isinstance(m, dict) else None
                value = m.get("value") if isinstance(m, dict) else None
                if key and value:
                    self._touch(str(key), str(value))
        except Exception as exc:
            logger.warning("ActiveContext: note_saved_memories failed: %s", exc)

    def note_recalled_memory(self, memory: dict | None) -> None:
        """
        Call this whenever a memory was found relevant to the current
        turn (e.g. by MemoryContextInjector's own semantic/keyword
        lookups) — keeps it "active" for a few more turns instead of
        letting it go stale immediately. Never raises.
        """
        try:
            if not memory:
                return
            key = memory.get("key")
            value = memory.get("value")
            if key and value:
                self._touch(str(key), str(value))
        except Exception as exc:
            logger.warning("ActiveContext: note_recalled_memory failed: %s", exc)

    def get_continuation_snippet(self, prompt: str) -> str | None:
        """
        If `prompt` reads like a vague continuation ("help me continue
        coding", "what's next", "keep going with it") and there is a
        still-fresh active topic, return one plain-English sentence
        naming it (e.g. "Hydra's current project is Atlas."). Returns
        None if the prompt doesn't look like a continuation, or
        nothing active/fresh exists. Never raises.
        """
        if not prompt or not str(prompt).strip():
            return None
        try:
            if not self._active:
                return None
            if not self._looks_like_continuation(prompt):
                return None

            candidate = self._freshest()
            if candidate is None:
                return None

            key, entry = candidate
            return self._render(key, entry["value"])
        except Exception as exc:
            logger.warning("ActiveContext: get_continuation_snippet failed: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _touch(self, key: str, value: str) -> None:
        self._active[key] = {"value": value, "last_turn": self._turn}
        if len(self._active) > _MAX_ACTIVE_TOPICS:
            oldest_key = min(
                self._active, key=lambda k: self._active[k]["last_turn"]
            )
            if oldest_key != key:
                self._active.pop(oldest_key, None)

    def _prune(self) -> None:
        stale = [
            k for k, v in self._active.items()
            if self._turn - v["last_turn"] > _FRESHNESS_TURNS
        ]
        for k in stale:
            self._active.pop(k, None)

    def _freshest(self) -> tuple[str, dict] | None:
        if not self._active:
            return None
        key = max(self._active, key=lambda k: self._active[k]["last_turn"])
        return key, self._active[key]

    @staticmethod
    def _looks_like_continuation(prompt: str) -> bool:
        try:
            words = _WORD_RE.findall(prompt.lower())
            return any(w in _CONTINUATION_WORDS for w in words)
        except Exception as exc:
            logger.warning("ActiveContext: _looks_like_continuation failed: %s", exc)
            return False

    @staticmethod
    def _render(key: str, value: str) -> str:
        try:
            phrase = describe_memory({"category": "", "key": key, "value": value})
            if phrase:
                sentence = phrase[0].upper() + phrase[1:]
                if not sentence.endswith((".", "!", "?")):
                    sentence += "."
                return sentence
        except Exception as exc:
            logger.warning("ActiveContext: _render failed: %s", exc)
        return f"Hydra's {key.replace('_', ' ')} is {value}."