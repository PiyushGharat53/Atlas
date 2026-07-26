"""
voice/settings_manager.py
--------------------------
Lightweight JSON settings persistence for A.T.L.A.S voice controls.
No Qt dependency — safe to import from any module.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULTS: dict[str, Any] = {
    "voice_index": 1,     # 0 = first system voice (often male), 1 = second (often female)
    "rate":        175,   # words per minute
    "volume":      1.0,   # 0.0 – 1.0
}

def _resolve_settings_path() -> str:
    """
    Find storage/settings.json relative to the project root.
    Tries (in order):
      1. Directory of the entry-point script (sys.argv[0]) — works when
         launched as  python main.py  from the Jarvis folder.
      2. Two levels up from this file — fallback for import-only scenarios.
    """
    import sys
    candidates = [
        os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])),
                     "storage", "settings.json"),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "storage", "settings.json"),
    ]
    # Return the first candidate whose parent directory already exists,
    # or the first candidate if none do (makedirs will create it).
    for p in candidates:
        if os.path.isdir(os.path.dirname(p)):
            return p
    return candidates[0]


_SETTINGS_PATH = _resolve_settings_path()


class SettingsManager:
    """Read/write voice settings from storage/settings.json."""

    def __init__(self, path: str = _SETTINGS_PATH):
        self._path = path
        self._data: dict[str, Any] = {}
        self._load()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get(self, key: str) -> Any:
        return self._data.get(key, _DEFAULTS.get(key))

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self._save()

    def update(self, values: dict[str, Any]) -> None:
        self._data.update(values)
        self._save()

    def all(self) -> dict[str, Any]:
        """Return a copy of all settings merged with defaults."""
        merged = dict(_DEFAULTS)
        merged.update(self._data)
        return merged

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _load(self) -> None:
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            if os.path.exists(self._path):
                with open(self._path, "r", encoding="utf-8") as fh:
                    self._data = json.load(fh)
                logger.debug("Voice settings loaded from %s", self._path)
            else:
                self._data = dict(_DEFAULTS)
                self._save()
                logger.debug("settings.json not found — created with defaults.")
        except Exception as exc:
            logger.warning("Could not load settings.json: %s — using defaults.", exc)
            self._data = dict(_DEFAULTS)

    def _save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with open(self._path, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, indent=2)
        except Exception as exc:
            logger.warning("Could not save settings.json: %s", exc)