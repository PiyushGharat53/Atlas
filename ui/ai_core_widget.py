"""
ui/ai_core_widget.py  —  ATLAS AI Core v3  (Full HUD Redesign)
-----------------------------------------------------------------
This version stops treating the core as "a circle in a black box" and
instead builds a true multi-zone holographic command display:

  ┌─ NEURAL CORE ──────────────────────────────────┐
  │ [DIAG]                                  [LINK]  │ ← corner readout chips
  │                                                   │
  │              (( plasma sphere ))                 │ ← large dominant core
  │                                                   │
  │ [SYNC]                                  [PWR ]  │
  └───────────────────────────────────────────────────┘
       ▂▃▅▇█▇▅▃▂  live data strip (state-aware)
         A.T.L.A.S · STATUS · SUBTITLE

Each corner chip shows a live, slowly-changing readout (latency, sync %,
power draw, link integrity) — this is what was missing versus the Jarvis
reference: information DENSITY around the core, not just animation ON it.
"""
from __future__ import annotations

import logging
import math
import random

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy, QGridLayout,
)
from PyQt6.QtCore    import Qt, QTimer, QRectF
from PyQt6.QtGui     import (
    QPainter, QPen, QColor, QRadialGradient, QFont, QBrush, QPainterPath,
)

logger = logging.getLogger(__name__)

_PALETTE = {
    "IDLE":      {"core": "#00b4ff", "glow": "#001830", "ring": "#0066aa",
                  "label": "#00b4ff", "dim": "#001428", "nebula": "#001040"},
    "LISTENING": {"core": "#ff8800", "glow": "#200a00", "ring": "#994400",
                  "label": "#ff9922", "dim": "#180c00", "nebula": "#1a0800"},
    "THINKING":  {"core": "#aa44ff", "glow": "#110028", "ring": "#6610cc",
                  "label": "#cc88ff", "dim": "#0a0418", "nebula": "#0e0020"},
    "SPEAKING":  {"core": "#00ff88", "glow": "#001a10", "ring": "#008844",
                  "label": "#00ff88", "dim": "#001a10", "nebula": "#001a0a"},
    "ERROR":     {"core": "#ff2244", "glow": "#1a0008", "ring": "#880020",
                  "label": "#ff4466", "dim": "#180000", "nebula": "#120000"},
}

_TICK_COUNT = 64
_CORE_R     = 0.045

_PANEL_STYLE = "QWidget#AICoreWidget { background-color: #04040c; }"
_LABEL_STYLE = ("font-family: Consolas; font-weight: bold; font-size: 11px;"
                " letter-spacing: 3px; background: transparent;")
_NAME_STYLE  = ("font-family: Consolas; font-weight: bold; font-size: 16px;"
                " letter-spacing: 8px; background: transparent;")
_SUB_STYLE   = ("color: #0d2030; font-family: Consolas; font-size: 8px;"
                " letter-spacing: 2px; background: transparent;")

# Corner readout chip labels — what each one displays, per state-agnostic slot
_CHIP_LABELS = ["DIAG", "LINK", "SYNC", "PWR"]


