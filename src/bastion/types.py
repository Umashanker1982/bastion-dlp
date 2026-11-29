"""Core data types shared by every part of Bastion."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Label(str, Enum):
    """Redaction categories from the brief. The value is what appears in brackets."""

    NAME = "NAME"
    ADDRESS = "ADDRESS"
    CLIENT_NAME = "CLIENT_NAME"
    COMPANY_INFO = "COMPANY_INFO"
    DOB = "DOB"
    SENSITIVE_INFO = "SENSITIVE_INFO"

    @property
    def tag(self) -> str:
        return f"[{self.value}]"


@dataclass(frozen=True, slots=True)
class Span:
    """One detected piece of sensitive text: text[start:end]."""

    start: int
    end: int
    label: Label
    source: str          # which detector found it, e.g. "pattern.us_street"
    confidence: float    # 0.0 to 1.0
    reason: str          # short human explanation, shown in the UI on hover

    def __post_init__(self) -> None:
        if not (0 <= self.start < self.end):
            raise ValueError(f"invalid span bounds: {self.start}..{self.end}")
        if not (0.0 <= self.confidence <= 1.0):
            raise ValueError(f"confidence out of range: {self.confidence}")

    @property
    def length(self) -> int:
        return self.end - self.start

    def overlaps(self, other: Span) -> bool:
        return self.start < other.end and other.start < self.end
