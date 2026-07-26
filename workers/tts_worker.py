"""
workers/tts_worker.py
----------------------
A.T.L.A.S  —  TTS background worker (Phase 3.1)

Runs TextToSpeech.speak() on a QThread so the main thread (and therefore
the entire HUD) never blocks during voice output.

Fix (Phase 3.1 patch):
  • Removed pyttsx3.init() from __init__ — engine is created inside run()
    on the correct thread (pyttsx3 is not thread-safe to construct cross-thread)
  • finished signal is emitted in a finally block so UI always unblocks
    even if speak() raises
"""
from PyQt6.QtCore import QObject, pyqtSignal


class TTSWorker(QObject):
    finished = pyqtSignal()

    def __init__(self, tts, text: str, settings: dict):
        super().__init__()
        self._tts      = tts
        self._text     = text
        self._settings = settings

    def run(self):
        try:
            self._tts.speak(
                self._text,
                rate=self._settings.get("rate", 175),
                volume=self._settings.get("volume", 1.0),
                voice_index=self._settings.get("voice_index", 1),
            )
        except Exception as exc:
            print(f"TTS Worker Error: {exc}")
        finally:
            self.finished.emit()