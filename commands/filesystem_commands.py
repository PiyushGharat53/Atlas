"""
commands/filesystem_commands.py
----------------------------------
Phase 5.4 — File Manager: create/delete/rename/copy/move folders and
files, plus a recursive filename search, all in natural language.

Supported patterns
-------------------
Folders:
    create folder called <name> / create a folder named <name> /
    make folder <name> / make directory <name>
    delete folder <name>
    rename folder <old> to <new>
    open folder <name>

Files:
    create file <name>
    delete file <name>
    rename file <old> to <new>
    copy file <source> to <destination>
    move file <source> to <destination>

Search:
    find file <filename> / search for file <filename> /
    locate file <filename>
    (scans the user's home directory tree; returns the full path if
    found)

Design notes
------------
- stdlib only: os, pathlib, shutil, subprocess, logging.
- A bare (non-absolute) name is resolved relative to the user's home
  directory, matching the "search starts in the home directory"
  requirement and keeping behaviour predictable and consistent
  across every command in this module.
- Destructive operations (delete) refuse to touch the home directory
  itself or a filesystem root, so a mis-parsed command can't wipe out
  the user's whole home folder or a drive root.
- Every public entry point (`match`) and every private helper is
  wrapped in try/except; nothing here ever raises out to
  CommandRouter. Failures are logged and turned into a friendly
  spoken response instead, per the standard error messages requested
  ("I couldn't find that file.", "Folder already exists.", etc).
"""

from __future__ import annotations

import logging
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

_HOME = Path.home()


# ------------------------------------------------------------------
# Regex patterns — each captures the natural-language argument(s).
# ------------------------------------------------------------------

_FOLDER_CREATE_RE = re.compile(
    r"^(?:create(?: a)? folder(?: called| named)?|make (?:folder|directory))\s+(.+)$"
)
_FOLDER_DELETE_RE = re.compile(r"^(?:delete|remove) folder (.+)$")
_FOLDER_RENAME_RE = re.compile(r"^rename folder (.+?) to (.+)$")
_FOLDER_OPEN_RE = re.compile(r"^open folder (.+)$")

_FILE_CREATE_RE = re.compile(r"^create(?: a)? file (.+)$")
_FILE_DELETE_RE = re.compile(r"^(?:delete|remove) file (.+)$")
_FILE_RENAME_RE = re.compile(r"^rename file (.+?) to (.+)$")
_FILE_COPY_RE = re.compile(r"^copy file (.+?) to (.+)$")
_FILE_MOVE_RE = re.compile(r"^move file (.+?) to (.+)$")

_SEARCH_RE = re.compile(r"^(?:find|search for|locate) file (.+)$")

# Safety cap on how many files a single search will scan before
# giving up — protects against a pathologically large home directory
# hanging the chat pipeline.
_MAX_SEARCH_SCAN = 200_000


# ------------------------------------------------------------------
# Path resolution + safety helpers
# ------------------------------------------------------------------

def _resolve(name: str) -> Path:
    """
    Resolve a spoken name into a Path. Absolute paths are used as-is;
    bare names are resolved relative to the user's home directory, so
    "College" means "~/College" and "Notes/todo.txt" means
    "~/Notes/todo.txt".
    """
    cleaned = name.strip().strip('"').strip("'")
    p = Path(cleaned).expanduser()
    if not p.is_absolute():
        p = _HOME / p
    return p


def _is_protected_path(path: Path) -> bool:
    """
    True if deleting `path` would remove the home directory itself or
    a filesystem root — refused unconditionally regardless of what
    the user said, since that can never be the intended target of a
    "delete folder X" / "delete file X" command.
    """
    try:
        resolved = path.resolve()
    except Exception:
        # If we can't even resolve it, treat it as protected — err on
        # the side of refusing rather than guessing.
        return True

    try:
        home_resolved = _HOME.resolve()
    except Exception:
        home_resolved = _HOME

    if resolved == home_resolved:
        return True
    if resolved == resolved.parent:  # filesystem root, e.g. "/" or "C:\\"
        return True
    return False


# ------------------------------------------------------------------
# Folder operations
# ------------------------------------------------------------------

def _create_folder(name: str) -> str:
    try:
        path = _resolve(name)
        if path.exists():
            return "Folder already exists."
        path.mkdir(parents=True, exist_ok=False)
        return f"Folder '{path.name}' created."
    except FileExistsError:
        return "Folder already exists."
    except Exception as exc:
        logger.warning("filesystem_commands: create folder '%s' failed: %s", name, exc)
        return "I couldn't create that folder."


def _delete_folder(name: str) -> str:
    try:
        path = _resolve(name)
        if not path.exists():
            return "I couldn't find that folder."
        if not path.is_dir():
            return "That's not a folder."
        if _is_protected_path(path):
            logger.warning("filesystem_commands: refused to delete protected path %s", path)
            return "I can't delete that folder for safety reasons."
        shutil.rmtree(path)
        return f"Folder '{path.name}' deleted."
    except Exception as exc:
        logger.warning("filesystem_commands: delete folder '%s' failed: %s", name, exc)
        return "I couldn't delete that item."


def _rename_folder(old_name: str, new_name: str) -> str:
    try:
        old_path = _resolve(old_name)
        new_path = _resolve(new_name)
        if not old_path.exists():
            return "I couldn't find that folder."
        if not old_path.is_dir():
            return "That's not a folder."
        if new_path.exists():
            return "A folder with that name already exists."
        old_path.rename(new_path)
        return f"Folder renamed to '{new_path.name}'."
    except Exception as exc:
        logger.warning("filesystem_commands: rename folder '%s' -> '%s' failed: %s",
                        old_name, new_name, exc)
        return "I couldn't rename that folder."


