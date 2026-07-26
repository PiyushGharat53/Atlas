"""
ui/system_panel.py
------------------
Live system-metrics panel for the A.T.L.A.S dashboard.

Updates every 2 seconds via QTimer.
Requires:  pip install psutil

Features
--------
- Animated progress bars (smooth value transitions)
- CPU warning colours  (>70 % yellow, >90 % red)
- Battery state colours (charging green, low red, normal cyan)
- Network status with icon
- Live clock
- Subtle card glow on high-load warnings
"""

import logging
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QFrame, QProgressBar, QSizePolicy,
)
from PyQt6.QtCore import Qt, QTimer, QDateTime, QPropertyAnimation, QEasingCurve
from PyQt6.QtGui import QFont, QColor

logger = logging.getLogger(__name__)

try:
    import psutil
    _PSUTIL = True
except ImportError:
    _PSUTIL = False
    logger.warning("psutil not installed — metrics will be static.")

# ---------------------------------------------------------------------------
# Colour tokens
# ---------------------------------------------------------------------------

_BG           = "#0a0a14"
_CARD_BG      = "#07070f"
_CARD_BORDER  = "#0d1f30"
_CARD_ACCENT  = "#0a1a38"

_CYAN         = "#00b4ff"
_CYAN_DIM     = "#004060"
_GREEN        = "#00ff88"
_GREEN_DIM    = "#004422"
_ORANGE       = "#ff8800"
_ORANGE_DIM   = "#301800"
_RED          = "#ff2244"
_RED_DIM      = "#300010"
_PURPLE       = "#aa44ff"

_TEXT_BRIGHT  = "#c8dce8"
_TEXT_DIM     = "#3a5a6a"
_TEXT_LABEL   = "#1e4a5a"

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------

_CPU_WARN     = 70     # % — switches to orange
_CPU_CRIT     = 90     # % — switches to red
_BAT_LOW      = 20     # % — switches to red
_BAT_MED      = 50     # % — switches to orange

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_PANEL_STYLE = f"QWidget#SystemPanel {{ background-color: {_BG}; }}"

_SECTION_STYLE = (
    f"color: {_CYAN}; font-family: Consolas; font-size: 8px;"
    " font-weight: bold; letter-spacing: 2px; background: transparent;"
)

_FOOTER_STYLE = (
    f"color: {_TEXT_DIM}; font-family: Consolas; font-size: 7px;"
    " letter-spacing: 1px; background: transparent;"
)


def _hline(color: str = "#0d1f30") -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setFixedHeight(1)
    f.setStyleSheet(f"background-color: {color}; border: none;")
    return f


def _bar_stylesheet(fill: str, track: str = "#0a0a18",
                    border: str = "#001828") -> str:
    return f"""
        QProgressBar {{
            background-color: {track};
            border: 1px solid {border};
            border-radius: 3px;
        }}
        QProgressBar::chunk {{
            background-color: {fill};
            border-radius: 2px;
        }}
    """


# ---------------------------------------------------------------------------
# Animated progress bar
# ---------------------------------------------------------------------------

class _AnimBar(QProgressBar):
    """QProgressBar whose value transitions smoothly via QPropertyAnimation."""

    def __init__(self, color: str = _CYAN, parent=None):
        super().__init__(parent)
        self.setRange(0, 100)
        self.setValue(0)
        self.setTextVisible(False)
        self.setFixedHeight(6)
        self._color = color
        self._apply_color(color)

        self._anim = QPropertyAnimation(self, b"value", self)
        self._anim.setDuration(600)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _apply_color(self, color: str) -> None:
        self._color = color
        self.setStyleSheet(_bar_stylesheet(color))

    def set_value_animated(self, target: int) -> None:
        target = max(0, min(100, int(target)))
        if self._anim.state() == QPropertyAnimation.State.Running:
            self._anim.stop()
        self._anim.setStartValue(self.value())
        self._anim.setEndValue(target)
        self._anim.start()

    def set_color(self, color: str) -> None:
        if color != self._color:
            self._apply_color(color)


# ---------------------------------------------------------------------------
# Metric card
# ---------------------------------------------------------------------------

