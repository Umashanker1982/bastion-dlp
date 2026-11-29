"""The public entry point: redact(text) -> redacted text.

Phase 1 only sets up the shape of the API. Detection arrives in phases 2 to 4.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RedactionResult:
    text: str                                   # the redacted text
    spans: list = field(default_factory=list)   # what was found (filled from phase 2)
    elapsed_ms: float = 0.0                     # how long it took


def redact(text: str) -> str:
    """Return `text` with sensitive spans replaced by [CATEGORY] labels."""
    return redact_detailed(text).text


def redact_detailed(text: str) -> RedactionResult:
    """Like redact(), but also returns what was found and the time taken."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    import time

    start = time.perf_counter()
    result = text  # nothing is detected yet (phase 1)
    return RedactionResult(text=result, elapsed_ms=(time.perf_counter() - start) * 1000)
