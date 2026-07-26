"""
memory/memory_reasoner.py
--------------------------
Phase 7.3A — Memory Reasoning Engine.

Adds a small, read-only reasoning layer on top of the existing
PersonalMemory store. Given a free-form question, MemoryReasoner tries
to work out which *semantic group* the question is about (studies,
favourite browser, laptop, current project, ...), looks up the
matching memory, and phrases it back as a natural sentence — e.g.
"Tell me about my studies." -> "You're studying Computer Engineering."

This module is intentionally narrow in scope and completely
additive:

    * It never calls Gemini or any other model — it only inspects
      memories that are already stored locally.
    * It never writes to PersonalMemory, never touches
      storage/memory.json directly, and never mutates anything it is
      given. It only calls the existing read-only PersonalMemory
      methods (get_memory / search / get_all_memories).
    * It reuses personal_memory.describe_memory() /
      sentence_for_memory() for phrasing wherever possible, instead of
      re-implementing that presentation logic, so a memory reads the
      same way here as it does everywhere else in Atlas.
    * It does not modify dashboard.py, MemoryExtractor, MemoryRecall,
      or PersonalMemory in any way.

Following the same fail-safe philosophy as the rest of the memory
package: every public method is stdlib-only and never raises. Any
internal error is logged and turned into a graceful "no answer"
(None) result.

Public API
----------
    MemoryReasoner(memory_store)  -- wrap an existing PersonalMemory
                                      instance (or any object that
                                      exposes the same read-only
                                      get_memory / search /
                                      get_all_memories methods)
    MemoryReasoner.answer(question) -> str | None
                                      -- best-effort natural-language
                                         answer inferred from stored
                                         memories, or None if nothing
                                         relevant could be found
    MemoryReasoner.find_memory(question) -> dict | None
                                      -- Phase 4.4: same semantic-group
                                         matching as answer(), but
                                         returns the raw memory dict
                                         instead of a phrased sentence.
                                         Lets other read-only modules
                                         (e.g. memory_context) reuse the
                                         matching logic without
                                         duplicating it or depending on
                                         answer()'s sentence phrasing.
    MemoryReasoner.explain(question) -> str | None
                                      -- Phase 7.4: answers "why do you
                                         think ..." / "how do you know
                                         ..." style questions using the
                                         same semantic-group matching as
                                         find_memory(), but phrased around
                                         the matched memory's provenance
                                         (source/confidence) instead of
                                         just restating the fact, e.g.
                                         "I believe your preferred
                                         language is Python because
                                         you've mentioned it 18 times in
                                         our conversations (confidence:
                                         92%)." Returns None if the
                                         question isn't a "why/how do you
                                         know" question, or no matching
                                         memory is stored.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

try:
    # Reuse the existing presentation helpers rather than duplicating
    # key -> phrase knowledge that already lives in personal_memory.
    from memory.personal_memory import sentence_for_memory, why_sentence
except Exception:  # pragma: no cover - defensive import fallback
    # If the import path differs at runtime (e.g. module executed
    # outside the `memory` package) we still degrade gracefully
    # instead of crashing the whole reasoner.
    sentence_for_memory = None  # type: ignore[assignment]
    why_sentence = None  # type: ignore[assignment]


# ----------------------------------------------------------------------
# Semantic groups
# ----------------------------------------------------------------------
#
# Each entry maps a *canonical memory key* (the key PersonalMemory is
# expected to store the fact under, matching the naming already used
# by MemoryExtractor / personal_memory._KEY_PHRASES) to the set of
# words/phrases a question might use to refer to that concept.
#
# Longer, more specific phrases are matched before shorter ones (see
# _match_canonical_key), so "internet browser" beats a bare "browser"
# check, and "working on" beats a bare "project", etc.
#
# This table is the only place new semantic groups need to be added —
# everything else in the module is generic.
SEMANTIC_GROUPS: dict[str, tuple[str, ...]] = {
    "course": (
        "studies",
        "study",
        "studying",
        "college",
        "education",
        "degree",
        "major",
        "course",
    ),
    "favourite_browser": (
        "internet browser",
        "web browser",
        "browser",
    ),
    "laptop": (
        "computer",
        "machine",
        "pc",
        "laptop",
    ),
    "current_project": (
        "current project",
        "working on",
        "developing",
        "building",
        "project",
    ),
}

# A handful of stray punctuation characters worth stripping before
# matching; kept intentionally small since we only need a loose,
# forgiving match, not a full tokenizer.
_PUNCT_RE = re.compile(r"[^\w\s]")

# Phase 7.4 — recognises provenance questions like "why do you think
# I use Python?" / "why do you believe my favourite browser is
# Brave?" / "how do you know my birthday?". Deliberately loose (a
# handful of common openers) rather than an exhaustive grammar, same
# philosophy as SEMANTIC_GROUPS above.
_WHY_RE = re.compile(
    r"\bwhy\s+(?:do\s+you|are\s+you|would\s+you)\s+(?:think|believe|say|assume)\b"
    r"|\bhow\s+do\s+you\s+know\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    """Lowercase and strip punctuation for loose phrase matching."""
    try:
        return _PUNCT_RE.sub(" ", text.lower())
    except Exception as exc:
        logger.warning("memory_reasoner: _normalize failed: %s", exc)
        return text.lower() if isinstance(text, str) else ""


def _fallback_sentence(memory: dict) -> str:
    """
    Minimal "your <key> is <value>" phrasing used only if
    personal_memory.sentence_for_memory could not be imported. Kept
    deliberately simple — the real phrasing logic lives in
    personal_memory and should be used whenever available.
    """
    try:
        key = str(memory.get("key") or "").replace("_", " ").strip() or "thing"
        value = str(memory.get("value") or "").strip()
        if not value:
            return ""
        sentence = f"Your {key} is {value}."
        return sentence
    except Exception as exc:
        logger.warning("memory_reasoner: _fallback_sentence failed: %s", exc)
        return ""


def _describe(memory: dict) -> str:
    """Phrase a memory dict as a sentence, reusing personal_memory when possible."""
    if sentence_for_memory is not None:
        try:
            phrase = sentence_for_memory(memory)
            if phrase:
                return phrase
        except Exception as exc:
            logger.warning("memory_reasoner: sentence_for_memory failed: %s", exc)
    return _fallback_sentence(memory)


class MemoryReasoner:
    """
    Read-only reasoning layer over an existing PersonalMemory store.

    Never writes to the store, never calls any AI model, and never
    raises. Designed to sit alongside MemoryRecall/MemoryExtractor
    without touching them.
    """

    def __init__(self, memory_store) -> None:
        """
        Args:
            memory_store: an existing PersonalMemory instance (or any
                object exposing get_memory(key), search(keyword), and
                get_all_memories() with the same semantics).
        """
        self._store = memory_store

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def answer(self, question: str) -> str | None:
        """
        Best-effort natural-language answer inferred purely from
        stored memories.

        Args:
            question: a free-form question, e.g. "Tell me about my
                studies." or "What browser do I use?".

        Returns:
            A natural-language sentence such as "You're studying
            Computer Engineering." if a relevant memory could be
            found and confidently matched to the question, otherwise
            None. Never raises.
        """
        try:
            memory = self.find_memory(question)
            if memory is None:
                return None

            sentence = _describe(memory)
            return sentence or None
        except Exception as exc:
            # Reasoning is a nice-to-have, never a hard dependency —
            # any unexpected failure just means "no answer" instead
            # of crashing whatever called us.
            logger.warning("memory_reasoner: answer() failed for %r: %s", question, exc)
            return None

    def explain(self, question: str) -> str | None:
        """
        Phase 7.4: best-effort answer to a "why do you think ...?" /
        "how do you know ...?" style question, phrased around the
        matched memory's provenance rather than just restating the
        fact.

        Uses the exact same semantic-group matching as find_memory()
        (so it understands the same phrasings — "why do you think I
        study Computer Engineering", "how do you know my favourite
        browser" — for free), then hands the matched memory to
        personal_memory.why_sentence() for the provenance-aware
        phrasing.

        Returns None if `question` doesn't look like a provenance
        question, nothing matches, or why_sentence() isn't available
        for any reason. Never raises.
        """
        if not question or not isinstance(question, str) or not question.strip():
            return None
        if why_sentence is None:
            return None
        try:
            if not _WHY_RE.search(question):
                return None

            memory = self.find_memory(question)
            if memory is None:
                return None

            sentence = why_sentence(memory)
            return sentence or None
        except Exception as exc:
            logger.warning("memory_reasoner: explain() failed for %r: %s", question, exc)
            return None

    def find_memory(self, question: str) -> dict | None:
        """
        Phase 4.4: same semantic-group matching used by answer(), but
        returns the raw stored memory dict instead of a phrased
        sentence (or None if nothing matched / nothing is stored for
        the matched group).

        This exists so other read-only modules — e.g. a contextual
        memory injector that needs the raw category/key/value rather
        than a second-person sentence — can reuse this class's
        question -> semantic-group -> stored-memory matching logic
        instead of re-implementing it. Never raises.
        """
        if not question or not isinstance(question, str) or not question.strip():
            return None
        if self._store is None:
            return None

        try:
            canonical_key = self._match_canonical_key(question)
            if canonical_key is None:
                return None
            return self._lookup(canonical_key)
        except Exception as exc:
            logger.warning(
                "memory_reasoner: find_memory() failed for %r: %s", question, exc
            )
            return None

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _match_canonical_key(self, question: str) -> str | None:
        """
        Scan the question for the semantic group whose trigger phrase
        appears in it. Returns the canonical memory key for the first
        (longest-phrase-first) match, or None if nothing matches.
        """
        normalized = _normalize(question)
        if not normalized:
            return None

        # Flatten to (phrase, canonical_key) pairs and check longest
        # phrases first, so multi-word triggers ("internet browser",
        # "working on") take priority over shorter, more generic ones
        # ("browser", "project") that might otherwise match first.
        candidates: list[tuple[str, str]] = [
            (phrase, canonical_key)
            for canonical_key, phrases in SEMANTIC_GROUPS.items()
            for phrase in phrases
        ]
        candidates.sort(key=lambda item: len(item[0]), reverse=True)

        for phrase, canonical_key in candidates:
            pattern = r"\b" + re.escape(phrase) + r"\b"
            if re.search(pattern, normalized):
                return canonical_key
        return None

    def _lookup(self, canonical_key: str) -> dict | None:
        """
        Try to find a stored memory for `canonical_key`. First tries
        a direct key lookup (the common case, matching how
        MemoryExtractor is expected to store facts); if that misses,
        falls back to a keyword search using the semantic group's own
        trigger words, in case the fact was stored under a related
        but differently-named key.
        """
        try:
            direct = self._store.get_memory(canonical_key)
            if direct:
                return direct
        except Exception as exc:
            logger.warning(
                "memory_reasoner: direct lookup failed for '%s': %s", canonical_key, exc
            )

        # Fallback: search using this group's own trigger words so a
        # differently-named key (e.g. "college" instead of "course")
        # can still be found.
        try:
            for phrase in SEMANTIC_GROUPS.get(canonical_key, ()):
                results = self._store.search(phrase)
                if results:
                    return results[0]
        except Exception as exc:
            logger.warning(
                "memory_reasoner: fallback search failed for '%s': %s", canonical_key, exc
            )
        return None