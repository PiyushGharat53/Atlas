"""
ui/history_panel.py
--------------------
Phase 4.1C — History Dashboard UI.

Read-only browser over the sessions written/loaded by
memory/chat_history.py (Phase 4.1A/4.1B). This module never touches
that storage layer's API beyond calling its existing public methods:

    get_all_sessions()
    get_total_sessions()
    get_last_session()
    load_session(filename)
    search(keyword)

Public API
----------
HistoryPanel(history)   -- QWidget, embeddable anywhere
HistoryDialog(parent, history)  -- QDialog wrapper, ready to .show()/.exec()

Both accept `history=None` (e.g. if memory/chat_history.py failed to
import upstream) and degrade gracefully instead of crashing — every
list/search/load call is wrapped so a corrupted JSON file or a missing
ChatHistory instance can never bring down the dashboard.
"""

from __future__ import annotations

import logging

from PyQt6.QtWidgets import (
    QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QTextEdit, QFrame, QPushButton,
    QSizePolicy, QScrollArea,
)
from PyQt6.QtCore import Qt, QPropertyAnimation, QEasingCurve
from PyQt6.QtGui import QFont

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Styling — matches the existing A.T.L.A.S holographic HUD palette
# (cyan accents, near-black panels, Consolas HUD typography).
# ---------------------------------------------------------------------------

_BG          = "#05050e"
_PANEL_BG    = "#06060e"
_BORDER      = "#0d1f2f"
_BORDER_GLOW = "#00dcff"
_CYAN        = "#00b4ff"
_CYAN_BRIGHT = "#00dcff"
_TEXT        = "#b8d0e4"
_DIM         = "#5a7a90"
_HYDRA       = "#00ff99"
_ATLAS       = "#00b4ff"

_STYLE = f"""
QWidget#HistoryRoot {{
    background-color: {_BG};
}}
QLabel#SectionTitle {{
    color: {_CYAN_BRIGHT};
    letter-spacing: 4px;
    font-weight: bold;
}}
QLineEdit#SearchBar {{
    background-color: #03030a;
    color: {_TEXT};
    border: 1px solid {_BORDER};
    border-radius: 4px;
    padding: 6px 10px;
    font-family: Consolas;
    font-size: 11px;
}}
QLineEdit#SearchBar:focus {{
    border: 1px solid {_BORDER_GLOW};
}}
QListWidget#SessionList {{
    background-color: {_PANEL_BG};
    border: 1px solid {_BORDER};
    border-radius: 4px;
    color: {_TEXT};
    font-family: Consolas;
    outline: none;
}}
QListWidget#SessionList::item {{
    padding: 8px 10px;
    border-bottom: 1px solid #001828;
}}
QListWidget#SessionList::item:selected {{
    background-color: #08182a;
    border-left: 2px solid {_CYAN_BRIGHT};
    color: {_CYAN_BRIGHT};
}}
QListWidget#SessionList::item:hover {{
    background-color: #071420;
}}
QTextEdit#Viewer {{
    background-color: {_PANEL_BG};
    border: 1px solid {_BORDER};
    border-radius: 4px;
    color: {_TEXT};
    font-family: Consolas;
    font-size: 11px;
    padding: 8px;
}}
QLabel#StatLabel {{
    color: {_DIM};
    font-family: Consolas;
    font-size: 10px;
    letter-spacing: 1px;
}}
QLabel#StatValue {{
    color: {_CYAN_BRIGHT};
    font-family: Consolas;
    font-size: 14px;
    font-weight: bold;
}}
QLabel#EmptyState {{
    color: {_DIM};
    font-family: Consolas;
    font-size: 11px;
    letter-spacing: 1px;
}}
QPushButton#CloseBtn {{
    background-color: #03030a;
    color: {_CYAN};
    border: 1px solid {_BORDER};
    border-radius: 4px;
    font-family: Consolas;
    font-size: 10px;
    letter-spacing: 2px;
    padding: 6px 14px;
}}
QPushButton#CloseBtn:hover {{
    border: 1px solid {_BORDER_GLOW};
    color: {_CYAN_BRIGHT};
}}
QScrollBar:vertical {{
    background: #06060e; width: 3px; border-radius: 1px;
}}
QScrollBar::handle:vertical {{
    background: {_CYAN}; border-radius: 1px; min-height: 24px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
"""


def _hline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setFixedHeight(1)
    f.setStyleSheet("background-color: #001828; border: none;")
    return f


def _vline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.VLine)
    f.setFixedWidth(1)
    f.setStyleSheet("background-color: #001020; border: none;")
    return f


