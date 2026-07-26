"""
vision/vision_analyzer.py
---------------------------
Phase 6.2 — Atlas Vision: Gemini Vision analysis.
Phase 6.3 — prompt upgraded to reason like a desktop assistant
(identify apps/errors/pages, prioritize, hedge on uncertainty).
No change to the public API or error-handling behavior.
Phase 6.4 — after every successful analysis, the explanation is also
recorded into VisualContextManager (vision/visual_context.py) as the
latest in-memory "what Atlas last saw" snapshot. This is purely a
side effect for future phases to build on; it changes nothing about
analyze()'s inputs, return value, or error-handling behavior.
Phase 6.5 — analyze() accepts an optional `question`. When present,
it's combined with the existing desktop-assistant prompt so Gemini
answers Hydra's actual question ("What error am I getting?", "What
website is this?", etc.) using the screenshot, instead of always
returning the generic screen rundown. When `question` is omitted (or
empty), behavior is byte-for-byte identical to Phase 6.3/6.4 — the
plain _DEFAULT_PROMPT is sent, same as before.

VisionAnalyzer takes a screenshot Path (as produced by
ScreenshotAnalyzer.capture()) and asks Gemini Vision to describe
what's on screen in natural language. This is the only place in the
vision/ package that knows anything about Gemini — ScreenshotAnalyzer
stays untouched and unaware that analysis exists at all.

    ScreenshotAnalyzer -> VisionAnalyzer -> Gemini

No OCR. No OpenCV. No object detection. Only Gemini Vision.

Designed to never raise: any internal error (missing file, missing
dependency, Gemini failure, etc.) is caught and turned into a
friendly string, same pattern as the rest of the project.

Public API
----------
VisionAnalyzer(gemini_client=None)
VisionAnalyzer.analyze(image_path: Path, question: str | None = None) -> str
    Sends the image at `image_path` to Gemini Vision and returns its
    natural-language explanation. If `question` is provided, Gemini
    is asked to answer that specific question about the screenshot
    instead of giving the generic desktop-assistant rundown. Returns
    a friendly error string if anything goes wrong.
"""

from __future__ import annotations

import logging
from pathlib import Path

from vision import visual_context

logger = logging.getLogger(__name__)

# Default instruction sent alongside the screenshot. Phase 6.3:
# pushed from a plain "describe the pixels" prompt toward reasoning
# like an attentive desktop assistant glancing over Hydra's shoulder
# — identify what's open, summarize what matters, and flag likely
# problems, without narrating minor UI chrome or claiming more
# certainty than a single screenshot actually supports. Still no
# OCR-style full transcription and no UI-element-by-element listing.
_DEFAULT_PROMPT = (
    "You are Atlas, Hydra's personal AI assistant, glancing at a "
    "screenshot of Hydra's screen. Respond like a sharp, helpful "
    "assistant looking over their shoulder, not like you're "
    "describing pixels.\n\n"
    "First, identify what's actually on screen: which application(s) "
    "are open — browser, code editor/IDE, terminal, document/office "
    "app, game, system settings, a specific website, a login or "
    "sign-in page, or something else. Name it plainly when you're "
    "confident.\n\n"
    "Then give a short, natural summary of what matters most, in "
    "priority order:\n"
    "- If it's code: summarize what the code appears to do, in "
    "plain language, not a line-by-line read.\n"
    "- If it's a terminal or IDE showing an error, stack trace, or "
    "Python traceback: point out the error and explain the likely "
    "cause in plain terms.\n"
    "- If it's a webpage: summarize what the page is and its main "
    "content or purpose.\n"
    "- If it's a login/sign-in page: say so, and avoid describing "
    "any entered credentials or personal fields in detail.\n"
    "- Otherwise: describe the general activity and anything "
    "genuinely notable.\n\n"
    "Skip minor UI chrome (menu bars, icon layouts, exact pixel "
    "positions, tiny widgets) unless it's directly relevant to what "
    "Hydra would want to know.\n\n"
    "Be honest about uncertainty. If a screenshot is ambiguous, "
    "partially obscured, or you're inferring rather than reading "
    "clearly, say so with phrasing like 'It appears...', 'It looks "
    "like...', or 'I may be seeing...' — never state a guess as "
    "settled fact."
)

# Phase 6.5 — wraps _DEFAULT_PROMPT with Hydra's actual question when
# one is recognized by vision_commands.py. The desktop-assistant
# framing (identify the app, be honest about uncertainty, etc.) is
# kept intact by reusing _DEFAULT_PROMPT as-is; this template just
# appends the question and an instruction to answer it directly,
# rather than replacing the base prompt with something new.
_QUESTION_PROMPT_TEMPLATE = (
    "{base_prompt}\n\n"
    "Hydra asks:\n"
    "\"{question}\"\n\n"
    "Answer that question specifically, using this screenshot as your "
    "only source of information. Lead with the direct answer, then "
    "add only the extra context needed to make it useful — don't fall "
    "back to a generic rundown of everything on screen."
)

