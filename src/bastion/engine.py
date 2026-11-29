"""The engine: runs every detector, resolves overlaps, and replaces spans with labels.

Each stage is timed in nanoseconds and reported, so every result carries a
per-stage speed breakdown. The judge (judge.py) weighs the candidates in context.

Detectors (in order): patterns (shapes), gazetteer (name and place lists),
companies (company list), lowercase (lists, for text typed in lower case), ner (spaCy model, used when installed).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field, replace

from bastion import gazetteer as gz
from bastion.detectors import Detector
from bastion.detectors.companies import CompanyDetector
from bastion.detectors.gazetteer import GazetteerDetector
from bastion.detectors.lowercase import LowercaseDetector
from bastion.detectors.ner import SpacyDetector, load_model
from bastion.detectors.patterns import PatternDetector
from bastion.judge import MIN_CONFIDENCE, drop_safe, judge, resolve  # noqa: F401  (re-exported)
from bastion.types import Span


LONG_CHUNK = 20_000  # characters per chunk for whole documents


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
    detectors: list[Detector] = [PatternDetector(), GazetteerDetector(), CompanyDetector(), LowercaseDetector()]
    nlp = load_model()
    if nlp is not None:
        detectors.append(SpacyDetector(nlp))
    return detectors


class Engine:
    def __init__(self, detectors: list[Detector] | None = None,
                 gazetteer: gz.Gazetteer | None = None) -> None:
        self.detectors: list[Detector] = detectors if detectors is not None else default_detectors()
        self.gz = gazetteer if gazetteer is not None else gz.default()
        # Phrases the user marked "never redact this" (Settings > feedback), lower case.
        self.user_allow: frozenset[str] = frozenset()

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
        spans = self._allowed(text, judge(text, candidates, self.gz))
        timings["judge"] = (time.perf_counter_ns() - t) / 1e6

        t = time.perf_counter_ns()
        redacted = apply(text, spans)
        timings["apply"] = (time.perf_counter_ns() - t) / 1e6

        return RedactionResult(redacted, spans, timings, (time.perf_counter_ns() - t_total) / 1e6)

    def _allowed(self, text: str, spans: list[Span]) -> list[Span]:
        if not self.user_allow:
            return spans
        return [s for s in spans if " ".join(text[s.start:s.end].split()).lower() not in self.user_allow]

    def run_many(self, texts: list[str]) -> list[RedactionResult]:
        """Redact many texts (pages of a document). Same results as calling run() on
        each, but detectors that can work in batches (the spaCy model) get all texts
        at once, which is faster. Each result's timings are its share of each stage."""
        if not texts:
            return []
        n = len(texts)
        per_text: list[list[Span]] = [[] for _ in texts]
        stage_ms: dict[str, float] = {}
        t_total = time.perf_counter_ns()
        for det in self.detectors:
            t = time.perf_counter_ns()
            batch = getattr(det, "detect_many", None)
            found = batch(texts) if batch else [det.detect(x) for x in texts]
            for i, spans in enumerate(found):
                per_text[i].extend(spans)
            stage_ms[det.name] = (time.perf_counter_ns() - t) / 1e6

        results = []
        judge_ms = apply_ms = 0.0
        for text, candidates in zip(texts, per_text):
            t = time.perf_counter_ns()
            spans = self._allowed(text, judge(text, candidates, self.gz))
            t2 = time.perf_counter_ns()
            redacted = apply(text, spans)
            t3 = time.perf_counter_ns()
            judge_ms += (t2 - t) / 1e6
            apply_ms += (t3 - t2) / 1e6
            results.append(RedactionResult(redacted, spans))
        stage_ms["judge"], stage_ms["apply"] = judge_ms, apply_ms
        total_ms = (time.perf_counter_ns() - t_total) / 1e6
        for r in results:
            r.timings_ms = {k: v / n for k, v in stage_ms.items()}
            r.elapsed_ms = total_ms / n
        return results


    def run_long(self, text: str, chunk_chars: int = LONG_CHUNK) -> RedactionResult:
        """Redact a long text (a whole document) in paragraph-sized chunks, batched.

        Splitting happens only at line breaks, so no name or address is cut in two,
        and the results are stitched back into one result for the whole text."""
        if len(text) <= chunk_chars:
            return self.run(text)
        t0 = time.perf_counter_ns()
        chunks: list[tuple[int, str]] = []
        start = 0
        while start < len(text):
            end = min(len(text), start + chunk_chars)
            if end < len(text):
                cut = text.rfind("\n", start + chunk_chars // 2, end)
                end = cut + 1 if cut != -1 else end
            chunks.append((start, text[start:end]))
            start = end
        results = self.run_many([c for _, c in chunks])
        spans: list[Span] = []
        timings: dict[str, float] = {}
        for (offset, _), r in zip(chunks, results):
            spans.extend(replace(s, start=s.start + offset, end=s.end + offset) for s in r.spans)
            for k, v in r.timings_ms.items():
                timings[k] = timings.get(k, 0.0) + v
        return RedactionResult(apply(text, spans), spans, timings, (time.perf_counter_ns() - t0) / 1e6)


_default_engine: Engine | None = None
_lock = threading.Lock()


def default_engine() -> Engine:
    """The shared engine, built once and reused (keeps everything warm). Thread-safe."""
    global _default_engine
    with _lock:
        if _default_engine is None:
            _default_engine = Engine()
            _default_engine.run("warm up")  # the first call initialises internal caches
        return _default_engine


def warm_up_in_background() -> threading.Thread:
    """Start loading the lists and the model without waiting. The app window can open
    straight away; the first redaction waits only for whatever is not ready yet."""
    t = threading.Thread(target=default_engine, name="bastion-warm-up", daemon=True)
    t.start()
    return t