def _format_created_at(raw: str | None, filename: str = "") -> str:
    """
    Best-effort human formatting of an ISO timestamp into something like
    '30 Jun 2026 10:13 PM'. Falls back to the raw string, then the
    filename, then a generic placeholder — never raises.
    """
    if raw:
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(raw)
            return dt.strftime("%d %b %Y %I:%M %p").lstrip("0").replace(" 0", " ")
        except Exception:
            pass
        return raw
    if filename:
        return filename.replace(".json", "")
    return "Unknown session"


class HistoryPanel(QWidget):
    """
    Embeddable HUD-styled history browser. Read-only — never writes
    to memory/chat_history.py's storage. Safe to construct even with
    history=None or an empty/corrupted storage directory.
    """

    def __init__(self, history=None, parent=None):
        super().__init__(parent)
        self._history = history
        self._all_sessions_cache: list[dict] = []

        self.setObjectName("HistoryRoot")
        self.setStyleSheet(_STYLE)

        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        title = QLabel("CHAT HISTORY")
        title.setObjectName("SectionTitle")
        title.setFont(QFont("Consolas", 13, QFont.Weight.Bold))
        outer.addWidget(title)
        outer.addWidget(_hline())

        body = QHBoxLayout()
        body.setSpacing(12)
        outer.addLayout(body, 1)

        # ---- Left column: search + stats + session list -------------
        left = QVBoxLayout()
        left.setSpacing(8)

        self._search_bar = QLineEdit()
        self._search_bar.setObjectName("SearchBar")
        self._search_bar.setPlaceholderText("Search memories...")
        self._search_bar.textChanged.connect(self._on_search_changed)
        left.addWidget(self._search_bar)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(18)

        self._total_sessions_val = self._stat_block(
            stats_row, "TOTAL SESSIONS"
        )
        self._total_messages_val = self._stat_block(
            stats_row, "TOTAL MESSAGES"
        )
        left.addLayout(stats_row)

        self._session_list = QListWidget()
        self._session_list.setObjectName("SessionList")
        self._session_list.itemClicked.connect(self._on_session_selected)
        left.addWidget(self._session_list, 1)

        self._left_empty_label = QLabel("No sessions found")
        self._left_empty_label.setObjectName("EmptyState")
        self._left_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._left_empty_label.hide()
        left.addWidget(self._left_empty_label)

        left_wrap = QWidget()
        left_wrap.setLayout(left)
        left_wrap.setMinimumWidth(280)
        left_wrap.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
        )
        body.addWidget(left_wrap, 2)
        body.addWidget(_vline())

        # ---- Right column: session viewer ----------------------------
        right = QVBoxLayout()
        right.setSpacing(6)

        self._viewer_title = QLabel("Select a session to view")
        self._viewer_title.setObjectName("StatLabel")
        right.addWidget(self._viewer_title)

        self._viewer = QTextEdit()
        self._viewer.setObjectName("Viewer")
        self._viewer.setReadOnly(True)
        right.addWidget(self._viewer, 1)

        right_wrap = QWidget()
        right_wrap.setLayout(right)
        body.addWidget(right_wrap, 3)

    def _stat_block(self, layout: QHBoxLayout, label_text: str) -> QLabel:
        col = QVBoxLayout()
        col.setSpacing(2)
        lbl = QLabel(label_text)
        lbl.setObjectName("StatLabel")
        val = QLabel("0")
        val.setObjectName("StatValue")
        col.addWidget(lbl)
        col.addWidget(val)
        wrap = QWidget()
        wrap.setLayout(col)
        layout.addWidget(wrap)
        return val

    # ------------------------------------------------------------------
    # Data loading — every call here is defensive; corrupted JSON or a
    # missing ChatHistory instance must never raise out of this class.
    # ------------------------------------------------------------------

    def refresh(self):
        """Reload session list + stats from disk. Safe to call anytime."""
        sessions = self._safe_get_all_sessions()
        self._all_sessions_cache = sessions
        self._populate_list(sessions)
        self._update_stats(sessions)
        self._search_bar.clear()

    def _safe_get_all_sessions(self) -> list[dict]:
        if self._history is None:
            return []
        try:
            return self._history.get_all_sessions() or []
        except Exception as exc:
            logger.warning("HistoryPanel: get_all_sessions failed: %s", exc)
            return []

    def _safe_get_total_sessions(self) -> int:
        if self._history is None:
            return 0
        try:
            return self._history.get_total_sessions()
        except Exception as exc:
            logger.warning("HistoryPanel: get_total_sessions failed: %s", exc)
            return 0

    def _populate_list(self, sessions: list[dict]):
        self._session_list.clear()
        # Newest first — get_all_sessions() is oldest -> newest.
        ordered = list(reversed(sessions))
        if not ordered:
            self._session_list.hide()
            self._left_empty_label.setText("No sessions found")
            self._left_empty_label.show()
            return

        self._left_empty_label.hide()
        self._session_list.show()
        for s in ordered:
            label = _format_created_at(s.get("created_at"), s.get("filename", ""))
            count = s.get("message_count", 0)
            item = QListWidgetItem(f"{label}\nMessages: {count}")
            item.setData(Qt.ItemDataRole.UserRole, s.get("filename"))
            self._session_list.addItem(item)

    def _update_stats(self, sessions: list[dict]):
        total_sessions = self._safe_get_total_sessions()
        total_messages = 0
        try:
            total_messages = sum(int(s.get("message_count", 0)) for s in sessions)
        except Exception:
            total_messages = 0
        self._total_sessions_val.setText(str(total_sessions))
        self._total_messages_val.setText(str(total_messages))

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def _on_search_changed(self, keyword: str):
        keyword = keyword.strip()
        if not keyword:
            self._populate_list(self._all_sessions_cache)
            return

        if self._history is None:
            self._session_list.clear()
            self._session_list.hide()
            self._left_empty_label.setText("No search results")
            self._left_empty_label.show()
            return

        try:
            results = self._history.search(keyword) or []
        except Exception as exc:
            logger.warning("HistoryPanel: search failed: %s", exc)
            results = []

        self._session_list.clear()
        if not results:
            self._session_list.hide()
            self._left_empty_label.setText("No search results")
            self._left_empty_label.show()
            return

        self._left_empty_label.hide()
        self._session_list.show()
        for r in results:
            label = _format_created_at(r.get("created_at"), r.get("filename", ""))
            match_count = len(r.get("matches", []))
            item = QListWidgetItem(f"{label}\nMatches: {match_count}")
            item.setData(Qt.ItemDataRole.UserRole, r.get("filename"))
            self._session_list.addItem(item)

    # ------------------------------------------------------------------
    # Session viewer
    # ------------------------------------------------------------------

    def _on_session_selected(self, item: QListWidgetItem):
        filename = item.data(Qt.ItemDataRole.UserRole)
        if not filename:
            return
        self._load_and_render(filename)

    def _load_and_render(self, filename: str):
        if self._history is None:
            self._viewer.setPlainText("History unavailable.")
            return
        try:
            data = self._history.load_session(filename)
        except Exception as exc:
            logger.warning("HistoryPanel: load_session failed: %s", exc)
            data = None

        if data is None:
            self._viewer_title.setText("Session could not be loaded")
            self._viewer.setPlainText(
                "This session file appears to be missing or corrupted."
            )
            return

        created = _format_created_at(data.get("created_at"), filename)
        self._viewer_title.setText(f"{created}   ·   {filename}")
        self._viewer.setHtml(self._render_messages(data.get("messages", [])))

    def _render_messages(self, messages: list[dict]) -> str:
        if not messages:
            return f'<p style="color:{_DIM};">No messages in this session.</p>'

        parts = []
        for m in messages:
            if not isinstance(m, dict):
                continue
            sender = str(m.get("sender", "?"))
            text = (str(m.get("message", ""))
                    .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    .replace("\n", "<br>"))
            color = _HYDRA if sender.lower() == "hydra" else _ATLAS
            parts.append(
                f'<p style="margin:10px 0 2px 0;">'
                f'<span style="color:{color};font-weight:bold;'
                f'letter-spacing:1px;">{sender}:</span><br>'
                f'<span style="color:{_TEXT};">{text}</span></p>'
            )
        return "".join(parts)


class HistoryDialog(QDialog):
    """
    Thin QDialog wrapper around HistoryPanel — this is what
    dashboard.py opens from the History button. Non-modal by default
    so the rest of A.T.L.A.S keeps running (chat, TTS, etc.) while
    it's open.
    """

    def __init__(self, parent=None, history=None):
        super().__init__(parent)
        self.setWindowTitle("A.T.L.A.S — Chat History")
        self.setModal(False)
        self.resize(820, 560)
        self.setStyleSheet(f"QDialog {{ background-color: {_BG}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._panel = HistoryPanel(history=history, parent=self)
        layout.addWidget(self._panel, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(14, 0, 14, 12)
        footer.addStretch(1)
        close_btn = QPushButton("CLOSE")
        close_btn.setObjectName("CloseBtn")
        close_btn.clicked.connect(self.close)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

    def refresh(self):
        """Re-pull sessions from disk (call when re-opening the dialog)."""
        self._panel.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()