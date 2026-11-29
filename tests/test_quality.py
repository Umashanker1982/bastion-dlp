"""Quality and speed budgets: CI fails if a change makes Bastion less accurate or slower.

Budgets sit a little below today's measurements (docs/results/), so normal noise passes
but a real regression does not. Raise them as Bastion improves; never lower them to
make a change pass.
"""
import statistics
from pathlib import Path

import pytest

from bastion.engine import default_engine
from bastion.evaluation import evaluate, load_set

EVAL = Path(__file__).resolve().parents[1] / "eval"

BUDGETS = {
    #        strict F1  leak rate  trap false alarms
    "dev":  (0.95,      0.01,      3),
    "test": (0.88,      0.02,      4),
    "test2": (0.90,     0.03,      3),
}


@pytest.fixture(scope="module")
def engine():
    return default_engine()


@pytest.mark.parametrize("name", ["dev", "test", "test2"])
def test_accuracy_budget(engine, name):
    min_f1, max_leak, max_false_alarms = BUDGETS[name]
    rep = evaluate(engine, load_set(EVAL / f"{name}.txt"), name)
    assert rep.total("strict").f1 >= min_f1, f"strict F1 {rep.total('strict').f1:.3f} < {min_f1}"
    assert rep.leak_rate <= max_leak, f"leak rate {rep.leak_rate:.3%} > {max_leak:.0%}"
    assert rep.trap_false_alarms <= max_false_alarms


def test_speed_budget_500_words(engine):
    """The brief: under 1,000 ms for 500 words. Budget 250 ms: slow CI machines pass,
    a real slowdown (say, loading the full spaCy pipeline again) does not."""
    from scripts_benchmark import pages

    page = pages(500, 1)[0]
    for _ in range(3):
        engine.run(page)
    median = statistics.median(engine.run(page).elapsed_ms for _ in range(15))
    assert median < 250, f"500 words took {median:.1f} ms"


def test_batch_gives_identical_results(engine):
    texts = [e.text for e in load_set(EVAL / "dev.txt")]
    one = [engine.run(t) for t in texts]
    many = engine.run_many(texts)
    assert [(r.text, r.spans) for r in one] == [(r.text, r.spans) for r in many]
