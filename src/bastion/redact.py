"""Public API: redact(text) -> redacted text."""
from __future__ import annotations

from bastion.engine import RedactionResult, default_engine


def redact(text: str) -> str:
    """Return `text` with sensitive spans replaced by [CATEGORY] labels."""
    return default_engine().run(text).text


def redact_detailed(text: str) -> RedactionResult:
    """Like redact(), but also returns the spans found and per-stage timings."""
    return default_engine().run(text)


__all__ = ["RedactionResult", "redact", "redact_detailed"]
