"""The judge, step by step, on hand-made candidates and a small controlled word list.

These tests do not depend on the big data lists or the spaCy model, so they pin down
the rules themselves.
"""
import pytest

from bastion import gazetteer as gz
from bastion.judge import (
    combine_agreement,
    drop_weak_model_spans,
    judge,
    merge_addresses,
    resolve,
)
from bastion.types import Label, Span

N, A, C = Label.NAME, Label.ADDRESS, Label.CLIENT_NAME


def g_with(tech=(), collisions=(), business=()):
    """A gazetteer with only the safe-vocabulary parts set."""
    tech = frozenset(t.lower() for t in tech)
    coll = frozenset(c.lower() for c in collisions)
    return gz.Gazetteer(gz.Lexicon(), gz.Lexicon(), gz.Lexicon(), 4,
                        business_terms=frozenset(b.lower() for b in business),
                        tech_terms=tech, name_collisions=coll, tech_collisions=coll)


G = g_with(tech=["Kubernetes", "Python", "Azure Kubernetes Service", "Argo CD"],
           collisions=["Jenkins", "Kafka", "Slack", "Docker", "Ruby", "Ping"],
           business=["Sales Forecast", "Main Conference Room", "Board"])


def span(text, word, label=N, source="gazetteer.name", conf=0.75, nth=0):
    start = -1
    for _ in range(nth + 1):
        start = text.index(word, start + 1)
    return Span(start, start + len(word), label, source, conf, "test")


def kept(text, candidates, g=G):
    return [(text[s.start:s.end], s.label) for s in judge(text, candidates, g)]


# ------------------------------------------------------------------ 1. safe vocabulary

def test_guess_inside_a_safe_phrase_is_dropped():
    t = "Deploy to Azure Kubernetes Service today."
    assert kept(t, [span(t, "Azure Kubernetes", conf=0.85)]) == []


def test_pattern_match_is_kept_even_if_safe():
    t = "Board"
    assert kept(t, [Span(0, 5, C, "pattern.org_suffix", 0.9, "x")]) == [("Board", C)]


# ------------------------------------------------------------------ 2. weak model spans

def test_model_span_that_reads_like_a_clause_is_dropped():
    t = "The Board will Review the Sales Forecast today."
    cands = [span(t, "Board will Review the Sales Forecast", C, "ner.org", 0.55)]
    assert drop_weak_model_spans(t, cands) == []


@pytest.mark.parametrize("name", ["Bank of America", "State Bank of India", "Johnson & Johnson"])
def test_organisation_names_with_connectors_are_kept(name):
    cands = [span(name, name, C, "ner.org", 0.55)]
    assert drop_weak_model_spans(name, cands) == cands


def test_unknown_acronym_is_dropped_but_known_company_acronym_kept():
    t = "Ask the CAB and TCS."
    cands = [span(t, "CAB", C, "ner.org", 0.55), span(t, "TCS", C, "ner.org", 0.55),
             span(t, "TCS", C, "gazetteer.company", 0.65)]
    assert [t[s.start:s.end] for s in drop_weak_model_spans(t, cands)] == ["TCS", "TCS"]


# ------------------------------------------------------------------ 3. context

@pytest.mark.parametrize("text,word", [
    ("The Jenkins pipeline failed.", "Jenkins"),           # tool noun after
    ("We use Kafka for events.", "Kafka"),                  # tool verb before
    ("Ping me on Slack today.", "Slack"),                   # "on" + tool
    ("We use Docker, Kafka and Slack.", "Slack"),           # list anchored by "use Docker"
    ("Python, Ruby and Kubernetes are required.", "Ruby"),  # list with a plain tech term
])
def test_tool_names_are_not_people(text, word):
    assert kept(text, [span(text, word)]) == []


@pytest.mark.parametrize("text,word", [
    ("Mr. Jenkins restarted it.", "Jenkins"),               # title
    ("Slack and Ruby are my colleagues.", "Slack"),         # a list with no tool evidence
    ("Please send the report to Jenkins.", "Jenkins"),      # "to" does not make a tool
    ("Ruby joined the team.", "Ruby"),
])
def test_people_with_tool_names_stay_names(text, word):
    assert kept(text, [span(text, word)]) == [(word, N)]