def _lerp_color(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(a.red()   + (b.red()   - a.red())   * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue()  + (b.blue()  - a.blue())  * t),
        int(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


# ---------------------------------------------------------------------------
# Corner readout chip — small HUD widget with a label + live ticking value
# ---------------------------------------------------------------------------

class _ReadoutChip(QWidget):
    """
    Small bracket-framed HUD readout: label on top, live numeric value below,
    plus a thin animated bar. Reuses the same painter-driven style as the
    core so it doesn't look like a bolted-on Qt widget.
    """

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self._label   = label
        self._value   = 0.0          # 0..100
        self._target  = random.uniform(20, 90)
        self._color   = QColor(_PALETTE["IDLE"]["core"])
        self.setFixedSize(108, 46)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_color(self, color: QColor) -> None:
        self._color = color
        self.update()

    def advance(self) -> None:
        # Smoothly drift value toward a randomly-walking target
        self._value += (self._target - self._value) * 0.06
        if random.random() < 0.02:
            self._target = random.uniform(15, 95)
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        c = self._color

        # Bracket corners (small L shapes top-left + bottom-right only)
        pen = QPen(QColor(c.red(), c.green(), c.blue(), 140), 1.2)
        painter.setPen(pen)
        arm = 8
        painter.drawLine(0, 0, arm, 0)
        painter.drawLine(0, 0, 0, arm)
        painter.drawLine(w-1, h-1, w-1-arm, h-1)
        painter.drawLine(w-1, h-1, w-1, h-1-arm)

        # Label
        lbl_c = QColor(c.red(), c.green(), c.blue(), 200)
        painter.setPen(lbl_c)
        f = QFont("Consolas", 7)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        painter.setFont(f)
        painter.drawText(QRectF(4, 2, w-8, 12), Qt.AlignmentFlag.AlignLeft, self._label)

        # Value
        val_c = QColor(255, 255, 255, 220)
        painter.setPen(val_c)
        f2 = QFont("Consolas", 10)
        f2.setBold(True)
        painter.setFont(f2)
        painter.drawText(QRectF(4, 14, w-8, 16), Qt.AlignmentFlag.AlignLeft,
                         f"{self._value:4.1f}")

        # Thin progress bar
        bar_y = h - 8
        track_c = QColor(c.red(), c.green(), c.blue(), 40)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(track_c))
        painter.drawRect(QRectF(4, bar_y, w-8, 3))
        fill_w = (w-8) * (self._value / 100.0)
        fill_c = QColor(c.red(), c.green(), c.blue(), 220)
        painter.setBrush(QBrush(fill_c))
        painter.drawRect(QRectF(4, bar_y, fill_w, 3))

        painter.end()


# ---------------------------------------------------------------------------
# Holographic data fragments — floating text snippets that drift and fade
# ---------------------------------------------------------------------------

_FRAGMENT_POOL = [
    "SCANNING...", "NEURAL SYNC", "0x4F2A91", "PACKET OK",
    "LATENCY 12ms", "BUFFER CLEAR", "AUTH·OK", "FREQ 440Hz",
    "NODE ACTIVE", "ENTROPY LOW", "CACHE HIT", "UPLINK·OK",
    "TENSOR READY", "GC CYCLE", "HEAP 64%", "PING 8ms",
]


class _HoloFragment:
    """A single floating diagnostic text snippet — spawns, drifts up, fades."""

    __slots__ = ("x", "y", "vy", "life", "max_life", "text", "alpha0")

    def __init__(self, w: int, h: int):
        self.respawn(w, h)

    def respawn(self, w: int, h: int) -> None:
        self.x        = random.uniform(w * 0.08, w * 0.92)
        self.y        = random.uniform(h * 0.55, h * 0.95)
        self.vy       = random.uniform(0.12, 0.30)
        self.max_life = random.uniform(180, 320)   # frames
        self.life     = self.max_life
        self.text     = random.choice(_FRAGMENT_POOL)
        self.alpha0   = random.uniform(0.35, 0.75)

    def step(self, w: int, h: int) -> bool:
        """Returns False when the fragment has fully faded (needs respawn)."""
        self.y    -= self.vy
        self.life -= 1
        return self.life > 0

    def alpha_now(self) -> float:
        """Fade in over first 15%, hold, fade out over last 35% of life."""
        t = 1.0 - (self.life / self.max_life)
        if t < 0.15:
            return self.alpha0 * (t / 0.15)
        if t > 0.65:
            return self.alpha0 * max(0.0, (1.0 - t) / 0.35)
        return self.alpha0


class _HoloLayer(QWidget):
    """
    Transparent overlay sitting on top of the core canvas — draws sparse
    floating diagnostic text fragments that drift upward and fade.
    Mouse-transparent so it never intercepts clicks.
    """

    _COUNT = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._fragments: list[_HoloFragment] = []
        self._color = QColor(_PALETTE["IDLE"]["core"])
        self._font  = QFont("Consolas", 8)

    def set_color(self, color: QColor) -> None:
        self._color = color

    def advance(self) -> None:
        w, h = max(self.width(), 1), max(self.height(), 1)
        while len(self._fragments) < self._COUNT:
            self._fragments.append(_HoloFragment(w, h))
        for frag in self._fragments:
            if not frag.step(w, h):
                frag.respawn(w, h)
        self.update()

    def paintEvent(self, _event):
        if self.width() < 2:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self._font)
        c = self._color
        for frag in self._fragments:
            a = frag.alpha_now()
            if a <= 0.01:
                continue
            col = QColor(c.red(), c.green(), c.blue(), int(255 * a))
            painter.setPen(col)
            painter.drawText(QRectF(frag.x - 50, frag.y - 8, 100, 16),
                             Qt.AlignmentFlag.AlignCenter, frag.text)
        painter.end()


