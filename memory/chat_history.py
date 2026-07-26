"""
memory/chat_history.py
-----------------------
Phase 4.1A — Automatic Conversation History (saving).
Phase 4.1B — Conversation History Loading Backend (reading).

Creates one JSON session file per app run under storage/chats/ and
appends every chat message (user + A.T.L.A.S) to it as the conversation
happens (4.1A). Phase 4.1B adds read-only helpers on top of that same
storage layout so other code (no UI yet) can enumerate, load, and
search past sessions.

This module is intentionally dependency-free (stdlib only) and fails
silently/gracefully on any disk or parse error so it can never
destabilise the dashboard, chat panel, or any other already-working
system. Reading is lazy: session files are only opened and parsed when
their contents are actually needed (get_total_sessions() / listing
filenames never parses JSON bodies).

Public API
----------
Writing (4.1A, unchanged):
    ChatHistory()                  -- create/open a new session at startup
    ChatHistory.log_user(text)     -- record a message from Hydra (the user)
    ChatHistory.log_atlas(text)    -- record a message from A.T.L.A.S

Reading (4.1B, new):
    ChatHistory.get_all_sessions()   -- list of {filename, created_at, message_count}
    ChatHistory.get_total_sessions() -- int count of session files on disk
    ChatHistory.get_last_session()   -- full contents of the most recent session, or None
    ChatHistory.load_session(name)   -- full contents of a specific session file, or None
    ChatHistory.search(keyword)      -- sessions/messages containing the keyword
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# storage/chats/  (relative to project root, same convention as
# storage/settings.json already used elsewhere in the project)
_STORAGE_DIR = Path(__file__).resolve().parent.parent / "storage" / "chats"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _session_filename(created_at: datetime) -> str:
    # e.g. 2026-06-30_22-15-12.json
    return created_at.strftime("%Y-%m-%d_%H-%M-%S") + ".json"


def _list_session_paths() -> list[Path]:
    """
    Lazily enumerate session files on disk, oldest -> newest.

    Filenames are timestamp-formatted (see _session_filename), so a
    plain lexicographic sort already yields chronological order. This
    never opens/parses any file — safe to call cheaply and often.
    Returns [] if the storage directory doesn't exist yet (e.g. first
    run, or 4.1A never created a session for some reason).
    """
    try:
        if not _STORAGE_DIR.is_dir():
            return []
        return sorted(_STORAGE_DIR.glob("*.json"), key=lambda p: p.name)
    except Exception as exc:
        logger.warning("ChatHistory: could not list sessions: %s", exc)
        return []


def _safe_load_session(path: Path) -> dict | None:
    """
    Load and lightly validate one session JSON file. Returns None
    (never raises) if the file is missing, unreadable, not valid JSON,
    or doesn't look like a session — callers must treat None as
    "skip this one" rather than a fatal error, so a single corrupted
    file can never break enumeration/search of the rest.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or "messages" not in data:
            logger.warning("ChatHistory: %s is not a valid session file.", path.name)
            return None
        data.setdefault("session_id", None)
        data.setdefault("created_at", None)
        if not isinstance(data.get("messages"), list):
            data["messages"] = []
        return data
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("ChatHistory: failed to load %s: %s", path.name, exc)
        return None


def _resolve_session_path(filename: str) -> Path | None:
    """
    Turn a bare filename (e.g. "2026-06-30_22-15-12.json") into a path
    inside _STORAGE_DIR, rejecting anything that tries to escape that
    directory (path separators, "..", absolute paths, etc.). Returns
    None on any suspicious or non-existent input instead of raising.
    """
    try:
        if not filename or "/" in filename or "\\" in filename:
            return None
        candidate = (_STORAGE_DIR / filename).resolve()
        if candidate.parent != _STORAGE_DIR.resolve():
            return None
        if not candidate.is_file():
            return None
        return candidate
    except Exception as exc:
        logger.warning("ChatHistory: could not resolve session filename '%s': %s",
                       filename, exc)
        return None