def test_title_turns_a_model_organisation_into_a_person():
    t = "Dr. Kafka approved it."
    out = judge(t, [span(t, "Kafka", C, "ner.org", 0.55)], G)
    assert [(t[s.start:s.end], s.label, s.confidence) for s in out] == [("Kafka", N, 0.9)]
    assert 'after the title "Dr"' in out[0].reason


def test_imperative_verb_at_sentence_start_is_not_a_name():
    t = "Mark the date in your calendar."
    assert kept(t, [span(t, "Mark", N, "ner.person", 0.8)]) == []


def test_name_at_sentence_start_followed_by_a_verb_is_kept():
    t = "Mark approved the date."
    assert kept(t, [span(t, "Mark", N, "ner.person", 0.8)]) == [("Mark", N)]


def test_instruction_word_is_trimmed_from_a_name():
    t = "Ping Rahul on Slack."
    assert kept(t, [span(t, "Ping Rahul", conf=0.9)]) == [("Rahul", N)]


# ------------------------------------------------------------------ 4. agreement

def test_independent_detectors_agreeing_raise_confidence():
    t = "Visit Mobile soon."
    cands = [span(t, "Mobile", A, "gazetteer.place", 0.35), span(t, "Mobile", A, "ner.gpe", 0.7)]
    (s,) = combine_agreement(cands)
    assert s.confidence == pytest.approx(1 - 0.65 * 0.3) and "confirmed by" in s.reason


def test_same_detector_twice_is_not_extra_evidence():
    t = "Pune"
    cands = [span(t, "Pune", A, "gazetteer.place", 0.75), span(t, "Pune", A, "gazetteer.place", 0.6)]
    assert [s.confidence for s in combine_agreement(cands)] == [0.75]


def test_known_company_beats_a_person_guess():
    t = "We use Salesforce daily."
    cands = [span(t, "Salesforce", N, "ner.person", 0.8),
             span(t, "Salesforce", C, "gazetteer.company", 0.65)]
    assert kept(t, cands) == [("Salesforce", C)]


# ------------------------------------------------------------------ 5. resolve

def test_resolve_prefers_longer_then_more_confident():
    t = "Rahul Sharma"
    cands = [span(t, "Rahul", conf=0.95), span(t, "Rahul Sharma", conf=0.6)]
    assert [(t[s.start:s.end]) for s in resolve(cands)] == ["Rahul Sharma"]


def test_resolve_drops_low_confidence():
    t = "Grace"
    assert resolve([span(t, "Grace", conf=0.3)]) == []


# ------------------------------------------------------------------ 6. merge

def test_street_and_city_become_one_address():
    t = "at 450 Lexington Ave, New York, Rahul"
    spans = [span(t, "450 Lexington Ave", A, "pattern.us_street", 0.9),
             span(t, "New York", A, "gazetteer.place", 0.85)]
    (s,) = merge_addresses(t, spans)
    assert t[s.start:s.end] == "450 Lexington Ave, New York" and "joined with" in s.reason


def test_list_of_cities_stays_separate():
    t = "offices in Pune, Mumbai and Delhi"
    spans = [span(t, c, A, "gazetteer.place", 0.9) for c in ("Pune", "Mumbai", "Delhi")]
    assert len(merge_addresses(t, spans)) == 3


def test_street_then_far_city_is_not_merged():
    t = "450 Lexington Ave is near our New York office"
    spans = [span(t, "450 Lexington Ave", A, "pattern.us_street", 0.9),
             span(t, "New York", A, "gazetteer.place", 0.85)]
    assert len(merge_addresses(t, spans)) == 2


def test_model_span_with_a_stray_edge_word_is_trimmed_then_checked():
    t = "Notes from today's Sprint Review for Project Atlas."
    g = g_with(tech=["Sprint Review"])
    assert kept(t, [span(t, "Sprint Review for", C, "ner.org", 0.55)], g) == []
    t2 = "the deal with Acme Robotics for"
    out = judge(t2, [span(t2, "Acme Robotics for", C, "ner.org", 0.75)], g)
    assert [t2[s.start:s.end] for s in out] == ["Acme Robotics"] and "trimmed" in out[0].reason


