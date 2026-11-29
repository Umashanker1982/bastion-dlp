"""Measure Bastion's accuracy on the hand-labelled sets in eval/.

    uv run python scripts/evaluate.py              # dev set, with every mistake listed
    uv run python scripts/evaluate.py --set test   # held-out test set (report as-is!)
    uv run python scripts/evaluate.py --set all --save

--save writes docs/results/accuracy.md and docs/results/accuracy.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bastion import __version__
from bastion.engine import default_engine
from bastion.evaluation import error_lines, evaluate, load_set, to_markdown

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "eval"
RESULTS = ROOT / "docs" / "results"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", choices=["dev", "test", "test2", "all"], default="dev")
    ap.add_argument("--save", action="store_true", help="write docs/results/accuracy.{md,json}")
    ap.add_argument("--quiet", action="store_true", help="do not list individual mistakes")
    a = ap.parse_args()

    engine = default_engine()
    engine.run("warm up")
    names = ["dev", "test", "test2"] if a.set == "all" else [a.set]
    reports = [evaluate(engine, load_set(EVAL / f"{n}.txt"), n) for n in names]

    for rep in reports:
        print(to_markdown(rep))
        print()
        if not a.quiet and rep.errors:
            print(f"Mistakes on the {rep.name} set:")
            print("\n".join(error_lines(rep)))
            print()

    if a.save:
        RESULTS.mkdir(parents=True, exist_ok=True)
        md = [f"# Accuracy (Bastion {__version__})", "",
              "Measured by `uv run python scripts/evaluate.py --set all --save` on the hand-labelled",
              "sets in `eval/` (see `eval/README.md` for the labelling policy and history).",
              "- **dev**: used to develop the rules.",
              "- **test**: written before Bastion was run on it; first scored in v0.6 (93.7% strict F1),",
              "  its mistakes were later fixed through new dev examples, so it is now *seen*.",
              "- **test2**: blind set written before the phase 10 changes and never used for tuning.", ""]
        md += [to_markdown(r) + "\n" for r in reports]
        (RESULTS / "accuracy.md").write_text("\n".join(md), encoding="utf-8", newline="\n")
        (RESULTS / "accuracy.json").write_text(
            json.dumps({"version": __version__, "sets": [r.as_dict() for r in reports]}, indent=2) + "\n",
            encoding="utf-8", newline="\n")
        print(f"Saved to {RESULTS.relative_to(ROOT)}/accuracy.md and accuracy.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
