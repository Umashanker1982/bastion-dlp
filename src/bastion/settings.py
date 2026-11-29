"""App settings, stored as JSON in the user's data folder (never in the install folder).

Unknown or invalid values fall back to the defaults, so a damaged settings file can
never stop the app from starting.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "keep_history": True,
    "vault_enabled": True,       # used only when the computer can verify its owner
    "lock_minutes": 5,           # lock the window after this many idle minutes (0 = never)
    "theme": "auto",             # auto | light | dark
}
LOCK_CHOICES = (0, 1, 2, 5, 10, 15, 30)
_lock = threading.Lock()


def path() -> Path:
    from bastion.paths import data_dir

    return data_dir() / "settings.json"


def load() -> dict[str, Any]:
    try:
        raw = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    out = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key, default in DEFAULTS.items():
            if key in raw and isinstance(raw[key], type(default)):
                out[key] = raw[key]
    if out["lock_minutes"] not in LOCK_CHOICES:
        out["lock_minutes"] = DEFAULTS["lock_minutes"]
    if out["theme"] not in ("auto", "light", "dark"):
        out["theme"] = "auto"
    return out


def get(key: str) -> Any:
    return load()[key]


def update(**changes: Any) -> dict[str, Any]:
    with _lock:
        current = load()
        for key, value in changes.items():
            if key in DEFAULTS and isinstance(value, type(DEFAULTS[key])):
                current[key] = value
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(current, indent=2) + "\n")
        os.replace(tmp, p)
    return load()
