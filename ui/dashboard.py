"""
ui/dashboard.py
---------------
A.T.L.A.S  —  fullscreen HUD dashboard  (Phase 4 polish)

New in this revision
--------------------
- Animated particle field drawn on a QTimer (canvas overlay)
- Scan-line + holographic grid overlay (lightweight, transparent)
- Startup boot sequence with per-line fade-in
- Status-bar pill animates colour for every AI state
- Panel borders pulse when state changes
- Typing / Speaking indicators wired to ChatPanel
- Full AI-state machine:
    mic_started       → LISTENING
    mic_finished(txt) → THINKING (if text) else ONLINE
    user message sent → THINKING
    AI reply          → SPEAKING → ONLINE
    error             → ERROR    → ONLINE (after 2 s)
- Phase 3.2: Typing animation — character-by-character typewriter effect
"""
from __future__ import annotations

import logging
import math
import os
import random
import re

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QLabel, QFrame, QSizePolicy, QGraphicsOpacityEffect, QPushButton,
)
from PyQt6.QtCore import (
    Qt, QDateTime, QThread, QTimer, QPointF, QRectF, QEvent,
    QPropertyAnimation, QEasingCurve, pyqtSignal,
)
from PyQt6.QtGui import (
    QPainter, QPen, QColor, QFont,
    QRadialGradient, QBrush, QLinearGradient,
)
from ui.chat_panel      import ChatPanel
from ui.ai_core_widget  import AICoreWidget
from ui.system_panel    import SystemPanel
from ui.command_bar     import CommandBar
from ai.ai_manager import AIManager  # Phase 8.3 — was OpenRouterClient / GeminiClient
from workers.gemini_worker import GeminiWorker
from workers.tts_worker import TTSWorker
from ui.typing_animator import TypingAnimator
from ui.sound_manager  import SoundManager
from ui.hover_glow     import install_hover_glow
from ui.border_animator import BorderPulse          # Phase 3.2
from ui.voice_settings_panel import VoiceSettingsPanel
from ui.history_panel import HistoryDialog          # Phase 4.1C
from ui.memory_center import MemoryCenterDialog     # Phase 4.3A
from memory.personal_memory import PersonalMemory   # Phase 4.2A
from memory.memory_extractor import MemoryExtractor # Phase 4.2B
from memory.memory_recall import MemoryRecall        # Phase 4.2C
from memory.memory_context import MemoryContextInjector  # Phase 4.4 (now actually wired in — Phase 8)
from memory.active_context import ActiveContext           # Phase 8.1
from commands.command_router import CommandRouter    # Phase 5.1
from commands import vision_commands                  # Phase 6.3

logger = logging.getLogger(__name__)

try:
    from voice.text_to_speech import TextToSpeech
    _TTS_AVAILABLE = True
except Exception:
    _TTS_AVAILABLE = False

# ---------------------------------------------------------------------------
# State → pill appearance
# ---------------------------------------------------------------------------

_PILL = {
    "ONLINE":    ("● ONLINE",    "#00ff99", "#00100a", "#00cc66"),
    "OFFLINE":   ("● OFFLINE",   "#ff4444", "#100000", "#cc2222"),
    "LISTENING": ("◉ LISTENING", "#ff8800", "#0f0600", "#cc6600"),
    "THINKING":  ("◎ THINKING",  "#bb66ff", "#0a0418", "#8833cc"),
    "SPEAKING":  ("◈ SPEAKING",  "#00ff88", "#001a0e", "#00cc66"),
    "ERROR":     ("✕ ERROR",     "#ff2244", "#100008", "#cc1133"),
}

# ---------------------------------------------------------------------------
# Particle system
# ---------------------------------------------------------------------------

class _Particle:
    __slots__ = ("x", "y", "vx", "vy", "alpha", "radius", "color",
                 "ox", "oy", "push_x", "push_y")

    def __init__(self, w: int, h: int):
        self.reset(w, h, initial=True)

    def reset(self, w: int, h: int, initial: bool = False):
        self.x      = random.uniform(0, w)
        self.y      = random.uniform(0, h) if initial else random.uniform(-10, 0)
        self.vx     = random.uniform(-0.15, 0.15)
        self.vy     = random.uniform(0.2, 0.6)
        self.alpha  = random.randint(30, 110)
        self.radius = random.uniform(1.0, 2.5)
        # ox/oy = "true" position before cursor displacement is applied
        self.ox     = self.x
        self.oy     = self.y
        self.push_x = 0.0
        self.push_y = 0.0
        # Tint: mostly cyan, occasional purple/green
        pick = random.random()
        if pick < 0.70:
            self.color = QColor(0, 180, 255, self.alpha)
        elif pick < 0.85:
            self.color = QColor(0, 255, 140, self.alpha)
        else:
            self.color = QColor(160, 80, 255, self.alpha)

    def step(self, w: int, h: int, cursor_x: float = -9999, cursor_y: float = -9999,
              repel_radius: float = 90.0, repel_strength: float = 26.0):
        # Advance the "true" drift position
        self.ox += self.vx
        self.oy += self.vy
        if self.oy > h + 4:
            self.reset(w, h)
            return

        # Compute repulsion push from cursor proximity (inverse-square falloff)
        dx = self.ox - cursor_x
        dy = self.oy - cursor_y
        dist_sq = dx * dx + dy * dy
        if dist_sq < repel_radius * repel_radius and dist_sq > 1.0:
            dist = math.sqrt(dist_sq)
            falloff = 1.0 - (dist / repel_radius)         # 1 at center, 0 at edge
            push_mag = falloff * falloff * repel_strength  # quadratic falloff = snappier near cursor
            target_push_x = (dx / dist) * push_mag
            target_push_y = (dy / dist) * push_mag
        else:
            target_push_x = 0.0
            target_push_y = 0.0

        # Ease toward target push (snap away fast, drift back slow = organic "parting" feel)
        ease = 0.35 if (target_push_x or target_push_y) else 0.08
        self.push_x += (target_push_x - self.push_x) * ease
        self.push_y += (target_push_y - self.push_y) * ease

        self.x = self.ox + self.push_x
        self.y = self.oy + self.push_y


_PARTICLE_COUNT = 55


