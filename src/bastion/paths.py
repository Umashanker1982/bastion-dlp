"""Where Bastion keeps its own files on this computer (never inside the install folder).

    Windows  %LOCALAPPDATA%\\Bastion\\...
    macOS    ~/Library/Application Support/Bastion  (data), ~/Library/Caches/Bastion (cache)
    Linux    ~/.local/share/bastion (data), ~/.cache/bastion (cache)

BASTION_HOME overrides both (used by tests and portable installs).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    """Logs, settings and history. Stays on this computer."""
    if home := os.environ.get("BASTION_HOME"):
        return Path(home) / "data"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Bastion" / "data"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Bastion"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "bastion"


def cache_dir() -> Path:
    """Rebuildable files (the start-up cache). Safe to delete at any time."""
    if home := os.environ.get("BASTION_HOME"):
        return Path(home) / "cache"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Bastion" / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "Bastion"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "bastion"
