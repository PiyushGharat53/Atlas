"""
memory/memory_recall.py
------------------------
Phase 4.2C — Memory Recall.
Phase 7.1  — Structured Long-Term Personal Memory (show-all + forget).

Given a user message, checks whether it's actually a question about
something already stored in PersonalMemory (e.g. "What is my dog's
name?") and, if so, answers it directly from storage instead of
letting the message go to Gemini at all.

Like memory_extractor.py, this is intentionally simple: pure stdlib
`re` pattern matching against a fixed set of known question shapes,
no AI/Gemini calls, no PyQt dependency. It follows the same fail-safe
philosophy as the rest of memory/*: answer() can never raise — on any
internal error, or whenever no pattern matches or the matched memory
doesn't exist, it returns None so the caller can fall back to the
normal Gemini pipeline.

Phase 7.1 note: MemoryRecall was previously read-only. It now also
recognises "what do you remember/know about me" / "show my memory"
(reads everything via PersonalMemory.get_all_memories()) and
"forget/remove/delete ..." commands (mutates storage via
PersonalMemory.delete_memory()/clear_all()). This is still the same
single recall entry point (answer() -> str | None), so no caller
needs to change — it just now understands a couple more question
shapes.

Phase 7.2B note: the "show my memory" and "forget ..." responses now
read like a real assistant instead of a raw key/value dump — e.g.
"I remember quite a few things about you, Hydra. Your dog's name is
Bunny. ..." and "Got it. I'll forget that your laptop is Lenovo LOQ."
This is purely a wording change (built via personal_memory's
describe_memory()/sentence_for_memory() helpers): the same data is
read, the same keys are deleted, and every other pattern/response in
this file is unchanged.

Phase 7.3B note: when none of the fixed patterns below match (i.e.
this class would previously have returned None and let the message
fall through to Gemini), answer() now makes one extra, purely
additive attempt: it asks MemoryReasoner — a separate, read-only
reasoning layer over the same PersonalMemory store — whether it can
infer an answer from broader semantic groups (e.g. "tell me about my
studies" without matching any exact pattern here). This is a soft
enhancement only: MemoryReasoner is constructed defensively and
wrapped in try/except, so if it's unavailable, disabled, or raises
for any reason, behavior is identical to before — answer() still
returns None and Atlas still falls back to Gemini exactly as it
always has. No existing pattern, response, or the public API changed.

Phase 8.2 note — MemoryReasoner.answer() is now only consulted for
messages that actually *look like* a recall question ("what browser
do I use", "tell me about my studies", "do you know my birthday").
Previously it was tried for absolutely any message the fixed patterns
didn't match, which meant a real question like "Can my machine run
Unreal Engine?" — which merely mentions "machine" (one of
MemoryReasoner's "laptop" semantic-group trigger words) — got
answered with a flat restatement ("Your laptop is Lenovo LOQ.") and
never reached Gemini at all, even though the user was asking Gemini
to reason about that fact, not just recite it. MemoryReasoner.explain()
was already self-gated to "why/how do you know ...?" phrasing and is
unaffected; MemoryReasoner.find_memory() (used separately by
MemoryContextInjector to feed facts to Gemini as background context)
is also unaffected and deliberately stays ungated, since surfacing
"machine" -> laptop as *context* for Gemini is exactly what should
happen there.

Phase 8.2 note — honest "I don't remember" for forgotten/unknown
facts: previously, a question that clearly matched one of the
*specific, curated* patterns below (dog's name, name, course,
location, favourite X, likes, current project) but had no stored
memory behind it (never learned, or explicitly forgotten) fell
through silently to Gemini, which had no way to know the honest
answer was "I don't remember" and would invent its own filler
("I don't have access to..."). answer() now recognises this specific
situation — pattern matched, but the key genuinely isn't in
PersonalMemory, and neither MemoryReasoner nor any other pattern
found it either — and returns a plain "I don't remember your ..."
instead of returning None. This is deliberately restricted to the
curated patterns only: the broad, generic "what/which <noun> do I
have" catch-alls are too ambiguous (they'd also match things that
aren't stored facts at all, like "what's my next move") to safely
assert non-existence, so those keep falling through to Gemini exactly
as before. The public answer() signature and return type (str | None)
are unchanged.

Public API
----------
    MemoryRecall(memory_store)   -- memory_store is a PersonalMemory instance
    MemoryRecall.answer(question) -- str answer, or None if not a recall
                                      question / no matching memory
"""

from __future__ import annotations

import logging
import re

try:
    from .personal_memory import describe_memory, sentence_for_memory
