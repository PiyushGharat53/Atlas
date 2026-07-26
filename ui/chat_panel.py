"""
ui/chat_panel.py
----------------
Premium A.T.L.A.S bubble chat panel — Iron Man HUD aesthetic.

Public API
----------
add_message(sender, message)    backwards-compatible generic router
add_user_message(text)
add_jarvis_message(text)        alias → add_atlas_message
add_atlas_message(text)
add_system_message(text)
show_typing_indicator()
hide_typing_indicator()
show_speaking_indicator()
hide_speaking_indicator()
clear()
"""

import logging
import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QScrollArea, QFrame, QSizePolicy,
    QGraphicsOpacityEffect, QPushButton, QTextEdit, QApplication,
)
from PyQt6.QtCore import (
    Qt, QDateTime, QTimer, QPropertyAnimation,
    QEasingCurve, QParallelAnimationGroup,
    QPoint, pyqtSignal,
)
from PyQt6.QtGui import QFont, QColor

# Phase 4.1A — Automatic Conversation History (optional, never fatal)
try:
    from memory.chat_history import ChatHistory
except Exception:  # pragma: no cover - module missing/broken should never crash chat
    ChatHistory = None

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Markdown → Qt HTML helpers  (Phase 3.2)
# ---------------------------------------------------------------------------

