"""
ui/voice_settings_panel.py
---------------------------
A.T.L.A.S  Voice Settings panel — Phase 3.1 Final Polish

A compact, HUD-styled QWidget containing:
  • Voice dropdown  (Male / Female)
  • Speech rate slider (100 – 250 WPM)
  • Volume slider (0 – 100 %)
  • Stop Speaking button

Emits settings_changed(dict) whenever any control is adjusted.
Loads initial state from SettingsManager on construction.
Persists immediately on every change.
"""
from __future__ import annotations

import logging

from PyQt6.QtCore    import Qt, pyqtSignal
from PyQt6.QtGui     import QFont
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QSlider, QComboBox, QPushButton, QFrame,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shared style tokens (match dashboard palette)
# ---------------------------------------------------------------------------

_FG       = "#00b4ff"
_FG_DIM   = "#1a4a60"
_BG       = "transparent"
_ACCENT   = "#00ff88"
_STOP_FG  = "#ff4444"
_FONT     = "Consolas"


def _label(text: str, color: str = _FG_DIM, size: int = 8) -> QLabel:
    lbl = QLabel(text)
    lbl.setFont(QFont(_FONT, size))
    lbl.setStyleSheet(f"color: {color}; background: transparent; letter-spacing: 1px;")
    return lbl


def _hsep() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setFixedHeight(1)
    f.setStyleSheet("background-color: #001828; border: none;")
    return f


# ---------------------------------------------------------------------------
# VoiceSettingsPanel
# ---------------------------------------------------------------------------