except ImportError:  # pragma: no cover - flat/test import layout
    from personal_memory import describe_memory, sentence_for_memory

try:
    from .memory_reasoner import MemoryReasoner
except ImportError:  # pragma: no cover - flat/test import layout
    try:
        from memory_reasoner import MemoryReasoner
    except ImportError:  # pragma: no cover - reasoner module missing entirely
        MemoryReasoner = None  # type: ignore[assignment,misc]

logger = logging.getLogger(__name__)

# Phase 8.2: gates MemoryReasoner.answer() (see note above) — a
# message only gets a shot at a direct, Gemini-skipping answer via the
# reasoner if it actually reads like a request to be told a stored
# fact, not just any sentence that happens to mention a related noun.
# Deliberately loose/forgiving (same philosophy as the rest of this
# module) rather than an exhaustive grammar.
_RECALL_QUESTION_RE = re.compile(
    r"^\s*(?:"
    r"what(?:'s|\s+is|\s+are|\s+do|\s+does|\s+am)?\b|"
    r"which\b|"
    r"who(?:'s|\s+is)?\b|"
    r"where\s+(?:do|is|are)\b|"
    r"tell\s+me\s+about\b|"
    r"do\s+you\s+(?:know|remember)\b|"
    r"how\s+(?:much|many)\b"
    r")",
    re.IGNORECASE,
)


