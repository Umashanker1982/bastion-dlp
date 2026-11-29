"""The engine: runs every detector, resolves overlaps, and replaces spans with labels.

Each stage is timed in nanoseconds and reported, so every result carries a
per-stage speed breakdown. Phase 4 replaces `resolve` with the full judge.

Detectors (in order): patterns (shapes), gazetteer (name and place lists),
companies (company list), ner (spaCy model, used when installed).
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from bastion import gazetteer as gz

from bastion.detectors import Detector
from bastion.detectors.companies import CompanyDetector
from bastion.detectors.gazetteer import GazetteerDetector
from bastion.detectors.ner import SpacyDetector, load_model
from bastion.detectors.patterns import PatternDetector
from bastion.types import Span

# Candidates below this confidence are dropped (phase 4 adds context to rescue them).
MIN_CONFIDENCE = 0.5


@dataclass
class RedactionResult:
    text: str                                              # the redacted text
    spans: list[Span] = field(default_factory=list)       # what was redacted, in text order
    timings_ms: dict[str, float] = field(default_factory=dict)  # per stage
    elapsed_ms: float = 0.0                                # total


def resolve(candidates: list[Span], min_confidence: float = MIN_CONFIDENCE) -> list[Span]:
    """Pick a non-overlapping set: longer spans win, then higher confidence.

    Deterministic: ties are broken by position and detector name.
    """
    kept = [s for s in candidates if s.confidence >= min_confidence]
    ordered = sorted(kept, key=lambda s: (-s.length, -s.confidence, s.start, s.source))
    chosen: list[Span] = []
    for span in ordered:
        if not any(span.overlaps(c) for c in chosen):
            chosen.append(span)
    return sorted(chosen, key=lambda s: s.start)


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


def drop_safe(text: str, candidates: list[Span], is_safe: Callable[[str], bool],
              safe_spans: list[tuple[int, int]] | None = None) -> list[Span]:
    """Remove list and model guesses that are a job title, business or tech term
    ("Customer Success", "QBR", "Main Conference Room"), or lie inside one
    ("Azure Kubernetes" inside "Azure Kubernetes Service"). Pattern matches are
    kept: their shape is the evidence."""
    def inside_safe(s: Span) -> bool:
        return any(a <= s.start and s.end <= b for a, b in safe_spans or ())

    return [s for s in candidates
            if s.source.startswith("pattern.") or not (is_safe(text[s.start:s.end]) or inside_safe(s))]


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
        safe = drop_safe(text, candidates, self.gz.is_safe_phrase, self.gz.safe_spans(text))
        spans = resolve(safe)
        timings["resolve"] = (time.perf_counter_ns() - t) / 1e6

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