class _ParticleCanvas(QWidget):
    """
    Transparent overlay — draws drifting particles + holographic grid lines.
    Receives no mouse events directly, but reads cursor position from the
    parent window for a parallax effect (the whole layer drifts slightly
    opposite to where the cursor is, like a depth-of-field starfield).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAutoFillBackground(False)

        self._particles: list[_Particle] = []
        self._frame     = 0

        # Parallax offset — smoothed toward cursor-derived target each tick
        self._parallax_x  = 0.0
        self._parallax_y  = 0.0
        self._target_px   = 0.0
        self._target_py   = 0.0
        self._max_shift   = 14.0   # px — how far the layer can drift

        # Local cursor position (in THIS widget's coordinate space) for
        # the particle repulsion field. Off-screen by default so nothing
        # repels until the cursor actually enters this canvas's bounds.
        self._cursor_local_x = -9999.0
        self._cursor_local_y = -9999.0

        # Deep starfield — fixed-position, depth-layered, twinkling stars.
        # Separate from the drifting _particles: these never move position,
        # only brightness, simulating a true deep-space backdrop.
        self._stars: list[tuple] = []   # (x, y, base_alpha, size, phase, speed, layer)

        self._timer = QTimer(self)
        self._timer.setInterval(40)          # 25 fps — cheap but smooth
        self._timer.timeout.connect(self._step)
        self._timer.start()

    def update_cursor(self, win_x: int, win_y: int, win_w: int, win_h: int) -> None:
        """
        Called by the host window on every mouseMoveEvent. win_x/win_y are
        in the MAIN WINDOW's coordinate space (not this widget's, since this
        widget is mouse-transparent and can't receive its own move events).

        Does two things:
          1. Normalizes to -1..1 for the slow full-layer parallax drift.
          2. Converts to THIS widget's local coordinate space (this canvas
             is positioned at the same geometry as centralWidget, so the
             mapping is a straight subtract of this widget's own offset)
             for the per-particle repulsion field.
        """
        if win_w <= 0 or win_h <= 0:
            return
        nx = (win_x / win_w) * 2.0 - 1.0     # -1 (left) .. +1 (right)
        ny = (win_y / win_h) * 2.0 - 1.0     # -1 (top)  .. +1 (bottom)
        self._target_px = -nx * self._max_shift
        self._target_py = -ny * self._max_shift

        # This canvas is geometry-matched to the central widget, so window
        # coordinates map 1:1 to this widget's local coordinates.
        self._cursor_local_x = float(win_x)
        self._cursor_local_y = float(win_y)

    def _ensure_particles(self):
        w, h = max(self.width(), 1), max(self.height(), 1)
        while len(self._particles) < _PARTICLE_COUNT:
            self._particles.append(_Particle(w, h))

    def _ensure_stars(self):
        """
        Seed a fixed deep-starfield once geometry is known. 3 depth layers:
        far (tiny, dim, slow twinkle), mid, near (slightly bigger, faster
        twinkle, more parallax). Position never changes — only brightness.
        """
        if self._stars:
            return
        w, h = max(self.width(), 1), max(self.height(), 1)
        layer_specs = [
            (90, 0.6, 1.0, 0.015, 0.25),   # far:  count, size, alpha_mul, speed, parallax_mul
            (50, 1.1, 1.0, 0.030, 0.55),   # mid
            (22, 1.7, 1.0, 0.050, 0.85),   # near
        ]
        for count, size, alpha_mul, speed, par_mul in layer_specs:
            for _ in range(count):
                x = random.uniform(0, w)
                y = random.uniform(0, h)
                base_alpha = random.uniform(40, 130) * alpha_mul
                phase = random.uniform(0, 2 * math.pi)
                self._stars.append((x, y, base_alpha, size, phase, speed, par_mul))

    def _step(self):
        self._ensure_particles()
        self._ensure_stars()
        w, h = self.width(), self.height()
        for p in self._particles:
            p.step(w, h, self._cursor_local_x, self._cursor_local_y)
        # Ease parallax position toward target — smooth, never snaps
        self._parallax_x += (self._target_px - self._parallax_x) * 0.06
        self._parallax_y += (self._target_py - self._parallax_y) * 0.06
        self._frame += 1
        self.update()

    # ------------------------------------------------------------------
    def paintEvent(self, _event):
        if self.width() < 2:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Stars: each layer gets its own parallax strength (depth illusion)
        self._draw_starfield(painter)

        # Grid + scanlines drift with full parallax (they read as "far")
        painter.save()
        painter.translate(self._parallax_x, self._parallax_y)
        self._draw_grid(painter)
        self._draw_scanlines(painter)
        painter.restore()

        # Particles drift at half parallax strength (read as "nearer")
        painter.save()
        painter.translate(self._parallax_x * 0.5, self._parallax_y * 0.5)
        self._draw_particles(painter)
        painter.restore()

        painter.end()

    def _draw_starfield(self, painter: QPainter):
        """
        Deep-space backdrop: 3 depth layers of fixed-position stars that
        twinkle (sine-modulated alpha) and drift with per-layer parallax
        strength — far stars barely move, near stars move more, giving a
        true sense of depth rather than a single flat particle field.
        """
        t = self._frame * 0.05
        painter.setPen(Qt.PenStyle.NoPen)
        for (x, y, base_alpha, size, phase, speed, par_mul) in self._stars:
            twinkle = (math.sin(t * speed * 20 + phase) + 1) / 2   # 0..1
            alpha = int(base_alpha * (0.35 + 0.65 * twinkle))
            if alpha < 3:
                continue
            px = x + self._parallax_x * par_mul
            py = y + self._parallax_y * par_mul
            c = QColor(210, 235, 255, alpha)
            painter.setBrush(QBrush(c))
            painter.drawEllipse(QPointF(px, py), size, size)
            # Faint cross-flare on the brightest near-layer stars only
            if size > 1.4 and twinkle > 0.75:
                flare_c = QColor(210, 235, 255, int(alpha * 0.4))
                painter.setPen(QPen(flare_c, 0.6))
                fl = size * 2.4
                painter.drawLine(QPointF(px - fl, py), QPointF(px + fl, py))
                painter.drawLine(QPointF(px, py - fl), QPointF(px, py + fl))
                painter.setPen(Qt.PenStyle.NoPen)

    def _draw_grid(self, painter: QPainter):
        """
        Holographic perspective grid — faint lines with brighter glowing
        nodes at every intersection, like a deep-space tactical overlay
        rather than plain crosshatching.
        """
        w, h    = self.width(), self.height()
        spacing = 80
        line_pen = QPen(QColor(0, 180, 255, 10))
        line_pen.setWidth(1)
        painter.setPen(line_pen)
        x = 0
        while x < w:
            painter.drawLine(x, 0, x, h)
            x += spacing
        y = 0
        while y < h:
            painter.drawLine(0, y, w, y)
            y += spacing

        # Glowing intersection nodes — sparse, only a fraction lit at once,
        # cycling slowly so the grid feels like it's "scanning" itself.
        painter.setPen(Qt.PenStyle.NoPen)
        gx = 0
        col = 0
        while gx < w:
            gy = 0
            row = 0
            while gy < h:
                seed = (col * 7919 + row * 104729) % 97
                pulse = (math.sin(self._frame * 0.02 + seed) + 1) / 2
                if pulse > 0.82:
                    a = int(60 * (pulse - 0.82) / 0.18)
                    c = QColor(0, 200, 255, a)
                    painter.setBrush(QBrush(c))
                    painter.drawEllipse(QPointF(gx, gy), 1.6, 1.6)
                gy += spacing
                row += 1
            gx += spacing
            col += 1


    def _draw_scanlines(self, painter: QPainter):
        """Subtle horizontal scan lines scrolling downward."""
        w, h   = self.width(), self.height()
        offset = (self._frame * 2) % 8
        pen    = QPen(QColor(0, 140, 255, 5))
        pen.setWidth(1)
        painter.setPen(pen)
        y = offset
        while y < h:
            painter.drawLine(0, y, w, y)
            y += 8

    def _draw_particles(self, painter: QPainter):
        painter.setPen(Qt.PenStyle.NoPen)
        for p in self._particles:
            c = QColor(p.color)
            painter.setBrush(QBrush(c))
            painter.drawEllipse(
                QPointF(p.x, p.y), p.radius, p.radius
            )


# ---------------------------------------------------------------------------
# Ambient corner glow
# ---------------------------------------------------------------------------

class _AmbientGlow(QWidget):
    """
    Four radial corner glows that shift colour with AI state.
    Sits behind everything else.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAutoFillBackground(False)
        self._color = QColor(0, 80, 180, 18)

    def set_state_color(self, state: str):
        mapping = {
            "ONLINE":    QColor(0,  100, 200,  18),
            "LISTENING": QColor(180, 80,   0,  18),
            "THINKING":  QColor(120, 30, 220,  18),
            "SPEAKING":  QColor(0,  200, 100,  18),
            "ERROR":     QColor(200,  0,  40,  22),
        }
        self._color = mapping.get(state, QColor(0, 80, 180, 18))
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        w, h    = self.width(), self.height()
        r       = min(w, h) * 0.55
        corners = [
            QPointF(0, 0), QPointF(w, 0),
            QPointF(0, h), QPointF(w, h),
        ]
        for cx in corners:
            grad = QRadialGradient(cx, r * 0.9)
            inner = QColor(self._color)
            inner.setAlpha(self._color.alpha())
            outer = QColor(self._color)
            outer.setAlpha(0)
            grad.setColorAt(0.0, inner)
            grad.setColorAt(1.0, outer)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(grad))
            painter.drawEllipse(cx, int(r * 0.9), int(r * 0.9))
        painter.end()


