"""Name and place lists, and the gazetteer detector (with a small controlled list)."""
import pytest

from bastion import gazetteer as gz
from bastion.detectors.gazetteer import GazetteerDetector
from bastion.engine import Engine
from bastion.types import Label


def make_gazetteer(first=(), last=(), places=(), ambiguous=()):
    g = gz.Gazetteer(gz.Lexicon(), gz.Lexicon(), gz.Lexicon(), 4)
    for n in first:
        g.first_names.add(n, "ambiguous" if n in ambiguous else "clear", "K")
    for n in last:
        g.last_names.add(n, "ambiguous" if n in ambiguous else "clear", "K")
    for p in places:
        g.places.add(p, "ambiguous" if p in ambiguous else "clear", "G")
    return g


G = make_gazetteer(
    first=["Rahul", "Emily", "Priya", "Sarah", "Grace", "Mark"],
    last=["Sharma", "Carter", "Jenkins", "Young"],
    places=["Hyderabad", "New York", "Jubilee Hills", "Mobile", "Austin"],
    ambiguous=["Grace", "Young", "Mobile", "Mark"],
)
ENGINE = Engine([GazetteerDetector(G)])


def found(text):
    return [(text[s.start:s.end], s.label) for s in ENGINE.run(text).spans]


# ---------------------------------------------------------------- the shipped lists

def test_seed_lists_load():
    g = gz.default()
    for name in ("priyadarshini", "rahul", "emily"):
        assert g.first_names.get(name) is not None
    for name in ("sharma", "carter", "iyer"):
        assert g.last_names.get(name) is not None
    for place in ("hyderabad", "new york", "jubilee hills", "koramangala"):
        assert g.places.get(place) is not None


def test_place_that_is_also_a_first_name_is_ambiguous():
    g = gz.default()
    assert g.first_names.get("austin")[0] == "clear"
    assert g.places.get("austin")[0] == "ambiguous"


def test_lexicon_merge_prefers_clear_and_joins_sources():
    lex = gz.Lexicon()
    lex.add("Grace", "ambiguous", "S")
    lex.add("grace", "clear", "W")
    assert lex.get("GRACE") == ("clear", "SW")


# ---------------------------------------------------------------- detector behaviour

@pytest.mark.parametrize("text,expected", [
    ("Rahul Sharma joined.", [("Rahul Sharma", Label.NAME)]),
    ("We met Emily Carter and Sarah Jenkins.", [("Emily Carter", Label.NAME), ("Sarah Jenkins", Label.NAME)]),
    ("Access goes to Priya.", [("Priya", Label.NAME)]),
    ("Ask Priya Venkataraman.", [("Priya Venkataraman", Label.NAME)]),     # first name + unknown surname
    ("Mr. Sharma agreed.", [("Sharma", Label.NAME)]),
    ("The team in Hyderabad shipped it.", [("Hyderabad", Label.ADDRESS)]),
    ("Our office in New York is open.", [("New York", Label.ADDRESS)]),
    ("Plots in Jubilee Hills sold out.", [("Jubilee Hills", Label.ADDRESS)]),
    ("We moved to Austin, TX 78701 last year.", [("Austin, TX 78701", Label.ADDRESS)]),
    ("Send it to Hyderabad, Telangana - 500033.", [("Hyderabad, Telangana - 500033", Label.ADDRESS)]),
    ("Rahul's laptop is here.", [("Rahul", Label.NAME)]),                   # possessive
])
def test_finds(text, expected):
    assert found(text) == expected


@pytest.mark.parametrize("text", [
    "By God's grace it shipped.",          # lower case
    "Grace was said before dinner.",       # ambiguous name alone, sentence start
    "Mark the date in your calendar.",     # ambiguous word
    "Young people joined the program.",    # ambiguous surname
    "We bought a Mobile phone.",           # ambiguous place
    "Priya on Monday",                     # known name is found ...
])
def test_ambiguous_words_alone_are_not_redacted(text):
    spans = found(text)
    assert all(label is Label.NAME and t == "Priya" for t, label in spans)


def test_two_ambiguous_names_together_are_a_name():
    assert found("Grace Young called.") == [("Grace Young", Label.NAME)]


def test_name_followed_by_weekday_is_not_a_surname():
    assert found("Ask Priya Monday morning.") == [("Priya", Label.NAME)]


def test_every_span_explains_itself():
    for s in ENGINE.run("Rahul Sharma moved to Hyderabad.").spans:
        assert s.reason and s.source.startswith("gazetteer.")
