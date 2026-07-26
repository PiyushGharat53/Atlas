"""
ui/border_animator.py
---------------------
Slow neon border pulse on any QFrame — no subclassing required.

Usage
-----
    from ui.border_animator import BorderPulse
    pulse = BorderPulse(my_frame,
                        color_a="#0d1f2f",
                        color_b="#003060",
                        period_ms=3000)
    pulse.start()
    pulse.stop()    # call on shutdown if needed
"""

import logging
import math
from PyQt6.QtCore    import QTimer, QObject
from PyQt6.QtWidgets import QFrame
from PyQt6.QtGui     import QColor

logger = logging.getLogger(__name__)


class BorderPulse(QObject):
    """
    Drives a slow sinusoidal border-colour oscillation on a QFrame.
    Runs at ~20 fps — imperceptible CPU cost.
    """

    _FPS = 20

    def __init__(
        self,
        frame:      QFrame,
        color_a:    str = "#0d1f2f",   # dim colour
        color_b:    str = "#003868",   # bright colour
        period_ms:  int = 3000,        # one full cycle
        parent:     QObject | None = None,
    ) -> None:
        super().__init__(parent or frame)
        self._frame    = frame
        self._ca       = QColor(color_a)
        self._cb       = QColor(color_b)
        self._period   = period_ms / 1000.0   # seconds
        self._phase    = 0.0                  # seconds elapsed

        self._timer = QTimer(self)
        self._timer.setInterval(1000 // self._FPS)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------

    def start(self) -> None:
        self._timer.start()
        logger.debug("BorderPulse started on %s.", self._frame.objectName())

    def stop(self) -> None:
        self._timer.stop()

    # ------------------------------------------------------------------

    def _tick(self) -> None:
        self._phase += 1.0 / self._FPS
        raw = (math.sin(2 * math.pi * self._phase / self._period) + 1) / 2
        t = raw ** 1.8   # sharpen: lingers low, snaps bright at the peak
        border = self._lerp(self._ca, self._cb, t)
        # Only update the border — don't clobber hover-glow background
        current = self._frame.styleSheet()
        # If hover glow is active (t>0), let it own the style
        if hasattr(self._frame, "_glow_animator"):
            if self._frame._glow_animator._t > 0.05:
                return    # defer to hover glow
        self._frame.setStyleSheet(f"""
            QFrame#PanelFrame {{
                background-color: #05050e;
                border: 1px solid {border};
                border-radius: 6px;
            }}
        """)

    @staticmethod
    def _lerp(a: QColor, b: QColor, t: float) -> str:
        r  = int(a.red()   + (b.red()   - a.red())   * t)
        g  = int(a.green() + (b.green() - a.green()) * t)
        bl = int(a.blue()  + (b.blue()  - a.blue())  * t)
        return f"#{r:02x}{g:02x}{bl:02x}"