# ---------------------------------------------------------------------------
# Core canvas — the plasma sphere + rings + waveform
# ---------------------------------------------------------------------------

class _CoreCanvas(QWidget):
    """
    A.T.L.A.S core -- original design built for maximum 'alive' feel:
    layered counter-rotating rings, an orbiting particle field, random
    energy ping arcs, a softly internally-animated glossy sphere, and
    state-driven personality (each state changes speed, density, colour
    and behaviour, not just colour).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state       = "IDLE"
        self._p           = _PALETTE["IDLE"]
        self._target_p    = _PALETTE["IDLE"]
        self._blend       = 1.0
        self._tick        = 0
        self._breath      = 0.0
        self._wave_rings  = []
        self._flash_on    = True
        self._holo_angle  = 0.0

        # Ring rotation angles -- 4 independent layers, different speeds
        self._ring_angles = [0.0, 0.0, 0.0, 0.0]

        # Orbiting particle field -- small dots drifting at varied radii
        self._particles = []
        for _ in range(22):
            self._particles.append({
                "radius_f": random.uniform(0.30, 0.62),
                "angle":    random.uniform(0, 360),
                "speed":    random.uniform(-1.4, 1.4),
                "size":     random.uniform(1.2, 2.6),
                "phase":    random.uniform(0, 2 * math.pi),
            })

        # Random energy-ping arcs -- short bright flashes that sweep and fade
        self._pings = []   # each: {"angle":.., "life":.., "max_life":.., "radius_f":..}

        self._wave_phases = [random.uniform(0, 2 * math.pi) for _ in range(64)]
        self._glyph_table = list("01") * 8 + list("0123456789ABCDEF")

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(220, 220)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self._holo = _HoloLayer(self)
        self._holo.setGeometry(self.rect())
        self._holo.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._holo.setGeometry(self.rect())

    def apply_state(self, state: str, p: dict) -> None:
        self._state    = state
        self._target_p = p
        self._blend    = 0.0
        self._wave_rings = []
        self._holo.set_color(QColor(p["core"]))
        self.update()

    def current_color(self) -> QColor:
        return QColor(self._p["core"])

    def advance(self) -> None:
        self._tick  = (self._tick + 1) % 36000
        t           = self._tick
        self._breath = (math.sin(t * math.pi / 90) + 1) / 2

        if self._blend < 1.0:
            self._blend = min(1.0, self._blend + 0.04)
            self._p = self._blend_palette(self._blend)

        self._holo_angle = (self._holo_angle + 0.25) % 360

        # Per-state ring speeds -- this is the core "personality" driver
        speed_sets = {
            "IDLE":      [0.18, -0.12, 0.08, -0.05],
            "LISTENING": [0.55, -0.42, 0.30, -0.20],
            "THINKING":  [1.10, -0.95, 0.75, -0.60],
            "SPEAKING":  [0.70, -0.55, 0.45, -0.35],
            "ERROR":     [0.10, -0.08, 0.05, -0.04],
        }
        speeds = speed_sets.get(self._state, speed_sets["IDLE"])
        for i in range(4):
            self._ring_angles[i] = (self._ring_angles[i] + speeds[i]) % 360

        # Particle drift
        activity = {
            "IDLE": 0.4, "LISTENING": 0.8, "THINKING": 1.3,
            "SPEAKING": 1.0, "ERROR": 0.3,
        }.get(self._state, 0.4)
        for pt in self._particles:
            pt["angle"] = (pt["angle"] + pt["speed"] * activity) % 360

        # Random energy pings -- more frequent when active
        ping_chance = {
            "IDLE": 0.004, "LISTENING": 0.02, "THINKING": 0.035,
            "SPEAKING": 0.025, "ERROR": 0.05,
        }.get(self._state, 0.004)
        if random.random() < ping_chance:
            self._pings.append({
                "angle": random.uniform(0, 360),
                "life": 0,
                "max_life": random.uniform(18, 34),
                "radius_f": random.uniform(0.32, 0.60),
            })
        for ping in self._pings:
            ping["life"] += 1
        self._pings = [pg for pg in self._pings if pg["life"] < pg["max_life"]]

        if self._state == "LISTENING":
            if t % 45 == 0:
                self._wave_rings.append([0.10, 255])
            self._wave_rings = [[r + 0.008, max(0, a - 5)]
                                 for r, a in self._wave_rings if a > 0]
        elif self._state == "SPEAKING":
            if t % 22 == 0:
                self._wave_rings.append([0.10, 220])
            self._wave_rings = [[r + 0.012, max(0, a - 7)]
                                 for r, a in self._wave_rings if a > 0]
        elif self._state == "ERROR":
            self._flash_on = (t % 6) < 3

        self.update()

    def _blend_palette(self, t: float) -> dict:
        src = _PALETTE[self._state]
        dst = self._target_p
        out = {}
        for k in src:
            ca = QColor(src[k]); cb = QColor(dst[k])
            out[k] = _lerp_color(ca, cb, t).name()
        return out

    # ------------------------------------------------------------------
    # Paint
    # ------------------------------------------------------------------

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h   = self.width(), self.height()
        side   = min(w, h)
        cx, cy = w / 2.0, h / 2.0
        p      = self._p

        self._draw_outer_glow      (painter, cx, cy, side, p)
        self._draw_tick_bezel      (painter, cx, cy, side, p)
        self._draw_glyph_ring      (painter, cx, cy, side, p)
        self._draw_particle_field  (painter, cx, cy, side, p)
        self._draw_ring_layer      (painter, cx, cy, side, p, idx=3, r=0.62, segs=10, width=1.2, alpha=70, dashed=True)
        self._draw_ring_layer      (painter, cx, cy, side, p, idx=2, r=0.52, segs=26, width=1.6, alpha=110)
        self._draw_ring_layer      (painter, cx, cy, side, p, idx=1, r=0.42, segs=34, width=1.8, alpha=150)
        self._draw_ring_layer      (painter, cx, cy, side, p, idx=0, r=0.33, segs=44, width=2.0, alpha=190)
        self._draw_accent_arc      (painter, cx, cy, side, p)
        self._draw_energy_pings    (painter, cx, cy, side, p)
        self._draw_pulse_rings     (painter, cx, cy, side, p)
        self._draw_core_sphere     (painter, cx, cy, side, p)
        self._draw_state_accent    (painter, cx, cy, side, p)
        painter.end()

    def _draw_outer_glow(self, painter, cx, cy, side, p):
        """Soft ambient glow behind everything, breathing gently."""
        r = side * 0.34 * (1.0 + 0.06 * self._breath)
        c = QColor(p["core"]); c.setAlpha(int(28 + 14 * self._breath))
        g = QRadialGradient(cx, cy, r)
        g.setColorAt(0.0, c)
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(g))
        painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

    def _draw_tick_bezel(self, painter, cx, cy, side, p):
        """
        Outermost instrument-dial bezel — fine tick marks all the way
        around, with longer/brighter major ticks every 10th position.
        This is the detail that reads as "precision HUD" rather than
        "glowing blob" — straight off the Jarvis reference plates.
        """
        outer_r = side/2 * 0.94
        n = 72
        base_c = QColor(p["core"])
        for i in range(n):
            a = math.radians(i * 360 / n + self._holo_angle * 0.15)
            major  = (i % 9 == 0)
            medium = (i % 3 == 0) and not major
            length = (outer_r * 0.05) if major else ((outer_r * 0.03) if medium else (outer_r * 0.016))
            inner_r = outer_r - length
            x1 = cx + outer_r * math.cos(a); y1 = cy + outer_r * math.sin(a)
            x2 = cx + inner_r * math.cos(a); y2 = cy + inner_r * math.sin(a)
            c = QColor(base_c)
            c.setAlpha(200 if major else (120 if medium else 60))
            painter.setPen(QPen(c, 1.6 if major else 1.0))
            painter.drawLine(int(x1), int(y1), int(x2), int(y2))

        # Thin solid ring tracing the base of the ticks
        ring_c = QColor(base_c); ring_c.setAlpha(50)
        painter.setPen(QPen(ring_c, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rr = outer_r - outer_r * 0.016
        painter.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))

    def _draw_glyph_ring(self, painter, cx, cy, side, p):
        """
        A ring of small mono-spaced binary/hex glyphs slowly rotating
        around the core — the signature 'machine is reading data'
        detail seen in HUD reference imagery. Glyphs occasionally
        flip value to feel alive without being distracting.
        """
        radius = side/2 * 0.78
        n = 46
        base_c = QColor(p["ring"])
        font = QFont("Consolas", 6)
        painter.setFont(font)
        for i in range(n):
            seed = (i * 7 + int(self._tick * 0.02)) % 97
            glyph = self._glyph_table[(i + int(self._tick * 0.01)) % len(self._glyph_table)] \
                if hasattr(self, "_glyph_table") else "01"[seed % 2]
            a = math.radians(i * 360 / n - self._holo_angle * 0.4)
            x = cx + radius * math.cos(a)
            y = cy + radius * math.sin(a)
            twinkle = (math.sin(self._tick * 0.04 + i * 0.5) + 1) / 2
            c = QColor(base_c); c.setAlpha(int(40 + 90 * twinkle))
            painter.setPen(c)
            painter.drawText(QRectF(x - 6, y - 6, 12, 12),
                             Qt.AlignmentFlag.AlignCenter, glyph)

    def _draw_accent_arc(self, painter, cx, cy, side, p):
        """
        A single bright, fast-sweeping accent arc riding just inside the
        bezel — the small flash of contrasting motion that keeps a static
        dial from reading 'dead'. Echoes the warm accent sweep seen on
        classic HUD concept art.
        """
        r = side/2 * 0.585
        sweep_deg = 34
        start = (self._ring_angles[2] * 1.6) % 360
        c = QColor(p["core"]).lighter(160)
        c.setAlpha(190)
        pen = QPen(c, 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = QRectF(cx - r, cy - r, r * 2, r * 2)
        painter.drawArc(rect.toRect(), int(start * 16), int(sweep_deg * 16))

    def _draw_particle_field(self, painter, cx, cy, side, p):
        """Small dots orbiting at varied radii -- reads as live data/satellites."""
        base_c = QColor(p["core"])
        for pt in self._particles:
            r = side/2 * pt["radius_f"]
            a = math.radians(pt["angle"])
            x = cx + r * math.cos(a)
            y = cy + r * math.sin(a)
            twinkle = (math.sin(self._tick * 0.05 + pt["phase"]) + 1) / 2
            c = QColor(base_c); c.setAlpha(int(60 + 140 * twinkle))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(c))
            d = pt["size"] * (0.7 + 0.5 * twinkle)
            painter.drawEllipse(QRectF(x - d/2, y - d/2, d, d))

    def _draw_ring_layer(self, painter, cx, cy, side, p, idx, r, segs, width, alpha, dashed=False):
        """
        One segmented ring layer, independently rotating. Layering 4 of
        these at different radii/speeds/segment counts is what creates
        the parallax 'machine thinking' feel.
        """
        radius = side/2 * r
        angle0 = self._ring_angles[idx]
        base_c = QColor(p["core"] if idx % 2 == 0 else p["ring"])

        if dashed:
            c = QColor(base_c); c.setAlpha(alpha)
            pen = QPen(c, width, Qt.PenStyle.DashLine)
            pen.setDashPattern([4, 7])
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(angle0)
            painter.drawEllipse(QRectF(-radius, -radius, radius * 2, radius * 2))
            painter.restore()
            return

        gap_frac = 0.45
        for i in range(segs):
            a0 = angle0 + i * 360 / segs
            a1 = a0 + (360 / segs) * (1 - gap_frac)
            c = QColor(base_c); c.setAlpha(alpha)
            pen = QPen(c, width)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
            painter.drawArc(rect.toRect(), int(a0 * 16), int((a1 - a0) * 16))

    def _draw_energy_pings(self, painter, cx, cy, side, p):
        """Short bright arc flashes that randomly appear, sweep and fade."""
        base_c = QColor(p["core"]).lighter(150)
        for ping in self._pings:
            frac = ping["life"] / ping["max_life"]
            alpha = int(230 * (1 - frac))
            radius = side/2 * ping["radius_f"]
            sweep = 26 * (1 - frac * 0.5)
            c = QColor(base_c); c.setAlpha(alpha)
            pen = QPen(c, 2.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
            start = ping["angle"] + frac * 60
            painter.drawArc(rect.toRect(), int(start * 16), int(sweep * 16))

    def _draw_pulse_rings(self, painter, cx, cy, side, p):
        """Expanding rings from the core -- used during LISTENING/SPEAKING."""
        base_c = QColor(p["core"])
        for rf, alpha in self._wave_rings:
            r = side/2 * (0.10 + rf * 0.55)
            c = QColor(base_c); c.setAlpha(int(alpha * 0.65))
            pen = QPen(c, 1.6)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

    def _draw_core_sphere(self, painter, cx, cy, side, p):
        """
        Glossy 3D sphere with an internally rotating plasma swirl --
        the highlight and banding drift slowly so the sphere itself
        never looks static, even at rest.
        """
        scale = 1.0 + 0.05 * self._breath
        r     = side * _CORE_R / 2 * scale * 4.4   # slightly larger, central focal point
        alpha = 0.25 if (self._state == "ERROR" and not self._flash_on) else 1.0

        # Outer halo
        halo_r = r * 2.8
        hg = QRadialGradient(cx, cy, halo_r)
        hc = QColor(p["core"]); hc.setAlpha(int(40 * alpha))
        hg.setColorAt(0.0, hc); hg.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QBrush(hg))
        painter.drawEllipse(QRectF(cx - halo_r, cy - halo_r, halo_r * 2, halo_r * 2))

        # Corona
        cor_r = r * 1.6
        cg = QRadialGradient(cx, cy, cor_r)
        cc = QColor(p["core"]); cc.setAlpha(int(80 * alpha))
        cg.setColorAt(0.0, cc); cg.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(QBrush(cg))
        painter.drawEllipse(QRectF(cx - cor_r, cy - cor_r, cor_r * 2, cor_r * 2))

        # Main sphere body
        bg = QRadialGradient(cx - r * 0.2, cy - r * 0.2, r * 1.1)
        bg.setColorAt(0.00, QColor(235, 250, 255, int(255 * alpha)))
        core_c = QColor(p["core"]); core_c.setAlpha(int(245 * alpha))
        bg.setColorAt(0.42, core_c)
        mid_c = QColor(p["core"]).darker(155); mid_c.setAlpha(int(210 * alpha))
        bg.setColorAt(0.74, mid_c)
        edge_c = QColor(p["ring"]).darker(180); edge_c.setAlpha(int(170 * alpha))
        bg.setColorAt(1.00, edge_c)
        ring_c = QColor(p["core"]).lighter(170); ring_c.setAlpha(int(200 * alpha))
        painter.setPen(QPen(ring_c, 1.2)); painter.setBrush(QBrush(bg))
        painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        # Internal plasma swirl bands -- rotating clipped arcs across the sphere
        painter.save()
        clip_path = QPainterPath()
        clip_path.addEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        painter.setClipPath(clip_path)
        swirl_c = QColor(p["core"]).lighter(190)
        for i in range(3):
            band_angle = (self._tick * (1.4 + i * 0.5)) % 360
            bc = QColor(swirl_c); bc.setAlpha(int((50 - i * 12) * alpha))
            pen = QPen(bc, r * 0.18)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            band_r = r * (0.55 + i * 0.18)
            rect = QRectF(cx - band_r, cy - band_r, band_r * 2, band_r * 2)
            painter.drawArc(rect.toRect(), int(band_angle * 16), int(110 * 16))
        painter.restore()

        # Drifting inner glow blob (parallax highlight)
        drift_x = cx + r * 0.18 * math.cos(self._tick * 0.014)
        drift_y = cy + r * 0.14 * math.sin(self._tick * 0.019)
        pl_r = r * 0.6
        pg = QRadialGradient(drift_x, drift_y, pl_r)
        pc = QColor(p["core"]).lighter(185); pc.setAlpha(int(65 * alpha))
        pg.setColorAt(0.0, pc); pg.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QBrush(pg))
        painter.drawEllipse(QRectF(drift_x - pl_r, drift_y - pl_r, pl_r * 2, pl_r * 2))

        # Specular highlight
        sr = r * 0.24
        sg = QRadialGradient(cx - r * 0.22, cy - r * 0.26, sr)
        sg.setColorAt(0.0, QColor(255, 255, 255, int(210 * alpha)))
        sg.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(QBrush(sg))
        painter.drawEllipse(QRectF(cx - r*0.22 - sr, cy - r*0.26 - sr, sr * 2, sr * 2))

    def _draw_state_accent(self, painter, cx, cy, side, p):
        """
        Small state-specific flourish layered on top -- keeps each
        state visually distinct beyond just colour.
        """
        base_c = QColor(p["core"])
        r = side/2 * 0.27

        if self._state == "THINKING":
            # Fast flickering arc fragments orbiting close to the sphere
            for i in range(6):
                a = math.radians(self._tick * 3.2 + i * 60)
                flick = random.random() > 0.4
                if not flick:
                    continue
                x1 = cx + r * 0.85 * math.cos(a); y1 = cy + r * 0.85 * math.sin(a)
                x2 = cx + r * math.cos(a);        y2 = cy + r * math.sin(a)
                c = QColor(base_c).lighter(140); c.setAlpha(200)
                painter.setPen(QPen(c, 1.6))
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))

        elif self._state == "LISTENING":
            # Converging inward ticks, breathing
            n = 8
            inset = 4 * self._breath
            for i in range(n):
                a = math.radians(i * 360 / n + self._tick * 0.8)
                x1 = cx + (r + 6) * math.cos(a); y1 = cy + (r + 6) * math.sin(a)
                x2 = cx + (r + 6 - inset) * math.cos(a); y2 = cy + (r + 6 - inset) * math.sin(a)
                c = QColor(base_c); c.setAlpha(180)
                painter.setPen(QPen(c, 2.0))
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))

        elif self._state == "SPEAKING":
            # Rhythmic pulse dots synced to a fake waveform
            n = 16
            for i in range(n):
                a = math.radians(i * 360 / n)
                amp = (math.sin(self._tick * 0.3 + i * 0.7) + 1) / 2
                rr = r * (0.9 + 0.25 * amp)
                x = cx + rr * math.cos(a); y = cy + rr * math.sin(a)
                c = QColor(base_c); c.setAlpha(int(100 + 130 * amp))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(c))
                d = 2 + 2.5 * amp
                painter.drawEllipse(QRectF(x - d/2, y - d/2, d, d))

        elif self._state == "ERROR":
            # Strobing warning ring
            if self._flash_on:
                c = QColor(base_c); c.setAlpha(160)
                painter.setPen(QPen(c, 2.4))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))


class _DataStrip(QWidget):
    """
    Horizontal strip of N thin vertical bars, height driven by state.
    Reads as a live telemetry/EQ band — ties the core to a 'system is
    actively processing' feeling even when idle.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._n = 40
        self._phases = [random.uniform(0, 2*math.pi) for _ in range(self._n)]
        self._color  = QColor(_PALETTE["IDLE"]["core"])
        self._tick   = 0
        self._activity = 0.25     # 0..1 — how lively the bars are
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_color(self, color: QColor) -> None:
        self._color = color

    def set_activity(self, level: float) -> None:
        self._activity = level

    def advance(self) -> None:
        self._tick += 1
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        gap = 2
        bar_w = max(1.5, (w / self._n) - gap)
        c = self._color
        for i in range(self._n):
            ph = self._phases[i]
            amp = (math.sin(self._tick*0.12 + ph) + 1)/2
            amp = 0.15 + amp * self._activity
            bh = h * amp
            x = i * (bar_w + gap)
            y = (h - bh) / 2
            cc = QColor(c.red(), c.green(), c.blue(), int(60 + 140*amp))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(cc))
            painter.drawRoundedRect(QRectF(x, y, bar_w, bh), 1, 1)
        painter.end()


