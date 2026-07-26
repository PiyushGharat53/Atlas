"""
memory/memory_context.py
--------------------------
Phase 4.4 — Contextual Memory Injection.

Given the user's raw prompt, MemoryContextInjector figures out which
already-known personal facts (if any) are relevant to it, and hands
back a short block of plain-English context that GeminiClient can
prepend before the prompt ever reaches Gemini.

This module does no matching of its own — it is pure orchestration
plus rendering on top of three already-existing, read-only layers:

    1. MemoryReasoner.find_memory(prompt)
       Semantic-group matching (e.g. "studies" / "college" / "degree"
       all resolve to the same stored fact). This is tried first.

    2. PersonalMemory.search(keyword)
       Plain substring fallback over significant words pulled from
       the prompt, used only when (1) finds nothing — this is what
       lets something like "My dog isn't eating" surface the stored
       dog_name fact, since "dog" isn't one of MemoryReasoner's
       semantic groups.

    3. ActiveContext.get_continuation_snippet(prompt)   (Phase 8.1)
       Short-term/session-only fallback, used only when (1) and (2)
       both find nothing. Catches vague continuations ("help me
       continue coding") that name no noun a semantic group or
       keyword search could latch onto, by offering whatever
       long-term fact was recently active in the conversation (e.g.
       the current project). Purely additive: if no ActiveContext is
       supplied, behavior is identical to before Phase 8.1.

Nothing here calls Gemini, and nothing here writes to memory —
get_context() only ever reads via the methods above.

Public API
----------
MemoryContextInjector(memory_store, reasoner=None, active_context=None)
    `memory_store` -- an existing PersonalMemory instance (or
        anything exposing search(keyword) with the same semantics).
    `reasoner` -- optional, an existing MemoryReasoner instance to
        reuse. If omitted, one is created from `memory_store`
        (cheap, stateless) rather than left unavailable.
    `active_context` -- Phase 8.1, optional. A
        memory.active_context.ActiveContext instance (or any object
        exposing get_continuation_snippet(prompt)). If omitted,
        strategy 3 above is simply skipped — everything else behaves
        exactly as it did before Phase 8.1.
MemoryContextInjector.get_context(prompt: str) -> str
    Returns a newline-separated block of relevant, plain-English
    facts (e.g. "Hydra is studying Computer Engineering."), or ""
    if nothing relevant is stored. Never raises.

build_prompt_with_context(prompt: str, context: str) -> str
    Prepends `context` (if non-empty) to `prompt` in the fixed
    "Relevant information I already know about Hydra: ... User
    request: ..." format GeminiClient sends to Gemini. Returns
    `prompt` unchanged if `context` is empty/blank. Never raises.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

try:
    # Reuse the existing semantic-group matcher rather than
    # reimplementing question -> stored-fact matching here.
    from memory.memory_reasoner import MemoryReasoner
except Exception:  # pragma: no cover - defensive import fallback
    MemoryReasoner = None  # type: ignore[assignment]

# Hard cap on how many distinct facts get injected per prompt, so a
# vague message can never balloon the context block. Small on
# purpose — this is meant to be a light nudge, not a full memory dump.
_MAX_CONTEXT_MEMORIES = 3

# Deliberately small stopword list: we only need to filter out the
# most common filler words before trying each remaining word against
# PersonalMemory.search(); missing a stopword just costs one wasted
# (harmless) search call, not correctness.
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "are", "was", "were",
    "have", "has", "had", "you", "your", "yours", "please", "help",
    "can", "could", "would", "should", "need", "needs", "wanted",
    "want", "about", "tell", "give", "today", "tomorrow", "into",
    "from", "just", "some", "any", "what", "when", "where", "how",
    "does", "did", "not", "isn", "aren", "doesn", "didn", "there",
    "here", "over", "again", "recommend", "continue", "prepare",
})

_WORD_RE = re.compile(r"[a-zA-Z]{3,}")


def _extract_keywords(prompt: str) -> list[str]:
    """
    Pull out lowercase, order-preserved, deduplicated candidate words
    (length >= 3, not in _STOPWORDS) from `prompt` for the keyword
    fallback search. Never raises — returns [] on any error.
    """
    try:
        seen: set[str] = set()
        keywords: list[str] = []
        for match in _WORD_RE.finditer(prompt.lower()):
            word = match.group(0)
            if word in _STOPWORDS or word in seen:
                continue
            seen.add(word)
            keywords.append(word)
        return keywords
    except Exception as exc:
        logger.warning("memory_context: _extract_keywords failed: %s", exc)
        return []


def _render_sentence(memory: dict) -> str:
    """
    Phrase a stored memory dict as a third-person sentence suitable
    for telling Gemini about Hydra (as opposed to
    memory_reasoner._describe(), which phrases things second-person
    for talking directly to Hydra). Small, key-based rule set — not a
    duplicate of any existing parsing/matching logic, just wording.
    Never raises; returns "" if the memory has no usable value.
    """
    try:
        key = str(memory.get("key") or "").strip()
        value = str(memory.get("value") or "").strip()
        if not value:
            return ""

        if key == "course":
            return f"Hydra is studying {value}."
        if key == "current_project":
            return f"Hydra's current project is {value}."
        if key.startswith("favourite_") or key.startswith("favorite_") or key.startswith("prefers_"):
            return f"Hydra prefers {value}."
        if key.endswith("_name"):
            base = key[: -len("_name")].replace("_", " ").strip()
            noun = f"{base}'s name" if base else "name"
            return f"Hydra's {noun} is {value}."

        # Generic fallback for any key without a specific rule above.
        phrase = key.replace("_", " ").strip() or "fact"
        return f"Hydra's {phrase} is {value}."
    except Exception as exc:
        logger.warning("memory_context: _render_sentence failed: %s", exc)
        return ""


class MemoryContextInjector:
    """
    Orchestrates the two-strategy lookup (semantic, then keyword) and
    renders whatever it finds into plain-English lines. Holds no
    state of its own beyond references to the store/reasoner it was
    given — safe to construct once and reuse for every prompt.
    """

    def __init__(self, memory_store, reasoner=None, active_context=None) -> None:
        self._store = memory_store

        if reasoner is not None:
            self._reasoner = reasoner
        elif MemoryReasoner is not None and memory_store is not None:
            try:
                self._reasoner = MemoryReasoner(memory_store)
            except Exception as exc:
                logger.warning("memory_context: could not create MemoryReasoner: %s", exc)
                self._reasoner = None
        else:
            self._reasoner = None

        # Phase 8.1 — optional short-term context fallback (strategy 3
        # below). Left as None (feature simply skipped) if the caller
        # doesn't have one wired up yet.
        self._active_context = active_context

    def get_context(self, prompt: str) -> str:
        """
        Return a newline-separated block of relevant fact sentences
        for `prompt`, or "" if nothing relevant is stored, the store
        is unavailable, or anything goes wrong. Never raises.
        """
        if not prompt or not str(prompt).strip() or self._store is None:
            return ""

        try:
            memories: list[dict] = []
            seen_keys: set[str] = set()

            # Strategy 1 — semantic-group match via MemoryReasoner.
            if self._reasoner is not None:
                try:
                    memory = self._reasoner.find_memory(prompt)
                    key = memory.get("key") if memory else None
                    if memory and key and key not in seen_keys:
                        memories.append(memory)
                        seen_keys.add(key)
                except Exception as exc:
                    logger.warning("memory_context: reasoner lookup failed: %s", exc)

            # Strategy 2 — keyword fallback via PersonalMemory.search(),
            # only used to fill in facts the reasoner didn't cover.
            if len(memories) < _MAX_CONTEXT_MEMORIES:
                for word in _extract_keywords(prompt):
                    if len(memories) >= _MAX_CONTEXT_MEMORIES:
                        break
                    try:
                        results = self._store.search(word)
                    except Exception as exc:
                        logger.warning(
                            "memory_context: search('%s') failed: %s", word, exc
                        )
                        continue
                    for result in results or []:
                        result_key = result.get("key")
                        if result_key and result_key not in seen_keys:
                            memories.append(result)
                            seen_keys.add(result_key)
                            break  # one match per keyword is plenty

            # Both long-term strategies found something relevant — feed
            # them back to ActiveContext so they stay "fresh" for any
            # vague follow-up in the next turn or two.
            if memories and self._active_context is not None:
                for memory in memories:
                    try:
                        self._active_context.note_recalled_memory(memory)
                    except Exception as exc:
                        logger.warning(
                            "memory_context: note_recalled_memory failed: %s", exc
                        )

            sentences = [s for s in (_render_sentence(m) for m in memories) if s]

            # Strategy 3 — Phase 8.1: only consulted when strategies 1
            # and 2 found nothing at all. Catches vague continuations
            # ("help me continue coding") that name no noun the two
            # long-term strategies above could match, by offering
            # whatever fact was recently active in the conversation.
            if not sentences and self._active_context is not None:
                try:
                    hint = self._active_context.get_continuation_snippet(prompt)
                    if hint:
                        sentences = [hint]
                except Exception as exc:
                    logger.warning(
                        "memory_context: active_context lookup failed: %s", exc
                    )

            if not sentences:
                return ""

            return "\n".join(sentences)
        except Exception as exc:
            logger.warning("memory_context: get_context() failed: %s", exc)
            return ""


def build_prompt_with_context(prompt: str, context: str) -> str:
    """
    Prepend `context` to `prompt` in the fixed format GeminiClient
    sends to Gemini:

        Relevant information I already know about Hydra:
        - <fact one>
        - <fact two>

        User request: <prompt>

    Returns `prompt` unchanged (never raises) if `context` is empty,
    blank, or anything goes wrong while formatting it.
    """
    try:
        if not context or not str(context).strip():
            return prompt

        lines = [line.strip() for line in context.strip().splitlines() if line.strip()]
        if not lines:
            return prompt

        bullets = "\n".join(f"- {line.lstrip('- ').strip()}" for line in lines)
        return (
            "Relevant information I already know about Hydra:\n"
            f"{bullets}\n\n"
            f"User request: {prompt}"
        )
    except Exception as exc:
        logger.warning("memory_context: build_prompt_with_context() failed: %s", exc)
        return prompt