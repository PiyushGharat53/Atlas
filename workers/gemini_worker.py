"""
workers/gemini_worker.py
------------------------
QThread-based worker that calls GeminiClient.generate_response()
off the main thread so the GUI never freezes.

Usage
-----
    worker = GeminiWorker(gemini_client, "Hello Atlas")
    thread = QThread()
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.response_ready.connect(on_response)
    worker.error_occurred.connect(on_error)
    worker.finished.connect(cleanup)
    thread.start()
"""

import logging
from PyQt6.QtCore import QObject, pyqtSignal

logger = logging.getLogger(__name__)


class GeminiWorker(QObject):
    """
    Runs one GeminiClient.generate_response() call on a dedicated QThread.

    Signals
    -------
    response_ready(str)
        Emitted with the model's reply text on a successful API call.

    error_occurred(str)
        Emitted with a human-readable error string when the call fails
        or the response itself contains an error prefix.

    finished()
        Always emitted last, whether the call succeeded or failed.
        The dashboard uses this to clean up the thread.
    """

    response_ready = pyqtSignal(str)
    error_occurred  = pyqtSignal(str)
    finished        = pyqtSignal()

    def __init__(self, client, prompt: str) -> None:
        """
        Parameters
        ----------
        client:  An initialised GeminiClient instance.
        prompt:  The user's plain-text message to send.
        """
        super().__init__()
        self._client = client
        self._prompt = prompt

    # ------------------------------------------------------------------

    def run(self) -> None:
        """
        Called automatically when the owning QThread starts.
        Never call this directly from the main thread.
        """

        print("GeminiWorker started")
        
        try:
            logger.debug(
                "GeminiWorker: sending prompt (%d chars).", len(self._prompt)
            )

            print("Sending prompt:", self._prompt)
            reply = self._client.generate_response(self._prompt)

            if not reply:
                self.error_occurred.emit(
                    "[Error] Empty response received from Gemini."
                )
                return

            # Treat responses that begin with our error sentinel as failures
            if reply.startswith("[Error]"):
                logger.warning("GeminiWorker: API returned error — %s", reply)
                self.error_occurred.emit(reply)
                return

            logger.debug(
                "GeminiWorker: reply received (%d chars).", len(reply)
            )
            self.response_ready.emit(reply)

        except Exception as exc:           # pylint: disable=broad-except
            logger.error(
                "GeminiWorker: unhandled exception — %s", exc, exc_info=True
            )
            self.error_occurred.emit(f"[Error] {exc}")

        finally:
            # Always signal completion so the dashboard can clean up
            self.finished.emit()