def _inline_md(text: str) -> str:
    """Apply bold, italic, inline-code to a single line of text."""
    text = (text
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;"))
    # Inline code  `code`
    text = re.sub(
        r"`([^`]+)`",
        lambda m: (
            f'<code style="background-color:#030312;color:#00dcff;'
            f'font-family:Consolas;font-size:11px;'
            f'padding:1px 4px;border-radius:3px;'
            f'border:1px solid #002040;">'
            f'{m.group(1)}</code>'
        ),
        text,
    )
    # Bold  **text**
    text = re.sub(r"\*\*([^*]+)\*\*",
                  r'<b style="color:#d0eeff;">\1</b>', text)
    # Italic  *text*
    text = re.sub(r"\*([^*]+)\*",
                  r'<i style="color:#a0c8e0;">\1</i>', text)
    return text


def _md_to_html(text: str) -> str:
    """
    Convert markdown subset → Qt-compatible rich HTML.
    Supports: # headings, - lists, **bold**, *italic*, `inline code`.
    Code fences are already stripped before this is called.
    """
    lines   = text.split("\n")
    out     = []
    in_list = False
    body_color = "#b8d0e4"

    for line in lines:
        s = line.strip()

        if s.startswith("### "):
            if in_list: out.append("</ul>"); in_list = False
            out.append(
                f'<p style="margin:6px 0 2px 0;color:#00dcff;font-size:13px;'
                f'font-weight:bold;letter-spacing:1px;">{_inline_md(s[4:])}</p>'
            )
        elif s.startswith("## "):
            if in_list: out.append("</ul>"); in_list = False
            out.append(
                f'<p style="margin:8px 0 3px 0;color:#00dcff;font-size:14px;'
                f'font-weight:bold;letter-spacing:2px;">{_inline_md(s[3:])}</p>'
            )
        elif s.startswith("# "):
            if in_list: out.append("</ul>"); in_list = False
            out.append(
                f'<p style="margin:10px 0 4px 0;color:#00dcff;font-size:15px;'
                f'font-weight:bold;letter-spacing:3px;">{_inline_md(s[2:])}</p>'
            )
        elif s.startswith("- ") or s.startswith("* "):
            if not in_list:
                out.append(
                    '<ul style="margin:4px 0;padding-left:18px;list-style-type:none;">'
                )
                in_list = True
            out.append(
                f'<li style="color:{body_color};margin:2px 0;">'
                f'<span style="color:#00b4ff;">▸</span>&nbsp;{_inline_md(s[2:])}</li>'
            )
        elif s == "":
            if in_list: out.append("</ul>"); in_list = False
            out.append('<p style="margin:2px 0;">&nbsp;</p>')
        else:
            if in_list: out.append("</ul>"); in_list = False
            out.append(
                f'<p style="margin:2px 0;color:{body_color};'
                f'line-height:160%;">{_inline_md(s)}</p>'
            )

    if in_list:
        out.append("</ul>")
    return "".join(out)


def _split_segments(text: str) -> list[dict]:
    """
    Split message text into prose and code-fence segments.
    Returns: [{"type": "prose"|"code", "content": str, "lang": str}, ...]
    """
    pattern  = re.compile(r"```(\w*)\n?(.*?)```", re.DOTALL)
    segments: list[dict] = []
    last = 0

    for m in pattern.finditer(text):
        prose = text[last:m.start()].strip()
        if prose:
            segments.append({"type": "prose", "content": prose})
        segments.append({
            "type":    "code",
            "content": m.group(2).rstrip(),
            "lang":    m.group(1).strip() or "code",
        })
        last = m.end()

    tail = text[last:].strip()
    if tail:
        segments.append({"type": "prose", "content": tail})
    if not segments:
        segments.append({"type": "prose", "content": text})
    return segments


# ---------------------------------------------------------------------------
# Code block widget  (Phase 3.2)
# ---------------------------------------------------------------------------

_COPY_BTN_STYLE = """
    QPushButton {
        background-color: transparent;
        color: #1a4a6a;
        border: 1px solid #0d2030;
        border-radius: 4px;
        font-family: Consolas;
        font-size: 9px;
        padding: 2px 8px;
        letter-spacing: 1px;
    }
    QPushButton:hover {
        background-color: #001828;
        color: #00b4ff;
        border: 1px solid #00b4ff;
    }
    QPushButton:pressed {
        background-color: #002040;
        color: #00ff99;
        border: 1px solid #00ff99;
    }
"""

_CODE_EDITOR_STYLE = """
    QTextEdit {
        background-color: #020208;
        color: #00dcff;
        border: none;
        font-family: Consolas;
        font-size: 11px;
        padding: 4px;
        selection-background-color: #003060;
        selection-color: #00dcff;
    }
    QScrollBar:horizontal {
        background: #030310; height: 5px; border-radius: 2px;
    }
    QScrollBar::handle:horizontal {
        background: #004080; border-radius: 2px; min-width: 20px;
    }
    QScrollBar::add-line:horizontal,
    QScrollBar::sub-line:horizontal { width: 0px; }
    QScrollBar:vertical {
        background: #030310; width: 4px; border-radius: 2px;
    }
    QScrollBar::handle:vertical {
        background: #004080; border-radius: 2px; min-height: 20px;
    }
    QScrollBar::add-line:vertical,
    QScrollBar::sub-line:vertical { height: 0px; }
"""


class _CodeBlock(QFrame):
    """
    Neon-styled code panel with:
    - Language label in header
    - Scrollable monospaced code editor (horizontal scroll enabled)
    - Copy button
    """

    def __init__(self, code: str, lang: str = "code", parent=None):
        super().__init__(parent)
        self._code = code
        self.setObjectName("CodeBlock")
        self.setStyleSheet("""
            QFrame#CodeBlock {
                background-color: #020208;
                border: 1px solid #003060;
                border-radius: 6px;
            }
        """)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # Header bar
        hdr = QWidget()
        hdr.setStyleSheet(
            "background-color: #030312;"
            " border-bottom: 1px solid #003060;"
            " border-radius: 6px 6px 0 0;"
        )
        hdr_row = QHBoxLayout(hdr)
        hdr_row.setContentsMargins(10, 4, 6, 4)
        hdr_row.setSpacing(8)

        lang_lbl = QLabel(lang.upper() if lang else "CODE")
        lang_lbl.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        lang_lbl.setStyleSheet(
            "color: #004080; background: transparent; letter-spacing: 2px;"
        )

        self._copy_btn = QPushButton("⎘  COPY")
        self._copy_btn.setStyleSheet(_COPY_BTN_STYLE)
        self._copy_btn.setFixedHeight(20)
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.clicked.connect(self._copy_code)

        hdr_row.addWidget(lang_lbl)
        hdr_row.addStretch()
        hdr_row.addWidget(self._copy_btn)
        vbox.addWidget(hdr)

        # Code editor — no line wrap, horizontal scroll enabled
        self._editor = QTextEdit()
        self._editor.setReadOnly(True)
        self._editor.setPlainText(code)
        self._editor.setFont(QFont("Consolas", 11))
        self._editor.setStyleSheet(_CODE_EDITOR_STYLE)
        self._editor.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._editor.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._editor.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)

        # Size to content, max 300 px tall
        doc_h = self._editor.document().size().height()
        self._editor.setFixedHeight(min(int(doc_h) + 24, 300))
        vbox.addWidget(self._editor)

    def _copy_code(self):
        QApplication.clipboard().setText(self._code)
        self._copy_btn.setText("✓  COPIED")
        QTimer.singleShot(1800, lambda: self._copy_btn.setText("⎘  COPY"))

