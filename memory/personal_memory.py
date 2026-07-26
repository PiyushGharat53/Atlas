"""
memory/personal_memory.py
--------------------------
Phase 4.2A — Personal Memory storage.

Provides a small key/value style memory store, persisted as a single
JSON file at storage/memory.json (created automatically if missing).
Each memory entry has a category, a unique key, a value, and
created_at/updated_at timestamps.

This module follows the exact same fail-safe philosophy as
memory/chat_history.py: it is stdlib-only, has no PyQt/UI
dependencies, and is designed to never crash the dashboard. Any disk
or parse error is caught, logged, and turned into a graceful
"nothing happened" result (None / False / [] as appropriate) rather
than an exception.

Phase 7.1 adds a single new method, clear_all(), used by the "forget
everything" recall command so a bulk clear is one disk write instead
of N individual delete_memory() calls. Everything else — schema,
file layout, and the rest of the API — is unchanged.

Phase 7.2B adds two small, purely-presentational module-level helper
functions, describe_memory() and sentence_for_memory(). They turn a
stored memory dict into a natural-language phrase (e.g. "your dog's
name is Bunny" / "you're studying Computer Engineering") instead of
a raw "key: value" line. They are read-only, stateless, and never
raise. Nothing about storage, the class API, or the on-disk schema
changes — MemoryRecall and MemoryExtractor now call these helpers to
build friendlier responses, but the underlying memories are identical
to before.

Phase 7.4 adds provenance to every memory: each entry now also
carries a `source` (how Atlas came to know it), a `confidence`
(0-100), and an `evidence_count` (how many times that source has
reinforced it). This is purely additive:

    * add_memory()'s new source/confidence/evidence parameters are
      all optional with defaults that reproduce the exact old
      behavior (source="user_explicit", confidence=100), so every
      existing caller keeps storing memories exactly as before.
    * Memories written before Phase 7.4 (missing these fields on
      disk) are transparently migrated on load with the same
      defaults, so old data reads back identically.
    * describe_source()/why_sentence() are new, read-only helpers
      (same philosophy as describe_memory()) that turn a memory's
      provenance into a natural-language explanation, e.g. "because
      you told me directly" or "because you've mentioned it 18 times
      in our conversations".

Public API
----------
    PersonalMemory()                         -- open/create the memory store
    PersonalMemory.add_memory(category, key, value,
                               source="user_explicit", confidence=100,
                               evidence=None)
                                              -- add a memory, or update/
                                                 reinforce it if the key
                                                 already exists (see class
                                                 docstring for the
                                                 confidence/reinforcement
                                                 rules)
    PersonalMemory.get_memory(key)           -- single memory dict, or None
    PersonalMemory.update_memory(key, value) -- update value, or None if
                                                 the key doesn't exist
    PersonalMemory.delete_memory(key)        -- True if deleted, False
                                                 if not found / on error
    PersonalMemory.get_all_memories()        -- list of all memory dicts
    PersonalMemory.search(keyword)           -- case-insensitive search
                                                 over category/key/value
    PersonalMemory.clear_all()               -- delete every stored memory,
                                                 returns the count removed
    describe_memory(memory)                  -- Phase 7.2B: natural-language
                                                 phrase for a memory dict,
                                                 e.g. "your dog's name is
                                                 Bunny" (no capital, no
                                                 trailing period — meant to
                                                 be embedded in a sentence)
    sentence_for_memory(memory)              -- Phase 7.2B: same, but as a
                                                 standalone capitalized
                                                 sentence with a trailing
                                                 period, e.g. "Your dog's
                                                 name is Bunny."
    describe_source(memory)                  -- Phase 7.4: natural-language
                                                 provenance phrase, e.g.
                                                 "you told me directly" or
                                                 "you've mentioned it 18
                                                 times in our conversations"
                                                 (no capital, no trailing
                                                 period — meant to follow
                                                 "because ...")
    why_sentence(memory)                     -- Phase 7.4: full "why do you
                                                 think ..." style answer,
                                                 e.g. "I believe your
                                                 favourite browser is Brave
                                                 because you told me
                                                 directly (confidence:
                                                 100%)."

Source values
-------------
    "user_explicit"       -- Hydra stated it directly in a message
    "learned_repetition"  -- inferred after the same fact came up
                              repeatedly without an explicit "remember
                              that ..." (Phase 11 — Learning Memory)
    "vision_inferred"     -- inferred from what the Vision system saw
                              on screen
    "imported"            -- loaded from an external source, not
                              stated in conversation at all
    "derived"             -- inferred from another stored memory
                              rather than from a direct statement
Unrecognised source strings are accepted and stored as-is (so this
list can grow without touching this module) — describe_source() just
falls back to a generic phrase for anything it doesn't recognise.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# storage/memory.json  (relative to project root, same convention as
# storage/chats/ used by chat_history.py)
_STORAGE_DIR = Path(__file__).resolve().parent.parent / "storage"
_STORAGE_FILE = _STORAGE_DIR / "memory.json"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ----------------------------------------------------------------------
# Phase 7.4 — memory provenance (source / confidence / evidence)
# ----------------------------------------------------------------------

SOURCE_USER_EXPLICIT = "user_explicit"
SOURCE_LEARNED_REPETITION = "learned_repetition"
SOURCE_VISION_INFERRED = "vision_inferred"
SOURCE_IMPORTED = "imported"
SOURCE_DERIVED = "derived"

# Default confidence used when a caller supplies a source but not an
# explicit confidence — deliberately conservative for anything that
# isn't a direct statement from Hydra.
_DEFAULT_CONFIDENCE_BY_SOURCE: dict[str, int] = {
    SOURCE_USER_EXPLICIT: 100,
    SOURCE_LEARNED_REPETITION: 60,
    SOURCE_VISION_INFERRED: 55,
    SOURCE_IMPORTED: 70,
    SOURCE_DERIVED: 65,
}

# Cap evidence samples stored per memory so a heavily-repeated fact
# can't grow the store file unboundedly.
_MAX_EVIDENCE_SAMPLES = 3


def _clamp_confidence(value) -> int:
    """Best-effort coercion of `value` into an int in [0, 100]."""
    try:
        confidence = int(round(float(value)))
    except (TypeError, ValueError):
        return 100
    return max(0, min(100, confidence))


def _migrate_memory(memory: dict) -> dict:
    """
    Ensure a memory dict loaded from disk has the Phase 7.4 provenance
    fields, defaulting anything missing (i.e. memories written before
    this phase existed) to source="user_explicit", confidence=100,
    evidence_count=1 — which reproduces exactly how those memories
    were treated before provenance existed. Mutates and returns the
    same dict; never raises.
    """
    try:
        memory.setdefault("source", SOURCE_USER_EXPLICIT)
        memory["confidence"] = _clamp_confidence(memory.get("confidence", 100))
        memory.setdefault("evidence_count", 1)
        memory.setdefault("evidence", [])
    except Exception as exc:
        logger.warning("personal_memory: _migrate_memory failed: %s", exc)
    return memory


def describe_source(memory: dict) -> str:
    """
    Turn a memory's provenance into a natural-language phrase meant
    to follow the word "because", e.g. "you told me directly" or
    "you've mentioned it 18 times in our conversations". Returns a
    safe generic fallback ("it's stored in memory") for an unknown or
    missing source, and never raises.
    """
    if not isinstance(memory, dict):
        return "it's stored in memory"
    try:
        source = str(memory.get("source") or SOURCE_USER_EXPLICIT).strip().lower()
        evidence_count = memory.get("evidence_count") or 1

        if source == SOURCE_USER_EXPLICIT:
            return "you told me directly"
        if source == SOURCE_LEARNED_REPETITION:
            times = "once" if evidence_count == 1 else f"{evidence_count} times"
            return f"you've mentioned it {times} in our conversations"
        if source == SOURCE_VISION_INFERRED:
            return "I noticed it on your screen"
        if source == SOURCE_IMPORTED:
            return "it was imported from another source"
        if source == SOURCE_DERIVED:
            return "I inferred it from something else you told me"

        return "it's stored in memory"
    except Exception as exc:
        logger.warning("personal_memory: describe_source failed: %s", exc)
        return "it's stored in memory"


def why_sentence(memory: dict) -> str:
    """
    Build a full "why do you think ..." style answer for a memory,
    combining what is remembered (describe_memory), why (describe_source),
    and how sure Atlas is (confidence), e.g.:

        "I believe your favourite browser is Brave because you told
        me directly (confidence: 100%)."

        "I believe your preferred language is Python because you've
        mentioned it 18 times in our conversations (confidence: 92%)."

    Returns "" if the memory can't be described at all (missing
    key/value); never raises.
    """
    if not isinstance(memory, dict):
        return ""
    try:
        phrase = describe_memory(memory)
        if not phrase:
            return ""
        reason = describe_source(memory)
        confidence = _clamp_confidence(memory.get("confidence", 100))
        return f"I believe {phrase} because {reason} (confidence: {confidence}%)."
    except Exception as exc:
        logger.warning("personal_memory: why_sentence failed: %s", exc)
        return ""


# ----------------------------------------------------------------------
# Phase 7.2B — natural-language presentation helpers
# ----------------------------------------------------------------------
#
# These are pure functions over a memory dict ({"category", "key",
# "value", ...}) — they never touch disk and never mutate anything.
# They exist purely so MemoryRecall / MemoryExtractor can present a
# memory as a sentence instead of a raw "key: value" line, without
# either module needing to re-implement key-naming knowledge that
# already lives here alongside the schema.

# Keys that get a fully bespoke phrasing (most common / highest-value
# facts). Anything not listed here falls back to a generic
# "your <key> is <value>" style phrase built from the key name.
_KEY_PHRASES: dict[str, str] = {
    "dog_name": "your dog's name is {value}",
    "name": "your name is {value}",
    "nickname": "people call you {value}",
    "birthday": "your birthday is {value}",
    "location": "you live in {value}",
    "course": "you're studying {value}",
    "current_project": "you're currently building {value}",
    "prefers": "you prefer {value}",
    "likes": "you like {value}",
    "goal": "your goal is to {value}",
}

# First-person -> second-person swaps used to humanize free-form
# "remember that ..." notes (category "general", key "note_..."),
# which are stored as the user's own first-person sentence, e.g.
# "I usually study after 10 PM" -> "you usually study after 10 PM".
# Order matters: longer/more specific phrases first.
_PERSONIFY_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bI'm\b", re.IGNORECASE), "you're"),
    (re.compile(r"\bI am\b", re.IGNORECASE), "you are"),
    (re.compile(r"\bmyself\b", re.IGNORECASE), "yourself"),
    (re.compile(r"\bmine\b", re.IGNORECASE), "yours"),
    (re.compile(r"\bmy\b", re.IGNORECASE), "your"),
    (re.compile(r"\bme\b", re.IGNORECASE), "you"),
    (re.compile(r"\bI\b"), "you"),
]


def _personify(text: str) -> str:
    """
    Best-effort first-person -> second-person flip for free-form notes.
    Never invents content — only swaps pronouns/possessives already
    present in `text`. Falls back to `text` unchanged on any error.
    """
    try:
        result = text
        for pattern, replacement in _PERSONIFY_PATTERNS:
            result = pattern.sub(replacement, result)
        return result
    except Exception as exc:
        logger.warning("personal_memory: _personify failed: %s", exc)
        return text


def describe_memory(memory: dict) -> str:
    """
    Turn a stored memory dict into a natural-language phrase, e.g.
    {"category": "personal", "key": "dog_name", "value": "Bunny"} ->
    "your dog's name is Bunny".

    The returned phrase has no leading capital and no trailing
    punctuation — it's meant to be embedded inside a larger sentence
    such as "Got it. I'll remember that {phrase}." Returns "" if the
    memory is missing a key/value or on any internal error; never
    raises and never fabricates a value that wasn't actually stored.
    """
    if not isinstance(memory, dict):
        return ""
    try:
        category = str(memory.get("category") or "").strip().lower()
        key = str(memory.get("key") or "").strip()
        value = str(memory.get("value") or "").strip()
        if not key or not value:
            return ""

        # Free-form "remember that ..." fallback notes already read as
        # a full first-person sentence — just flip the pronouns.
        if key.startswith("note_"):
            return _personify(value)

        if key in _KEY_PHRASES:
            return _KEY_PHRASES[key].format(value=value)

        if key.startswith("favourite_"):
            thing = key[len("favourite_"):].replace("_", " ").strip()
            thing = thing or "thing"
            return f"your favourite {thing} is {value}"

        if category == "relationships" and key.endswith("_name"):
            relation = key[: -len("_name")].replace("_", " ").strip()
            relation = relation or "contact"
            return f"your {relation}'s name is {value}"

        if category == "devices":
            device = key.replace("_", " ").strip() or "device"
            return f"your {device} is {value}"

        # Generic fallback: still natural-sounding, just less bespoke.
        noun = key.replace("_", " ").strip() or "thing"
        return f"your {noun} is {value}"
    except Exception as exc:
        logger.warning("personal_memory: describe_memory failed: %s", exc)
        return ""


def sentence_for_memory(memory: dict) -> str:
    """
    Same as describe_memory(), but returned as a standalone sentence:
    capitalized first letter and a trailing period, e.g. "Your dog's
    name is Bunny." Returns "" under the same conditions as
    describe_memory(); never raises.
    """
    try:
        phrase = describe_memory(memory)
        if not phrase:
            return ""
        phrase = phrase.strip()
        phrase = phrase[0].upper() + phrase[1:]
        if not phrase.endswith((".", "!", "?")):
            phrase += "."
        return phrase
    except Exception as exc:
        logger.warning("personal_memory: sentence_for_memory failed: %s", exc)
        return ""


def _safe_load_store(path: Path) -> list[dict]:
    """
    Load and lightly validate the memory store file. Returns []
    (never raises) if the file is missing, unreadable, not valid
    JSON, or doesn't look like a memory list — callers must treat
    that as "start from an empty store" rather than a fatal error, so
    a single corrupted file can never break the rest of the app.
    """
    try:
        if not path.is_file():
            return []
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            logger.warning("PersonalMemory: %s is not a valid memory store.", path.name)
            return []
        # Phase 7.4: memories saved before provenance existed are
        # migrated in place (source/confidence/evidence defaulted) so
        # they read back identically to how they always behaved.
        return [_migrate_memory(m) for m in data if isinstance(m, dict) and "key" in m]
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("PersonalMemory: failed to load %s: %s", path.name, exc)
        return []


class PersonalMemory:
    """
    Wraps a single JSON file (storage/memory.json) holding a flat list
    of memory entries. Every mutating call writes the full store back
    to disk immediately (simple, crash-safe, no buffering), matching
    the approach used by ChatHistory._flush().
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._enabled = True
        self._path = _STORAGE_FILE

        try:
            _STORAGE_DIR.mkdir(parents=True, exist_ok=True)
            if not self._path.is_file():
                self._memories: list[dict] = []
                self._flush()
            else:
                self._memories = _safe_load_store(self._path)
            logger.info("PersonalMemory store ready: %s", self._path.name)
        except Exception as exc:
            # Never let memory failures take down the app.
            self._enabled = False
            self._memories = []
            logger.warning("PersonalMemory disabled (could not init storage): %s", exc)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def add_memory(
        self,
        category: str,
        key: str,
        value: str,
        source: str = SOURCE_USER_EXPLICIT,
        confidence: int | None = None,
        evidence: str | None = None,
    ) -> dict | None:
        """
        Add a new memory under `key`, or reinforce/update it if a
        memory with that key already exists.

        Args (Phase 7.4, all optional — omitting them reproduces the
        exact pre-7.4 behavior: source="user_explicit", confidence=100):
            source: how this fact was learned — one of the
                SOURCE_* constants (or any custom string; unknown
                values are stored as-is). Defaults to
                "user_explicit", matching every pre-7.4 caller
                (MemoryExtractor pattern matches, explicit "remember
                that ..." commands).
            confidence: 0-100. If omitted, a sensible default is
                chosen based on `source` (100 for user_explicit, lower
                for inferred sources — see
                _DEFAULT_CONFIDENCE_BY_SOURCE).
            evidence: an optional short string describing this
                specific occurrence (e.g. the sentence it came from),
                kept as supporting context — capped at
                _MAX_EVIDENCE_SAMPLES per memory, oldest dropped first.

        Reinforcement / contradiction rules when `key` already exists:
            * Same value, same or higher-trust source: evidence_count
              is incremented, confidence is raised to the higher of
              the two (capped at 100), and the new evidence sample (if
              any) is appended.
            * Different value, new confidence >= existing confidence:
              treated as a correction — value/category/source/
              confidence are overwritten, evidence resets to this one
              occurrence, and the previous value is kept on the entry
              as "previous_value" for transparency.
            * Different value, new confidence < existing confidence:
              the existing (more trusted) memory wins and is left
              untouched — a lower-confidence guess never silently
              overwrites something Atlas is more sure of.

        Returns the resulting memory dict, or None on failure /
        invalid input.
        """
        if not self._enabled or not key or not str(key).strip():
            return None
        try:
            resolved_confidence = _clamp_confidence(
                confidence
                if confidence is not None
                else _DEFAULT_CONFIDENCE_BY_SOURCE.get(source, 100)
            )
            with self._lock:
                existing = self._find(key)

                if existing is not None:
                    existing.setdefault("evidence_count", 1)
                    existing.setdefault("evidence", [])
                    existing_confidence = _clamp_confidence(existing.get("confidence", 100))
                    same_value = str(existing.get("value")) == str(value)

                    if same_value:
                        existing["category"] = category
                        existing["source"] = existing.get("source") or source
                        existing["confidence"] = max(existing_confidence, resolved_confidence)
                        existing["evidence_count"] = int(existing["evidence_count"]) + 1
                    elif resolved_confidence >= existing_confidence:
                        existing["previous_value"] = existing.get("value")
                        existing["category"] = category
                        existing["value"] = value
                        existing["source"] = source
                        existing["confidence"] = resolved_confidence
                        existing["evidence_count"] = 1
                        existing["evidence"] = []
                    else:
                        # Lower-confidence contradiction: keep the
                        # existing, more-trusted memory untouched.
                        return dict(existing)

                    if evidence:
                        existing["evidence"].append(str(evidence))
                        existing["evidence"] = existing["evidence"][-_MAX_EVIDENCE_SAMPLES:]

                    existing["updated_at"] = _now_iso()
                    self._flush()
                    return dict(existing)

                entry = {
                    "id": str(uuid.uuid4()),
                    "category": category,
                    "key": key,
                    "value": value,
                    "source": source,
                    "confidence": resolved_confidence,
                    "evidence_count": 1,
                    "evidence": [str(evidence)] if evidence else [],
                    "created_at": _now_iso(),
                    "updated_at": _now_iso(),
                }
                self._memories.append(entry)
                self._flush()
                return dict(entry)
        except Exception as exc:
            logger.warning("PersonalMemory failed to add memory '%s': %s", key, exc)
            return None

    def get_memory(self, key: str) -> dict | None:
        """Return the memory dict for `key`, or None if not found."""
        if not self._enabled or not key:
            return None
        try:
            with self._lock:
                found = self._find(key)
                return dict(found) if found is not None else None
        except Exception as exc:
            logger.warning("PersonalMemory failed to get memory '%s': %s", key, exc)
            return None

    def update_memory(self, key: str, value: str) -> dict | None:
        """
        Update the value of an existing memory. Returns the updated
        memory dict, or None if the key doesn't exist or on error.
        """
        if not self._enabled or not key:
            return None
        try:
            with self._lock:
                existing = self._find(key)
                if existing is None:
                    return None
                existing["value"] = value
                existing["updated_at"] = _now_iso()
                self._flush()
                return dict(existing)
        except Exception as exc:
            logger.warning("PersonalMemory failed to update memory '%s': %s", key, exc)
            return None

    def delete_memory(self, key: str) -> bool:
        """
        Delete the memory with the given key. Returns True if a
        memory was deleted, False if not found or on error.
        """
        if not self._enabled or not key:
            return False
        try:
            with self._lock:
                existing = self._find(key)
                if existing is None:
                    return False
                self._memories.remove(existing)
                self._flush()
                return True
        except Exception as exc:
            logger.warning("PersonalMemory failed to delete memory '%s': %s", key, exc)
            return False

    def get_all_memories(self) -> list[dict]:
        """Return a list of all stored memories (oldest -> newest)."""
        if not self._enabled:
            return []
        try:
            with self._lock:
                return [dict(m) for m in self._memories]
        except Exception as exc:
            logger.warning("PersonalMemory failed to list memories: %s", exc)
            return []

    def search(self, keyword: str) -> list[dict]:
        """
        Case-insensitive substring search over category, key, and
        value of every stored memory. An empty/blank keyword returns
        [] rather than every memory.
        """
        if not self._enabled or not keyword or not keyword.strip():
            return []
        needle = keyword.lower()
        try:
            with self._lock:
                results = []
                for m in self._memories:
                    haystack = " ".join(
                        str(m.get(field, "")) for field in ("category", "key", "value")
                    ).lower()
                    if needle in haystack:
                        results.append(dict(m))
                return results
        except Exception as exc:
            logger.warning("PersonalMemory search failed: %s", exc)
            return []

    def clear_all(self) -> int:
        """
        Delete every stored memory in one operation (single disk
        flush, rather than calling delete_memory() once per entry).

        Returns the number of memories removed, or 0 if the store was
        already empty or on any error (never raises).
        """
        if not self._enabled:
            return 0
        try:
            with self._lock:
                count = len(self._memories)
                if count == 0:
                    return 0
                self._memories = []
                self._flush()
                return count
        except Exception as exc:
            logger.warning("PersonalMemory failed to clear all memories: %s", exc)
            return 0

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _find(self, key: str) -> dict | None:
        """Find a memory dict by key (internal, no locking)."""
        for m in self._memories:
            if m.get("key") == key:
                return m
        return None

    def _flush(self) -> None:
        """Write current memory store to disk."""
        with open(self._path, "w", encoding="utf-8") as f:
            json.dump(self._memories, f, indent=2, ensure_ascii=False)