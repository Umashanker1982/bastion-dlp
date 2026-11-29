"""Ablation study: what each detector, the judge and each dataset contributes.

Each row switches ONE part off and scores the dev + test sets with the same scorer.
(The blind set eval/test2.txt is deliberately not used here.)

    uv run python scripts/ablation.py            # print the table
    uv run python scripts/ablation.py --save     # also write docs/results/ablation.md

Datasets are switched off without rebuilding: every list entry records which sources
listed it, so an entry is removed when the switched-off source was its only source.
"""
from __future__ import annotations

import argparse
import copy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs" / "results"


def without_source(g, letters: str):
    """A copy of the gazetteer without entries listed ONLY by these sources."""
    g2 = copy.copy(g)
    for attr in ("first_names", "last_names", "places", "companies"):
        lex = copy.copy(getattr(g, attr))
        lex.entries = {k: v for k, v in lex.entries.items() if set(v[1]) - set(letters)}
        setattr(g2, attr, lex)
    return g2


def score(engine, sets):
    from bastion.evaluation import evaluate

    reps = [evaluate(engine, s, n) for n, s in sets]
    tp = sum(r.total("strict").tp for r in reps)
    fp = sum(r.total("strict").fp for r in reps)
    fn = sum(r.total("strict").fn for r in reps)
    p = tp / (tp + fp) if tp + fp else 1.0
    rc = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * p * rc / (p + rc) if p + rc else 0.0
    sens = sum(r.sensitive_chars for r in reps)
    leak = sum(r.leaked_chars for r in reps) / sens if sens else 0.0
    false_alarms = sum(r.trap_false_alarms for r in reps)
    traps = sum(r.trap_sentences for r in reps)
    n = sum(r.examples for r in reps)
    ms = sum(r.elapsed_ms for r in reps) / n
    return {"f1": f1, "precision": p, "recall": rc, "leak": leak, "false_alarms": false_alarms, "traps": traps,
            "ms": ms}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()

    import bastion.engine as eng_mod
    from bastion import __version__, gazetteer as gz
    from bastion.detectors.companies import CompanyDetector
    from bastion.detectors.gazetteer import GazetteerDetector
    from bastion.detectors.lowercase import LowercaseDetector
    from bastion.detectors.ner import SpacyDetector, load_model
    from bastion.detectors.patterns import PatternDetector
    from bastion.evaluation import load_set
    from bastion.judge import resolve

    sets = [(n, load_set(ROOT / "eval" / f"{n}.txt")) for n in ("dev", "test")]
    g = gz.default()
    nlp = load_model()

    def build(names=("patterns", "gazetteer", "companies", "lowercase", "ner"), gaz=g):
        dets = {"patterns": PatternDetector(), "gazetteer": GazetteerDetector(gaz), "companies": CompanyDetector(gaz),
                "lowercase": LowercaseDetector(gaz), "ner": SpacyDetector(nlp)}
        return eng_mod.Engine([dets[n] for n in names], gaz)

    all_det = ("patterns", "gazetteer", "companies", "lowercase", "ner")
    rows: list[tuple[str, str, dict]] = []

    def run(group: str, name: str, engine) -> None:
        engine.run("warm up")
        rows.append((group, name, score(engine, sets)))
        r = rows[-1][2]
        print(f"  {name:<44} F1 {r['f1']:.1%}  leak {r['leak']:.2%}  false alarms {r['false_alarms']}/{r['traps']}"
              f"  {r['ms']:.2f} ms")

    print("Detectors")
    run("Detectors", "Bastion (everything on)", build())
    for d in all_det:
        run("Detectors", f"without {d}", build(tuple(x for x in all_det if x != d)))
    run("Detectors", "patterns only (regular expressions)", build(("patterns",)))
    run("Detectors", "spaCy model only (en_core_web_md NER)", build(("ner",)))

    print("Judge")
    real_judge = eng_mod.judge
    eng_mod.judge = lambda text, cands, gaz: resolve(cands)  # longest-then-confident only, no context rules
    try:
        run("Judge", "without the judge (only overlap resolution)", build())
    finally:
        eng_mod.judge = real_judge

    print("Datasets (entries listed only by that source are removed)")
    for letters, label in (("S", "US Social Security names"), ("F", "Census 2020 first names"),
                           ("C", "Census 2010 surnames"), ("L", "Census 2020 surnames"), ("W", "Wikidata given names"),
                           ("D", "Wikidata people of India"), ("G", "GeoNames world cities"),
                           ("I", "GeoNames India localities"), ("P", "GeoNames India postal"),
                           ("E", "SEC company register"), ("B", "Wikidata companies of India"),
                           ("K", "Bastion curated lists")):
        run("Datasets", f"without {label}", build(gaz=without_source(g, letters)))
    g_safe = copy.copy(g)
    g_safe.job_titles = g_safe.business_terms = g_safe.tech_terms = frozenset()
    run("Datasets", "without safe vocabulary (jobs, business, tech)", build(gaz=g_safe))
    g_lc = copy.copy(g)
    g_lc.lowercase = {}
    run("Datasets", "without the lower-case list (Hunspell rule)", build(gaz=g_lc))

    base = rows[0][2]
    md = [f"# Ablation study (Bastion {__version__})", "",
          "Each row switches one part off; dev + test sets together "
          f"({sum(len(s) for _, s in sets)} sentences), strict F1 and leak rate as in `accuracy.md`. "
          "The blind set `eval/test2.txt` is not used here.", "",
          "| Part | Configuration | Strict F1 | Change | Leak rate | Trap false alarms | ms / sentence |",
          "|---|---|---|---|---|---|---|"]
    for group, name, r in rows:
        delta = (r["f1"] - base["f1"]) * 100
        md.append(f"| {group} | {name} | {r['f1']:.1%} | {delta:+.1f} pts | {r['leak']:.2%} | "
                  f"{r['false_alarms']} / {r['traps']} | {r['ms']:.2f} |")
    text = "\n".join(md)
    print("\n" + text)
    if a.save:
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / "ablation.md").write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"\nSaved to {RESULTS.relative_to(ROOT)}/ablation.md")
    return 0


if __name__ == "__main__":
    t = time.perf_counter()
    code = main()
    print(f"({time.perf_counter() - t:.0f} s)")
    sys.exit(code)
