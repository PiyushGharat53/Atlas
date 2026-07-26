"""
ui/typing_animator.py
------------------------------------
Phase 3.2 — Character-by-character typing animation.

Runs entirely on Qt's main thread using QTimer.
No extra threads are created.
"""

from PyQt6.QtCore import QObject, QTimer, pyqtSignal


class TypingAnimator(QObject):
    """
    Emits progressively longer slices of text.

    Signals
    -------
    character_typed(str)
        Emits the current partial text.

    animation_finished(str)
        Emits the complete text once typing is finished.
    """

    character_typed = pyqtSignal(str)
    animation_finished = pyqtSignal(str)

    def __init__(self, parent=None, interval_ms: int = 28):
        super().__init__(parent)

        self._interval = interval_ms
        self._text = ""
        self._index = 0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    # -------------------------------------------------------------

    def start(self, text: str) -> None:
        """
        Begin animating the supplied text.
        """
        self.stop()

        self._text = text
        self._index = 0

        if not text:
            self.animation_finished.emit("")
            return

        self._timer.start(self._interval)

    # -------------------------------------------------------------

    def stop(self) -> None:
        """
        Stop any active animation.
        """
        if self._timer.isActive():
            self._timer.stop()

    # -------------------------------------------------------------

    def _tick(self) -> None:
        """
        Emit one additional character each timer tick.
        """
        self._index += 1

        partial = self._text[:self._index]
        self.character_typed.emit(partial)

        if self._index >= len(self._text):
            self._timer.stop()
            self.animation_finished.emit(self._text)