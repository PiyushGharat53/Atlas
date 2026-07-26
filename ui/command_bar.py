"""
ui/command_bar.py
-----------------
Bottom command-input bar for the Jarvis dashboard.

Signals
-------
message_sent(str)    – non-empty command ready for processing.
mic_started()        – emitted the instant recording begins.
mic_finished(str)    – emitted when STT completes; carries recognised text.
"""

import logging
from PyQt6.QtWidgets import (
    QWidget, QHBoxLayout, QPushButton, QLineEdit, QSizePolicy,
)
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QFont

from voice.speech_to_text import SpeechToText
from workers.mic_worker import MicWorker

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Stylesheets
# ---------------------------------------------------------------------------

_PANEL_STYLE = "QWidget#CommandBar { background-color: #080810; }"

_INPUT_IDLE = """
    QLineEdit {
        background-color: #0c0c1c;
        color: #c8d8e0;
        border: 1px solid #003050;
        border-radius: 6px;
        padding: 0px 16px;
        font-family: Consolas;
        font-size: 13px;
        selection-background-color: #00b4ff;
        selection-color: #07070f;
    }
    QLineEdit:focus {
        border: 1px solid #00b4ff;
        background-color: #0a0a18;
        color: #e0f0f8;
    }
    QLineEdit:hover {
        border: 1px solid #005880;
    }
"""

_INPUT_LISTENING = """
    QLineEdit {
        background-color: #0d0500;
        color: #ff8800;
        border: 1px solid #ff4400;
        border-radius: 6px;
        padding: 0px 16px;
        font-family: Consolas;
        font-size: 13px;
        font-style: italic;
    }
"""

_MIC_IDLE = """
    QPushButton {
        background-color: #0c0c1c;
        color: #4a8090;
        border: 1px solid #003050;
        border-radius: 6px;
        font-size: 17px;
        padding: 0px;
    }
    QPushButton:hover {
        background-color: #0a1828;
        color: #00dcff;
        border: 1px solid #00b4ff;
    }
    QPushButton:pressed {
        background-color: #001828;
        color: #00ff99;
        border: 1px solid #00ff99;
    }
"""

# Two alternating styles create the pulse effect
_MIC_LISTENING_A = """
    QPushButton {
        background-color: #3a0000;
        color: #ff2200;
        border: 2px solid #ff2200;
        border-radius: 6px;
        font-size: 17px;
        padding: 0px;
    }
"""

_MIC_LISTENING_B = """
    QPushButton {
        background-color: #1a0000;
        color: #ff6600;
        border: 2px solid #550000;
        border-radius: 6px;
        font-size: 17px;
        padding: 0px;
    }
"""

_SEND_STYLE = """
    QPushButton {
        background-color: #003050;
        color: #00b4ff;
        border: 1px solid #00b4ff;
        border-radius: 6px;
        font-family: Consolas;
        font-size: 11px;
        font-weight: bold;
        letter-spacing: 2px;
        padding: 0px 20px;
    }
    QPushButton:hover {
        background-color: #004870;
        color: #00dcff;
        border: 1px solid #00dcff;
    }
    QPushButton:pressed {
        background-color: #001828;
        color: #00ff99;
        border: 1px solid #00ff99;
    }
    QPushButton:disabled {
        background-color: #0a0a14;
        color: #1a3a4a;
        border: 1px solid #0f2030;
    }
"""


# ---------------------------------------------------------------------------
# CommandBar
# ---------------------------------------------------------------------------

