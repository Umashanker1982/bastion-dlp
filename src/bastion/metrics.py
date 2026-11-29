"""Local health numbers: how many redactions, how fast, any errors. Never sent anywhere.

Kept in memory and saved to the data folder now and then, so the Settings panel can show
a small health report and the support report can include it (numbers only, no text).
"""
from __future__ import annotations

import json
import math
import threading
import time
from collections import deque
from typing import Any

_lock = threading.Lock()
_state: dict[str, Any] = {"redactions": 0, "words": 0, "items": 0, "total_ms": 0.0, "max_ms": 0.0,
                          "since": time.strftime("%Y-%m-%d %H:%M"), "errors": 0}
_recent: deque[float] = deque(maxlen=200)
_errors: deque[str] = deque(maxlen=10)


def record(elapsed_ms: float, words: int, items: int) -> None:
    with _lock:
        _state["redactions"] += 1
        _state["words"] += words
        _state["items"] += items
        _state["total_ms"] += elapsed_ms
        _state["max_ms"] = max(_state["max_ms"], elapsed_ms)
        _recent.append(elapsed_ms)


def error(message: str) -> None:
    """Record an error message. Callers pass it through the redaction engine first."""
    with _lock:
        _state["errors"] += 1
        _errors.append(f"{time.strftime('%H:%M:%S')} {message[:300]}")


def snapshot() -> dict[str, Any]:
    with _lock:
        recent = sorted(_recent)
        n = _state["redactions"]
        return {
            **_state,
            "avg_ms": round(_state["total_ms"] / n, 2) if n else 0.0,
            # nearest-rank percentile: the smallest value that at least 95% of runs are within
            "p95_ms": round(recent[max(0, math.ceil(0.95 * len(recent)) - 1)], 2) if recent else 0.0,
            "max_ms": round(_state["max_ms"], 2),
            "total_ms": round(_state["total_ms"], 1),
            "recent_errors": list(_errors),
        }


def save() -> None:
    try:
        from bastion.paths import data_dir

        p = data_dir() / "health.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(snapshot(), indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def reset() -> None:
    with _lock:
        _state.update(redactions=0, words=0, items=0, total_ms=0.0, max_ms=0.0, errors=0,
                      since=time.strftime("%Y-%m-%d %H:%M"))
        _recent.clear()
        _errors.clear()
