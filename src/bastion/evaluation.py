"""Accuracy measurement on hand-labelled sentence sets (eval/*.txt).

Three views of quality, because for a privacy tool not every mistake costs the same:

* strict    the exact words with the right label                 (the brief's own standard)
* lenient   overlapping words with the right label               ("Mr. Patel" vs "Patel")
* leak rate share of sensitive characters left visible, whatever  (the cost that matters
            label covered them                                      most: data escaping)

Plus false alarms on the trap sentences, which contain nothing to redact.
"""
from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from bastion.types import Label

MARK_RE = re.compile(r"\[\[(.+?)\|([A-Z_]+)\]\]")


@dataclass(frozen=True)
class Example:
    text: str
    gold: tuple[tuple[int, int, Label], ...]
    category: str
    line: int


def parse_markup(line: str) -> tuple[str, list[tuple[int, int, Label]]]:
    """'[[Rahul|NAME]] said' -> ('Rahul said', [(0, 5, Label.NAME)])."""
    out, spans, pos = [], [], 0
    length = 0
    for m in MARK_RE.finditer(line):
        before = line[pos:m.start()]
        out.append(before)
        length += len(before)
        surface, label = m.group(1), Label(m.group(2))
        spans.append((length, length + len(surface), label))
        out.append(surface)
        length += len(surface)
        pos = m.end()
    out.append(line[pos:])
    return "".join(out), spans


def load_set(path: Path) -> list[Example]:
    examples, category = [], "general"
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if line.startswith("## "):
            category = line[3:].strip()
            continue
        if not line or line.startswith("#"):
            continue
        text, spans = parse_markup(line)
        examples.append(Example(text, tuple(spans), category, n))
    return examples


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    def as_dict(self) -> dict[str, float | int]:
        return {"tp": self.tp, "fp": self.fp, "fn": self.fn, "precision": round(self.precision, 4),
                "recall": round(self.recall, 4), "f1": round(self.f1, 4)}


@dataclass
class Report:
    name: str
    examples: int = 0
    strict: dict[str, Counts] = field(default_factory=dict)
    lenient: dict[str, Counts] = field(default_factory=dict)
    sensitive_chars: int = 0
    leaked_chars: int = 0
    trap_sentences: int = 0
    trap_false_alarms: int = 0
    exact_sentences: int = 0
    elapsed_ms: float = 0.0
    errors: list[dict[str, object]] = field(default_factory=list)

    @property
    def leak_rate(self) -> float:
        return self.leaked_chars / self.sensitive_chars if self.sensitive_chars else 0.0

    def total(self, kind: str = "strict") -> Counts:
        c = Counts()
        for v in getattr(self, kind).values():
            c.tp, c.fp, c.fn = c.tp + v.tp, c.fp + v.fp, c.fn + v.fn
        return c

    def as_dict(self) -> dict[str, object]:
        return {
            "set": self.name, "examples": self.examples,
            "strict": {"all": self.total("strict").as_dict(),
                       **{k: v.as_dict() for k, v in sorted(self.strict.items())}},
            "lenient": {"all": self.total("lenient").as_dict(),
                        **{k: v.as_dict() for k, v in sorted(self.lenient.items())}},
            "leak_rate": round(self.leak_rate, 4),
            "sensitive_chars": self.sensitive_chars, "leaked_chars": self.leaked_chars,
            "exact_sentences": self.exact_sentences,
            "trap_sentences": self.trap_sentences, "trap_false_alarms": self.trap_false_alarms,
            "elapsed_ms": round(self.elapsed_ms, 2),
            "errors": self.errors,
        }