class MemoryRecall:
    """
    Stateless-except-for-storage-handle rule-based recall engine.
    Wraps a PersonalMemory instance and never mutates it — only reads
    via get_memory()/search().

    Each entry in `_PATTERNS` is a tuple of
    (compiled regex, key_or_callable, response_builder) where:
      - key_or_callable resolves to the PersonalMemory key to look up
        (a plain string, or a callable taking the regex match and
        returning the key — used for "favourite X" questions).
      - response_builder is a callable taking (key, value) and
        returning the natural-language answer string.
    """

    def __init__(self, memory_store) -> None:
        self._memory = memory_store
        self._patterns = self._build_patterns()

        # Phase 7.3B: MemoryReasoner is a purely optional enhancement.
        # It is built once here, defensively, so a missing module,
        # import error, or constructor failure just leaves it
        # disabled (None) rather than affecting MemoryRecall at all —
        # existing pattern-based recall keeps working exactly as
        # before regardless of whether this succeeds.
        self._reasoner = None
        if MemoryReasoner is not None:
            try:
                self._reasoner = MemoryReasoner(memory_store)
            except Exception as exc:
                logger.warning("MemoryRecall: MemoryReasoner unavailable: %s", exc)
                self._reasoner = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def answer(self, question: str) -> str | None:
        """
        Try every known recall pattern against `question`. Returns the
        first natural-language answer found, or None if the message
        doesn't look like a recall question, or it does but no
        matching memory is stored. Never raises.
        """
        if not self._memory or not question or not str(question).strip():
            return None

        try:
            cleaned = question.strip()

            show_all = self._try_show_all(cleaned)
            if show_all is not None:
                return show_all

            forget = self._try_forget(cleaned)
            if forget is not None:
                return forget

            # Phase 8.2: tracks the first curated pattern that matched
            # the question's *shape* but found no stored memory behind
            # it, so we can honestly admit "I don't remember ..." at
            # the end instead of silently falling through to Gemini —
            # but only after every other avenue (remaining patterns,
            # MemoryReasoner) has had a chance to actually answer it.
            unresolved_curated_key: str | None = None

            for pattern, key_source, responder, curated in self._patterns:
                try:
                    match = pattern.search(cleaned)
                    if not match:
                        continue

                    key = key_source(match) if callable(key_source) else key_source
                    if not key:
                        continue

                    memory = self._memory.get_memory(key)
                    value = memory.get("value") if memory else None
                    if not value:
                        if curated and unresolved_curated_key is None:
                            unresolved_curated_key = key
                        continue

                    return responder(key, value)
                except Exception as exc:
                    # A single bad pattern/lookup should never stop the
                    # rest of the patterns from being tried.
                    logger.warning("MemoryRecall: pattern failed: %s", exc)
                    continue

            # Phase 7.3B: none of the fixed patterns matched — before
            # giving up and falling back to Gemini, give the optional
            # MemoryReasoner a chance to infer an answer from broader
            # semantic groups. Any failure here is swallowed exactly
            # like a failed pattern above: answer() still ends up
            # returning None, so callers see no behavior change.
            if self._reasoner is not None:
                try:
                    # Phase 7.4: try provenance ("why do you think
                    # ...?") first — it's a strict subset of what
                    # answer() would otherwise match (same semantic
                    # groups), just phrased differently, so checking
                    # it first lets a "why ...?" question get the
                    # provenance-aware reply instead of a plain
                    # restatement of the fact.
                    explained = self._reasoner.explain(cleaned)
                    if explained:
                        return explained
                except Exception as exc:
                    logger.warning("MemoryRecall: reasoner explain failed: %s", exc)

                try:
                    # Phase 8.2: only let the reasoner give a direct,
                    # Gemini-skipping answer when the message actually
                    # looks like a recall question. Otherwise a
                    # question like "Can my machine run Unreal
                    # Engine?" would get flatly answered "Your laptop
                    # is Lenovo LOQ." instead of reaching Gemini with
                    # that fact as context to actually reason about.
                    if _RECALL_QUESTION_RE.match(cleaned):
                        reasoned = self._reasoner.answer(cleaned)
                        if reasoned:
                            return reasoned
                except Exception as exc:
                    logger.warning("MemoryRecall: reasoner failed: %s", exc)

            # Phase 8.2: nothing actually answered the question, but a
            # curated pattern did match its shape — Atlas genuinely
            # knows this is a recall question and genuinely has no
            # memory for it (forgotten, or never learned). Say so
            # honestly instead of letting it fall through to Gemini.
            if unresolved_curated_key is not None:
                return self._unknown_response(unresolved_curated_key)
        except Exception as exc:
            logger.warning("MemoryRecall: answer() failed: %s", exc)

        return None

    # ------------------------------------------------------------------
    # Internal — key resolution
    # ------------------------------------------------------------------

    @staticmethod
    def _favourite_key(match: re.Match) -> str:
        """
        Build the lookup key for "What is my favourite X?" ->
        key="favourite_x", mirroring MemoryExtractor's key naming.
        """
        noun = (match.group("thing") or "").strip().lower()
        noun = re.sub(r"[^a-z0-9]+", "_", noun).strip("_")
        return f"favourite_{noun}" if noun else ""

    # ------------------------------------------------------------------
    # Internal — response builders
    # ------------------------------------------------------------------

    @staticmethod
    def _dog_name_response(key: str, value: str) -> str:
        return f"Your dog's name is {value}."

    @staticmethod
    def _name_response(key: str, value: str) -> str:
        return f"Your name is {value}."

    @staticmethod
    def _course_response(key: str, value: str) -> str:
        return f"You are studying {value}."

    @staticmethod
    def _location_response(key: str, value: str) -> str:
        return f"You live in {value}."

    @staticmethod
    def _favourite_response(key: str, value: str) -> str:
        thing = key[len("favourite_"):].replace("_", " ") if key.startswith("favourite_") else "thing"
        return f"Your favourite {thing} is {value}."

    @staticmethod
    def _likes_response(key: str, value: str) -> str:
        return f"You told me that you like {value}."

    @staticmethod
    def _generic_response(key: str, value: str) -> str:
        noun = key.replace("_", " ") if key else "thing"
        return f"Your {noun} is {value}."

    # ------------------------------------------------------------------
    # Internal — Phase 8.2: honest "I don't remember ..." responses
    # ------------------------------------------------------------------

    @staticmethod
    def _unknown_phrase(key: str) -> str:
        """
        Turn a curated pattern's lookup key into the noun phrase used
        in "I don't remember your {phrase}." Mirrors the same key
        naming conventions as personal_memory._KEY_PHRASES, but never
        needs a value (there isn't one — that's the whole point).
        """
        if key == "dog_name":
            return "dog's name"
        if key == "name":
            return "name"
        if key == "course":
            return "course of study"
        if key == "location":
            return "location"
        if key == "likes":
            return "likes"
        if key == "current_project":
            return "current project"
        if key.startswith("favourite_"):
            thing = key[len("favourite_"):].replace("_", " ").strip()
            return f"favourite {thing}" if thing else "favourite thing"
        return key.replace("_", " ").strip() or "that"

    @classmethod
    def _unknown_response(cls, key: str) -> str:
        return f"I don't remember your {cls._unknown_phrase(key)}."

    # ------------------------------------------------------------------
    # Internal — generic "what/which <noun> do I have/use ..." key resolution
    # ------------------------------------------------------------------

    # Synonyms that should resolve to the same stored key as the more
    # "canonical" noun MemoryExtractor is expected to store under (e.g.
    # "computer"/"notebook" -> "laptop"). Extend this table rather than
    # adding new hardcoded regex patterns whenever a new synonym shows up.
    _NOUN_ALIASES = {
        "computer": "laptop",
        "notebook": "laptop",
        "pc": "laptop",
        # MemoryExtractor stores "I'm building/working on X" under the
        # fixed key "current_project", not the literal word "project" —
        # so a noun-based question ("what project am I working on")
        # needs the same alias to land on the key that was actually
        # saved.
        "project": "current_project",
    }

    @classmethod
    def _generic_key(cls, match: re.Match) -> str:
        """
        Build the lookup key for generic "what/which <noun> do I
        have/use/own/am I building/working on/studying" questions,
        e.g. noun="laptop" -> key="laptop", noun="computer" ->
        key="laptop" (via alias table).
        """
        noun = (match.group("noun") or "").strip().lower()
        noun = re.sub(r"[^a-z0-9]+", "_", noun).strip("_")
        if not noun:
            return ""
        return cls._NOUN_ALIASES.get(noun, noun)

    # ------------------------------------------------------------------
    # Internal — Phase 7.1: "show all memories"
    # ------------------------------------------------------------------

    _SHOW_ALL_PATTERN = re.compile(
        r"\b(?:what\s+do\s+you\s+(?:remember|know)\s+about\s+me|"
        r"show\s+my\s+memory|show\s+memories)\b",
        re.IGNORECASE,
    )

    def _try_show_all(self, text: str) -> str | None:
        """
        Handle "what do you remember about me" / "what do you know
        about me" / "show my memory". Returns a natural-language
        summary of every stored memory (one sentence per memory, via
        personal_memory.sentence_for_memory()), a friendly "nothing
        yet" message if the store is empty, or None if `text` isn't
        this kind of request (so the caller keeps trying other
        patterns). Never raises.
        """
        try:
            if not self._SHOW_ALL_PATTERN.search(text):
                return None

            memories = self._memory.get_all_memories()
            if not memories:
                return "I don't have anything saved about you yet, Hydra."

            # Personalize the greeting with the stored name, if any,
            # falling back to the existing default otherwise.
            name_memory = next((m for m in memories if m.get("key") == "name"), None)
            person = (name_memory.get("value") if name_memory else None) or "Hydra"

            sentences = [sentence_for_memory(m) for m in memories]
            lines = [f"- {s}" for s in sentences if s]
            if not lines:
                return "I don't have anything saved about you yet, Hydra."

            return (
                f"I remember quite a few things about you, {person}.\n"
                + "\n".join(lines)
                + "\n\nLet me know if you'd like me to forget or update anything."
            )
        except Exception as exc:
            logger.warning("MemoryRecall: show-all failed: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Internal — Phase 7.1: "forget / remove / delete"
    # ------------------------------------------------------------------

    _FORGET_ALL_PATTERN = re.compile(
        r"\bforget\s+(?:everything|all)\b", re.IGNORECASE,
    )
    _FORGET_PATTERN = re.compile(
        r"\b(?:forget|remove|delete\s+memory(?:\s+of)?)\s+(?:that\s+)?"
        r"(?P<phrase>.+)$",
        re.IGNORECASE,
    )

    def _try_forget(self, text: str) -> str | None:
        """
        Handle "forget my dog's name", "forget everything", "remove
        my nickname", "delete memory of my birthday", etc. Returns a
        natural-language confirmation string (e.g. "Got it. I'll
        forget that your laptop is Lenovo LOQ."), or None if `text`
        isn't a forget command (so the caller keeps trying other
        patterns) or nothing matched to delete. Never raises.
        """
        try:
            if self._FORGET_ALL_PATTERN.search(text):
                cleared = self._memory.clear_all()
                return (
                    f"Done — I've cleared everything I remembered about you "
                    f"({cleared} item{'s' if cleared != 1 else ''})."
                    if cleared
                    else "I didn't have anything saved to forget."
                )

            match = self._FORGET_PATTERN.search(text)
            if not match:
                return None

            phrase = (match.group("phrase") or "").strip().rstrip(".!?")
            if not phrase:
                return None

            # Strip a leading "my " so "forget my nickname" searches
            # on "nickname" the same as "forget nickname" would.
            search_phrase = re.sub(r"^my\s+", "", phrase, flags=re.IGNORECASE).strip()
            if not search_phrase:
                return None

            matches = self._memory.search(search_phrase)
            if not matches:
                return None

            if len(matches) > 1:
                options = ", ".join(m.get("key", "?").replace("_", " ") for m in matches)
                return (
                    f"I found more than one memory matching '{search_phrase}': "
                    f"{options}. Which one should I forget?"
                )

            target = matches[0]
            key = target.get("key")
            if not key:
                return None

            # Build the natural-language description BEFORE deleting,
            # since it needs the (about to be removed) stored value.
            description = describe_memory(target)

            if not self._memory.delete_memory(key):
                return None

            if description:
                return f"Got it. I'll forget that {description}."
            return f"Done — I've forgotten {key.replace('_', ' ')}."
        except Exception as exc:
            logger.warning("MemoryRecall: forget failed: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Internal — pattern table
    # ------------------------------------------------------------------

    def _build_patterns(self) -> list[tuple[re.Pattern, object, object, bool]]:
        # The 4th element, `curated`, marks whether a pattern is
        # specific/unambiguous enough that a miss (regex matched, but
        # no stored memory) can safely be reported as an honest "I
        # don't remember ..." (Phase 8.2) rather than silently falling
        # through to Gemini. The two broad generic-noun catch-alls at
        # the end are marked False because they also match plenty of
        # phrasings that were never meant to be memory lookups at all
        # (e.g. "what is my problem", "what's my next move") — for
        # those, asserting "I don't remember" would be wrong more
        # often than it would be helpful, so they keep today's
        # behavior of falling through silently.
        return [
            # "what is my dog's name" / "what's my dog's name" /
            # "do you know my dog's name"
            (
                re.compile(
                    r"\b(?:what(?:'s| is)|do you know)\s+my\s+dog(?:'s)?\s+name\b",
                    re.IGNORECASE,
                ),
                "dog_name",
                self._dog_name_response,
                True,
            ),
            # "what is my name"
            (
                re.compile(
                    r"\bwhat(?:'s| is)\s+my\s+name\b",
                    re.IGNORECASE,
                ),
                "name",
                self._name_response,
                True,
            ),
            # "where do i study" / "what do i study" / "what am i studying"
            (
                re.compile(
                    r"\b(?:where\s+do\s+i\s+study|what\s+do\s+i\s+study|"
                    r"what\s+am\s+i\s+studying)\b",
                    re.IGNORECASE,
                ),
                "course",
                self._course_response,
                True,
            ),
            # "where do i live"
            (
                re.compile(
                    r"\bwhere\s+do\s+i\s+live\b",
                    re.IGNORECASE,
                ),
                "location",
                self._location_response,
                True,
            ),
            # "what is my favourite car" / "what's my favorite color"
            (
                re.compile(
                    r"\bwhat(?:'s| is)\s+my\s+favou?rite\s+(?P<thing>[a-zA-Z ]+?)\s*\??$",
                    re.IGNORECASE,
                ),
                lambda m: MemoryRecall._favourite_key(m),
                self._favourite_response,
                True,
            ),
            # "what do i like"
            (
                re.compile(
                    r"\bwhat\s+do\s+i\s+like\b",
                    re.IGNORECASE,
                ),
                "likes",
                self._likes_response,
                True,
            ),
            # Generic: "what am i building" / "what am i working on"
            # (no explicit noun in the question) -> treated as "project".
            (
                re.compile(
                    r"\bwhat\s+am\s+i\s+(?:building|working\s+on)\b",
                    re.IGNORECASE,
                ),
                # Must match the literal key MemoryExtractor stores this
                # under ("current_project"), not the bare noun "project" —
                # see _NOUN_ALIASES for the same mapping applied to
                # noun-based questions like "what project am I working on".
                "current_project",
                self._generic_response,
                True,
            ),
            # Generic: "what/which <noun> do i have/use/own" or
            # "what <noun> am i using/studying/building/working on",
            # e.g. "what laptop do i have", "which browser do i use",
            # "what course am i studying", "what project am i working on".
            # Covers many phrasings without hardcoding each one; synonyms
            # (e.g. "computer" -> "laptop") are resolved via _NOUN_ALIASES.
            (
                re.compile(
                    r"\b(?:what|which)\s+(?P<noun>[a-zA-Z]+)\s+"
                    r"(?:do\s+i\s+(?:have|use|own)|"
                    r"am\s+i\s+(?:using|studying|building|working\s+on))\b",
                    re.IGNORECASE,
                ),
                lambda m: MemoryRecall._generic_key(m),
                self._generic_response,
                False,
            ),
            # Generic: "what is my <noun>" / "what's my <noun>", e.g.
            # "what is my course". Excludes "favourite ..." (handled by
            # the dedicated favourite pattern above) to avoid double
            # matching on the word "favourite" itself as a noun.
            (
                re.compile(
                    r"\bwhat(?:'s| is)\s+my\s+(?!favou?rite\b)"
                    r"(?P<noun>[a-zA-Z]+)\b",
                    re.IGNORECASE,
                ),
                lambda m: MemoryRecall._generic_key(m),
                self._generic_response,
                False,
            ),
        ]