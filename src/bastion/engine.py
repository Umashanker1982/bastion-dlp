"""The engine: runs every detector, resolves overlaps, and replaces spans with labels.

Each stage is timed in nanoseconds and reported, so every result carries a
per-stage speed breakdown. The judge (judge.py) weighs the candidates in context.

Detectors (in order): patterns (shapes), gazetteer (name and place lists),
companies (company list), ner (spaCy model, used when installed).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from bastion import gazetteer as gz
from bastion.detectors import Detector
from bastion.detectors.companies import CompanyDetector
from bastion.detectors.gazetteer import GazetteerDetector
from bastion.detectors.ner import SpacyDetector, load_model
from bastion.detectors.patterns import PatternDetector
from bastion.judge import MIN_CONFIDENCE, drop_safe, judge, resolve  # noqa: F401  (re-exported)
from bastion.types import Span


@dataclass
class RedactionResult:
    text: str                                              # the redacted text
    spans: list[Span] = field(default_factory=list)       # what was redacted, in text order
    timings_ms: dict[str, float] = field(default_factory=dict)  # per stage
    elapsed_ms: float = 0.0                                # total


def apply(text: str, spans: list[Span]) -> str:
    """Replace each span with its [LABEL], working from the end so positions stay valid."""
    out = text
    for span in sorted(spans, key=lambda s: s.start, reverse=True):
        out = out[: span.start] + span.label.tag + out[span.end :]
    return out


def default_detectors() -> list[Detector]:
    detectors: list[Detector] = [PatternDetector(), GazetteerDetector(), CompanyDetector()]
    nlp = load_model()
    if nlp is not None:
        detectors.append(SpacyDetector(nlp))
    return detectors


class Engine:
    def __init__(self, detectors: list[Detector] | None = None,
                 gazetteer: gz.Gazetteer | None = None) -> None:
        self.detectors: list[Detector] = detectors if detectors is not None else default_detectors()
        self.gz = gazetteer if gazetteer is not None else gz.default()

    @property
    def detector_names(self) -> list[str]:
        return [d.name for d in self.detectors]

    def run(self, text: str) -> RedactionResult:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        timings: dict[str, float] = {}
        t_total = time.perf_counter_ns()

        candidates: list[Span] = []
        for det in self.detectors:
            t = time.perf_counter_ns()
            candidates.extend(det.detect(text))
            timings[det.name] = (time.perf_counter_ns() - t) / 1e6

        t = time.perf_counter_ns()
        spans = judge(text, candidates, self.gz)
        timings["judge"] = (time.perf_counter_ns() - t) / 1e6

        t = time.perf_counter_ns()
        redacted = apply(text, spans)
        timings["apply"] = (time.perf_counter_ns() - t) / 1e6

        return RedactionResult(redacted, spans, timings, (time.perf_counter_ns() - t_total) / 1e6)


_default_engine: Engine | None = None


def default_engine() -> Engine:
    """The shared engine, built once and reused (keeps everything warm)."""
    global _default_engine
    if _default_engine is None:
        _default_engine = Engine()
    return _default_engine