# ---------------------------------------------------------------------------
# Public widget — full HUD layout
# ---------------------------------------------------------------------------

class AICoreWidget(QWidget):
    """
    A.T.L.A.S animated AI core — v3 full HUD redesign.

    Layout
    ------
    Row 1: [DIAG chip]              [LINK chip]      ← corner readouts
    Row 2:           (( core canvas ))               ← large dominant sphere
    Row 3: [SYNC chip]              [PWR  chip]      ← corner readouts
    Row 4:        live data strip (EQ bars)
    Row 5:        A.T.L.A.S / STATUS / subtitle
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AICoreWidget")
        self.setStyleSheet(_PANEL_STYLE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._current = "IDLE"
        self._build_ui()

        self._timer = QTimer(self)
        self._timer.setInterval(16)   # 60 fps
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(4)

        # ── Top chip row ────────────────────────────────────────────
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        self._chip_diag = _ReadoutChip("DIAG")
        self._chip_link = _ReadoutChip("LINK")
        top_row.addWidget(self._chip_diag, 0, Qt.AlignmentFlag.AlignLeft)
        top_row.addStretch(1)
        top_row.addWidget(self._chip_link, 0, Qt.AlignmentFlag.AlignRight)
        outer.addLayout(top_row)

        # ── Core canvas (dominant, expands to fill) ────────────────
        self._canvas = _CoreCanvas(self)
        outer.addWidget(self._canvas, 1)

        # ── Bottom chip row ──────────────────────────────────────────
        bot_row = QHBoxLayout()
        bot_row.setContentsMargins(0, 0, 0, 0)
        self._chip_sync = _ReadoutChip("SYNC")
        self._chip_pwr  = _ReadoutChip("PWR")
        bot_row.addWidget(self._chip_sync, 0, Qt.AlignmentFlag.AlignLeft)
        bot_row.addStretch(1)
        bot_row.addWidget(self._chip_pwr, 0, Qt.AlignmentFlag.AlignRight)
        outer.addLayout(bot_row)

        # ── Live data strip ──────────────────────────────────────────
        self._strip = _DataStrip(self)
        outer.addWidget(self._strip)

        # ── Name / status / subtitle ─────────────────────────────────
        self._name_lbl = QLabel("A.T.L.A.S")
        self._name_lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._name_lbl.setStyleSheet(_NAME_STYLE + f"color: {_PALETTE['IDLE']['label']};")
        outer.addWidget(self._name_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        self._status_lbl = QLabel("IDLE")
        self._status_lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._status_lbl.setStyleSheet(_LABEL_STYLE + f"color: {_PALETTE['IDLE']['label']};")
        outer.addWidget(self._status_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        sub = QLabel("ADAPTIVE TACTICAL LINGUISTIC AI SYSTEM")
        sub.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        sub.setStyleSheet(_SUB_STYLE)
        outer.addWidget(sub, 0, Qt.AlignmentFlag.AlignHCenter)

        self._chips = [self._chip_diag, self._chip_link, self._chip_sync, self._chip_pwr]

    def _on_tick(self) -> None:
        self._canvas.advance()
        self._canvas._holo.advance()
        self._strip.advance()
        for chip in self._chips:
            chip.advance()

    def set_status(self, status: str) -> None:
        key = status.upper().strip()
        if key not in _PALETTE:
            logger.warning("Unknown status '%s' — IDLE.", status)
            key = "IDLE"
        if key == self._current:
            return
        self._current = key
        p = _PALETTE[key]
        self._canvas.apply_state(key, p)
        self._status_lbl.setText(key)
        self._status_lbl.setStyleSheet(_LABEL_STYLE + f"color: {p['label']};")
        self._name_lbl.setStyleSheet(_NAME_STYLE + f"color: {p['label']};")

        color = QColor(p["core"])
        for chip in self._chips:
            chip.set_color(color)
        self._strip.set_color(color)

        activity_map = {"IDLE": 0.20, "LISTENING": 0.55, "THINKING": 0.65,
                        "SPEAKING": 0.90, "ERROR": 0.35}
        self._strip.set_activity(activity_map.get(key, 0.3))

    def set_idle      (self) -> None: self.set_status("IDLE")
    def set_listening (self) -> None: self.set_status("LISTENING")
    def set_thinking  (self) -> None: self.set_status("THINKING")
    def set_speaking  (self) -> None: self.set_status("SPEAKING")
    def set_error     (self) -> None: self.set_status("ERROR")