"""Local history of exported redactions (copied or saved), on this computer only.

Privacy rules:
* Only the REDACTED text is stored, never the original.
* File names are not stored (they often contain names): only the file type.
* Entries are saved only when the user copies or saves a result, not while typing.
* The newest MAX_ENTRIES are kept; the user can switch history off and clear it.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

MAX_ENTRIES = 50
MAX_TEXT = 20_000  # characters of redacted text kept per entry

_lock = threading.Lock()


def _dir() -> Path:
    from bastion.paths import data_dir

    return data_dir()


def history_path() -> Path:
    return _dir() / "history.jsonl"


def settings_path() -> Path:
    return _dir() / "settings.json"


def _read_settings() -> dict[str, Any]:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def enabled() -> bool:
    return bool(_read_settings().get("keep_history", True))


def set_enabled(on: bool) -> None:
    s = _read_settings()
    s["keep_history"] = bool(on)
    _write_atomic(settings_path(), json.dumps(s, indent=2))


def _write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    os.replace(tmp, path)


def entries() -> list[dict[str, Any]]:
    """Newest first."""
    try:
        lines = history_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out[::-1]


def add(redacted: str, *, action: str, source: str, words: int, found: int,
        counts: dict[str, int], elapsed_ms: float) -> dict[str, Any] | None:
    if not enabled() or not redacted.strip():
        return None
    entry = {
        "id": f"{time.time_ns():x}",
        "time": time.strftime("%Y-%m-%d %H:%M"),
        "action": action,            # "copied" or "saved"
        "source": source,            # "typed", "docx file", "pdf file", ...
        "words": words, "found": found, "counts": counts, "elapsed_ms": round(elapsed_ms, 2),
        "redacted": redacted[:MAX_TEXT], "truncated": len(redacted) > MAX_TEXT,
    }
    with _lock:
        keep = entries()[::-1][-(MAX_ENTRIES - 1):] + [entry]
        _write_atomic(history_path(), "".join(json.dumps(e) + "\n" for e in keep))
    return entry


def clear() -> None:
    with _lock:
        try:
            history_path().unlink()
        except FileNotFoundError:
            pass
