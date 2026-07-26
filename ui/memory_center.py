"""
ui/memory_center.py
--------------------
Phase 4.3A — Memory Center UI.

Read/write browser + manager over the entries stored by
memory/personal_memory.py (Phase 4.2A). This module never touches
that storage layer's API beyond calling its existing public methods:

    get_all_memories()
    search(keyword)
    delete_memory(key)

Public API
----------
MemoryCenter(memory)            -- QWidget, embeddable anywhere
MemoryCenterDialog(parent, memory)  -- QDialog wrapper, ready to .show()

Both accept `memory=None` (e.g. if memory/personal_memory.py failed to
init upstream) and degrade gracefully instead of crashing — every
list/search/delete call is wrapped so a corrupted JSON file or a
missing PersonalMemory instance can never bring down the dashboard.
"""

from __future__ import annotations

import logging

from PyQt6.QtWidgets import (
    QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QTableWidget, QTableWidgetItem, QFrame, QPushButton,
    QAbstractItemView, QHeaderView, QSizePolicy,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Styling — matches the existing A.T.L.A.S holographic HUD palette
# (cyan accents, near-black panels, Consolas HUD typography). Kept in
# lockstep with ui/history_panel.py so the two windows feel identical.
# ---------------------------------------------------------------------------

_BG          = "#05050e"
_PANEL_BG    = "#06060e"
_BORDER      = "#0d1f2f"
_BORDER_GLOW = "#00dcff"
_CYAN        = "#00b4ff"
_CYAN_BRIGHT = "#00dcff"
_TEXT        = "#b8d0e4"
_DIM         = "#5a7a90"
_DANGER      = "#ff4d6d"
_DANGER_GLOW = "#ff7a90"

_STYLE = f"""
QWidget#MemoryRoot {{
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
QTableWidget#MemoryTable {{
    background-color: {_PANEL_BG};
    border: 1px solid {_BORDER};
    border-radius: 4px;
    color: {_TEXT};
    font-family: Consolas;
    font-size: 11px;
    gridline-color: #001828;
    outline: none;
}}
QTableWidget#MemoryTable::item {{
    padding: 4px 6px;
    border-bottom: 1px solid #001828;
}}
QTableWidget#MemoryTable::item:selected {{
    background-color: #08182a;
    color: {_CYAN_BRIGHT};
}}
QHeaderView::section {{
    background-color: #03030a;
    color: {_CYAN};
    border: none;
    border-bottom: 1px solid {_BORDER};
    padding: 6px;
    font-family: Consolas;
    font-size: 10px;
    letter-spacing: 1px;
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
QPushButton#RefreshBtn {{
    background-color: #03030a;
    color: {_CYAN};
    border: 1px solid {_BORDER};
    border-radius: 4px;
    font-family: Consolas;
    font-size: 10px;
    letter-spacing: 2px;
    padding: 6px 14px;
}}
QPushButton#RefreshBtn:hover {{
    border: 1px solid {_BORDER_GLOW};
    color: {_CYAN_BRIGHT};
}}
QPushButton#DeleteBtn {{
    background-color: #03030a;
    color: {_DANGER};
    border: 1px solid #3a0d18;
    border-radius: 4px;
    font-family: Consolas;
    font-size: 10px;
    letter-spacing: 2px;
    padding: 6px 14px;
}}
QPushButton#DeleteBtn:hover {{
    border: 1px solid {_DANGER_GLOW};
    color: {_DANGER_GLOW};
}}
QPushButton#DeleteBtn:disabled {{
    color: #3a4a55;
    border: 1px solid {_BORDER};
}}
QScrollBar:vertical {{
    background: #06060e; width: 3px; border-radius: 1px;
}}
QScrollBar::handle:vertical {{
    background: {_CYAN}; border-radius: 1px; min-height: 24px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
"""

_COLUMNS = ("Category", "Key", "Value", "Created", "Updated")


def _hline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setFixedHeight(1)
    f.setStyleSheet("background-color: #001828; border: none;")
    return f


def _format_ts(raw: str | None) -> str:
    """
    Best-effort human formatting of an ISO timestamp into something like
    '30 Jun 2026 10:13 PM'. Falls back to the raw string, then a
    generic placeholder — never raises.
    """
    if not raw:
        return "—"
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(raw)
        return dt.strftime("%d %b %Y %I:%M %p").lstrip("0").replace(" 0", " ")
    except Exception:
        return str(raw)


class MemoryCenter(QWidget):
    """
    Embeddable HUD-styled memory browser/manager. Reads and deletes
    through the existing memory/personal_memory.py PersonalMemory
    instance only — never writes new memory files of its own, never
    constructs a second PersonalMemory. Safe to construct even with
    memory=None or a corrupted storage/memory.json.
    """

    def __init__(self, memory=None, parent=None):
        super().__init__(parent)
        self._memory = memory
        self._all_memories_cache: list[dict] = []

        self.setObjectName("MemoryRoot")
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

        title = QLabel("MEMORY CENTER")
        title.setObjectName("SectionTitle")
        title.setFont(QFont("Consolas", 13, QFont.Weight.Bold))
        outer.addWidget(title)
        outer.addWidget(_hline())

        # ---- Search bar -------------------------------------------------
        self._search_bar = QLineEdit()
        self._search_bar.setObjectName("SearchBar")
        self._search_bar.setPlaceholderText("Search memories...")
        self._search_bar.textChanged.connect(self._on_search_changed)
        outer.addWidget(self._search_bar)

        # ---- Stats row ----------------------------------------------------
        stats_row = QHBoxLayout()
        stats_row.setSpacing(18)
        self._total_val = self._stat_block(stats_row, "TOTAL MEMORIES")
        self._categories_val = self._stat_block(stats_row, "CATEGORIES")
        self._shown_val = self._stat_block(stats_row, "SHOWN")
        stats_row.addStretch(1)
        outer.addLayout(stats_row)

        # ---- Table ----------------------------------------------------
        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setObjectName("MemoryTable")
        self._table.setHorizontalHeaderLabels(_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(False)
        self._table.setWordWrap(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        self._table.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        outer.addWidget(self._table, 1)

        self._empty_label = QLabel("No memories found.")
        self._empty_label.setObjectName("EmptyState")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.hide()
        outer.addWidget(self._empty_label)

        # ---- Action buttons --------------------------------------------
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self._refresh_btn = QPushButton("REFRESH")
        self._refresh_btn.setObjectName("RefreshBtn")
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(self._refresh_btn)

        self._delete_btn = QPushButton("DELETE SELECTED")
        self._delete_btn.setObjectName("DeleteBtn")
        self._delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_btn.setEnabled(False)
        self._delete_btn.clicked.connect(self._on_delete_selected)
        btn_row.addWidget(self._delete_btn)

        btn_row.addStretch(1)
        outer.addLayout(btn_row)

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
    # missing PersonalMemory instance must never raise out of this class.
    # ------------------------------------------------------------------

    def refresh(self):
        """Reload memories + stats from disk. Safe to call anytime."""
        memories = self._safe_get_all_memories()
        self._all_memories_cache = memories
        self._search_bar.blockSignals(True)
        self._search_bar.clear()
        self._search_bar.blockSignals(False)
        self._populate_table(memories)
        self._update_stats(memories, shown=len(memories))

    def _safe_get_all_memories(self) -> list[dict]:
        if self._memory is None:
            return []
        try:
            return self._memory.get_all_memories() or []
        except Exception as exc:
            logger.warning("MemoryCenter: get_all_memories failed: %s", exc)
            return []

    def _populate_table(self, memories: list[dict]):
        self._table.setRowCount(0)
        if not memories:
            self._table.hide()
            self._empty_label.setText("No memories found.")
            self._empty_label.show()
            self._delete_btn.setEnabled(False)
            return

        self._empty_label.hide()
        self._table.show()
        # Newest-updated first for convenience.
        ordered = sorted(
            memories, key=lambda m: str(m.get("updated_at", "")), reverse=True
        )
        self._table.setRowCount(len(ordered))
        for row, m in enumerate(ordered):
            if not isinstance(m, dict):
                continue
            values = [
                str(m.get("category", "") or "—"),
                str(m.get("key", "") or "—"),
                str(m.get("value", "") or "—"),
                _format_ts(m.get("created_at")),
                _format_ts(m.get("updated_at")),
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if col == 1:
                    # Stash the raw key on the row for delete operations.
                    item.setData(Qt.ItemDataRole.UserRole, m.get("key"))
                self._table.setItem(row, col, item)
        self._on_selection_changed()

    def _update_stats(self, memories: list[dict], shown: int):
        total = len(memories)
        try:
            categories = {
                str(m.get("category")) for m in memories
                if isinstance(m, dict) and m.get("category")
            }
            cat_count = len(categories)
        except Exception:
            cat_count = 0
        self._total_val.setText(str(total))
        self._categories_val.setText(str(cat_count))
        self._shown_val.setText(str(shown))

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def _on_search_changed(self, keyword: str):
        keyword = keyword.strip()
        if not keyword:
            self._populate_table(self._all_memories_cache)
            self._update_stats(self._all_memories_cache, shown=len(self._all_memories_cache))
            return

        if self._memory is None:
            self._table.setRowCount(0)
            self._table.hide()
            self._empty_label.setText("No memories found.")
            self._empty_label.show()
            self._delete_btn.setEnabled(False)
            return

        try:
            results = self._memory.search(keyword) or []
        except Exception as exc:
            logger.warning("MemoryCenter: search failed: %s", exc)
            results = []

        self._populate_table(results)
        self._update_stats(self._all_memories_cache, shown=len(results))

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------

    def _on_selection_changed(self):
        has_selection = bool(self._table.selectionModel() and
                              self._table.selectionModel().selectedRows())
        self._delete_btn.setEnabled(has_selection)

    def _on_delete_selected(self):
        """
        Delete every selected row from PersonalMemory, then refresh.
        Wrapped so a single bad key (or a backend that's gone away)
        can never crash the dashboard — partial failures just leave
        the remaining rows in place.
        """
        if self._memory is None:
            return
        try:
            rows = sorted(
                {idx.row() for idx in self._table.selectionModel().selectedRows()},
                reverse=True,
            )
            if not rows:
                return

            deleted = 0
            for row in rows:
                key_item = self._table.item(row, 1)
                if key_item is None:
                    continue
                key = key_item.data(Qt.ItemDataRole.UserRole)
                if not key:
                    continue
                try:
                    if self._memory.delete_memory(key):
                        deleted += 1
                except Exception as exc:
                    logger.warning(
                        "MemoryCenter: delete_memory failed for '%s': %s", key, exc
                    )
            logger.info("MemoryCenter: deleted %d memory(ies).", deleted)
        except Exception as exc:
            logger.warning("MemoryCenter: delete-selected failed: %s", exc)
        finally:
            self.refresh()


class MemoryCenterDialog(QDialog):
    """
    Thin QDialog wrapper around MemoryCenter — this is what
    dashboard.py opens from the Memory button. Non-modal by default
    so the rest of A.T.L.A.S keeps running (chat, TTS, etc.) while
    it's open.
    """

    def __init__(self, parent=None, memory=None):
        super().__init__(parent)
        self.setWindowTitle("A.T.L.A.S — Memory Center")
        self.setModal(False)
        self.resize(900, 560)
        self.setStyleSheet(f"QDialog {{ background-color: {_BG}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._panel = MemoryCenter(memory=memory, parent=self)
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
        """Re-pull memories from disk (call when re-opening the dialog)."""
        self._panel.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()