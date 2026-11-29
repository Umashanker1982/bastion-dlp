"""Feedback on redactions, kept on this computer, without the text itself.

Two kinds:
* "Never redact this": the user says a redacted phrase is not sensitive ("Atlas" is a
  team nickname). The phrase is added to a personal allow-list and Bastion stops
  redacting it at once. Only phrases the user has declared NOT sensitive are stored.
* A wrong or missed label: only the label, the rule that fired and the SHAPE of the
  text are stored ("Rahul Sharma" -> "Xx Xx", "prod-db-07" -> "x-x-9"), never the text.
  The shapes show which rules need work without keeping any private data.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

MAX_ALLOW = 500
_lock = threading.Lock()


def _dir() -> Path:
    from bastion.paths import data_dir

    return data_dir()


def allow_path() -> Path:
    return _dir() / "allow-list.txt"


def feedback_path() -> Path:
    return _dir() / "feedback.jsonl"


def shape(text: str) -> str:
    """'Rahul Sharma' -> 'Xx Xx', 'prod-db-07' -> 'x-x-9', 'rahul.s@acme.com' -> 'x.x@x.x'."""
    s = re.sub(r"[A-Z][a-z]+", "Xx", text)
    s = re.sub(r"[A-Z]+", "X", s)
    s = re.sub(r"[a-z]+", "x", s)
    s = re.sub(r"\d+", "9", s)
    return re.sub(r"\s+", " ", s)[:40]


def allow_list() -> set[str]:
    try:
        return {l.strip().lower() for l in allow_path().read_text(encoding="utf-8").splitlines() if l.strip()}
    except OSError:
        return set()


def never_redact(phrase: str) -> set[str]:
    phrase = " ".join(phrase.split())
    if not phrase or len(phrase) > 80:
        return allow_list()
    with _lock:
        items = allow_list() | {phrase.lower()}
        if len(items) > MAX_ALLOW:
            return allow_list()
        p = allow_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(sorted(items)) + "\n", encoding="utf-8")
    return items


def remove_allowed(phrase: str) -> set[str]:
    with _lock:
        items = allow_list() - {" ".join(phrase.split()).lower()}
        allow_path().write_text("\n".join(sorted(items)) + ("\n" if items else ""), encoding="utf-8")
    return items


def report(kind: str, label: str, source: str, text: str) -> dict[str, Any]:
    """kind: 'wrong_label' or 'missed'. Stores the shape of `text`, never the text."""
    entry = {"time": time.strftime("%Y-%m-%d %H:%M"), "kind": kind, "label": label, "source": source,
             "shape": shape(text), "words": len(text.split())}
    with _lock:
        p = feedback_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    return entry


def summary() -> dict[str, Any]:
    try:
        rows = [json.loads(l) for l in feedback_path().read_text(encoding="utf-8").splitlines() if l.strip()]
    except (OSError, ValueError):
        rows = []
    return {"reports": len(rows), "by_kind": dict(Counter(r["kind"] for r in rows)),
            "by_rule": dict(Counter(r["source"] for r in rows).most_common(10)), "allow_list": len(allow_list())}
