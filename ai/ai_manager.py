"""
ai/ai_manager.py
-----------------
Phase 8.3 — Provider abstraction layer.

    Dashboard
        |
    AIManager
        |
    Provider (Gemini / OpenRouter / ... )
        |
    Response

Dashboard constructs exactly ONE AIManager and never touches a
concrete provider (GeminiProvider, OpenRouterProvider, ...) directly.
GeminiWorker and CommandRouter are unaffected because AIManager
exposes the same generate_response(prompt) / generate_vision_response
(prompt, image) surface every provider — and the original
GeminiClient — has always had. Nothing about Phase 4.x memory
injection, Phase 5.1 command routing, or Phase 6.x vision changes
from the caller's point of view.

Adding a new provider (Groq, Ollama, OpenAI, Claude, ...) later means:
    1. Write ai/providers/<name>_provider.py implementing BaseProvider.
    2. Register it in _PROVIDER_REGISTRY below.
    3. Point AI_PROVIDER at it in config.

Dashboard, workers, memory, and command routing never change.

Vision routing
--------------
Gemini is currently the only provider with real vision support.
Whatever the active *text* provider is, AIManager keeps a Gemini
provider instance alive purely to serve generate_vision_response()
calls when the active provider's `supports_vision` is False. This is
intentionally NOT full automatic failover (that's future work per the
architecture notes below) — it's a fixed, always-on routing rule:
vision goes to whichever provider supports it, chat goes to whichever
provider is configured as active.

Future-proofing: automatic failover
------------------------------------
AIManager is structured so that a later phase can add real failover
(if health_check() fails on the active provider, try the next one in
a priority list) without touching any caller — that logic would live
entirely inside generate_response()/generate_vision_response() below.
It is intentionally NOT implemented yet, per the current scope.
"""

import logging

from ai.providers.base_provider import BaseProvider
from ai.providers.gemini_provider import GeminiProvider
from ai.providers.openrouter_provider import OpenRouterProvider, DEFAULT_MODEL as _OPENROUTER_DEFAULT_MODEL

logger = logging.getLogger(__name__)

_UNAVAILABLE_MSG = (
    "Hydra, my neural connection is currently unavailable. "
    "Please try again in a few moments."
)

# Registry of provider name -> constructor. Adding a provider is a
# one-line addition here (plus the new provider module) — nothing
# else in Atlas needs to know it exists.
_PROVIDER_REGISTRY = {
    "gemini": GeminiProvider,
    "openrouter": OpenRouterProvider,
}


class AIManager:

    def __init__(
        self,
        provider_name: str,
        api_key: str,
        model: str = None,
        memory_context_provider=None,
        vision_api_key: str = None,
    ):
        """
        Args:
            provider_name: Which provider is active for chat, e.g.
                "openrouter" or "gemini". Case-insensitive.
            api_key: API key for that provider.
            model: Optional model override for that provider (e.g.
                an OpenRouter model slug). Providers that don't take
                a model argument (currently: none, but future ones
                might) simply ignore it.
            memory_context_provider: Same contract every provider has
                always used — passed straight through so memory
                behaves identically no matter which provider is
                active.
            vision_api_key: Gemini API key used to build the standing
                Vision fallback provider, independent of whichever
                key/provider is active for chat. If omitted, vision
                requests degrade to a graceful "unavailable" message
                instead of crashing whenever the active chat provider
                doesn't support vision.
        """
        self._memory_context_provider = memory_context_provider
        self._provider: BaseProvider = self._build_provider(
            provider_name, api_key, model
        )

        # Vision fallback: only needed if the active provider can't
        # already do it natively.
        self._vision_provider: BaseProvider = self._provider
        if not self._provider.supports_vision:
            self._vision_provider = None
            if vision_api_key:
                try:
                    self._vision_provider = GeminiProvider(
                        vision_api_key,
                        memory_context_provider=memory_context_provider,
                    )
                    logger.info(
                        "AIManager: Vision fallback ready (Gemini), "
                        "active text provider '%s' has no native vision.",
                        self._provider.provider_name(),
                    )
                except Exception as exc:
                    logger.warning(
                        "AIManager: Vision fallback init failed: %s", exc
                    )
                    self._vision_provider = None

    # ------------------------------------------------------------------
    # Provider construction
    # ------------------------------------------------------------------

    def _build_provider(self, provider_name: str, api_key: str, model: str) -> BaseProvider:
        key = (provider_name or "").strip().lower()
        provider_cls = _PROVIDER_REGISTRY.get(key)

        if provider_cls is None:
            known = ", ".join(sorted(_PROVIDER_REGISTRY))
            raise ValueError(
                f"Unknown AI_PROVIDER '{provider_name}'. Known providers: {known}."
            )

        if provider_cls is OpenRouterProvider:
            return OpenRouterProvider(
                api_key,
                memory_context_provider=self._memory_context_provider,
                model=model or _OPENROUTER_DEFAULT_MODEL,
            )

        # GeminiProvider (and, by convention, any future provider that
        # doesn't need a model override) just takes the key.
        if model:
            try:
                return provider_cls(
                    api_key,
                    memory_context_provider=self._memory_context_provider,
                    model=model,
                )
            except TypeError:
                pass  # provider doesn't accept a model kwarg — fall through

        return provider_cls(
            api_key, memory_context_provider=self._memory_context_provider
        )

    # ------------------------------------------------------------------
    # Public interface — identical shape to the original GeminiClient,
    # so no caller (Dashboard, GeminiWorker, CommandRouter, vision
    # commands) needs to change.
    # ------------------------------------------------------------------

    def generate_response(self, prompt: str) -> str:
        """Delegate to the active provider. Never raises."""
        try:
            return self._provider.generate_response(prompt)
        except Exception as exc:
            logger.error(
                "AIManager: active provider '%s' failed: %s",
                self._provider.provider_name(), exc,
            )
            return _UNAVAILABLE_MSG

    def generate_vision_response(self, prompt: str, image) -> str:
        """
        Route to whichever provider actually supports vision. If the
        active provider supports it natively, use it. Otherwise use
        the standing Gemini vision fallback, if one was configured.
        If neither is available, degrade gracefully — never raise.
        """
        try:
            if self._provider.supports_vision:
                return self._provider.generate_vision_response(prompt, image)

            if self._vision_provider is not None:
                return self._vision_provider.generate_vision_response(prompt, image)

            return "Vision is currently unavailable on the selected AI provider."
        except Exception as exc:
            logger.error("AIManager: vision request failed: %s", exc)
            return _UNAVAILABLE_MSG

    def health_check(self) -> bool:
        """Health of the active provider. Never raises."""
        try:
            return self._provider.health_check()
        except Exception:
            return False

    def provider_name(self) -> str:
        """Name of the currently active text provider, e.g. 'openrouter'."""
        return self._provider.provider_name()