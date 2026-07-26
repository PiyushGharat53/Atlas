"""
ai/providers/openrouter_provider.py
-------------------------------------
Phase 8.3 — Provider abstraction layer.

OpenRouter implementation of BaseProvider. Builds on the Phase 8.2
OpenRouterClient, with the following improvements:

- Sends OpenRouter's recommended HTTP-Referer / X-Title headers.
- 60s timeout (was 30s) — some free-tier models are slow to respond.
- Handles both response shapes OpenRouter's various backing models
  can return: message["content"] as a plain string, or as a list of
  content parts (e.g. [{"type": "text", "text": "..."}]).
- Still uses a requests.Session, still has no native vision support
  (AIManager routes vision elsewhere; see generate_vision_response
  below for the standalone-use fallback message).
"""

import logging

import requests

from ai.providers.base_provider import BaseProvider

logger = logging.getLogger(__name__)

# Single place to change the active model — keep this the only
# provider-specific constant that other phases might ever want to
# tweak without digging through request-building code.
DEFAULT_MODEL = "qwen/qwen3-235b-a22b:free"

_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

_UNAVAILABLE_MSG = (
    "Hydra, my neural connection is currently unavailable. "
    "Please try again in a few moments."
)

# OpenRouter's recommended attribution headers. Neither is a secret;
# they just identify the calling app in OpenRouter's own dashboards.
_HTTP_REFERER = "https://atlas.local"
_X_TITLE = "A.T.L.A.S"


class OpenRouterProvider(BaseProvider):

    def __init__(self, api_key: str, memory_context_provider=None, model: str = DEFAULT_MODEL):
        """
        Args:
            api_key: OpenRouter API key.
            memory_context_provider: See BaseProvider.
            model: OpenRouter model slug. Defaults to DEFAULT_MODEL
                above — kept configurable from this one place.
        """
        super().__init__(memory_context_provider=memory_context_provider)

        print("Received API Key:", api_key[:15] + "...")

        self._api_key = api_key
        self._model = model

        self._session = requests.Session()
        self._session.headers.update({
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": _HTTP_REFERER,
            "X-Title": _X_TITLE,
        })

    @property
    def supports_vision(self) -> bool:
        # The currently configured model (qwen3-235b-a22b:free) has no
        # vision support. AIManager handles falling back to Gemini for
        # vision requests — this flag is what tells it to do so.
        return False

    def provider_name(self) -> str:
        return "openrouter"

    def health_check(self) -> bool:
        """No network call — just confirms the client is configured."""
        return bool(self._api_key) and self._session is not None

    @staticmethod
    def _extract_content(message: dict) -> str:
        """
        Normalise OpenRouter's two possible content shapes into plain
        text. Some models return message["content"] as a string;
        others return a list of content parts, e.g.
        [{"type": "text", "text": "..."}, ...]. Anything unrecognised
        falls through to an empty string rather than raising.
        """
        content = message.get("content")

        if isinstance(content, str):
            return content

        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    parts.append(part.get("text", ""))
                elif isinstance(part, str):
                    parts.append(part)
            return "".join(parts)

        return ""

    def generate_response(self, prompt: str) -> str:
        """
        Send prompt to OpenRouter and return the response text. The
        prompt actually sent is first (best-effort) enriched with
        relevant personal-memory context via
        self._memory_context_provider, when one is wired in.
        """

        print("OpenRouter generate_response called")
        print("Prompt received:", prompt)

        final_prompt = self._with_memory_context(prompt)

        try:
            print("="*60)
            print("URL:", _OPENROUTER_URL)
            print("MODEL:", self._model)
            print("="*60)
            response = self._session.post(
                _OPENROUTER_URL,
                json={
                    "model": self._model,
                    "messages": [
                        {"role": "user", "content": final_prompt},
                    ],
                },
                timeout=60,
            )
            print("STATUS:", response.status_code)
            print(response.text)
            response.raise_for_status()
            data = response.json()

            choices = data.get("choices") or []
            if choices:
                message = choices[0].get("message") or {}
                content = self._extract_content(message)
                if content:
                    return content

            return "I could not generate a response."

        except Exception as e:
            print("OpenRouter Error:", e)
            logger.error("OpenRouter request failed: %s", e)

            return _UNAVAILABLE_MSG

    def generate_vision_response(self, prompt: str, image) -> str:
        """
        Vision is not supported on the currently configured OpenRouter
        model. In normal operation AIManager never reaches this method
        — it routes vision requests to the Gemini fallback provider
        instead — but this stays safe to call directly (e.g. in tests
        or standalone use) rather than crashing.
        """

        print("OpenRouter generate_vision_response called (vision unsupported)")
        print("Prompt received:", prompt)

        return "Vision is currently unavailable on the selected AI provider."