_BG           = "#06060e"
_SCROLL_BG    = "#06060e"
_TITLE_BG     = "#07070f"

# User bubble
_U_BG         = "#001624"
_U_BORDER     = "#00b4ff"
_U_NAME       = "#00dcff"
_U_TEXT       = "#cce8ff"
_U_TIME       = "#0d3a52"

# Atlas bubble
_A_BG         = "#07070f"
_A_BORDER     = "#003888"
_A_NAME       = "#3a7fc0"
_A_TEXT       = "#b8d0e4"
_A_TIME       = "#0d2438"

# System pill
_S_BG         = "#050510"
_S_BORDER     = "#0f2820"
_S_TEXT       = "#3a7050"
_S_TIME       = "#0a1a10"

_FONT         = "Consolas"

# ---------------------------------------------------------------------------
# Stylesheet blocks
# ---------------------------------------------------------------------------

_SCROLL_STYLE = f"""
    QScrollArea {{
        background-color: {_BG};
        border: none;
    }}
    QWidget#scroll_contents {{
        background-color: {_BG};
    }}
    QScrollBar:vertical {{
        background: #08080f;
        width: 4px;
        border-radius: 2px;
        margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: #00b4ff;
        border-radius: 2px;
        min-height: 20px;
    }}
    QScrollBar::add-line:vertical,
    QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar:horizontal {{ height: 0px; }}
"""

_TITLE_STYLE = f"""
    color: #00dcff;
    font-family: {_FONT};
    font-size: 10px;
    font-weight: bold;
    letter-spacing: 3px;
    padding: 4px 10px;
    background-color: {_TITLE_BG};
"""

_HLINE = "background-color: #00b4ff; max-height: 1px; min-height: 1px;"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ts() -> str:
    return QDateTime.currentDateTime().toString("hh:mm:ss")


def _fade_in(widget: QWidget, duration: int = 300,
             slide: bool = True) -> None:
    """Fade + optional upward slide animation."""
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)

    anim_o = QPropertyAnimation(effect, b"opacity", widget)
    anim_o.setDuration(duration)
    anim_o.setStartValue(0.0)
    anim_o.setEndValue(1.0)
    anim_o.setEasingCurve(QEasingCurve.Type.OutCubic)

    group = QParallelAnimationGroup(widget)
    group.addAnimation(anim_o)

    if slide:
        anim_p = QPropertyAnimation(widget, b"pos", widget)
        anim_p.setDuration(duration)
        start = widget.pos() + QPoint(0, 18)
        anim_p.setStartValue(start)
        anim_p.setEndValue(widget.pos())
        anim_p.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(anim_p)

    group.start()
    # keep reference so it isn't GC'd before finishing
    widget._anim_group = group


# ---------------------------------------------------------------------------
# Typing / Speaking indicator
# ---------------------------------------------------------------------------

class _TypingIndicator(QWidget):
    """
    Animated  "A.T.L.A.S  ● ● ●"  bubble shown while Gemini is thinking.
    """

    def __init__(self, label: str = "A.T.L.A.S  IS THINKING",
                 dot_color: str = _A_NAME, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(8, 2, 8, 2)

        card = QFrame()
        card.setObjectName("typing_card")
        card.setStyleSheet(f"""
            QFrame#typing_card {{
                background-color: {_A_BG};
                border: 1px solid {_A_BORDER};
                border-radius: 10px;
                padding: 0px;
            }}
        """)
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        card.setMaximumWidth(320)

        inner = QHBoxLayout(card)
        inner.setContentsMargins(14, 10, 14, 10)
        inner.setSpacing(8)

        self._label = QLabel(label)
        self._label.setFont(QFont(_FONT, 8))
        self._label.setStyleSheet(
            f"color: {dot_color}; background: transparent; letter-spacing: 2px;"
        )
        inner.addWidget(self._label)

        self._dots_lbl = QLabel("●")
        self._dots_lbl.setFont(QFont(_FONT, 10))
        self._dots_lbl.setStyleSheet(
            f"color: {dot_color}; background: transparent;"
        )
        inner.addWidget(self._dots_lbl)
        inner.addStretch()

        outer.addWidget(card)
        outer.addStretch(1)

        self._dot_state = 0
        self._timer = QTimer(self)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self):
        self._dot_state = (self._dot_state + 1) % 4
        self._dots_lbl.setText(" ● " * self._dot_state or "   ")

    def stop(self):
        self._timer.stop()


