import google.generativeai as genai

# Phase 4.4 — Contextual Memory Injection. Optional: if the memory
# package isn't available for any reason, GeminiClient still works
# exactly as before, just without automatic context injection.
try:
    from memory.memory_context import build_prompt_with_context
except Exception:
    build_prompt_with_context = None  # type: ignore[assignment]


class GeminiClient:

    def __init__(self, api_key: str, memory_context_provider=None):
        """
        Args:
            api_key: Gemini API key (unchanged).
            memory_context_provider: Phase 4.4, optional. A
                memory.memory_context.MemoryContextInjector instance
                (or any object exposing get_context(prompt) -> str).
                Constructor-injected, same pattern as the existing
                single-GeminiClient wiring in dashboard.py. If not
                supplied, GeminiClient behaves exactly as before —
                no memory context is ever added to prompts.
        """

        print("Received API Key:", api_key[:15] + "...")

        genai.configure(api_key=api_key)

        self.model = genai.GenerativeModel(
            "gemini-2.5-flash"
        )

        self._memory_context_provider = memory_context_provider

    def _with_memory_context(self, prompt: str) -> str:
        """
        Phase 4.4: prepend relevant, already-known personal-memory
        context to `prompt` before it goes to Gemini, if a context
        provider is wired in and finds anything relevant. Falls back
        to `prompt` unchanged on any error, if no provider is set, or
        if no relevant memories exist — never raises.
        """
        if self._memory_context_provider is None or build_prompt_with_context is None:
            return prompt
        try:
            context = self._memory_context_provider.get_context(prompt)
            return build_prompt_with_context(prompt, context)
        except Exception as exc:
            print("Memory context injection skipped:", exc)
            return prompt

    def generate_response(self, prompt: str) -> str:
        """
        Send prompt to Gemini and return response. Phase 4.4: the
        prompt actually sent to Gemini is first (best-effort) enriched
        with relevant personal-memory context via
        self._memory_context_provider, when one is wired in.
        """

        print("Gemini generate_response called")
        print("Prompt received:", prompt)

        final_prompt = self._with_memory_context(prompt)

        try:
            response = self.model.generate_content(final_prompt)

            if hasattr(response, "text"):
                return response.text

            return "I could not generate a response."

        except Exception as e:
            print("Gemini Error:", e)

            return (
                "Hydra, my neural connection to Gemini is currently unavailable. "
                "Please try again in a few moments."
            )

    def generate_vision_response(self, prompt: str, image) -> str:
        """
        Send a prompt plus an image to Gemini Vision and return the
        response text. Mirrors generate_response(), just with an
        extra image part in the content list. All image-specific
        prep (loading the file, choosing the prompt wording) is the
        caller's job — this method only knows how to talk to Gemini.
        """

        print("Gemini generate_vision_response called")
        print("Prompt received:", prompt)

        try:
            response = self.model.generate_content([prompt, image])

            if hasattr(response, "text"):
                return response.text

            return "I could not generate a response."

        except Exception as e:
            print("Gemini Error:", e)

            return (
                "Hydra, my neural connection to Gemini is currently unavailable. "
                "Please try again in a few moments."
            )