class _MetricCard(QFrame):
    """
    One bordered tile:
        LABEL
        VALUE  UNIT
        ▬▬▬▬▬▬  (animated progress bar)
    """

    _CARD_STYLE = f"""
        QFrame#MetricCard {{
            background-color: {_CARD_BG};
            border: 1px solid {_CARD_BORDER};
            border-radius: 6px;
        }}
    """
    _WARN_STYLE = f"""
        QFrame#MetricCard {{
            background-color: {_CARD_BG};
            border: 1px solid {_ORANGE};
            border-radius: 6px;
        }}
    """
    _CRIT_STYLE = f"""
        QFrame#MetricCard {{
            background-color: {_CARD_BG};
            border: 1px solid {_RED};
            border-radius: 6px;
        }}
    """

    def __init__(self, label: str, unit: str = "%",
                 bar_color: str = _CYAN, parent=None):
        super().__init__(parent)
        self.setObjectName("MetricCard")
        self.setStyleSheet(self._CARD_STYLE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(12, 8, 12, 8)
        vbox.setSpacing(4)

        # Label
        lbl = QLabel(label.upper())
        lbl.setFont(QFont("Consolas", 8))
        lbl.setStyleSheet(f"color: {_TEXT_LABEL}; background: transparent;"
                          " letter-spacing: 1px;")
        vbox.addWidget(lbl)

        # Value row
        row = QHBoxLayout()
        row.setSpacing(4)
        row.setContentsMargins(0, 0, 0, 0)

        self._val = QLabel("0")
        self._val.setFont(QFont("Consolas", 15, QFont.Weight.Bold))
        self._val.setStyleSheet(f"color: {_TEXT_BRIGHT}; background: transparent;")

        self._unit = QLabel(unit)
        self._unit.setFont(QFont("Consolas", 9))
        self._unit.setStyleSheet(f"color: {_TEXT_DIM}; background: transparent;")
        self._unit.setAlignment(
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft
        )

        row.addWidget(self._val)
        row.addWidget(self._unit)
        row.addStretch()
        vbox.addLayout(row)

        # Animated bar
        self._bar = _AnimBar(bar_color)
        vbox.addWidget(self._bar)

    # ------------------------------------------------------------------

    def update_metric(
        self,
        display: str,
        pct: int,
        bar_color: str | None = None,
        card_level: str = "normal",   # "normal" | "warn" | "crit"
    ) -> None:
        self._val.setText(display)
        self._bar.set_value_animated(pct)
        if bar_color:
            self._bar.set_color(bar_color)

        if card_level == "crit":
            self.setStyleSheet(self._CRIT_STYLE)
        elif card_level == "warn":
            self.setStyleSheet(self._WARN_STYLE)
        else:
            self.setStyleSheet(self._CARD_STYLE)


# ---------------------------------------------------------------------------
# Network card
# ---------------------------------------------------------------------------

class _NetworkCard(QFrame):

    _BASE = f"""
        QFrame#NetCard {{
            background-color: {_CARD_BG};
            border: 1px solid {_CARD_BORDER};
            border-radius: 6px;
        }}
    """
    _CONNECTED = f"""
        QFrame#NetCard {{
            background-color: {_CARD_BG};
            border: 1px solid {_CYAN_DIM};
            border-radius: 6px;
        }}
    """
    _OFFLINE = f"""
        QFrame#NetCard {{
            background-color: {_CARD_BG};
            border: 1px solid {_RED_DIM};
            border-radius: 6px;
        }}
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NetCard")
        self.setStyleSheet(self._BASE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(12, 8, 12, 8)
        vbox.setSpacing(4)

        lbl = QLabel("NETWORK")
        lbl.setFont(QFont("Consolas", 8))
        lbl.setStyleSheet(f"color: {_TEXT_LABEL}; background: transparent;"
                          " letter-spacing: 1px;")
        vbox.addWidget(lbl)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 0, 0, 0)

        self._icon   = QLabel("◉")
        self._icon.setFont(QFont("Consolas", 14))
        self._icon.setStyleSheet(f"color: {_GREEN}; background: transparent;")

        self._status = QLabel("Connected")
        self._status.setFont(QFont("Consolas", 13, QFont.Weight.Bold))
        self._status.setStyleSheet(
            f"color: {_TEXT_BRIGHT}; background: transparent;"
        )

        row.addWidget(self._icon)
        row.addWidget(self._status)
        row.addStretch()
        vbox.addLayout(row)

        self._detail = QLabel("—")
        self._detail.setFont(QFont("Consolas", 8))
        self._detail.setStyleSheet(
            f"color: {_TEXT_DIM}; background: transparent;"
        )
        vbox.addWidget(self._detail)

        # Pulse timer — blinks icon while connected
        self._pulse = True
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(1200)
        self._pulse_timer.timeout.connect(self._tick)
        self._pulse_timer.start()

        self._connected = True

    def _tick(self):
        if not self._connected:
            return
        self._pulse = not self._pulse
        alpha = "ff" if self._pulse else "66"
        self._icon.setStyleSheet(
            f"color: {_GREEN}{alpha}; background: transparent;"
        )

    def update_network(self, connected: bool, detail: str = "") -> None:
        self._connected = connected
        if connected:
            self._icon.setText("◉")
            self._icon.setStyleSheet(f"color: {_GREEN}; background: transparent;")
            self._status.setText("Connected")
            self._status.setStyleSheet(
                f"color: {_TEXT_BRIGHT}; background: transparent;"
            )
            self.setStyleSheet(self._CONNECTED)
        else:
            self._icon.setText("○")
            self._icon.setStyleSheet(f"color: {_RED}; background: transparent;")
            self._status.setText("Offline")
            self._status.setStyleSheet(f"color: {_RED}; background: transparent;")
            self.setStyleSheet(self._OFFLINE)

        self._detail.setText(detail or "—")


# ---------------------------------------------------------------------------
# Clock card
# ---------------------------------------------------------------------------

class _ClockCard(QFrame):

    _STYLE = f"""
        QFrame#ClockCard {{
            background-color: {_CARD_BG};
            border: 1px solid {_CARD_ACCENT};
            border-radius: 6px;
        }}
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ClockCard")
        self.setStyleSheet(self._STYLE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(12, 8, 12, 8)
        vbox.setSpacing(2)

        lbl = QLabel("SYSTEM CLOCK")
        lbl.setFont(QFont("Consolas", 8))
        lbl.setStyleSheet(
            f"color: {_TEXT_LABEL}; background: transparent; letter-spacing: 1px;"
        )
        vbox.addWidget(lbl)

        self._time = QLabel("00:00:00")
        self._time.setFont(QFont("Consolas", 20, QFont.Weight.Bold))
        self._time.setStyleSheet(f"color: {_CYAN}; background: transparent;")
        vbox.addWidget(self._time)

        self._date = QLabel("---")
        self._date.setFont(QFont("Consolas", 8))
        self._date.setStyleSheet(f"color: {_TEXT_DIM}; background: transparent;")
        vbox.addWidget(self._date)

    def tick(self):
        now = QDateTime.currentDateTime()
        self._time.setText(now.toString("hh:mm:ss"))
        self._date.setText(now.toString("ddd  dd MMM yyyy"))


# ---------------------------------------------------------------------------
# SystemPanel
# ---------------------------------------------------------------------------

class SystemPanel(QWidget):
    """
    Live system-metrics panel.

    Public setters (also called by the 2 s QTimer internally):
        set_cpu(pct: int)
        set_ram(pct: int)
        set_battery(pct: int | None, charging: bool)
        set_network(connected: bool, detail: str)
    """

    _INTERVAL_MS = 2000

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SystemPanel")
        self.setStyleSheet(_PANEL_STYLE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._build_ui()
        self._start_timer()
        # Populate immediately — don't wait 2 s for first reading
        QTimer.singleShot(200, self._refresh)

        logger.debug("SystemPanel initialised (psutil=%s).", _PSUTIL)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)
        root.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Clock
        self._clock = _ClockCard()
        root.addWidget(self._clock)

        root.addSpacing(2)
        root.addWidget(_hline())
        sec1 = QLabel("◈  RESOURCE MONITOR")
        sec1.setStyleSheet(_SECTION_STYLE)
        root.addWidget(sec1)
        root.addWidget(_hline())

        self._cpu_card = _MetricCard("CPU Usage",  "%", _CYAN)
        self._ram_card = _MetricCard("RAM Usage",  "%", _PURPLE)
        self._bat_card = _MetricCard("Battery",    "%", _GREEN)

        root.addWidget(self._cpu_card)
        root.addWidget(self._ram_card)
        root.addWidget(self._bat_card)

        root.addSpacing(2)
        root.addWidget(_hline())
        sec2 = QLabel("◈  CONNECTIVITY")
        sec2.setStyleSheet(_SECTION_STYLE)
        root.addWidget(sec2)
        root.addWidget(_hline())

        self._net_card = _NetworkCard()
        root.addWidget(self._net_card)

        root.addStretch(1)
        root.addWidget(_hline())

        footer = QHBoxLayout()
        build = QLabel("A.T.L.A.S  ·  BUILD J-002")
        build.setStyleSheet(_FOOTER_STYLE)
        ver   = QLabel("v2.0")
        ver.setStyleSheet(_FOOTER_STYLE)
        ver.setAlignment(Qt.AlignmentFlag.AlignRight)
        footer.addWidget(build)
        footer.addStretch()
        footer.addWidget(ver)
        root.addLayout(footer)

    # ------------------------------------------------------------------
    # Timer
    # ------------------------------------------------------------------

    def _start_timer(self):
        self._timer = QTimer(self)
        self._timer.setInterval(self._INTERVAL_MS)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()

    def _refresh(self):
        self._clock.tick()

        if not _PSUTIL:
            return

        # CPU
        try:
            self.set_cpu(int(psutil.cpu_percent(interval=None)))
        except Exception:
            pass

        # RAM
        try:
            self.set_ram(int(psutil.virtual_memory().percent))
        except Exception:
            pass

        # Battery
        try:
            bat = psutil.sensors_battery()
            if bat is None:
                self._bat_card.update_metric("N/A", 0)
            else:
                self.set_battery(int(bat.percent), bat.power_plugged)
        except Exception:
            self._bat_card.update_metric("N/A", 0)

        # Network
        try:
            stats = psutil.net_if_stats()
            up    = any(s.isup for s in stats.values())
            # Best-effort: find first IPv4 address
            detail = ""
            addrs  = psutil.net_if_addrs()
            for iface, addr_list in addrs.items():
                if iface == "lo":
                    continue
                for a in addr_list:
                    import socket
                    if a.family == socket.AF_INET:
                        detail = a.address
                        break
                if detail:
                    break
            self.set_network(up, detail)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Public setters
    # ------------------------------------------------------------------

    def set_cpu(self, pct: int) -> None:
        pct = max(0, min(100, int(pct)))

        if pct >= _CPU_CRIT:
            color, level = _RED,    "crit"
        elif pct >= _CPU_WARN:
            color, level = _ORANGE, "warn"
        else:
            color, level = _CYAN,   "normal"

        self._cpu_card.update_metric(str(pct), pct, color, level)

    def set_ram(self, pct: int) -> None:
        pct   = max(0, min(100, int(pct)))
        color = _RED if pct >= 90 else (_ORANGE if pct >= 75 else _PURPLE)
        level = "crit" if pct >= 90 else ("warn" if pct >= 75 else "normal")
        self._ram_card.update_metric(str(pct), pct, color, level)

    def set_battery(self, pct: int | None, charging: bool = False) -> None:
        if pct is None:
            self._bat_card.update_metric("N/A", 0, _CYAN, "normal")
            return

        pct = max(0, min(100, int(pct)))

        if charging:
            color, level, suffix = _GREEN,  "normal", " ⚡"
        elif pct <= _BAT_LOW:
            color, level, suffix = _RED,    "crit",   " !"
        elif pct <= _BAT_MED:
            color, level, suffix = _ORANGE, "warn",   ""
        else:
            color, level, suffix = _GREEN,  "normal", ""

        self._bat_card.update_metric(f"{pct}{suffix}", pct, color, level)

    def set_network(self, connected: bool, detail: str = "") -> None:
        self._net_card.update_network(connected, detail)