class CommandBar(QWidget):
    """
    [ 🎙 ] [ Input Field ....................... ] [ SEND ]
    """

    message_sent = pyqtSignal(str)
    mic_started  = pyqtSignal()
    mic_finished = pyqtSignal(str)

    _PLACEHOLDER_IDLE      = "Enter command or ask A.T.L.A.S anything…"
    _PLACEHOLDER_LISTENING = "🎤  Listening…  speak now"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CommandBar")
        self.setStyleSheet(_PANEL_STYLE)
        self.setFixedHeight(48)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # STT engine
        try:
            self._stt = SpeechToText()
            self._stt_available = True
        except Exception as exc:
            logger.warning("SpeechToText init failed: %s — mic disabled.", exc)
            self._stt = None
            self._stt_available = False

        # Worker handles
        self._mic_thread: QThread | None   = None
        self._mic_worker: MicWorker | None = None

        # Pulse timer for mic button animation
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(500)           # toggle every 500 ms
        self._pulse_state = False
        self._pulse_timer.timeout.connect(self._pulse_tick)

        self._build_ui()
        self._connect_signals()
        logger.debug("CommandBar initialised.")

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(8)

        # Mic button
        self._mic_btn = QPushButton("🎙")
        self._mic_btn.setToolTip("Click to record voice input  (5 s)")
        self._mic_btn.setFixedSize(40, 40)
        self._mic_btn.setStyleSheet(_MIC_IDLE)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setEnabled(self._stt_available)
        layout.addWidget(self._mic_btn)

        # Text input
        self._input = QLineEdit()
        self._input.setPlaceholderText(self._PLACEHOLDER_IDLE)
        self._input.setFont(QFont("Consolas", 12))
        self._input.setFixedHeight(40)
        self._input.setStyleSheet(_INPUT_IDLE)
        self._input.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._input.setMaxLength(2048)
        layout.addWidget(self._input, 1)

        # Send button
        self._send_btn = QPushButton("SEND")
        self._send_btn.setToolTip("Send command  [Enter]")
        self._send_btn.setFixedSize(80, 40)
        self._send_btn.setStyleSheet(_SEND_STYLE)
        self._send_btn.setEnabled(False)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self._send_btn)

    def _connect_signals(self) -> None:
        self._send_btn.clicked.connect(self._on_send)
        self._input.returnPressed.connect(self._on_send)
        self._input.textChanged.connect(
            lambda t: self._send_btn.setEnabled(bool(t.strip()))
        )
        self._mic_btn.clicked.connect(self._on_mic_clicked)

    # ------------------------------------------------------------------
    # Send
    # ------------------------------------------------------------------

    def _on_send(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        logger.debug("message_sent: %.80s", text)
        self.message_sent.emit(text)
        self._input.clear()

    # ------------------------------------------------------------------
    # Mic — non-blocking via MicWorker + QThread
    # ------------------------------------------------------------------

    def _on_mic_clicked(self) -> None:
        if not self._stt_available:
            return
        if self._mic_thread and self._mic_thread.isRunning():
            return                          # already recording — ignore

        # 1. Update visuals FIRST so feedback is instant
        self._set_listening_state(True)

        # 2. Notify dashboard (AI Core → LISTENING)
        self.mic_started.emit()

        # 3. Start worker thread
        self._launch_mic_worker()

    def _launch_mic_worker(self) -> None:
        self._mic_thread = QThread(self)
        self._mic_worker = MicWorker(self._stt, duration=5)
        self._mic_worker.moveToThread(self._mic_thread)

        self._mic_thread.started.connect(self._mic_worker.run)
        self._mic_worker.text_ready.connect(self._on_mic_text)
        self._mic_worker.error_occurred.connect(self._on_mic_error)
        self._mic_worker.finished.connect(self._on_mic_done)

        self._mic_thread.start()
        logger.debug("MicWorker thread started.")

    def _on_mic_text(self, text: str) -> None:
        if text:
            self._input.setText(text)
            self._on_send()                 # auto-send recognised speech
        self.mic_finished.emit(text)

    def _on_mic_error(self, error: str) -> None:
        logger.warning("MicWorker error: %s", error)
        self.mic_finished.emit("")

    def _on_mic_done(self) -> None:
        self._set_listening_state(False)

        if self._mic_thread:
            self._mic_thread.quit()
            self._mic_thread.wait()
            self._mic_thread.deleteLater()
            self._mic_thread = None
        if self._mic_worker:
            self._mic_worker.deleteLater()
            self._mic_worker = None

        logger.debug("MicWorker cleaned up.")

    # ------------------------------------------------------------------
    # Pulse animation
    # ------------------------------------------------------------------

    def _pulse_tick(self) -> None:
        """Alternate between two red styles to create a heartbeat effect."""
        self._pulse_state = not self._pulse_state
        self._mic_btn.setStyleSheet(
            _MIC_LISTENING_A if self._pulse_state else _MIC_LISTENING_B
        )

    # ------------------------------------------------------------------
    # Visual state
    # ------------------------------------------------------------------

    def _set_listening_state(self, listening: bool) -> None:
        if listening:
            # Start pulse animation
            self._pulse_state = True
            self._mic_btn.setText("⏺")
            self._mic_btn.setStyleSheet(_MIC_LISTENING_A)
            self._mic_btn.setEnabled(False)
            self._pulse_timer.start()

            self._input.setPlaceholderText(self._PLACEHOLDER_LISTENING)
            self._input.setStyleSheet(_INPUT_LISTENING)
            self._input.setReadOnly(True)
            self._input.setText("")
            self._send_btn.setEnabled(False)
        else:
            # Stop pulse animation
            self._pulse_timer.stop()
            self._mic_btn.setText("🎙")
            self._mic_btn.setStyleSheet(_MIC_IDLE)
            self._mic_btn.setEnabled(self._stt_available)

            self._input.setPlaceholderText(self._PLACEHOLDER_IDLE)
            self._input.setStyleSheet(_INPUT_IDLE)
            self._input.setReadOnly(False)
            self._send_btn.setEnabled(bool(self._input.text().strip()))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_command(self) -> str:
        return self._input.text().strip()

    def clear_input(self) -> None:
        self._input.clear()

    def set_send_enabled(self, enabled: bool) -> None:
        """Dashboard calls this to lock Send while Gemini is thinking."""
        self._send_btn.setEnabled(enabled)

    def set_input_enabled(self, enabled: bool) -> None:
        self._input.setEnabled(enabled)
        if enabled:
            self._send_btn.setEnabled(bool(self._input.text().strip()))
        else:
            self._send_btn.setEnabled(False)