# ---------------------------------------------------------------------------
# Status bar
# ---------------------------------------------------------------------------

class _StatusBar(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AtlasStatusBar")
        self.setFixedHeight(46)
        self._state = "ONLINE"
        self._apply_bar_style("#00cc66")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 20, 0)
        layout.setSpacing(0)

        # Brand
        brand = QLabel("⬡  A . T . L . A . S")
        brand.setFont(QFont("Consolas", 12, QFont.Weight.Bold))
        brand.setStyleSheet("color: #00dcff; letter-spacing: 5px;"
                            " background: transparent;")

        # Pill
        self._pill = QLabel()
        self._pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pill.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        self._pill.setMinimumWidth(160)
        self._pill.setFixedHeight(28)

        # Clock
        self._clock = QLabel()
        self._clock.setFont(QFont("Consolas", 10))
        self._clock.setStyleSheet("color: #2a5a70; background: transparent;")
        self._clock.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        layout.addWidget(brand)
        layout.addStretch(1)
        layout.addWidget(self._pill)
        layout.addStretch(1)
        layout.addWidget(self._clock)

        # Clock timer
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._tick_clock)
        self._clock_timer.start()

        # Pill pulse timer
        self._pulse_on   = True
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(900)
        self._pulse_timer.timeout.connect(self._pulse_pill)

        self.set_state("ONLINE")

    # ------------------------------------------------------------------

    def set_state(self, state: str):
        self._state = state
        text, fg, bg, border = _PILL.get(state, _PILL["ONLINE"])
        self._pill.setText(text)
        self._pill.setStyleSheet(
            f"color: {fg}; background-color: {bg};"
            f" border: 1px solid {border}; border-radius: 10px;"
            f" padding: 2px 18px; letter-spacing: 1px;"
        )
        self._apply_bar_style(border)

        # Pulse pill while in active states
        if state in ("LISTENING", "THINKING", "SPEAKING", "ERROR"):
            if not self._pulse_timer.isActive():
                self._pulse_timer.start()
        else:
            self._pulse_timer.stop()
            self._pill.setVisible(True)

    def _pulse_pill(self):
        self._pulse_on = not self._pulse_on
        self._pill.setVisible(self._pulse_on)

    def _tick_clock(self):
        self._clock.setText(
            QDateTime.currentDateTime().toString("ddd  dd MMM yyyy    hh:mm:ss")
        )

    def _apply_bar_style(self, border: str):
        self.setStyleSheet(f"""
            QWidget#AtlasStatusBar {{
                background-color: #04040c;
                border-bottom: 1px solid {border};
            }}
        """)


# ---------------------------------------------------------------------------
# Panel frame with hover glow
# ---------------------------------------------------------------------------

class _PanelFrame(QFrame):

    _BASE = """
        QFrame#PanelFrame {{
            background-color: #05050e;
            border: 1px solid {border};
            border-radius: 6px;
        }}
    """

    def __init__(self, title: str, inner: QWidget,
                 border: str = "#0d1f2f", parent=None,
                 header_widget: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("PanelFrame")
        self._base_border   = border
        self._current_border = border
        self._apply_border(border)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # Header
        hdr = QLabel(f"  {title.upper()}")
        hdr.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        hdr.setFixedHeight(26)
        hdr.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setStyleSheet(
            "color: #00b4ff; letter-spacing: 3px;"
            " background-color: #06060e; padding-left: 8px;"
        )
        hdr.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background-color: #001828; border: none;")

        # Phase 4.1C — optional small action widget (e.g. a History
        # button) docked into the header row. None for every existing
        # panel, so behaviour is unchanged unless explicitly supplied.
        if header_widget is not None:
            hdr_row = QWidget()
            hdr_row.setFixedHeight(26)
            hdr_row.setStyleSheet("background-color: #06060e;")
            hdr_l = QHBoxLayout(hdr_row)
            hdr_l.setContentsMargins(0, 0, 6, 0)
            hdr_l.setSpacing(4)
            hdr_l.addWidget(hdr, 1)
            hdr_l.addWidget(header_widget, 0)
            vbox.addWidget(hdr_row)
        else:
            vbox.addWidget(hdr)
        vbox.addWidget(sep)
        vbox.addWidget(inner, 1)

    def _apply_border(self, color: str):
        self._current_border = color
        self.setStyleSheet(self._BASE.format(border=color))

    def pulse_border(self, color: str, duration_ms: int = 800):
        """Flash to accent colour then fade back to base."""
        self._apply_border(color)
        QTimer.singleShot(duration_ms,
                          lambda: self._apply_border(self._base_border))

    # Hover glow
    def enterEvent(self, event):
        self._apply_border("#003050")
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._apply_border(self._base_border)
        super().leaveEvent(event)


# ---------------------------------------------------------------------------
# Startup overlay
# ---------------------------------------------------------------------------

class _StartupOverlay(QWidget):

    finished = pyqtSignal()

    _SEQUENCE = [
        ("A . T . L . A . S",                      "#00dcff", 15, True),
        ("ADAPTIVE TACTICAL LINGUISTIC AI SYSTEM",  "#1a4a5a",  9, False),
        ("",                                        "#000000",  9, False),
        ("▸  NEURAL CORE           ONLINE",         "#00ff88", 10, False),
        ("▸  VOICE RECOGNITION     ONLINE",         "#00ff88", 10, False),
        ("▸  GEMINI NEURAL LINK    ONLINE",         "#00ff88", 10, False),
        ("▸  MEMORY SUBSYSTEM      ONLINE",         "#00ff88", 10, False),
        ("▸  SPEECH SYNTHESIS      ONLINE",         "#00ff88", 10, False),
        ("▸  SYSTEM MONITOR        ONLINE",         "#00ff88", 10, False),
        ("",                                        "#000000", 10, False),
        ("ALL SYSTEMS NOMINAL",                     "#00dcff", 11, False),
        ("ENGAGING INTERFACE",                      "#ffffff", 11, True),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAutoFillBackground(True)
        self.setStyleSheet("background-color: #04040c;")

        vbox = QVBoxLayout(self)
        vbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vbox.setSpacing(8)

        self._labels: list[QLabel] = []
        for text, color, size, bold in self._SEQUENCE:
            lbl = QLabel(text)
            w   = QFont.Weight.Bold if bold else QFont.Weight.Normal
            lbl.setFont(QFont("Consolas", size, w))
            lbl.setStyleSheet(
                f"color: {color}; background: transparent;"
                " letter-spacing: 2px;"
            )
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            eff = QGraphicsOpacityEffect(lbl)
            eff.setOpacity(0.0)
            lbl.setGraphicsEffect(eff)
            vbox.addWidget(lbl)
            self._labels.append(lbl)

        self._idx   = 0
        self._timer = QTimer(self)
        self._timer.setInterval(130)
        self._timer.timeout.connect(self._reveal_next)
        self._timer.start()

    def _reveal_next(self):
        if self._idx < len(self._labels):
            lbl = self._labels[self._idx]
            eff = lbl.graphicsEffect()
            anim = QPropertyAnimation(eff, b"opacity", lbl)
            anim.setDuration(280)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.start()
            lbl._anim = anim          # prevent GC
            self._idx += 1
        else:
            self._timer.stop()
            QTimer.singleShot(800, self._fade_out)

    def _fade_out(self):
        eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", self)
        anim.setDuration(800)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.Type.InCubic)
        anim.finished.connect(self._on_done)
        anim.start()
        self._fade_anim = anim

    def _on_done(self):
        self.hide()
        self.finished.emit()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _hline(color: str = "#001828") -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setFixedHeight(1)
    f.setStyleSheet(f"background-color: {color}; border: none;")
    return f


def _vline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.VLine)
    f.setFixedWidth(1)
    f.setStyleSheet("background-color: #001020; border: none;")
    return f