# ---------------------------------------------------------------------------
# Individual bubble
# ---------------------------------------------------------------------------

class _Bubble(QWidget):

    def __init__(
        self,
        sender:     str,
        text:       str,
        timestamp:  str,
        align:      str,       # "left" | "right"
        bg:         str,
        border:     str,
        name_col:   str,
        text_col:   str,
        time_col:   str,
        max_pct:    float = 0.84,    # fraction of panel width
        is_atlas:   bool = False,    # enables rich markdown + copy button
        parent=None,
    ):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._align    = align
        self._max_pct  = max_pct
        self._is_atlas = is_atlas
        self._raw_text = text        # preserved for copy-all and typewriter
        self._build(sender, text, timestamp,
                    bg, border, name_col, text_col, time_col)

    def _build(self, sender, text, timestamp,
               bg, border, name_col, text_col, time_col):
        
        self._raw_text = text

        outer = QHBoxLayout(self)
        outer.setContentsMargins(6, 2, 6, 2)
        outer.setSpacing(0)

        card = QFrame()
        card.setObjectName("bubble_card")
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        card.setStyleSheet(f"""
            QFrame#bubble_card {{
                background-color: {bg};
                border: 1px solid {border};
                border-radius: 10px;
            }}
        """)

        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(14, 9, 14, 9)
        vbox.setSpacing(5)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(0)

        name = QLabel(sender.upper())
        name.setFont(QFont(_FONT, 8, QFont.Weight.Bold))
        name.setStyleSheet(
            f"color: {name_col}; background: transparent; letter-spacing: 2px;"
        )

        ts = QLabel(timestamp)
        ts.setFont(QFont(_FONT, 7))
        ts.setStyleSheet(f"color: {time_col}; background: transparent;")

        hdr.addWidget(name)
        hdr.addStretch()
        hdr.addWidget(ts)

        # Copy button — Atlas bubbles only
        if self._is_atlas:
            self._copy_all_btn = QPushButton("⎘")
            self._copy_all_btn.setToolTip("Copy message")
            self._copy_all_btn.setFixedSize(22, 18)
            self._copy_all_btn.setStyleSheet(_COPY_BTN_STYLE)
            self._copy_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._copy_all_btn.clicked.connect(self._copy_all)
            hdr.addWidget(self._copy_all_btn)

        vbox.addLayout(hdr)

        # Divider
        div = QFrame()
        div.setFixedHeight(1)
        c = QColor(border); c.setAlpha(50)
        div.setStyleSheet(f"background-color: {c.name(QColor.NameFormat.HexArgb)};")
        vbox.addWidget(div)

        # Content — rich markdown for Atlas, plain text for user
        # NOTE: self._txt is always set so typewriter animation keeps working
        if self._is_atlas:
            self._build_rich_content(vbox, text, text_col)
        else:
            txt = QLabel(text)
            txt.setFont(QFont(_FONT, 12))
            txt.setStyleSheet(
                f"color: {text_col}; background: transparent; line-height: 160%;"
            )
            txt.setWordWrap(True)
            txt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            txt.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            vbox.addWidget(txt)
            # Expose label for typewriter animation
            self._txt = txt

        # Alignment
        if self._align == "right":
            outer.addStretch(1)
            outer.addWidget(card)
        else:
            outer.addWidget(card)
            outer.addStretch(1)

    def _build_rich_content(self, vbox: QVBoxLayout,
                             text: str, text_col: str) -> None:
        """
        Render Atlas message as prose segments + code blocks.
        Also sets self._txt to the first prose QLabel so typewriter
        animation continues to work for streaming responses.
        """
        segments = _split_segments(text)
        self._txt = None   # will be set to first prose label

        for seg in segments:
            if seg["type"] == "prose" and seg["content"]:
                lbl = QLabel()
                lbl.setFont(QFont(_FONT, 12))
                lbl.setStyleSheet("background: transparent;")
                lbl.setWordWrap(True)
                lbl.setTextFormat(Qt.TextFormat.RichText)
                lbl.setText(_md_to_html(seg["content"]))
                lbl.setTextInteractionFlags(
                    Qt.TextInteractionFlag.TextSelectableByMouse
                )
                lbl.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
                )
                vbox.addWidget(lbl)
                # First prose label becomes the typewriter target
                if self._txt is None:
                    self._txt = lbl

            elif seg["type"] == "code":
                block = _CodeBlock(seg["content"], seg["lang"])
                vbox.addWidget(block)

        # Fallback: if message was pure code with no prose, create a
        # hidden label so typewriter references never raise AttributeError
        if self._txt is None:
            self._txt = QLabel("")
            self._txt.setFont(QFont(_FONT, 12))
            self._txt.setStyleSheet("background: transparent;")
            self._txt.setWordWrap(True)
            self._txt.setTextFormat(Qt.TextFormat.RichText)
            self._txt.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            vbox.addWidget(self._txt)
    
    def _copy_all(self):
        clipboard = QApplication.clipboard()
        clipboard.clear()
        clipboard.setText(self._raw_text)

        self._copy_all_btn.setText("✓")

        QTimer.singleShot(
            1500,
            lambda: self._copy_all_btn.setText("⎘")
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Enforce max width as % of panel
        for i in range(self.layout().count()):
            item = self.layout().itemAt(i)
            if item and item.widget():
                w = item.widget()
                if w.objectName() == "bubble_card":
                    w.setMaximumWidth(int(self.width() * self._max_pct))


# ---------------------------------------------------------------------------
# System pill
# ---------------------------------------------------------------------------

class _SystemPill(QWidget):
    def __init__(self, text: str, timestamp: str, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(30, 2, 30, 2)

        pill = QLabel(f"◈  {text}  ·  {timestamp}")
        pill.setFont(QFont(_FONT, 8))
        pill.setStyleSheet(f"""
            color: {_S_TEXT};
            background-color: {_S_BG};
            border: 1px solid {_S_BORDER};
            border-radius: 8px;
            padding: 3px 16px;
            letter-spacing: 1px;
        """)
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill.setWordWrap(True)

        outer.addStretch(1)
        outer.addWidget(pill)
        outer.addStretch(1)


# ---------------------------------------------------------------------------
# ChatPanel
# ---------------------------------------------------------------------------

class ChatPanel(QWidget):

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("ChatPanel")
        self.setStyleSheet(f"QWidget#ChatPanel {{ background-color: {_BG}; }}")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._typing_widget:  _TypingIndicator | None = None
        self._speaking_widget: _TypingIndicator | None = None
        self._live_bubble: _Bubble | None = None
        self._typing_label_widget = None

        # Phase 4.1A — one history session per app run, created here so
        # it covers the panel's full lifetime without touching dashboard.py
        self._history = ChatHistory() if ChatHistory is not None else None

        self._build_ui()
        self._boot()
        logger.debug("ChatPanel initialised.")

    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Title bar
        title = QLabel("▸  CONVERSATION LOG")
        title.setStyleSheet(_TITLE_STYLE)
        title.setFixedHeight(26)
        title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(title)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(_HLINE)
        root.addWidget(sep)

        # Scroll area
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setStyleSheet(_SCROLL_STYLE)

        self._contents = QWidget()
        self._contents.setObjectName("scroll_contents")
        self._contents.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )

        self._vbox = QVBoxLayout(self._contents)
        self._vbox.setContentsMargins(4, 8, 4, 8)
        self._vbox.setSpacing(3)
        self._vbox.addStretch(1)

        self._scroll.setWidget(self._contents)
        root.addWidget(self._scroll, 1)

    def _boot(self):
        # Boot messages are now delivered by dashboard._run_startup_chat_sequence()
        # in a staggered timeline so nothing fires here prematurely.
        pass

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _insert(self, widget: QWidget, animate: bool = True) -> None:
        """Insert before trailing stretch, then animate."""
        idx = self._vbox.count() - 1
        self._vbox.insertWidget(idx, widget)
        if animate:
            # Give Qt one event-loop tick to assign geometry before sliding
            QTimer.singleShot(30, lambda: _fade_in(widget, duration=320, slide=True))
        self._scroll_to_bottom()

    def _scroll_to_bottom(self) -> None:
        QTimer.singleShot(60, self._do_scroll)

    def _do_scroll(self) -> None:
        sb = self._scroll.verticalScrollBar()
        if sb:
            # Smooth-ish scroll: jump 90 % then animate rest
            target = sb.maximum()
            current = sb.value()
            if target - current > 60:
                sb.setValue(current + int((target - current) * 0.6))
                QTimer.singleShot(40, self._do_scroll)
            else:
                sb.setValue(target)

    def _remove_widget(self, widget: QWidget | None) -> None:
        if widget is None:
            return
        self._vbox.removeWidget(widget)
        widget.hide()
        widget.deleteLater()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def add_message(self, sender: str, message: str) -> None:
        """Backwards-compatible dispatcher."""
        key = sender.strip().lower()
        if key in ("you", "user"):
            self.add_user_message(message)
        elif key in ("jarvis", "atlas"):
            self.add_atlas_message(message)
        else:
            self.add_system_message(message)

    def add_user_message(self, text: str) -> None:
        if self._history is not None:
            self._history.log_user(text)
        b = _Bubble(
            sender="You", text=text, timestamp=_ts(), align="right",
            bg=_U_BG, border=_U_BORDER,
            name_col=_U_NAME, text_col=_U_TEXT, time_col=_U_TIME,
        )
        self._insert(b)

    def add_atlas_message(self, text: str) -> None:
        if self._history is not None:
            self._history.log_atlas(text)
        self.hide_typing_indicator()
        b = _Bubble(
            sender="A.T.L.A.S", text=text, timestamp=_ts(), align="left",
            bg=_A_BG, border=_A_BORDER,
            name_col=_A_NAME, text_col=_A_TEXT, time_col=_A_TIME,
            is_atlas=True,
        )
        self._insert(b)

    # Keep old name working
    def add_jarvis_message(self, text: str) -> None:
        self.add_atlas_message(text)

    def add_system_message(self, text: str) -> None:
        p = _SystemPill(text, _ts())
        self._insert(p, animate=False)

    # ------------------------------------------------------------------
    # Typing indicator
    # ------------------------------------------------------------------

    def show_typing_indicator(self) -> None:
        if self._typing_widget is not None:
            return
        self._typing_widget = _TypingIndicator(
            label="A.T.L.A.S  IS THINKING", dot_color=_A_NAME
        )
        self._insert(self._typing_widget, animate=False)

    def hide_typing_indicator(self) -> None:
        if self._typing_widget:
            self._typing_widget.stop()
            self._remove_widget(self._typing_widget)
            self._typing_widget = None

    # ------------------------------------------------------------------
    # Speaking indicator
    # ------------------------------------------------------------------

    def show_speaking_indicator(self) -> None:
        if self._speaking_widget is not None:
            return
        self._speaking_widget = _TypingIndicator(
            label="A.T.L.A.S  IS SPEAKING", dot_color="#00ff88"
        )
        self._insert(self._speaking_widget, animate=False)

    def hide_speaking_indicator(self) -> None:
        if self._speaking_widget:
            self._speaking_widget.stop()
            self._remove_widget(self._speaking_widget)
            self._speaking_widget = None

    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
# Typewriter animation support
# ------------------------------------------------------------------

    def begin_typewriter(self, text: str):
        """
        Create a blank Atlas bubble and prepare it for typing animation.
        """

        self.hide_typing_indicator()

        self._typing_label_widget = _TypingIndicator(
            label="A.T.L.A.S IS TYPING",
            dot_color=_A_NAME
        )
        self._insert(self._typing_label_widget, animate=False)

        bubble = _Bubble(
            sender="A.T.L.A.S",
            text="",
            timestamp=_ts(),
            align="left",
            bg=_A_BG,
            border=_A_BORDER,
            name_col=_A_NAME,
            text_col=_A_TEXT,
            time_col=_A_TIME,
            is_atlas=True,
        )

        self._insert(bubble)
        self._live_bubble = bubble

        return bubble


    def update_typewriter(self, partial_text: str):
        """
        Update live bubble text while typing.
        """
        if self._live_bubble is not None:

            self._live_bubble._raw_text = partial_text

            self._live_bubble._txt.setText(
                _md_to_html(partial_text)
            ) 

            QApplication.processEvents()

            sb = self._scroll.verticalScrollBar()
            sb.setValue(sb.maximum()) 


    def finish_typewriter(self):
        """
        Remove typing indicator after animation finishes.
        """
        if self._typing_label_widget:
            self._typing_label_widget.stop()
            self._remove_widget(self._typing_label_widget)
            self._typing_label_widget = None

        self._live_bubble = None



    def clear(self) -> None:
        self.hide_typing_indicator()
        self.hide_speaking_indicator()
        while self._vbox.count() > 1:
            item = self._vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        logger.debug("ChatPanel cleared.")