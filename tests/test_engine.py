"""The full engine (patterns + lists + spaCy) on the brief's sample and on traps."""
import pytest

from bastion.engine import default_engine
from bastion.types import Label

SAMPLE = (
    "During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter "
    "confirmed that Acme Global Corp signed the contract for Project Chronos. The engineering "
    "team in Hyderabad will migrate the Titan v2 database before handing over access to Priyadarshini."
)


def found(text):
    return [(text[s.start:s.end], s.label) for s in default_engine().run(text).spans]


def test_sample_finds_every_item():
    """All 9 items found; phase 4 merges the two neighbouring addresses into one."""
    assert found(SAMPLE) == [
        ("450 Lexington Ave", Label.ADDRESS),
        ("New York", Label.ADDRESS),
        ("Rahul Sharma", Label.NAME),
        ("Emily Carter", Label.NAME),
        ("Acme Global Corp", Label.CLIENT_NAME),
        ("Project Chronos", Label.COMPANY_INFO),
        ("Hyderabad", Label.ADDRESS),
        ("Titan v2", Label.COMPANY_INFO),
        ("Priyadarshini", Label.NAME),
    ]


def test_priyadarshini_is_a_name_even_though_spacy_says_place():
    spans = [s for s in default_engine().run(SAMPLE).spans if SAMPLE[s.start:s.end] == "Priyadarshini"]
    assert spans[0].label is Label.NAME and spans[0].source == "gazetteer.name"


@pytest.mark.parametrize("text", [
    "Please review the Python code by Monday.",
    "The Project Manager will join the Monday call.",
    "Our Sales team met in the Board Room.",
    "We ate apple pie at lunch.",
    "By God's grace the release shipped.",
    "May I join the meeting?",
    "Will you send the report?",
    "Send it to the India team.",
])
def test_traps_stay_untouched(text):
    assert found(text) == []


@pytest.mark.xfail(strict=True, reason="needs sentence context: the phase 4 judge")
def test_trap_imperative_verb_that_is_also_a_name():
    assert found("Mark the date in your calendar.") == []


def test_timings_reported_per_stage():
    r = default_engine().run(SAMPLE)
    assert set(r.timings_ms) >= {"patterns", "gazetteer", "resolve", "apply"}
    assert r.elapsed_ms < 1000