# ---------------------------------------------------------------------------
# DashboardWindow
# ---------------------------------------------------------------------------

class DashboardWindow(QMainWindow):

    _ROOT_STYLE = """
        QMainWindow, QWidget#root_widget {
            background-color: #03030a;
        }
        QScrollBar:vertical {
            background: #06060e; width: 3px; border-radius: 1px;
        }
        QScrollBar::handle:vertical {
            background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
                stop:0 #00dcff, stop:1 #0066aa);
            border-radius: 1px; min-height: 24px;
        }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        QScrollBar:horizontal { height: 0px; }
        QToolTip {
            background-color: #060614;
            color: #00b4ff;
            border: 1px solid #001828;
            font-family: Consolas;
            font-size: 10px;
            padding: 4px 8px;
        }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("A.T.L.A.S")
        self.setStyleSheet(self._ROOT_STYLE)
        self.setMouseTracking(True)   # fire mouseMoveEvent without a button held
        self._sfx = SoundManager(enabled=True)

        self._busy             = False
        self._worker           = None
        self._worker_thread    = None
        self._tts_thread = None
        self._tts_worker = None
        self._tts              = None
        self._gemini           = None
        self._memory_context   = None   # Phase 4.4 / 8 — now actually used
        self._active_context   = None   # Phase 8.1
        self._last_saved_memories: list[dict] = []   # Phase 8.1
        self._typing_animator  = None   # Phase 3.2
        self._pending_tts_text = ""     # Phase 3.2
        self._history_dialog   = None   # Phase 4.1C
        self._memory_center_dialog = None   # Phase 4.3A
        from voice.settings_manager import SettingsManager
        self._settings = SettingsManager()

        self._init_services()
        self._init_widgets()
        self._build_ui()
        self._wire_signals()
        
        QTimer.singleShot(100, self._on_startup_done)

        logger.info("A.T.L.A.S dashboard ready.")

    # ------------------------------------------------------------------
    # Services
    # ------------------------------------------------------------------

    def _init_services(self):
        # Phase 4.2A/B/C + 4.4 + 8.1 — personal memory store, extractor,
        # recall, short-term active context, and the context injector
        # that feeds relevant memory to Gemini. Built *before*
        # GeminiClient (below) so GeminiClient can be constructed with
        # a working memory_context_provider from the very start. Prior
        # to this phase, MemoryContextInjector existed but was never
        # instantiated or passed to GeminiClient anywhere — every
        # message reached Gemini with zero memory context regardless
        # of what Atlas actually knew. All of this is stdlib-only and
        # independent of Gemini/TTS, so its failure must never block
        # the rest of service init.
        try:
            self._memory = PersonalMemory()
            self._memory_extractor = MemoryExtractor()
            self._memory_recall = MemoryRecall(self._memory)
            self._active_context = ActiveContext()
            self._memory_context = MemoryContextInjector(
                self._memory, active_context=self._active_context
            )
            logger.info(
                "PersonalMemory + MemoryExtractor + MemoryRecall + "
                "ActiveContext + MemoryContextInjector ready."
            )
        except Exception as exc:
            self._memory = None
            self._memory_extractor = None
            self._memory_recall = None
            self._active_context = None
            self._memory_context = None
            logger.warning("PersonalMemory init failed: %s", exc)

        # Phase 8.3 — provider-abstracted config. AI_PROVIDER /
        # AI_API_KEY / AI_MODEL select the active chat provider.
        # GEMINI_API_KEY is read separately (env var still honored)
        # so Gemini can keep serving as the automatic Vision fallback
        # even when a different provider is active for chat.
        ai_provider = os.environ.get("AI_PROVIDER", "").strip()
        api_key     = os.environ.get("AI_API_KEY", "").strip()
        ai_model    = os.environ.get("AI_MODEL", "").strip()
        gemini_key  = os.environ.get("GEMINI_API_KEY", "").strip()

        if not (ai_provider and api_key):
            try:
                from config import AI_PROVIDER, AI_API_KEY, AI_MODEL
                ai_provider = ai_provider or AI_PROVIDER
                api_key     = api_key or AI_API_KEY
                ai_model    = ai_model or AI_MODEL
            except ImportError:
                pass

        if not gemini_key:
            try:
                from config import GEMINI_API_KEY
                gemini_key = GEMINI_API_KEY
            except ImportError:
                pass

        if api_key:
            try:
                # Phase 8: memory_context_provider is passed in, so
                # every AI call gets relevant long-term + short-term
                # memory context automatically instead of going in raw.
                # Phase 8.3: Dashboard now builds a single AIManager
                # instead of a concrete provider client. The
                # self._gemini attribute name is kept as-is so
                # GeminiWorker, CommandRouter, and every other caller
                # below need no changes — they just talk to whatever
                # object is wired in here (same duck-typed interface
                # AIManager, every provider, and the original
                # GeminiClient have all shared since Phase 4.4).
                self._gemini = AIManager(
                    provider_name=ai_provider or "openrouter",
                    api_key=api_key,
                    model=ai_model or None,
                    memory_context_provider=self._memory_context,
                    vision_api_key=gemini_key or None,
                )
                logger.info(
                    "AIManager ready — provider=%s (memory context injection: %s).",
                    self._gemini.provider_name(),
                    "enabled" if self._memory_context is not None else "disabled",
                )
            except Exception as exc:
                logger.error("AIManager init failed: %s", exc)

        if _TTS_AVAILABLE:
            try:
                self._tts = TextToSpeech()
                logger.info("TTS ready.")
            except Exception as exc:
                logger.warning("TTS init failed: %s", exc)

        # Phase 5.1 — command detection/routing. stdlib-only and
        # fully independent of Gemini/TTS/memory, so its failure must
        # never block the rest of service init or the chat pipeline;
        # CommandRouter.route() degrades to None if unavailable.
        try:
            self._command_router = CommandRouter(self._gemini)
            logger.info("CommandRouter ready.")
        except Exception as exc:
            self._command_router = None
            logger.warning("CommandRouter init failed: %s", exc)

        # Phase 6.3 — give vision_commands a handle to this window so
        # it can hide Atlas out of the way before a screen capture
        # and restore it afterward. Independent of CommandRouter/
        # GeminiClient setup above; failure here must never block
        # dashboard startup — vision commands just fall back to
        # capturing whatever's on screen (Phase 6.2 behavior).
        try:
            vision_commands.set_dashboard_window(self)
        except Exception as exc:
            logger.warning("vision_commands: failed to register dashboard window: %s", exc)

    # ------------------------------------------------------------------
    # Widgets
    # ------------------------------------------------------------------

    def _init_widgets(self):
        self.chat_panel   = ChatPanel()
        self.ai_core      = AICoreWidget()
        self.system_panel = SystemPanel()
        self.command_bar  = CommandBar()
        self._voice_panel = VoiceSettingsPanel()
        self._voice_panel.settings_changed.connect(
            self._on_voice_settings_changed
        )
        self._voice_panel.stop_requested.connect(
            self._on_stop_speaking
        )

        # Phase 3.2 — wire typing animator
        self._typing_animator = TypingAnimator(self, interval_ms=28)
        self._typing_animator.character_typed.connect(self._on_char_typed)
        self._typing_animator.animation_finished.connect(self._on_typing_done)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root_widget")
        self.setCentralWidget(root)

        # ── Global mouse-move tracking for parallax ────────────────────
        # Per-widget setMouseTracking() is fragile across many nested
        # children; an application-wide event filter catches MouseMove
        # no matter which child widget the cursor is currently over.
        from PyQt6.QtWidgets import QApplication
        QApplication.instance().installEventFilter(self)

        root_vbox = QVBoxLayout(root)
        root_vbox.setContentsMargins(0, 0, 0, 0)
        root_vbox.setSpacing(0)

        # ── Ambient glow (lowest layer) ───────────────────────────────
        self._glow = _AmbientGlow(root)

        # ── Status bar ────────────────────────────────────────────────
        self._status_bar = _StatusBar()
        root_vbox.addWidget(self._status_bar)

        self._voice_frame = _PanelFrame(
            "Voice",
            self._voice_panel,
            border="#0d1f2f"
     )

        # ── Middle content row ────────────────────────────────────────
        content = QWidget()
        content.setObjectName("root_widget")
        hbox = QHBoxLayout(content)
        hbox.setContentsMargins(12, 10, 12, 6)
        hbox.setSpacing(10)

        self._chat_frame   = _PanelFrame(
            "Chat",    self.chat_panel,   border="#0d1f2f"
        )
        self._core_frame   = _PanelFrame(
            "AI Core", self.ai_core,      border="#0a1540"
        )
        self._history_btn = QPushButton("🕘 HISTORY")
        self._history_btn.setObjectName("HistoryBtn")
        self._history_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._history_btn.setFixedHeight(20)
        self._history_btn.setStyleSheet(
            "QPushButton#HistoryBtn {"
            "  background-color: #03030a; color: #00b4ff;"
            "  border: 1px solid #0d1f2f; border-radius: 3px;"
            "  font-family: Consolas; font-size: 9px; letter-spacing: 1px;"
            "  padding: 2px 8px; }"
            "QPushButton#HistoryBtn:hover {"
            "  border: 1px solid #00dcff; color: #00dcff; }"
        )
        self._history_btn.clicked.connect(self._open_history_panel)

        # Phase 4.3A — Memory Center button, styled identically to
        # HistoryBtn. Both buttons share _PanelFrame's single
        # header_widget slot via a small container below, so
        # _PanelFrame itself needs no changes.
        self._memory_btn = QPushButton("🧠 MEMORY")
        self._memory_btn.setObjectName("MemoryBtn")
        self._memory_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._memory_btn.setFixedHeight(20)
        self._memory_btn.setStyleSheet(
            "QPushButton#MemoryBtn {"
            "  background-color: #03030a; color: #00b4ff;"
            "  border: 1px solid #0d1f2f; border-radius: 3px;"
            "  font-family: Consolas; font-size: 9px; letter-spacing: 1px;"
            "  padding: 2px 8px; }"
            "QPushButton#MemoryBtn:hover {"
            "  border: 1px solid #00dcff; color: #00dcff; }"
        )
        self._memory_btn.clicked.connect(self._open_memory_center)

        _header_btn_row = QWidget()
        _header_btn_l = QHBoxLayout(_header_btn_row)
        _header_btn_l.setContentsMargins(0, 0, 0, 0)
        _header_btn_l.setSpacing(4)
        _header_btn_l.addWidget(self._history_btn)
        _header_btn_l.addWidget(self._memory_btn)

        self._system_frame = _PanelFrame(
            "System",  self.system_panel, border="#0d1f2f",
            header_widget=_header_btn_row,
        )

        right_col = QWidget()
        right_layout = QVBoxLayout(right_col)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        right_layout.addWidget(self._system_frame, 3)
        right_layout.addWidget(self._voice_frame, 1)

        hbox.addWidget(self._chat_frame,   3)
        hbox.addWidget(_vline(),           0)
        hbox.addWidget(self._core_frame,   4)
        hbox.addWidget(_vline(),           0)
        hbox.addWidget(right_col,          3)

        root_vbox.addWidget(content, 1)
        root_vbox.addWidget(_hline("#001428"))

        # ── Command bar wrapper ───────────────────────────────────────
        cmd_wrap = QWidget()
        cmd_wrap.setObjectName("root_widget")
        cmd_wrap.setFixedHeight(62)
        cmd_l = QVBoxLayout(cmd_wrap)
        cmd_l.setContentsMargins(12, 6, 12, 6)
        cmd_l.setSpacing(0)
        cmd_l.addWidget(self.command_bar)
        root_vbox.addWidget(cmd_wrap)

        # ── Particle canvas (top layer, no mouse capture) ─────────────
        self._particles = _ParticleCanvas(root)
        self._particles.raise_()

        # ── Hover glow on panels ──────────────────────────────────────
        install_hover_glow(self._chat_frame,
                           base_border="#0d1f2f", glow_border="#00dcff",
                           base_bg="#05050e",     glow_bg="#081522",
                           sound_manager=self._sfx)
        install_hover_glow(self._core_frame,
                           base_border="#0a1540", glow_border="#cc66ff",
                           base_bg="#05050e",     glow_bg="#0c0824",
                           sound_manager=None)    # no hover sound on core
        install_hover_glow(self._system_frame,
                           base_border="#0d1f2f", glow_border="#00ff88",
                           base_bg="#05050e",     glow_bg="#08160f",
                           sound_manager=None)
        install_hover_glow(self._voice_frame,
                           base_border="#0d1f2f", glow_border="#00dcff",
                           base_bg="#05050e",     glow_bg="#081522",
                           sound_manager=None)

        # ── Slow border pulse ─────────────────────────────────────────
        self._pulse_chat   = BorderPulse(self._chat_frame,
                                         "#0d1f2f", "#002848", 4000)
        self._pulse_core   = BorderPulse(self._core_frame,
                                         "#0a1540", "#1a1060", 3200)
        self._pulse_system = BorderPulse(self._system_frame,
                                         "#0d1f2f", "#002030", 3800)
        self._pulse_voice  = BorderPulse(self._voice_frame,
                                         "#0d1f2f", "#002848", 4400)
        self._pulse_chat.start()
        self._pulse_core.start()
        self._pulse_system.start()
        self._pulse_voice.start()

    # ------------------------------------------------------------------
    # Startup
    # ------------------------------------------------------------------

    def _on_startup_done(self):
        """Called when the visual boot overlay finishes fading out."""
        self._run_startup_chat_sequence()
        QTimer.singleShot(200, lambda: self._sfx.play("boot"))

    def _run_startup_chat_sequence(self):
        """
        Staggered cinematic startup messages injected into the chat panel,
        followed by a time-aware dynamic greeting spoken via TTS.

        Timeline (all via QTimer — non-blocking, main-thread safe):
          0.0 s  Neural Core
          0.6 s  Voice Systems
          1.2 s  Gemini / API-key status
          1.8 s  System Diagnostics
          2.5 s  A.T.L.A.S Operational
          3.4 s  Dynamic greeting bubble + TTS
        """
        from ui.greeting_engine import (
            get_startup_greeting, get_period_label,
            get_current_mood, get_mood_description, get_context_message,
        )

        gemini_msg = (
            "Neural link established."
            if self._gemini
            else "Neural link offline — set AI_API_KEY to enable AI responses."
        )

        # ── Staggered system pills ─────────────────────────────────────
        steps = [
            (0,    lambda: self.chat_panel.add_system_message(
                               "A.T.L.A.S System Initialised")),
            (600,  lambda: self.chat_panel.add_system_message(
                               "[✓]  Neural Core Online")),
            (1200, lambda: self.chat_panel.add_system_message(
                               "[✓]  Voice Systems Online")),
            (1800, lambda: self.chat_panel.add_system_message(
                               f"[✓]  {gemini_msg}")),
            (2400, lambda: self.chat_panel.add_system_message(
                               "[✓]  System Diagnostics Complete")),
            (3000, lambda: self.chat_panel.add_system_message(
                               "[✓]  A.T.L.A.S Operational")),
        ]

        for delay_ms, fn in steps:
            QTimer.singleShot(delay_ms, fn)

        # ── Dynamic greeting  (Phase 3.6 — personality system) ────────
        greeting = get_startup_greeting()           # non-repeating, time-aware
        period   = get_period_label()
        mood     = get_current_mood()               # calm / focused / excited / alert
        mood_desc    = get_mood_description()       # one-liner for the chat panel
        context_msg  = get_context_message()        # contextual observation

        logger.info("Startup greeting (%s | mood=%s): %s", period, mood, greeting)
        QTimer.singleShot(4000, lambda: self._sfx.play("notify"))

        def _deliver_greeting():
            # Mood + context system messages appear just before the greeting bubble
            self.chat_panel.add_system_message(mood_desc)
            self.chat_panel.add_system_message(context_msg)

            # Atlas greeting bubble — typewriter animated.
            # NOTE: TTS is intentionally NOT started here. _on_typing_done()
            # (fired by self._typing_animator.animation_finished once typing
            # completes) is the single place TTS gets triggered for any
            # message — greeting or normal reply. Starting TTS here too
            # caused the greeting to be spoken twice back-to-back.
            self.chat_panel.begin_typewriter(greeting)
            self._typing_animator.start(greeting)

        QTimer.singleShot(3900, _deliver_greeting)

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _wire_signals(self):
        self.command_bar.message_sent.connect(self._on_user_message)
        self.command_bar.mic_started.connect(self._on_mic_started)
        self.command_bar.mic_finished.connect(self._on_mic_finished)

    # ------------------------------------------------------------------
    # State machine
    # ------------------------------------------------------------------

    def _set_state(self, state: str):
        self._status_bar.set_state(state)
        self.ai_core.set_status(state)
        self._glow.set_state_color(state)
        # Panel pulse colours
        _border = {
            "LISTENING": "#ff8800",
            "THINKING":  "#aa44ff",
            "SPEAKING":  "#00ff88",
            "ERROR":     "#ff2244",
            "ONLINE":    "#00b4ff",
        }.get(state, "#00b4ff")
        self._core_frame.pulse_border(_border, duration_ms=700)

    # ------------------------------------------------------------------
    # Phase 4.1C — History panel
    # ------------------------------------------------------------------

    def _open_history_panel(self):
        """
        Lazily create (once) and show the History dialog. Reuses the
        ChatHistory instance already owned by ChatPanel (Phase 4.1A) so
        we never spin up a second session file just by opening this
        window. Never lets a missing/broken history backend crash the
        dashboard — HistoryPanel itself degrades gracefully if so.
        """
        try:
            history = getattr(self.chat_panel, "_history", None)
            if self._history_dialog is None:
                self._history_dialog = HistoryDialog(self, history=history)
            self._history_dialog.show()
            self._history_dialog.raise_()
            self._history_dialog.activateWindow()
        except Exception as exc:
            logger.warning("History panel failed to open: %s", exc)

    # ------------------------------------------------------------------
    # Phase 4.3A — Memory Center
    # ------------------------------------------------------------------

    def _open_memory_center(self):
        """
        Lazily create (once) and show the Memory Center dialog. Reuses
        the single PersonalMemory instance already owned by the
        dashboard (Phase 4.2A, self._memory) so we never construct a
        second store just by opening this window. Never lets a
        missing/broken memory backend crash the dashboard —
        MemoryCenter itself degrades gracefully if so.
        """
        try:
            if self._memory_center_dialog is None:
                self._memory_center_dialog = MemoryCenterDialog(
                    self, memory=self._memory
                )
            self._memory_center_dialog.show()
            self._memory_center_dialog.raise_()
            self._memory_center_dialog.activateWindow()
        except Exception as exc:
            logger.warning("Memory Center failed to open: %s", exc)

    # ------------------------------------------------------------------
    # Phase 4.2B — Automatic personal memory extraction
    # ------------------------------------------------------------------

    def _extract_and_save_memories(self, text: str) -> bool:
        """
        Best-effort step run on every user message: extract personal
        facts via MemoryExtractor and persist them with PersonalMemory.
        Returns True if at least one memory was successfully stored so
        the caller can decide to acknowledge it. Returns False on no
        match, unavailable services, or any error — in which case the
        normal Gemini pipeline continues untouched.

        Phase 8.1: also records exactly which memory dicts were saved
        this call on self._last_saved_memories (cleared to [] at the
        start of every call), so the caller can feed them to
        ActiveContext without re-running extraction. This is additive
        bookkeeping only — the bool return value and its meaning are
        unchanged from before Phase 8.
        """
        self._last_saved_memories: list[dict] = []
        if not self._memory_extractor or not self._memory:
            return False
        try:
            memories = self._memory_extractor.extract(text)
            for memory in memories:
                result = self._memory.add_memory(
                    memory.get("category"),
                    memory.get("key"),
                    memory.get("value"),
                    # Phase 7.4: pass through provenance if the
                    # extractor supplied it; add_memory() defaults to
                    # the exact same values (source="user_explicit",
                    # confidence=100) if it didn't, so this is a no-op
                    # for any caller/shape that predates Phase 7.4.
                    source=memory.get("source", "user_explicit"),
                    confidence=memory.get("confidence", 100),
                    evidence=memory.get("evidence"),
                )
                if result is not None:
                    self._last_saved_memories.append(result)
        except Exception as exc:
            logger.warning("Memory extraction/save failed: %s", exc)
        return bool(self._last_saved_memories)

    # ------------------------------------------------------------------
    # Phase 5.1 — Command detection and routing
    # ------------------------------------------------------------------

    def _handle_command(self, text: str) -> bool:
        """
        Check whether `text` matches a known command pattern via
        CommandRouter (e.g. "open chrome", "shutdown computer", "take
        screenshot"). If so, display + speak the canned response
        immediately and return True so the caller skips memory
        recall, memory extraction, and Gemini entirely. Phase 5.1 is
        detection + routing only — no OS action is taken here. Returns
        False if no command matched or the router is unavailable, in
        which case the normal pipeline proceeds untouched. Never
        raises.
        """
        if not self._command_router:
            return False
        try:
            command_response = self._command_router.route(text)
        except Exception as exc:
            logger.warning("CommandRouter failed: %s", exc)
            return False

        if not command_response:
            return False

        try:
            self.chat_panel.add_atlas_message(command_response)
            self._chat_frame.pulse_border("#00ff99", 600)

            if self._tts:
                self._set_state("SPEAKING")
                self.chat_panel.show_speaking_indicator()
                s = self._voice_panel.current_settings()
                self._tts_thread = QThread(self)
                self._tts_worker = TTSWorker(self._tts, command_response, s)
                self._tts_worker.moveToThread(self._tts_thread)
                self._tts_thread.started.connect(self._tts_worker.run)
                self._tts_worker.finished.connect(self._tts_thread.quit)
                self._tts_thread.finished.connect(self._on_speaking_done)
                self._tts_thread.start()
            else:
                self._set_state("ONLINE")
        except Exception as exc:
            logger.warning("CommandRouter: failed to display/speak response: %s", exc)
            self._set_state("ONLINE")

        return True

    # ------------------------------------------------------------------
    # Phase 4.2C — Memory recall (answer from PersonalMemory, skip Gemini)
    # ------------------------------------------------------------------

    def _handle_memory_recall(self, text: str) -> bool:
        """
        Check whether `text` is a question MemoryRecall can answer
        from PersonalMemory. If so, display + speak the answer
        immediately and return True so the caller skips Gemini
        entirely. Returns False if it's not a recall question, no
        matching memory exists, or MemoryRecall is unavailable —
        in every such case the normal pipeline proceeds untouched.
        Never raises.
        """
        if not self._memory_recall:
            return False
        try:
            memory_answer = self._memory_recall.answer(text)
        except Exception as exc:
            logger.warning("MemoryRecall failed: %s", exc)
            return False

        if not memory_answer:
            return False

        try:
            self.chat_panel.add_atlas_message(memory_answer)
            self._chat_frame.pulse_border("#00b4ff", 600)

            if self._tts:
                self._set_state("SPEAKING")
                self.chat_panel.show_speaking_indicator()
                s = self._voice_panel.current_settings()
                self._tts_thread = QThread(self)
                self._tts_worker = TTSWorker(self._tts, memory_answer, s)
                self._tts_worker.moveToThread(self._tts_thread)
                self._tts_thread.started.connect(self._tts_worker.run)
                self._tts_worker.finished.connect(self._tts_thread.quit)
                self._tts_thread.finished.connect(self._on_speaking_done)
                self._tts_thread.start()
            else:
                self._set_state("ONLINE")
        except Exception as exc:
            logger.warning("MemoryRecall: failed to display/speak answer: %s", exc)
            self._set_state("ONLINE")

        return True

    def _acknowledge_memory_saved(self) -> None:
        """
        Phase 4.2B improvement: respond to memory-statement messages
        (e.g. "My dog's name is Bunny") with a natural acknowledgement
        instead of forwarding them to Gemini. Uses the same
        display + TTS pattern as _handle_memory_recall. Never raises.
        """
        _ACK = "Got it, I'll remember that."
        try:
            self.chat_panel.add_atlas_message(_ACK)
            self._chat_frame.pulse_border("#00b4ff", 600)

            if self._tts:
                self._set_state("SPEAKING")
                self.chat_panel.show_speaking_indicator()
                s = self._voice_panel.current_settings()
                self._tts_thread = QThread(self)
                self._tts_worker = TTSWorker(self._tts, _ACK, s)
                self._tts_worker.moveToThread(self._tts_thread)
                self._tts_thread.started.connect(self._tts_worker.run)
                self._tts_worker.finished.connect(self._tts_thread.quit)
                self._tts_thread.finished.connect(self._on_speaking_done)
                self._tts_thread.start()
            else:
                self._set_state("ONLINE")
        except Exception as exc:
            logger.warning("Memory acknowledgement failed: %s", exc)
            self._set_state("ONLINE")

    # ------------------------------------------------------------------
    # Mic slots
    # ------------------------------------------------------------------

    def _on_mic_started(self):
        self._set_state("LISTENING")
        self._chat_frame.pulse_border("#ff8800", 600)
        self.chat_panel.add_system_message("Voice input active — listening…")

    def _on_mic_finished(self, text: str):
        if text:
            self._set_state("THINKING")
        else:
            self._set_state("ONLINE")
            self.chat_panel.add_system_message(
                "Audio not recognised — please try again."
            )

    # ------------------------------------------------------------------
    # Message pipeline
    # ------------------------------------------------------------------

    # Phase 8: gates the "acknowledge and stop" shortcut below. A
    # message only skips Gemini entirely because a fact was saved if
    # it *also* doesn't look like it's asking or requesting anything
    # else. Without this, "I'm building Atlas. Help me continue
    # coding." in one message would get acknowledged and never
    # actually reach Gemini for the "help me continue" part.
    _QUESTION_OR_REQUEST_RE = re.compile(
        r"^\s*(?:what|who|where|when|why|how|can|could|would|should|"
        r"do|does|did|is|are|will|help|please)\b",
        re.IGNORECASE,
    )

    @classmethod
    def _looks_like_pure_statement(cls, text: str) -> bool:
        """
        Best-effort heuristic: True if `text` reads as *only* a
        factual statement with nothing else to answer, so it's safe
        to acknowledge and stop. False if it contains a question mark
        or opens with a question/request word, in which case the
        fact still gets saved but the message continues on to Gemini
        (now with that fact available as context) so whatever else
        was actually asked still gets answered. Never raises; defaults
        to True (today's original behavior) if the check itself fails.
        """
        try:
            if "?" in text:
                return False
            return not cls._QUESTION_OR_REQUEST_RE.match(text.strip())
        except Exception as exc:
            logger.warning("DashboardWindow: _looks_like_pure_statement failed: %s", exc)
            return True

    def _on_user_message(self, text: str):
        if self._busy:
            return

        self.chat_panel.add_user_message(text)

        # Phase 8.1 — advance the short-term active-context turn
        # counter for every incoming message, independent of whatever
        # path this message ends up taking below.
        if self._active_context is not None:
            try:
                self._active_context.advance_turn()
            except Exception as exc:
                logger.warning("ActiveContext: advance_turn failed: %s", exc)

        memory_saved = self._extract_and_save_memories(text)
        self._sfx.play("click")
        self.command_bar.set_send_enabled(False)

        # Phase 5.1 — command detection/routing runs first, before
        # memory recall, memory acknowledgement, and Gemini. If a known
        # command pattern matches, respond directly and skip the rest
        # of the pipeline entirely.
        if self._handle_command(text):
            self.command_bar.set_send_enabled(True)
            return

        # Phase 4.2C / 8.2 — if the message was a recall question,
        # MemoryRecall now either answers it directly from memory, or
        # (Phase 8.2) honestly admits "I don't remember ..." for a
        # curated fact that's genuinely missing — either way, skip
        # Gemini entirely.
        if self._handle_memory_recall(text):
            self.command_bar.set_send_enabled(True)
            return

        # Phase 8.1 — whatever was just saved this turn is immediately
        # "active" for short-term continuity, regardless of which path
        # below this message takes next.
        if self._active_context is not None and self._last_saved_memories:
            try:
                self._active_context.note_saved_memories(self._last_saved_memories)
            except Exception as exc:
                logger.warning("ActiveContext: note_saved_memories failed: %s", exc)

        # Phase 4.2B / 8 — only acknowledge-and-stop when the message
        # was *purely* a statement (nothing else to answer). If it also
        # asked or requested something ("I'm building Atlas. Help me
        # continue coding."), the fact is still saved above, but the
        # message falls through to Gemini so the request itself still
        # gets answered — now with that fact available as context.
        if memory_saved and self._looks_like_pure_statement(text):
            self._acknowledge_memory_saved()
            self.command_bar.set_send_enabled(True)
            return

        if self._gemini is None:
            self.chat_panel.add_system_message(
                "AI backend not configured — set AI_API_KEY."
            )
            return

        self._busy = True
        self._set_state("THINKING")
        self._chat_frame.pulse_border("#aa44ff", 600)
        self.chat_panel.show_typing_indicator()

        self._worker_thread = QThread(self)
        self._worker        = GeminiWorker(self._gemini, text)
        self._worker.moveToThread(self._worker_thread)

        self._worker_thread.started.connect(self._worker.run)
        self._worker.response_ready.connect(self._on_ai_response)
        self._worker.error_occurred.connect(self._on_ai_error)
        self._worker.finished.connect(self._on_worker_done)

        self._worker_thread.start()

    # ------------------------------------------------------------------
    # Phase 3.2 — replaced _on_ai_response + new typewriter slots
    # ------------------------------------------------------------------

    def _on_ai_response(self, reply: str):
        """
        Gemini response received.
        AI Core stays THINKING while the typewriter plays.
        begin_typewriter() removes the IS THINKING dots and inserts
        an IS TYPING indicator + an empty ATLAS bubble.
        The TypingAnimator then fills the bubble character by character.
        """
        self._pending_tts_text = reply
        self._chat_frame.pulse_border("#00b4ff", 600)
        self.chat_panel.begin_typewriter(reply)
        self._typing_animator.start(reply)

    def _on_char_typed(self, partial: str) -> None:
        """Called every 28 ms — push the latest partial text into the live bubble."""
        self.chat_panel.update_typewriter(partial)

    def _on_typing_done(self, full_text: str) -> None:
        """
        All characters typed.
        Remove IS TYPING indicator → switch to SPEAKING → start TTS.
        """
        self.chat_panel.finish_typewriter()

        if self._tts:
            self._set_state("SPEAKING")
            self.chat_panel.show_speaking_indicator()

            s = self._voice_panel.current_settings()

            self._tts_thread = QThread(self)  # parent=self, Qt owns lifetime
            self._tts_worker = TTSWorker(self._tts, full_text, s)
            self._tts_worker.moveToThread(self._tts_thread)

            self._tts_thread.started.connect(self._tts_worker.run)
            self._tts_worker.finished.connect(self._tts_thread.quit)
            # thread.finished fires on main thread AFTER thread fully stops
            self._tts_thread.finished.connect(self._on_speaking_done)

            self._tts_thread.start()

        else:
            self._set_state("ONLINE")

    # ------------------------------------------------------------------
    # Existing error / worker / speaking slots — unchanged
    # ------------------------------------------------------------------

    def _on_ai_error(self, msg: str):
        self.chat_panel.hide_typing_indicator()
        self.chat_panel.add_system_message(f"Error: {msg}")
        self._set_state("ERROR")
        QTimer.singleShot(2200, lambda: self._set_state("ONLINE"))

    def _on_worker_done(self):
        self._busy = False
        self.command_bar.set_send_enabled(True)
        if self._worker_thread:
            self._worker_thread.quit()
            self._worker_thread.wait()
            self._worker_thread.deleteLater()
            self._worker_thread = None
        if self._worker:
            self._worker.deleteLater()
            self._worker = None

    def _on_speaking_done(self):
        # Connected to tts_thread.finished — fires on main thread only AFTER
        # the worker thread has completely stopped. Safe to clear refs here.
        self.chat_panel.hide_speaking_indicator()
        self._set_state("ONLINE")
        self._tts_worker = None
        self._tts_thread = None

    def _on_voice_settings_changed(self, settings: dict) -> None:
        """
        Slot called when the user adjusts any voice control.
        Settings are already persisted by VoiceSettingsPanel.
        """
        rate  = settings.get("rate", 175)
        vol   = int(settings.get("volume", 1.0) * 100)
        voice = "Male" if settings.get("voice_index", 1) == 0 else "Female"

        logger.debug(
            "Voice settings updated — voice=%s rate=%d WPM volume=%d%%",
             voice, rate, vol,
       )


    def _on_stop_speaking(self) -> None:
        """Stop the current TTS utterance and return to ONLINE state."""
        if self._tts:
            self._tts.stop_speaking()
        # Ask the TTS thread to exit its event loop
        if self._tts_thread and self._tts_thread.isRunning():
            self._tts_thread.quit()
        self.chat_panel.hide_speaking_indicator()
        self._set_state("ONLINE")
        logger.debug("TTS stop requested by user.")

    # ------------------------------------------------------------------
    # Resize — keep overlays flush
    # ------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        """
        Application-wide filter: catches MouseMove regardless of which
        child widget currently has the cursor, and feeds the position
        to the particle canvas for the cursor-parallax background effect.
        """
        if event.type() == QEvent.Type.MouseMove and hasattr(self, "_particles"):
            try:
                global_pos = event.globalPosition().toPoint()
                local_pos  = self.mapFromGlobal(global_pos)
                self._particles.update_cursor(
                    local_pos.x(), local_pos.y(),
                    self.width(), self.height()
                )
            except Exception:
                pass   # never let parallax tracking break the app
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cw = self.centralWidget()
        if not cw:
            return
        r = cw.rect()
        if hasattr(self, "_glow"):
            self._glow.setGeometry(r)
        if hasattr(self, "_particles"):
            self._particles.setGeometry(r)
        if hasattr(self, "_overlay") and self._overlay.isVisible():
            self._overlay.setGeometry(r)

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def closeEvent(self, event):
        if self._worker_thread and self._worker_thread.isRunning():
            self._worker_thread.quit()
            self._worker_thread.wait(2000)
        # Signal TTS to stop, then quit the thread — do NOT wait() here
        # because the TTS thread may be blocked inside pyttsx3.runAndWait()
        # which can't be interrupted. Give it a short grace period only.
        if self._tts:
            try:
                self._tts.shutdown()
            except Exception:
                pass
        if self._tts_thread and self._tts_thread.isRunning():
            self._tts_thread.quit()
            self._tts_thread.wait(1000)   # short grace, don't block forever
        for pulse in (self._pulse_chat, self._pulse_core, self._pulse_system, self._pulse_voice):
            pulse.stop()
        if self._sfx:
            self._sfx.set_enabled(False)
        super().closeEvent(event)