def _open_folder(name: str) -> str:
    try:
        path = _resolve(name)
        if not path.exists() or not path.is_dir():
            return "I couldn't find that folder."

        if hasattr(os, "startfile"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            opener = "open" if platform.system() == "Darwin" else "xdg-open"
            subprocess.Popen([opener, str(path)])
        return f"Opening {path.name}."
    except Exception as exc:
        logger.warning("filesystem_commands: open folder '%s' failed: %s", name, exc)
        return "I couldn't open that folder."


# ------------------------------------------------------------------
# File operations
# ------------------------------------------------------------------

def _create_file(name: str) -> str:
    try:
        path = _resolve(name)
        if path.exists():
            return "File already exists."
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=False)
        return f"File '{path.name}' created."
    except FileExistsError:
        return "File already exists."
    except Exception as exc:
        logger.warning("filesystem_commands: create file '%s' failed: %s", name, exc)
        return "I couldn't create that file."


def _delete_file(name: str) -> str:
    try:
        path = _resolve(name)
        if not path.exists():
            return "I couldn't find that file."
        if not path.is_file():
            return "That's not a file."
        if _is_protected_path(path):
            logger.warning("filesystem_commands: refused to delete protected path %s", path)
            return "I can't delete that file for safety reasons."
        path.unlink()
        return f"File '{path.name}' deleted."
    except Exception as exc:
        logger.warning("filesystem_commands: delete file '%s' failed: %s", name, exc)
        return "I couldn't delete that item."


def _rename_file(old_name: str, new_name: str) -> str:
    try:
        old_path = _resolve(old_name)
        new_path = _resolve(new_name)
        if not old_path.exists():
            return "I couldn't find that file."
        if not old_path.is_file():
            return "That's not a file."
        if new_path.exists():
            return "A file with that name already exists."
        old_path.rename(new_path)
        return f"File renamed to '{new_path.name}'."
    except Exception as exc:
        logger.warning("filesystem_commands: rename file '%s' -> '%s' failed: %s",
                        old_name, new_name, exc)
        return "I couldn't rename that file."


def _copy_file(src_name: str, dst_name: str) -> str:
    try:
        src = _resolve(src_name)
        dst = _resolve(dst_name)
        if not src.exists():
            return "I couldn't find that file."
        if not src.is_file():
            return "That's not a file."
        if dst.is_dir():
            dst = dst / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))
        return f"File copied to '{dst.name}'."
    except Exception as exc:
        logger.warning("filesystem_commands: copy file '%s' -> '%s' failed: %s",
                        src_name, dst_name, exc)
        return "I couldn't copy that file."


def _move_file(src_name: str, dst_name: str) -> str:
    try:
        src = _resolve(src_name)
        dst = _resolve(dst_name)
        if not src.exists():
            return "I couldn't find that file."
        if not src.is_file():
            return "That's not a file."
        if dst.is_dir():
            dst = dst / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return f"File moved to '{dst.name}'."
    except Exception as exc:
        logger.warning("filesystem_commands: move file '%s' -> '%s' failed: %s",
                        src_name, dst_name, exc)
        return "I couldn't move that file."


# ------------------------------------------------------------------
# Search
# ------------------------------------------------------------------

def _find_file(filename: str) -> str:
    try:
        target = filename.strip().strip('"').strip("'").lower()
        if not target:
            return "I couldn't find that file."

        scanned = 0
        for root, _dirs, files in os.walk(_HOME):
            for fname in files:
                scanned += 1
                if scanned > _MAX_SEARCH_SCAN:
                    logger.warning(
                        "filesystem_commands: search for '%s' aborted after scanning %d files.",
                        filename, _MAX_SEARCH_SCAN,
                    )
                    return "I couldn't find that file."
                if fname.lower() == target:
                    full_path = Path(root) / fname
                    return f"Found it: {full_path}"

        return "I couldn't find that file."
    except Exception as exc:
        logger.warning("filesystem_commands: search for '%s' failed: %s", filename, exc)
        return "I couldn't find that file."


# ------------------------------------------------------------------
# Public entry point
# ------------------------------------------------------------------

def match(text: str) -> str | None:
    """
    `text` arrives already stripped + lowercased by CommandRouter.
    Returns a spoken confirmation (or friendly failure message) if a
    filesystem command matched, else None. Never raises.
    """
    try:
        m = _FOLDER_CREATE_RE.match(text)
        if m:
            return _create_folder(m.group(1).strip())

        m = _FOLDER_RENAME_RE.match(text)
        if m:
            return _rename_folder(m.group(1).strip(), m.group(2).strip())

        m = _FOLDER_DELETE_RE.match(text)
        if m:
            return _delete_folder(m.group(1).strip())

        m = _FOLDER_OPEN_RE.match(text)
        if m:
            return _open_folder(m.group(1).strip())

        m = _FILE_RENAME_RE.match(text)
        if m:
            return _rename_file(m.group(1).strip(), m.group(2).strip())

        m = _FILE_COPY_RE.match(text)
        if m:
            return _copy_file(m.group(1).strip(), m.group(2).strip())

        m = _FILE_MOVE_RE.match(text)
        if m:
            return _move_file(m.group(1).strip(), m.group(2).strip())

        m = _FILE_CREATE_RE.match(text)
        if m:
            return _create_file(m.group(1).strip())

        m = _FILE_DELETE_RE.match(text)
        if m:
            return _delete_file(m.group(1).strip())

        m = _SEARCH_RE.match(text)
        if m:
            return _find_file(m.group(1).strip())
    except Exception as exc:
        logger.warning("filesystem_commands: match() failed: %s", exc)
        return "I couldn't process that file command."

    return None