class ChatHistory:
    """
    One instance == one session. Create it once at dashboard startup and
    call log_user()/log_atlas() whenever ChatPanel.add_user_message() /
    add_atlas_message() are invoked.

    Every call writes the full session file back to disk immediately
    (simple, crash-safe, no buffering) since chat volume is low and
    this is a desktop app, not a high-throughput service.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._enabled = True

        created_at = datetime.now()
        self.session_id = str(uuid.uuid4())
        self.created_at = created_at.isoformat(timespec="seconds")
        self._messages: list[dict] = []

        try:
            _STORAGE_DIR.mkdir(parents=True, exist_ok=True)
            self._path = _STORAGE_DIR / _session_filename(created_at)
            self._flush()
            logger.info("ChatHistory session started: %s", self._path.name)
        except Exception as exc:
            # Never let history failures take down the app.
            self._enabled = False
            self._path = None
            logger.warning("ChatHistory disabled (could not init storage): %s", exc)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def log_user(self, message: str) -> None:
        """Record a message from Hydra (the user)."""
        self._log("Hydra", message)

    def log_atlas(self, message: str) -> None:
        """Record a message from A.T.L.A.S."""
        self._log("Atlas", message)

    # ------------------------------------------------------------------
    # Public API — Phase 4.1B (reading)
    # ------------------------------------------------------------------

    def get_all_sessions(self) -> list[dict]:
        """
        List every session found on disk, oldest -> newest.

        Returns
        -------
        [
            {"filename": "2026-06-30_22-15-12.json",
             "created_at": "2026-06-30T22:15:12",
             "message_count": 7},
            ...
        ]

        Corrupted/unreadable session files are silently skipped (never
        raises). This does open and parse every file once (to report
        created_at / message_count), but that's fine at "hundreds of
        sessions, desktop app" scale per the spec.
        """
        sessions = []
        for path in _list_session_paths():
            data = _safe_load_session(path)
            if data is None:
                continue
            sessions.append({
                "filename":      path.name,
                "created_at":    data.get("created_at"),
                "message_count": len(data.get("messages", [])),
            })
        return sessions

    def get_total_sessions(self) -> int:
        """
        Count of session files on disk. Pure lazy file-listing — does
        NOT open/parse any JSON, so this is cheap even with hundreds
        of sessions.
        """
        return len(_list_session_paths())

    def get_last_session(self) -> dict | None:
        """
        Full contents of the most recently created session on disk
        (by filename, which is timestamp-formatted), or None if there
        are no sessions yet or the newest file can't be read.

        Returns
        -------
        {"filename": "...", "session_id": "...", "created_at": "...",
         "messages": [...]}
        or None
        """
        paths = _list_session_paths()
        if not paths:
            return None
        latest = paths[-1]
        data = _safe_load_session(latest)
        if data is None:
            return None
        return {**data, "filename": latest.name}

    def load_session(self, filename: str) -> dict | None:
        """
        Load one specific session by filename (as returned from
        get_all_sessions()/get_last_session()). Returns the full JSON
        contents, or None if the filename is missing, invalid, escapes
        storage/chats/, or the file is corrupted.
        """
        path = _resolve_session_path(filename)
        if path is None:
            return None
        data = _safe_load_session(path)
        if data is None:
            return None
        return {**data, "filename": path.name}

    def search(self, keyword: str) -> list[dict]:
        """
        Case-insensitive substring search over every message in every
        session on disk.

        Returns
        -------
        [
            {"filename": "...", "created_at": "...",
             "matches": [{"timestamp": "...", "sender": "...",
                          "message": "..."}, ...]},
            ...
        ]
        Sessions with no matching messages are omitted. An empty/blank
        keyword returns [] rather than every session.
        """
        if not keyword or not keyword.strip():
            return []
        needle = keyword.lower()

        results = []
        for path in _list_session_paths():
            data = _safe_load_session(path)
            if data is None:
                continue
            matches = [
                m for m in data.get("messages", [])
                if isinstance(m, dict) and needle in str(m.get("message", "")).lower()
            ]
            if matches:
                results.append({
                    "filename":   path.name,
                    "created_at": data.get("created_at"),
                    "matches":    matches,
                })
        return results

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _log(self, sender: str, message: str) -> None:
        if not self._enabled or not message:
            return
        try:
            with self._lock:
                self._messages.append({
                    "timestamp": _now_iso(),
                    "sender": sender,
                    "message": message,
                })
                self._flush()
        except Exception as exc:
            logger.warning("ChatHistory failed to log message: %s", exc)

    def _flush(self) -> None:
        """Write current session to disk."""
        data = {
            "session_id": self.session_id,
            "created_at": self.created_at,
            "messages": self._messages,
        }

        with open(self._path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)