_ANALYSIS_FAILED_MESSAGE = "I couldn't analyze the screenshot."


class VisionAnalyzer:
    """
    Sends a screenshot to Gemini Vision and returns a natural
    language explanation of its contents.

    All Gemini-specific logic for vision lives here. GeminiClient
    itself only knows how to send a prompt + image to the model and
    hand back text — it has no idea this is "vision analysis" for a
    screenshot specifically.

    Atlas has exactly one GeminiClient, owned by dashboard.py. This
    class never constructs one itself and never falls back to a
    second/shared instance — it only ever uses whatever client it
    was given at construction time. If that's None (e.g. Gemini
    failed to configure at startup), analyze() degrades gracefully
    instead of standing up a client of its own.
    """

    def __init__(self, gemini_client=None) -> None:
        self._gemini_client = gemini_client

    def _resolve_client(self):
        """Return the injected client to use for this call, or None if unavailable."""
        return self._gemini_client

    def _build_prompt(self, question: str | None) -> str:
        """
        Phase 6.5 — build the prompt to send to Gemini for this call.

        With no question (or a blank one), this returns _DEFAULT_PROMPT
        unchanged — identical to Phase 6.3/6.4 behavior. With a
        question, it combines _DEFAULT_PROMPT with that question via
        _QUESTION_PROMPT_TEMPLATE so Gemini still has the full
        desktop-assistant framing but is directed to answer what
        Hydra actually asked.

        Wrapped defensively: if formatting the question prompt fails
        for any reason, falls back to _DEFAULT_PROMPT rather than
        raising, so a bad/unusual question string can never break
        analyze().
        """
        if not question or not str(question).strip():
            return _DEFAULT_PROMPT

        try:
            return _QUESTION_PROMPT_TEMPLATE.format(
                base_prompt=_DEFAULT_PROMPT,
                question=str(question).strip(),
            )
        except Exception as exc:
            logger.warning("VisionAnalyzer: failed to build question prompt: %s", exc)
            return _DEFAULT_PROMPT

    def _record_visual_context(self, explanation: str) -> None:
        """
        Phase 6.4 — record a successful analysis into
        VisualContextManager so it's available as the latest
        "what Atlas last saw" snapshot for future phases to reuse.

        No structured extraction (no OCR, no parsing) happens here —
        VisionAnalyzer only ever gets back a single natural-language
        explanation from Gemini, so that's what's stored, in both
        `summary` and `raw_response`. The other VisualContext fields
        (primary_application, webpage, etc.) are left at their
        defaults; a future phase can start populating them without
        changing this method's call site or VisualContextManager's
        API.

        Wrapped defensively so a problem here can never affect
        analyze()'s own "never raise" contract or its return value.
        """
        try:
            visual_context.update(summary=explanation, raw_response=explanation)
        except Exception as exc:
            logger.warning(
                "VisionAnalyzer: failed to record visual context: %s", exc
            )

    def analyze(self, image_path: Path, question: str | None = None) -> str:
        """
        Analyze the screenshot at `image_path` using Gemini Vision
        and return a natural-language description. If `question` is
        given, Gemini is directed to answer that specific question
        about the screenshot instead of giving the generic
        desktop-assistant rundown (see _build_prompt()). Never
        raises — returns a friendly error string on any failure
        (missing file, missing Pillow, no Gemini client available,
        Gemini request failure, etc.).
        """
        if not image_path:
            logger.warning("VisionAnalyzer: no image_path provided.")
            return _ANALYSIS_FAILED_MESSAGE

        try:
            path = Path(image_path)
            if not path.exists():
                logger.warning("VisionAnalyzer: image not found at %s", path)
                return _ANALYSIS_FAILED_MESSAGE
        except Exception as exc:
            logger.warning("VisionAnalyzer: invalid image_path %s: %s", image_path, exc)
            return _ANALYSIS_FAILED_MESSAGE

        try:
            # Imported lazily so a missing/broken Pillow install can
            # never prevent the rest of Atlas from starting up.
            from PIL import Image
        except Exception as exc:
            logger.warning("VisionAnalyzer: Pillow unavailable: %s", exc)
            return _ANALYSIS_FAILED_MESSAGE

        client = self._resolve_client()
        if client is None:
            logger.warning("VisionAnalyzer: no Gemini client available.")
            return _ANALYSIS_FAILED_MESSAGE

        try:
            image = Image.open(path)
        except Exception as exc:
            logger.warning("VisionAnalyzer: failed to open image %s: %s", path, exc)
            return _ANALYSIS_FAILED_MESSAGE

        try:
            prompt = self._build_prompt(question)
            explanation = client.generate_vision_response(prompt, image)
            if not explanation or not str(explanation).strip():
                return _ANALYSIS_FAILED_MESSAGE
            self._record_visual_context(explanation)
            return explanation
        except Exception as exc:
            logger.warning("VisionAnalyzer: Gemini analysis failed: %s", exc)
            return _ANALYSIS_FAILED_MESSAGE