class VoiceSettingsPanel(QWidget):
    """
    Compact voice-control panel.

    Signals
    -------
    settings_changed(dict)  — emitted with full settings dict on any change
    stop_requested()        — emitted when the Stop button is pressed
    """

    settings_changed = pyqtSignal(dict)
    stop_requested   = pyqtSignal()

    # Voice display names → pyttsx3 voice index
    _VOICE_OPTIONS = [
        ("Male",   0),
        ("Female", 1),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("VoiceSettingsPanel")

        # Load persisted settings
        try:
            from voice.settings_manager import SettingsManager
            self._sm = SettingsManager()
        except Exception:
            self._sm = None

        s = self._current_settings()

        # ── Layout ──────────────────────────────────────────────────────
        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(12, 10, 12, 10)
        vbox.setSpacing(8)

        # ── Voice selector ──────────────────────────────────────────────
        vbox.addWidget(_label("VOICE"))
        self._voice_combo = QComboBox()
        self._voice_combo.setFont(QFont(_FONT, 9))
        self._voice_combo.setStyleSheet(self._combo_style())
        for name, _ in self._VOICE_OPTIONS:
            self._voice_combo.addItem(name)

        # Set initial selection to match saved voice_index
        saved_idx = s.get("voice_index", 1)
        combo_pos  = next(
            (i for i, (_, vi) in enumerate(self._VOICE_OPTIONS) if vi == saved_idx),
            1
        )
        self._voice_combo.setCurrentIndex(combo_pos)
        vbox.addWidget(self._voice_combo)

        vbox.addWidget(_hsep())

        # ── Rate slider ─────────────────────────────────────────────────
        rate_row = QHBoxLayout()
        rate_row.setContentsMargins(0, 0, 0, 0)
        rate_row.addWidget(_label("RATE"))
        rate_row.addStretch(1)
        self._rate_val_lbl = _label(f"{s.get('rate', 175)} WPM", _FG, 8)
        rate_row.addWidget(self._rate_val_lbl)
        vbox.addLayout(rate_row)

        self._rate_slider = self._make_slider(100, 250, s.get("rate", 175))
        vbox.addWidget(self._rate_slider)

        vbox.addWidget(_hsep())

        # ── Volume slider ───────────────────────────────────────────────
        vol_row = QHBoxLayout()
        vol_row.setContentsMargins(0, 0, 0, 0)
        vol_row.addWidget(_label("VOLUME"))
        vol_row.addStretch(1)
        self._vol_val_lbl = _label(f"{int(s.get('volume', 1.0) * 100)} %", _FG, 8)
        vol_row.addWidget(self._vol_val_lbl)
        vbox.addLayout(vol_row)

        self._vol_slider = self._make_slider(0, 100, int(s.get("volume", 1.0) * 100))
        vbox.addWidget(self._vol_slider)

        vbox.addWidget(_hsep())

        # ── Stop Speaking button ────────────────────────────────────────
        self._stop_btn = QPushButton("◼  STOP SPEAKING")
        self._stop_btn.setFont(QFont(_FONT, 8, QFont.Weight.Bold))
        self._stop_btn.setFixedHeight(30)
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.setStyleSheet(self._stop_style(active=False))
        vbox.addWidget(self._stop_btn)

        vbox.addStretch(1)

        # ── Connect signals ─────────────────────────────────────────────
        self._voice_combo.currentIndexChanged.connect(self._on_changed)
        # valueChanged updates the label live; sliderReleased saves+applies only on release
        self._rate_slider.valueChanged.connect(self._on_rate_label_update)
        self._rate_slider.sliderReleased.connect(self._on_changed)
        self._vol_slider.valueChanged.connect(self._on_vol_label_update)
        self._vol_slider.sliderReleased.connect(self._on_changed)
        self._stop_btn.clicked.connect(self._on_stop)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _on_rate_label_update(self, value: int) -> None:
        """Update the WPM label live as the slider moves — does NOT save yet."""
        self._rate_val_lbl.setText(f"{value} WPM")

    def _on_vol_label_update(self, value: int) -> None:
        """Update the % label live as the slider moves — does NOT save yet."""
        self._vol_val_lbl.setText(f"{value} %")

    def _on_changed(self) -> None:
        settings = self._read_controls()
        self._persist(settings)
        print("VOICE SETTINGS:", settings)
        self.settings_changed.emit(settings)

    def _on_stop(self) -> None:
        self._stop_btn.setStyleSheet(self._stop_style(active=True))
        # Brief visual flash, then restore
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(300, lambda: self._stop_btn.setStyleSheet(
            self._stop_style(active=False)
        ))
        self.stop_requested.emit()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def current_settings(self) -> dict:
        """Return current control values — always live, no disk read."""
        return self._read_controls()

    def _read_controls(self) -> dict:
        combo_idx  = self._voice_combo.currentIndex()
        _, voice_i = self._VOICE_OPTIONS[combo_idx]
        return {
            "voice_index": voice_i,
            "rate":        self._rate_slider.value(),
            "volume":      round(self._vol_slider.value() / 100.0, 2),
        }

    def _current_settings(self) -> dict:
        if self._sm:
            return self._sm.all()
        return {"voice_index": 1, "rate": 175, "volume": 1.0}

    def _persist(self, settings: dict) -> None:
        if self._sm:
            self._sm.update(settings)

    # ------------------------------------------------------------------
    # Widget factories
    # ------------------------------------------------------------------

    def _make_slider(self, lo: int, hi: int, val: int) -> QSlider:
        s = QSlider(Qt.Orientation.Horizontal)
        s.setMinimum(lo)
        s.setMaximum(hi)
        s.setValue(val)
        s.setFixedHeight(18)
        s.setStyleSheet(self._slider_style())
        return s

    # ------------------------------------------------------------------
    # Style helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _slider_style() -> str:
        return """
            QSlider::groove:horizontal {
                height: 3px;
                background: #001828;
                border-radius: 1px;
            }
            QSlider::handle:horizontal {
                background: #00b4ff;
                border: 1px solid #00dcff;
                width: 12px;
                height: 12px;
                margin: -5px 0;
                border-radius: 6px;
            }
            QSlider::sub-page:horizontal {
                background: #005080;
                border-radius: 1px;
            }
        """

    @staticmethod
    def _combo_style() -> str:
        return """
            QComboBox {
                background-color: #060610;
                color: #00b4ff;
                border: 1px solid #001828;
                border-radius: 4px;
                padding: 3px 8px;
                letter-spacing: 1px;
            }
            QComboBox::drop-down {
                border: none;
                width: 20px;
            }
            QComboBox::down-arrow {
                width: 8px;
                height: 8px;
                image: none;
                border-left:  3px solid transparent;
                border-right: 3px solid transparent;
                border-top:   5px solid #00b4ff;
            }
            QComboBox QAbstractItemView {
                background-color: #060610;
                color: #00b4ff;
                selection-background-color: #001828;
                border: 1px solid #001828;
            }
        """

    @staticmethod
    def _stop_style(active: bool) -> str:
        if active:
            return """
                QPushButton {
                    color: #ff6666;
                    background-color: #2a0000;
                    border: 1px solid #ff4444;
                    border-radius: 4px;
                    letter-spacing: 2px;
                }
            """
        return """
            QPushButton {
                color: #ff4444;
                background-color: #100005;
                border: 1px solid #3a0010;
                border-radius: 4px;
                letter-spacing: 2px;
            }
            QPushButton:hover {
                background-color: #200008;
                border: 1px solid #ff2244;
            }
            QPushButton:pressed {
                background-color: #2a0000;
            }
        """