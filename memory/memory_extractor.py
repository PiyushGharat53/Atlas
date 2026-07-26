"""
memory/memory_extractor.py
---------------------------
Phase 4.2B — Rule-based personal fact extraction.
Phase 7.1  — Structured Long-Term Personal Memory (extended patterns).

Scans a single user chat message for a small set of known sentence
patterns ("My dog's name is X", "I study X", ...) and turns any
matches into PersonalMemory-shaped dicts:

    {"category": str, "key": str, "value": str}

This module is intentionally dumb and cheap: pure stdlib `re`
pattern matching, no AI/Gemini calls, no PyQt dependency, and no
disk I/O of its own (saving is the caller's job, via PersonalMemory).
It follows the same fail-safe philosophy as the rest of memory/*:
extraction can never raise out of extract() — a single bad pattern
match is skipped rather than blowing up the whole call, and a fully
malformed/empty message just yields [].

Phase 7.1 adds no new storage or manager: it only grows the pattern
table (nickname, birthday, projects, devices, preferences,
relationships, goals) and adds a "remember that / don't forget"
prefix so free-form facts that don't match a specific pattern are
still captured as a general note instead of being silently dropped.
The output shape and the public API are unchanged, so every existing
caller keeps working exactly as before.

Phase 7.2B adds one small additive helper, the static method
MemoryExtractor.confirmation_message(memory), which turns a single
extracted/stored memory dict into a natural-language confirmation
sentence (e.g. "Got it. I'll remember that your favourite browser is
Brave.") instead of a generic "Got it, I'll remember that." It's
purely presentational — it doesn't change what extract() returns or
how memories are stored — and callers that don't use it are
unaffected.

Public API
----------
    MemoryExtractor()         -- stateless, no construction args needed
    MemoryExtractor.extract(text) -- list[dict] of extracted memories
    MemoryExtractor.confirmation_message(memory) -- Phase 7.2B: natural-
                                  language confirmation string for a
                                  single memory dict
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)


class MemoryExtractor:
    """
    Stateless rule-based extractor. Each entry in `_PATTERNS` is a
    tuple of (compiled regex, category, key_or_callable). When
    key_or_callable is a string it's used as-is; when it's callable
    it receives the regex match and returns the key (used for the
    "My favourite X is Y" pattern, where the key is derived from the
    matched noun).

    All patterns are matched case-insensitively and anchored loosely
    (re.search, not re.match) so the phrase can appear anywhere in
    the message. The captured value is trimmed of surrounding
    whitespace and a trailing period.
    """

    def __init__(self) -> None:
        self._patterns = self._build_patterns()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def extract(self, text: str) -> list[dict]:
        """
        Run every known pattern against `text` and return a list of
        {"category", "key", "value"} dicts for every match found.
        Never raises — on any internal error this returns [] (or
        whatever partial results were already collected) and logs a
        warning instead of propagating the exception.

        Phase 7.1: if `text` opens with an explicit "remember that ...",
        "remember ...", or "don't forget ..." command, that prefix is
        stripped before pattern matching (so "Remember that my
        birthday is July 5" still hits the birthday pattern). If the
        command was recognised but none of the specific patterns
        matched, the remainder is stored as a single general-category
        note instead of being dropped, so arbitrary facts the user
        explicitly asks to be remembered are never lost.
        """
        memories: list[dict] = []

        if not text or not str(text).strip():
            return memories

        try:
            cleaned = text.strip()
            search_text, is_remember_command = self._strip_remember_prefix(cleaned)

            for pattern, category, key_source in self._patterns:
                try:
                    match = pattern.search(search_text)
                    if not match:
                        continue

                    value = self._clean_value(match.group("value"))
                    if not value:
                        continue

                    key = key_source(match) if callable(key_source) else key_source

                    memory = {
                        "category": category,
                        "key": key,
                        "value": value,
                        # Phase 7.4: every pattern match here comes
                        # directly from something Hydra typed, so it's
                        # always full-confidence, explicitly-stated
                        # provenance — never a guess.
                        "source": "user_explicit",
                        "confidence": 100,
                        "evidence": text.strip(),
                    }
                    memories.append(memory)
                    print("Memory extracted:", memory)
                except Exception as exc:
                    # A single bad pattern/match should never stop the
                    # rest of extraction from running.
                    logger.warning("MemoryExtractor: pattern failed: %s", exc)
                    continue

            if not memories and is_remember_command:
                fallback = self._build_general_note(search_text)
                if fallback:
                    memories.append(fallback)
                    print("Memory extracted:", fallback)
        except Exception as exc:
            logger.warning("MemoryExtractor: extract() failed: %s", exc)

        return memories

    # ------------------------------------------------------------------
    # Public API — Phase 7.2B: natural-language confirmation
    # ------------------------------------------------------------------

    @staticmethod
    def confirmation_message(memory: dict) -> str:
        """
        Build a natural-language confirmation sentence for a memory
        that was just extracted/stored, e.g.:

            {"category": "preferences", "key": "favourite_browser",
             "value": "Brave"}
            -> "Got it. I'll remember that your favourite browser is
                Brave."

        Falls back to a generic "Got it, I'll remember that." if a
        natural phrase can't be built (missing/empty fields, unknown
        shape, etc). Never raises and never invents details that
        aren't in `memory`.
        """
        try:
            try:
                from .personal_memory import describe_memory
            except ImportError:  # pragma: no cover - flat/test import layout
                from personal_memory import describe_memory

            phrase = describe_memory(memory)
            if phrase:
                return f"Got it. I'll remember that {phrase}."
        except Exception as exc:
            logger.warning("MemoryExtractor: confirmation_message failed: %s", exc)

        return "Got it, I'll remember that."

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_value(raw: str) -> str:
        """Trim whitespace and a single trailing sentence terminator."""
        value = (raw or "").strip()
        value = value.rstrip(".!?")
        return value.strip()

    @staticmethod
    def _favourite_key(match: re.Match) -> str:
        """
        Build the key for "My favourite X is Y" -> key="favourite_x".
        Falls back to the generic "favourite" key if the captured
        noun is somehow empty.
        """
        noun = (match.group("thing") or "").strip().lower()
        noun = re.sub(r"[^a-z0-9]+", "_", noun).strip("_")
        return f"favourite_{noun}" if noun else "favourite"

    @staticmethod
    def _relation_key(match: re.Match) -> str:
        """
        Build the key for "My brother's name is X" / "My friend is X"
        -> key="brother_name" / "friend_name".
        """
        relation = (match.group("relation") or "").strip().lower()
        relation = re.sub(r"[^a-z0-9]+", "_", relation).strip("_")
        return f"{relation}_name" if relation else "relation_name"

    # Synonyms that should collapse onto the same stored key as the
    # more "canonical" noun (e.g. "computer"/"pc"/"notebook" -> "laptop").
    # This must stay in sync with MemoryRecall._NOUN_ALIASES, since
    # that's what recall uses to resolve a question's noun back to the
    # key a memory was actually stored under. Extend this table (on
    # both sides) rather than letting raw synonyms become separate keys.
    _CANONICAL_KEY_ALIASES = {
        "computer": "laptop",
        "notebook": "laptop",
        "pc": "laptop",
    }

    @classmethod
    def _device_key(cls, match: re.Match) -> str:
        """
        Build the key for "My laptop is X" -> key="laptop", normalising
        known synonyms (e.g. "My computer is X" / "My pc is X") onto the
        same canonical "laptop" key so recall's noun-alias resolution
        finds the memory regardless of which synonym the user typed.
        """
        device = (match.group("device") or "").strip().lower()
        device = re.sub(r"[^a-z0-9]+", "_", device).strip("_")
        device = cls._CANONICAL_KEY_ALIASES.get(device, device)
        return device or "device"

    # ------------------------------------------------------------------
    # Internal — Phase 7.1: "remember / don't forget" fallback
    # ------------------------------------------------------------------

    _REMEMBER_PREFIX = re.compile(
        r"^(?:remember\s+that|remember|don'?t\s+forget\s+that|don'?t\s+forget)\s+",
        re.IGNORECASE,
    )

    @classmethod
    def _strip_remember_prefix(cls, text: str) -> tuple[str, bool]:
        """
        If `text` opens with an explicit remember/don't-forget command,
        strip that prefix and return (remainder, True). Otherwise
        return (text, False) unchanged. Never raises.
        """
        try:
            match = cls._REMEMBER_PREFIX.match(text)
            if not match:
                return text, False
            remainder = text[match.end():].strip()
            return (remainder, True) if remainder else (text, False)
        except Exception as exc:
            logger.warning("MemoryExtractor: prefix strip failed: %s", exc)
            return text, False

    @staticmethod
    def _build_general_note(text: str) -> dict | None:
        """
        Turn an explicit "remember ..." statement that matched no
        specific pattern into a generic {"category": "general", ...}
        memory. The key is derived from the first few words of the
        statement (slugified) so that repeating the same reminder
        updates it in place instead of creating a duplicate, while
        distinct reminders still get distinct keys.
        """
        value = MemoryExtractor._clean_value(text)
        if not value:
            return None

        words = re.findall(r"[a-zA-Z0-9']+", value.lower())[:6]
        slug = "_".join(words).strip("_")
        if not slug:
            return None

        return {
            "category": "general",
            "key": f"note_{slug}",
            "value": value,
            # Phase 7.4: this only fires for an explicit "remember
            # that ..." / "don't forget ..." command, so it's just as
            # explicit/full-confidence as a matched pattern above.
            "source": "user_explicit",
            "confidence": 100,
            "evidence": value,
        }

    def _build_patterns(self) -> list[tuple[re.Pattern, str, object]]:
        return [
            # "My dog's name is Bunny" / "My dog is named Bunny"
            (
                re.compile(
                    r"\bmy\s+dog(?:'s)?\s+(?:name\s+is|is\s+named)\s+"
                    r"(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "personal",
                "dog_name",
            ),
            # "My name is Hydra"
            (
                re.compile(
                    r"\bmy\s+name\s+is\s+(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "personal",
                "name",
            ),
            # "My favourite car is Virtus" / "My favorite color is blue"
            (
                re.compile(
                    r"\bmy\s+favou?rite\s+(?P<thing>[a-zA-Z ]+?)\s+is\s+"
                    r"(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "preferences",
                lambda m: MemoryExtractor._favourite_key(m),
            ),
            # "I am studying Computer Engineering"
            (
                re.compile(
                    r"\bi\s+am\s+studying\s+(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "education",
                "course",
            ),
            # "I study Computer Engineering"
            (
                re.compile(
                    r"\bi\s+study\s+(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "education",
                "course",
            ),
            # "I live in Nashik"
            (
                re.compile(
                    r"\bi\s+live\s+in\s+(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "personal",
                "location",
            ),
            # "You can call me Ry" / "Call me Ry" / "My nickname is Ry"
            (
                re.compile(
                    r"\b(?:you\s+can\s+call\s+me|call\s+me|my\s+nickname\s+is)\s+"
                    r"(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "personal",
                "nickname",
            ),
            # "My birthday is July 5" / "I was born on July 5"
            (
                re.compile(
                    r"\b(?:my\s+birthday\s+is|i\s+was\s+born\s+on)\s+"
                    r"(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "personal",
                "birthday",
            ),
            # "I'm building Atlas" / "I am working on Atlas"
            (
                re.compile(
                    r"\bi(?:'m|\s+am)\s+(?:building|creating|developing|working\s+on)\s+"
                    r"(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "projects",
                "current_project",
            ),
            # "My laptop is Lenovo LOQ" / "My phone is a Pixel"
            (
                re.compile(
                    r"\bmy\s+(?P<device>laptop|phone|pc|computer|desktop|tablet|"
                    r"smartwatch)\s+is\s+(?:a\s+|an\s+)?(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "devices",
                lambda m: MemoryExtractor._device_key(m),
            ),
            # "I prefer VS Code"
            (
                re.compile(
                    r"\bi\s+prefer\s+(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "preferences",
                "prefers",
            ),
            # "My goal is to launch Atlas" / "I want to launch Atlas"
            (
                re.compile(
                    r"\b(?:my\s+goal\s+is|i\s+want\s+to)\s+(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "goals",
                "goal",
            ),
            # "My brother's name is Rahul" / "My friend is Aman"
            (
                re.compile(
                    r"\bmy\s+(?P<relation>friend|brother|sister|mother|father|mom|dad|"
                    r"wife|husband|girlfriend|boyfriend|partner|cousin|colleague|boss|"
                    r"teacher)(?:'s)?\s+(?:name\s+is|is)\s+(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "relationships",
                lambda m: MemoryExtractor._relation_key(m),
            ),
            # "I like pizza" (kept last: broadest / most generic pattern)
            (
                re.compile(
                    r"\bi\s+like\s+(?P<value>[^,.!?]+)",
                    re.IGNORECASE,
                ),
                "preferences",
                "likes",
            ),
        ]