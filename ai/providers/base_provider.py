"""
ai/providers/base_provider.py
------------------------------
Phase 8.3 — Provider abstraction layer.

Every AI provider (Gemini, OpenRouter, and anything added later —
Groq, Ollama, OpenAI, Claude, ...) implements this interface. Nothing
outside ai/ ever talks to a concrete provider directly; everything
goes through AIManager, which holds one BaseProvider instance.

Shared, provider-independent behaviour lives here so it's written
once: specifically the memory-context injection, since "memory must
behave identically regardless of provider" is a hard requirement.
Providers only need to implement the actual network call.
"""

from abc import ABC, abstractmethod

# Optional: if the memory package isn't available for any reason,
# every provider still works exactly as before, just without
# automatic context injection.
try:
    from memory.memory_context import build_prompt_with_context
except Exception:
    build_prompt_with_context = None  # type: ignore[assignment]


class BaseProvider(ABC):
    """
    Common interface + shared helpers for all AI providers.

    Subclasses must implement generate_response(), 
    generate_vision_response(), health_check(), and provider_name().
    Subclasses may override the `supports_vision` property (default
    False) to advertise native vision support to AIManager.
    """

    def __init__(self, memory_context_provider=None):
        """
        Args:
            memory_context_provider: Optional object exposing
                get_context(prompt) -> str. Same contract every
                provider has always used (originally introduced on
                GeminiClient in Phase 4.4).
        """
        self._memory_context_provider = memory_context_provider

    # ------------------------------------------------------------------
    # Shared helper — identical behaviour across every provider.
    # ------------------------------------------------------------------

    def _with_memory_context(self, prompt: str) -> str:
        """
        Prepend relevant, already-known personal-memory context to
        `prompt`, if a context provider is wired in and finds anything
        relevant. Falls back to `prompt` unchanged on any error, if no
        provider is set, or if no relevant memories exist — never
        raises. This is intentionally provider-agnostic so memory
        behaves identically no matter which provider is active.
        """
        if self._memory_context_provider is None or build_prompt_with_context is None:
            return prompt
        try:
            context = self._memory_context_provider.get_context(prompt)
            return build_prompt_with_context(prompt, context)
        except Exception as exc:
            print("Memory context injection skipped:", exc)
            return prompt

    # ------------------------------------------------------------------
    # Capability flags — AIManager reads these to make routing
    # decisions (e.g. vision fallback) without knowing concrete types.
    # ------------------------------------------------------------------

    @property
    def supports_vision(self) -> bool:
        """Whether this provider can handle generate_vision_response() natively."""
        return False

    # ------------------------------------------------------------------
    # Required interface
    # ------------------------------------------------------------------

    @abstractmethod
    def generate_response(self, prompt: str) -> str:
        """Send prompt to the provider and return the response text."""
        raise NotImplementedError

    @abstractmethod
    def generate_vision_response(self, prompt: str, image) -> str:
        """
        Send a prompt plus an image and return the response text.
        Providers without native vision support should return a
        graceful message (never crash) — AIManager will attempt a
        fallback provider before ever reaching this method, but a
        provider used standalone still needs to degrade safely.
        """
        raise NotImplementedError

    @abstractmethod
    def health_check(self) -> bool:
        """
        Lightweight, side-effect-free check that this provider is
        configured and ready (e.g. client initialised, key present).
        Not required to make a network call. Never raises.
        """
        raise NotImplementedError

    @abstractmethod
    def provider_name(self) -> str:
        """Short machine-readable name, e.g. 'gemini', 'openrouter'."""
        raise NotImplementedError