# ------------------------------------------------------------------ phase 5 rules (found on the dev set)

@pytest.mark.parametrize("phrase,label,source", [
    ("Sales Group", N, "gazetteer.name"),
    ("Finance Systems", C, "ner.org"),
    ("Platform Team", C, "ner.org"),
])
def test_internal_departments_are_dropped(phrase, label, source):
    t = f"Ask the {phrase} for numbers."
    assert kept(t, [span(t, phrase, label, source, 0.6)]) == []


def test_name_with_a_weekday_is_dropped():
    t = "Prepare for the Black Friday traffic."
    assert kept(t, [span(t, "Black Friday", N, "gazetteer.name", 0.55)]) == []


def test_possessive_is_trimmed_from_names():
    t = "Anjali Singh's appraisal is next week."
    assert kept(t, [span(t, "Anjali Singh's", N, "ner.person", 0.8)]) == [("Anjali Singh", N)]


def test_weak_suffix_match_inside_a_job_title_is_dropped():
    t = "She joined as a Senior Software Engineer."
    g = g_with(tech=["Senior Software Engineer"])
    assert kept(t, [span(t, "Senior Software", C, "pattern.org_suffix", 0.7)], g) == []


@pytest.mark.parametrize("greeting", ["Hi", "Hello", "Thanks", "Dear"])
def test_greeting_is_trimmed_from_a_name(greeting):
    t = f"{greeting} Sarah, the deck is ready."
    assert kept(t, [span(t, f"{greeting} Sarah", conf=0.9)]) == [("Sarah", N)]


# ------------------------------------------------------------------ phase 10 rules (found on the dev set)

A = Label.ADDRESS


def g_regions():
    g = g_with(collisions=["Postman"])
    g.regions = frozenset({"india", "america", "united kingdom", "texas"})
    return g


@pytest.mark.parametrize("text,word", [("Our India team joins.", "India"), ("Partners in America called.", "America")])
def test_countries_alone_are_not_addresses(text, word):
    assert kept(text, [span(text, word, A, "ner.gpe", 0.7)], g_regions()) == []


def test_a_known_company_beats_the_model_place_guess():
    t = "Deepika will present to Capgemini on Wednesday."
    cands = [span(t, "Capgemini", A, "ner.gpe", 0.7), span(t, "Capgemini", C, "gazetteer.company", 0.65)]
    assert kept(t, cands) == [("Capgemini", C)]


@pytest.mark.parametrize("text,expected", [
    ("Tejas merged the hotfix.", N),          # a verb after it: a person
    ("Divya is pairing with Mark.", N),
    ("The workshop is in Tejas next week.", A),  # a place word before it: a place
])
def test_name_or_place_by_context(text, expected):
    cands = [span(text, "Tejas" if "Tejas" in text else "Divya", N, "gazetteer.name", 0.75),
             span(text, "Tejas" if "Tejas" in text else "Divya", A, "ner.gpe", 0.7),
             span(text, "Tejas" if "Tejas" in text else "Divya", A, "gazetteer.place", 0.35)]
    assert [lab for _, lab in kept(text, cands)] == [expected]


def test_list_beats_a_model_only_guess():
    t = "Hand over access to Priyadarshini."
    cands = [span(t, "Priyadarshini", N, "gazetteer.name", 0.75), span(t, "Priyadarshini", A, "ner.gpe", 0.7)]
    assert kept(t, cands) == [("Priyadarshini", N)]


def test_instruction_then_tool_is_not_a_name():
    t = "Use Postman to replay the request."
    assert kept(t, [span(t, "Use Postman", N, "gazetteer.name", 0.9)], g_regions()) == []


def test_context_never_turns_a_redaction_into_a_leak():
    """A weak name guess must not beat a strong place guess: 'from Berlin and Dublin'."""
    t = "Our team works from Berlin and Dublin."
    cands = [span(t, "Berlin", N, "gazetteer.name", 0.3), span(t, "Berlin", A, "ner.gpe", 0.7)]
    assert kept(t, cands) == [("Berlin", A)]
