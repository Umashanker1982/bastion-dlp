"""Detectors find candidate spans. Each one is good at one kind of evidence."""
from __future__ import annotations

from typing import Protocol

from bastion.types import Span


class Detector(Protocol):
    name: str

    def detect(self, text: str) -> list[Span]: ...
