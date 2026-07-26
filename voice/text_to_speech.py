"""
voice/text_to_speech.py
------------------------
A.T.L.A.S  TTS engine wrapper — Phase 3.1 Final Polish

Stop fix: on Windows, pyttsx3 uses the SAPI5 driver. The only reliable way
to interrupt a running runAndWait() on Windows is to call engine.stop() from
a separate thread while it's blocking. We store the engine on self so
stop_speaking() can reach it.
"""
from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)


class TextToSpeech:

    def __init__(self):
        self._stop_flag   = threading.Event()
        self._speak_lock  = threading.Lock()
        self._engine      = None   # held during speak so stop() can reach it

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def speak(
        self,
        text: str,
        *,
        rate: int | None        = None,
        volume: float | None    = None,
        voice_index: int | None = None,
    ) -> None:
        self._stop_flag.clear()

        with self._speak_lock:
            if self._stop_flag.is_set():
                return
            self._run(rate, volume, voice_index, text)

    def stop_speaking(self) -> None:
        """
        Interrupt speech mid-sentence on Windows (SAPI5).
        Sets the flag AND calls engine.stop() on the live engine object.
        engine.stop() is thread-safe for SAPI5 — it posts a stop event
        that causes runAndWait() to return immediately.
        """
        self._stop_flag.set()
        engine = self._engine          # grab ref before it disappears
        if engine is not None:
            try:
                engine.stop()
                logger.debug("TTS: engine.stop() called mid-sentence.")
            except Exception as exc:
                logger.debug("TTS: engine.stop() raised %s (safe to ignore)", exc)

    def shutdown(self) -> None:
        self.stop_speaking()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _run(self, rate, volume, voice_index, text: str) -> None:
        import pyttsx3

        # Resolve defaults
        rate        = int(rate)        if rate        is not None else 175
        volume      = float(volume)    if volume      is not None else 1.0
        voice_index = int(voice_index) if voice_index is not None else 1

        try:
            engine = pyttsx3.init()
            self._engine = engine          # expose so stop_speaking() can reach it

            voices = engine.getProperty("voices")
            if voices:
                idx = max(0, min(voice_index, len(voices) - 1))
                engine.setProperty("voice", voices[idx].id)

            engine.setProperty("rate",   rate)
            engine.setProperty("volume", volume)

            print(f"Atlas speaking [rate={rate} vol={volume:.2f} voice={voice_index}]")

            if not self._stop_flag.is_set():
                engine.say(text)
                engine.runAndWait()   # blocks until done OR engine.stop() is called

        except Exception as exc:
            logger.error("TTS Error: %s", exc)
            print("TTS Error:", exc)
        finally:
            self._engine = None        # clear ref so stop() can't call a dead engine
            try:
                engine.stop()
            except Exception:
                pass