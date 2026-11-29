"""The methods the app window can call (window.pywebview.api.<name> in JavaScript).

Every method returns plain JSON-friendly data. The window never receives offsets into
the text (JavaScript counts characters differently from Python for emoji); it gets
ready-made segments: plain text pieces and redaction chips.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from bastion import __version__, guard
from bastion.types import Span

LIMIT_MS = 1000.0
MAX_CHARS = 1_000_000  # about 150,000 words: beyond this the app asks to use a file instead


def _segments(text: str, spans: list[Span]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    pos = 0
    for s in spans:
        if s.start > pos:
            out.append({"t": text[pos:s.start]})
        out.append({"label": s.label.value, "orig": text[s.start:s.end], "source": s.source,
                    "confidence": round(s.confidence, 2), "reason": s.reason})
        pos = s.end
    if pos < len(text):
        out.append({"t": text[pos:]})
    return out


class Api:
    """Exposed to JavaScript. pywebview calls these from its own threads, so the
    engine is used under a lock (one redaction at a time; each takes milliseconds)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._engine: Any = None
        self._ready = threading.Event()
        self._error: str | None = None
        self._started = time.perf_counter()
        self._ready_ms: float | None = None

    # ------------------------------------------------------------------ start-up
    def start_loading(self) -> None:
        """Load lists and model in the background; the window opens immediately."""
        threading.Thread(target=self._load, name="bastion-load", daemon=True).start()

    def _load(self) -> None:
        try:
            from bastion.engine import default_engine

            self._engine = default_engine()
            self._ready_ms = (time.perf_counter() - self._started) * 1000
        except Exception as exc:  # noqa: BLE001  (shown in the window, not a crash)
            self._error = f"{type(exc).__name__}: {exc}"
        finally:
            self._ready.set()

    def status(self) -> dict[str, Any]:
        from bastion import gazetteer

        ready = self._ready.is_set() and self._engine is not None
        return {
            "version": __version__,
            "ready": ready,
            "error": self._error,
            "ready_ms": round(self._ready_ms) if self._ready_ms else None,
            "detectors": self._engine.detector_names if ready else [],
            "lists": gazetteer.default().sizes if ready else {},
            "lists_from": gazetteer.load_source,
            "guard_armed": guard.is_armed(),
            "guard_blocked": len(guard.blocked_attempts()),
            "limit_ms": LIMIT_MS,
        }

    # ------------------------------------------------------------------ redaction
    def redact(self, text: str, request_id: int = 0) -> dict[str, Any]:
        """Redact one text. request_id comes back unchanged, so the window can ignore
        answers to keystrokes that have since been overtaken by newer ones."""
        if not isinstance(text, str):
            return {"request_id": request_id, "error": "Text expected"}
        if len(text) > MAX_CHARS:
            return {"request_id": request_id, "error": f"Text too long ({len(text):,} characters). "
                    f"Use a file for anything over {MAX_CHARS:,} characters."}
        self._ready.wait()
        if self._engine is None:
            return {"request_id": request_id, "error": self._error or "Engine not available"}
        with self._lock:
            result = self._engine.run(text)
        counts: dict[str, int] = {}
        for s in result.spans:
            counts[s.label.value] = counts.get(s.label.value, 0) + 1
        words = len(text.split())
        return {
            "request_id": request_id,
            "redacted": result.text,
            "segments": _segments(text, result.spans),
            "counts": counts,
            "found": len(result.spans),
            "words": words,
            "elapsed_ms": round(result.elapsed_ms, 2),
            "timings_ms": {k: round(v, 3) for k, v in result.timings_ms.items()},
            "limit_ms": LIMIT_MS,
            # how many times faster than the brief's limit per 500 words (the window shows
            # it only for texts of 500+ words, where the scaling is fair)
            "times_faster": round(LIMIT_MS / max(result.elapsed_ms * 500 / max(words, 1), 0.01))
            if words else None,
        }

    def sample(self) -> str:
        from bastion.cli import SAMPLE

        return SAMPLE

    # ------------------------------------------------------------------ offline guard
    def guard_test(self) -> dict[str, Any]:
        results = guard.self_test()
        return {
            "passed": all(r.blocked for r in results),
            "checks": [{"name": r.name, "target": r.target, "blocked": r.blocked, "detail": r.detail,
                        "ms": r.ms} for r in results],
            "log": str(guard.default_log_path()),
            "blocked_total": len(guard.blocked_attempts()),
        }
