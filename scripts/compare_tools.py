"""Compare Bastion with Microsoft Presidio and with spaCy NER alone, on the same sentences.

    uv sync --group research                       # installs Presidio (research only, not the app)
    uv run python scripts/compare_tools.py --save  # writes docs/results/comparison.md

Fairness:
* Same sentences (eval dev + test), same scorer (bastion.evaluation), same machine.
* Presidio uses the SAME spaCy model as Bastion (en_core_web_md), not a larger one.
* Presidio's entity types are mapped to the brief's labels as generously as possible:
  PERSON -> NAME, LOCATION -> ADDRESS, ORGANIZATION -> CLIENT_NAME, DATE_TIME -> DOB,
  URL -> COMPANY_INFO, and every contact/ID recognizer -> SENSITIVE_INFO.
  Presidio has nothing for project code names or internal servers; that gap is real.
* The Offline Guard is armed, so both tools run with no network.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs" / "results"

PRESIDIO_TO_BASTION = {
    "PERSON": "NAME", "LOCATION": "ADDRESS", "ORGANIZATION": "CLIENT_NAME", "DATE_TIME": "DOB",
    "URL": "COMPANY_INFO", "EMAIL_ADDRESS": "SENSITIVE_INFO", "PHONE_NUMBER": "SENSITIVE_INFO",
    "CREDIT_CARD": "SENSITIVE_INFO", "US_SSN": "SENSITIVE_INFO", "US_BANK_NUMBER": "SENSITIVE_INFO",
    "IBAN_CODE": "SENSITIVE_INFO", "IP_ADDRESS": "SENSITIVE_INFO", "US_DRIVER_LICENSE": "SENSITIVE_INFO",
    "US_PASSPORT": "SENSITIVE_INFO", "US_ITIN": "SENSITIVE_INFO", "IN_PAN": "SENSITIVE_INFO",
    "IN_AADHAAR": "SENSITIVE_INFO", "IN_VEHICLE_REGISTRATION": "SENSITIVE_INFO", "IN_VOTER": "SENSITIVE_INFO",
    "IN_PASSPORT": "SENSITIVE_INFO", "MEDICAL_LICENSE": "SENSITIVE_INFO", "CRYPTO": "SENSITIVE_INFO",
}


class PresidioEngine:
    """Presidio behind the same .run(text).spans interface the scorer uses."""

    name = "Microsoft Presidio"

    def __init__(self) -> None:
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import NlpEngineProvider

        config = {"nlp_engine_name": "spacy", "models": [{"lang_code": "en", "model_name": "en_core_web_md"}]}
        nlp = NlpEngineProvider(nlp_configuration=config).create_engine()
        self.analyzer = AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"])

    def run(self, text: str):
        from bastion.engine import RedactionResult
        from bastion.judge import resolve
        from bastion.types import Label, Span

        t = time.perf_counter()
        found = []
        for r in self.analyzer.analyze(text=text, language="en"):
            label = PRESIDIO_TO_BASTION.get(r.entity_type)
            if label and r.end > r.start:
                found.append(Span(r.start, r.end, Label(label), f"presidio.{r.entity_type.lower()}",
                                  min(1.0, max(0.5, float(r.score))), r.entity_type))
        spans = resolve(found, 0.5)  # Presidio returns overlaps; keep the longest, as Bastion does
        return RedactionResult("", spans, {}, (time.perf_counter() - t) * 1000)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()

    from bastion import __version__, guard

    guard.arm()  # both tools run with the network sealed
    from bastion.bench import pages
    from bastion.detectors.ner import SpacyDetector, load_model
    from bastion.engine import Engine, default_engine
    from bastion.evaluation import evaluate, load_set

    sets = [(n, load_set(ROOT / "eval" / f"{n}.txt")) for n in ("dev", "test")]
    try:
        presidio = PresidioEngine()
    except ImportError:
        print("Presidio is not installed: run `uv sync --group research` first.")
        return 1
    tools = [("Bastion", default_engine()),
             ("Microsoft Presidio (same spaCy model)", presidio),
             ("spaCy NER alone (en_core_web_md)", Engine([SpacyDetector(load_model())]))]
    page = pages(1)[0]
    rows = []
    for name, engine in tools:
        engine.run("warm up")
        reps = [evaluate(engine, s, n) for n, s in sets]
        strict = [r.total("strict") for r in reps]
        tp, fp, fn = (sum(getattr(c, k) for c in strict) for k in ("tp", "fp", "fn"))
        p = tp / (tp + fp) if tp + fp else 1.0
        rc = tp / (tp + fn) if tp + fn else 1.0
        per_label = {}
        for lab in ("NAME", "ADDRESS", "CLIENT_NAME", "COMPANY_INFO", "DOB", "SENSITIVE_INFO"):
            c_tp = sum(r.strict[lab].tp for r in reps)
            c_fn = sum(r.strict[lab].fn for r in reps)
            per_label[lab] = c_tp / (c_tp + c_fn) if c_tp + c_fn else 1.0
        sens = sum(r.sensitive_chars for r in reps)
        times = []
        for _ in range(10):
            t = time.perf_counter()
            engine.run(page)
            times.append((time.perf_counter() - t) * 1000)
        rows.append({"tool": name, "precision": p, "recall": rc, "f1": 2 * p * rc / (p + rc) if p + rc else 0.0,
                     "leak": sum(r.leaked_chars for r in reps) / sens,
                     "false_alarms": sum(r.trap_false_alarms for r in reps),
                     "traps": sum(r.trap_sentences for r in reps), "recall_by_label": per_label,
                     "ms_500": statistics.median(times)})
        r = rows[-1]
        print(f"{name:<40} F1 {r['f1']:.1%}  leak {r['leak']:.2%}  false alarms {r['false_alarms']}/{r['traps']}"
              f"  500 words {r['ms_500']:.1f} ms")

    md = [f"# Comparison (Bastion {__version__})", "",
          f"Same {sum(len(s) for _, s in sets)} sentences (eval dev + test), same scorer, same machine, network sealed.",
          "Presidio uses the same spaCy model as Bastion; its labels are mapped generously "
          "(see `scripts/compare_tools.py`).", "",
          "| Tool | Strict precision | Strict recall | Strict F1 | Leak rate | Trap false alarms | 500 words (median) |",
          "|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['tool']} | {r['precision']:.1%} | {r['recall']:.1%} | {r['f1']:.1%} | {r['leak']:.2%} | "
                  f"{r['false_alarms']} / {r['traps']} | {r['ms_500']:.1f} ms |")
    md += ["", "Recall by label (share of each kind of sensitive item found with the exact words and label):", "",
           "| Tool | NAME | ADDRESS | CLIENT_NAME | COMPANY_INFO | DOB | SENSITIVE_INFO |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        v = r["recall_by_label"]
        md.append(f"| {r['tool']} | " + " | ".join(f"{v[k]:.0%}" for k in
                  ("NAME", "ADDRESS", "CLIENT_NAME", "COMPANY_INFO", "DOB", "SENSITIVE_INFO")) + " |")
    md += ["", "Note: Bastion's rules were developed on the dev set, so these sets favour it. The fair Bastion-only "
           "number is the blind set in `accuracy.md`; this table shows where general-purpose tools fall short "
           "on the brief's categories (client names, internal project names, lower-case chat, business vocabulary)."]
    text = "\n".join(md)
    print("\n" + text)
    if a.save:
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / "comparison.md").write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"\nSaved to {RESULTS.relative_to(ROOT)}/comparison.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
