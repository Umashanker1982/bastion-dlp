"""Lower-case detector, with a small controlled list (no big data needed)."""
import pytest

from bastion import gazetteer as gz
from bastion.detectors.lowercase import LowercaseDetector
from bastion.engine import Engine
from bastion.types import Label

N, A, C = Label.NAME, Label.ADDRESS, Label.CLIENT_NAME


def make():
    g = gz.Gazetteer(gz.Lexicon(), gz.Lexicon(), gz.Lexicon(), 4)
    for n in ("rahul", "priya", "mark", "emily"):
        g.first_names.add(n, "clear", "K")
    for n in ("sharma", "brown"):
        g.last_names.add(n, "clear", "K")
    for p in ("hyderabad", "new york", "jubilee hills", "reading"):
        g.places.add(p, "clear", "G")
    for c in ("oracle", "infosys", "goldman sachs"):
        g.companies.add(c, "clear", "E")
    # only these are safe in lower case: "mark", "brown", "reading", "oracle" are English words
    g.lowercase = {"first": frozenset({"rahul", "priya", "emily"}), "last": frozenset({"sharma"}),
                   "place": frozenset({"hyderabad", "new york", "jubilee hills"}),
                   "company": frozenset({"infosys", "goldman sachs"})}
    return g


G = make()
ENGINE = Engine([LowercaseDetector(G)], G)


def found(text):
    return [(text[s.start:s.end], s.label) for s in ENGINE.run(text).spans]


@pytest.mark.parametrize("text,expected", [
    ("meet rahul sharma at hyderabad", [("rahul sharma", N), ("hyderabad", A)]),
    ("priya moved to new york", [("priya", N), ("new york", A)]),
    ("she works at oracle corporation now", [("oracle corporation", C)]),
    ("infosys and goldman sachs signed", [("infosys", C), ("goldman sachs", C)]),
    ("we paid zentrix technologies pvt ltd today", [("zentrix technologies pvt ltd", C)]),
    ("the client is acme inc. now", [("acme inc", C)]),
    ("office in jubilee hills, hyderabad", [("jubilee hills", A), ("hyderabad", A)]),
    ("he owns project priya now", [("project priya", Label.COMPANY_INFO)]),
])
def test_finds_lower_case(text, expected):
    assert found(text) == expected


@pytest.mark.parametrize("text", [
    "mark the date in your calendar",       # "mark" is an English word
    "reading the report took an hour",      # place that is an English word
    "the oracle of delphi",                 # company that is an English word, no suffix
    "mark brown paper bags",                # a pair where neither word is safe in lower case
    "the company paid the invoice",         # "company" alone is not a suffix rule
    "Rahul Sharma",                         # capitalised: the other detectors' job
    "email rahul@acme.com",                 # inside an email address
    "the project manager approved it",      # project + an ordinary word
])
def test_leaves_alone(text):
    assert found(text) == []


def test_unknown_company_stops_at_small_words():
    assert found("we invoiced northwind traders llc yesterday") == [("northwind traders llc", C)]
