"""
ai/providers/gemini_provider.py
--------------------------------
Phase 8.3 — Provider abstraction layer.

Gemini implementation of BaseProvider. This is the original
GeminiClient logic (Phase 4.4 onward), unchanged in behaviour, just
reshaped to fit the provider interface so AIManager can select it as
the active text provider AND — regardless of which provider is
active — use it as the automatic Vision fallback, since Gemini is
currently the only provider here with real vision support.

Do NOT delete this file when adding other providers. Vision depends
on it staying available even when it isn't the active chat provider.
"""

import google.generativeai as genai

from ai.providers.base_provider import BaseProvider

_UNAVAILABLE_MSG = (
    "Hydra, my neural connection to Gemini is currently unavailable. "
    "Please try again in a few moments."
)


class GeminiProvider(BaseProvider):

    def __init__(self, api_key: str, memory_context_provider=None, model: str = "gemini-2.5-flash"):
        """
        Args:
            api_key: Gemini API key.
            memory_context_provider: See BaseProvider.
            model: Gemini model name. Defaults to the model Atlas has
                used since Phase 4.4.
        """
        super().__init__(memory_context_provider=memory_context_provider)

        print("Received API Key:", api_key[:15] + "...")

        genai.configure(api_key=api_key)
        self.model = genai.GenerativeModel(model)

    @property
    def supports_vision(self) -> bool:
        return True

    def provider_name(self) -> str:
        return "gemini"

    def health_check(self) -> bool:
        """No network call — just confirms the client object exists."""
        return self.model is not None

    def generate_response(self, prompt: str) -> str:
        """
        Send prompt to Gemini and return response. The prompt actually
        sent is first (best-effort) enriched with relevant
        personal-memory context via self._memory_context_provider,
        when one is wired in. Unchanged from the original GeminiClient.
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

            return _UNAVAILABLE_MSG

    def generate_vision_response(self, prompt: str, image) -> str:
        """
        Send a prompt plus an image to Gemini Vision and return the
        response text. Unchanged from the original GeminiClient — this
        is the method AIManager falls back to whenever the active
        text provider doesn't support vision.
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

            return _UNAVAILABLE_MSG