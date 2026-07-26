"""
ui/hover_glow.py
----------------
Installs an animated hover-glow effect on any QFrame without
modifying the frame's own class.

Uses a QObject event filter + QPropertyAnimation so the border
colour smoothly transitions on mouse enter / leave.

Usage
-----
    from ui.hover_glow import install_hover_glow
    install_hover_glow(my_frame,
                       base_border="#0d1f2f",
                       glow_border="#00b4ff",
                       glow_bg="#0a1020")
"""

import logging
from PyQt6.QtCore  import QObject, QEvent, QPropertyAnimation, QEasingCurve, pyqtProperty, QTimer
from PyQt6.QtWidgets import QFrame, QApplication
from PyQt6.QtGui   import QColor

logger = logging.getLogger(__name__)


class _GlowAnimator(QObject):
    """
    Attached to a QFrame as a child QObject.
    Interpolates a 0.0→1.0 float and rebuilds the stylesheet on each tick.
    """

    def __init__(
        self,
        frame:        QFrame,
        base_border:  str,
        glow_border:  str,
        base_bg:      str,
        glow_bg:      str,
        duration_ms:  int,
    ) -> None:
        super().__init__(frame)     # parent = frame → destroyed with it
        self._frame        = frame
        self._base_border  = QColor(base_border)
        self._glow_border  = QColor(glow_border)
        self._base_bg      = QColor(base_bg)
        self._glow_bg      = QColor(glow_bg)
        self._duration     = duration_ms
        self._t            = 0.0

        self._anim = QPropertyAnimation(self, b"glow_t", self)
        self._anim.setDuration(self._duration)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

    # Qt property that the animation drives
    def _get_t(self) -> float:
        return self._t

    def _set_t(self, value: float) -> None:
        self._t = value
        self._apply()

    glow_t = pyqtProperty(float, fget=_get_t, fset=_set_t)

    def _lerp_color(self, a: QColor, b: QColor, t: float) -> str:
        r = int(a.red()   + (b.red()   - a.red())   * t)
        g = int(a.green() + (b.green() - a.green()) * t)
        b_ = int(a.blue() + (b.blue()  - a.blue())  * t)
        return f"#{r:02x}{g:02x}{b_:02x}"

    def _apply(self) -> None:
        border = self._lerp_color(self._base_border, self._glow_border, self._t)
        bg     = self._lerp_color(self._base_bg,     self._glow_bg,     self._t)
        self._frame.setStyleSheet(f"""
            QFrame#PanelFrame {{
                background-color: {bg};
                border: 1px solid {border};
                border-radius: 6px;
            }}
        """)

    def glow_in(self) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def glow_out(self) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(0.0)
        self._anim.start()


class _HoverEventFilter(QObject):
    """
    Installed on the target QFrame.
    Forwards Enter / Leave events to the _GlowAnimator.
    """

    def __init__(self, animator: _GlowAnimator,
                 sound_manager=None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._animator = animator
        self._sfx      = sound_manager

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Enter:
            self._animator.glow_in()
            if self._sfx:
                self._sfx.play("hover")
        elif event.type() == QEvent.Type.Leave:
            self._animator.glow_out()
        return False   # never consume the event


def install_hover_glow(
    frame:        QFrame,
    base_border:  str  = "#0d1f2f",
    glow_border:  str  = "#00dcff",
    base_bg:      str  = "#05050e",
    glow_bg:      str  = "#081428",
    duration_ms:  int  = 250,
    sound_manager       = None,
) -> None:
    """
    Attach an animated hover-glow effect to *frame*.
    Call once per frame after the dashboard is built.

    Parameters
    ----------
    frame        : the QFrame to enhance
    base_border  : border colour when not hovered
    glow_border  : border colour at full hover glow
    base_bg      : background when not hovered
    glow_bg      : background tint at full hover glow
    duration_ms  : transition time in milliseconds
    sound_manager: optional SoundManager — plays "hover" sound on enter
    """
    animator = _GlowAnimator(
        frame, base_border, glow_border,
        base_bg, glow_bg, duration_ms
    )
    filt = _HoverEventFilter(animator, sound_manager, parent=frame)
    frame.installEventFilter(filt)
    # Keep references so GC doesn't collect them
    frame._glow_animator = animator
    frame._glow_filter   = filt
    logger.debug("Hover glow installed on %s.", frame.objectName())