def evaluate(engine, examples: list[Example], name: str = "set") -> Report:
    rep = Report(name, len(examples))
    for label in Label:
        rep.strict[label.value] = Counts()
        rep.lenient[label.value] = Counts()
    t0 = time.perf_counter()
    for ex in examples:
        pred = [(s.start, s.end, s.label) for s in engine.run(ex.text).spans]
        gold = list(ex.gold)

        # strict: exact bounds and label
        gold_set, pred_set = set(gold), set(pred)
        for g in gold:
            if g in pred_set:
                rep.strict[g[2].value].tp += 1
            else:
                rep.strict[g[2].value].fn += 1
        for p in pred:
            if p not in gold_set:
                rep.strict[p[2].value].fp += 1

        # lenient: overlap and same label
        for g in gold:
            hit = any(p[2] is g[2] and p[0] < g[1] and g[0] < p[1] for p in pred)
            if hit:
                rep.lenient[g[2].value].tp += 1
            else:
                rep.lenient[g[2].value].fn += 1
        for p in pred:
            if not any(p[2] is g[2] and p[0] < g[1] and g[0] < p[1] for g in gold):
                rep.lenient[p[2].value].fp += 1

        # leaks: sensitive characters not covered by any prediction
        covered = [False] * len(ex.text)
        for a, b, _ in pred:
            for i in range(a, b):
                covered[i] = True
        for a, b, _ in gold:
            for i in range(a, b):
                if not ex.text[i].isspace():
                    rep.sensitive_chars += 1
                    rep.leaked_chars += not covered[i]

        if not gold:
            rep.trap_sentences += 1
            rep.trap_false_alarms += bool(pred)
        if gold_set == pred_set:
            rep.exact_sentences += 1
        else:
            rep.errors.append({
                "line": ex.line, "category": ex.category, "text": ex.text,
                "missed": [f"{ex.text[a:b]} [{lab.value}]" for a, b, lab in gold if (a, b, lab) not in pred_set],
                "extra": [f"{ex.text[a:b]} [{lab.value}]" for a, b, lab in pred if (a, b, lab) not in gold_set],
            })
    rep.elapsed_ms = (time.perf_counter() - t0) * 1000
    return rep


def to_markdown(rep: Report) -> str:
    lines = [f"### {rep.name} set: {rep.examples} sentences", "",
             "| Label | Strict P | Strict R | Strict F1 | Lenient F1 | Found / total |",
             "|---|---|---|---|---|---|"]
    for label in [*sorted(rep.strict), "all"]:
        s = rep.total("strict") if label == "all" else rep.strict[label]
        le = rep.total("lenient") if label == "all" else rep.lenient[label]
        if s.tp + s.fn + s.fp == 0:
            continue
        name = "**All**" if label == "all" else label
        lines.append(f"| {name} | {s.precision:.1%} | {s.recall:.1%} | {s.f1:.1%} | {le.f1:.1%} | "
                     f"{le.tp} / {le.tp + le.fn} |")
    lines += ["",
              f"- **Leak rate:** {rep.leak_rate:.2%} of sensitive characters left visible "
              f"({rep.leaked_chars} of {rep.sensitive_chars}).",
              f"- **Trap sentences with a false alarm:** {rep.trap_false_alarms} of {rep.trap_sentences}.",
              f"- **Sentences exactly right:** {rep.exact_sentences} of {rep.examples}.",
              f"- **Time:** {rep.elapsed_ms:.0f} ms for all {rep.examples} sentences "
              f"({rep.elapsed_ms / max(rep.examples, 1):.2f} ms each)."]
    return "\n".join(lines)


def error_lines(rep: Report, limit: int | None = None) -> list[str]:
    out = []
    for e in rep.errors[:limit]:
        out.append(f"line {e['line']} ({e['category']}): {e['text']}")
        if e["missed"]:
            out.append(f"    missed: {', '.join(e['missed'])}")  # type: ignore[arg-type]
        if e["extra"]:
            out.append(f"    extra : {', '.join(e['extra'])}")  # type: ignore[arg-type]
    return out


def most_common_misses(rep: Report, n: int = 10) -> list[tuple[str, int]]:
    c: Counter[str] = Counter()
    for e in rep.errors:
        for m in e["missed"]:  # type: ignore[union-attr]
            c[m.rsplit(" [", 1)[1].rstrip("]")] += 1
    return c.most_common(n)
