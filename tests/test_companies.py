"""Company list, company detector, and the safe business vocabulary."""
import pytest

from bastion import gazetteer as gz
from bastion.detectors.companies import CompanyDetector
from bastion.engine import Engine
from bastion.types import Label


def make_gazetteer(clear=(), ambiguous=(), safe=()):
    g = gz.Gazetteer(gz.Lexicon(), gz.Lexicon(), gz.Lexicon(), 4,
                     business_terms=frozenset(s.lower() for s in safe))
    for c in clear:
        g.companies.add(c, "clear", "E")
    for c in ambiguous:
        g.companies.add(c, "ambiguous", "E")
    g.max_company_words = 4
    return g


G = make_gazetteer(clear=["Microsoft", "Goldman Sachs", "Tata Consultancy Services", "Infosys", "Dr. Reddy's"],
                   ambiguous=["Apple", "Target"])
ENGINE = Engine([CompanyDetector(G)])


def found(text):
    return [(text[s.start:s.end], s.label) for s in ENGINE.run(text).spans]


@pytest.mark.parametrize("text,expected", [
    ("We renewed with Microsoft last week.", "Microsoft"),
    ("The deal with Goldman Sachs closed.", "Goldman Sachs"),
    ("Tata Consultancy Services won the bid.", "Tata Consultancy Services"),
    ("Invoices go to Infosys Ltd. on Friday.", "Infosys Ltd."),
    ("Samples from Dr. Reddy's arrived.", "Dr. Reddy's"),
    ("Microsoft Corporation signed.", "Microsoft Corporation"),
])
def test_finds_companies(text, expected):
    assert (expected, Label.CLIENT_NAME) in found(text)


@pytest.mark.parametrize("text", [
    "I ate an Apple at lunch.",           # ambiguous company: needs context (phase 4)
    "We hit the sales Target.",           # ambiguous
    "Use microsoft-style fonts.",         # lower case
    "Goldman went home.",                 # part of a name only
])
def test_leaves_alone(text):
    assert found(text) == []


def test_legal_suffix_raises_confidence_of_ambiguous_name():
    spans = ENGINE.run("Apple Inc. reported results.").spans
    assert [(s.label, s.confidence) for s in spans] == [(Label.CLIENT_NAME, 0.85)]


def test_shipped_lists_load_and_safe_terms_win():
    g = gz.default()
    assert g.companies.get("Infosys") is not None
    assert g.companies.get("Tata Consultancy Services") is not None
    assert g.is_safe_phrase("Sales Forecast")
    assert g.is_safe_phrase("main  conference room")
    assert g.companies.get("Strategy") is None  # a business term, never a company


def test_company_that_is_a_business_term_is_removed(tmp_path):
    (tmp_path / "companies.tsv").write_text("strategy\tclear\tE\ninfosys\tclear\tE\n")
    (tmp_path / "business_terms.txt").write_text("# terms\nStrategy\n")
    (tmp_path / "job_titles.txt").write_text("# titles\nMarketing Director\n")
    g = gz.load(tmp_path)
    assert g.companies.get("strategy") is None
    assert g.companies.get("infosys") == ("clear", "E")
    assert g.is_safe_phrase("Marketing Director")


# ------------------------------------------------------------------ tech vocabulary

def test_shipped_tech_terms_are_safe():
    g = gz.default()
    for term in ("Kubernetes", "Sprint Review", "Blue-Green Deployment", "GitHub Actions",
                 "Apache Kafka", "Terraform", "Azure DevOps", "Root Cause Analysis", "UAT", "Hypercare"):
        assert g.is_safe_phrase(term), term


def test_tech_word_that_is_also_a_name_is_not_safe(tmp_path):
    (tmp_path / "names_last.tsv").write_text("jenkins\tclear\tL\n")
    (tmp_path / "names_first.tsv").write_text("ruby\tclear\tF\n")
    (tmp_path / "tech_terms.txt").write_text("Jenkins\nJenkins Pipeline\nKubernetes\n")
    (tmp_path / "tech_languages.txt").write_text("Ruby\nPython\n")
    g = gz.load(tmp_path)
    assert not g.is_safe_phrase("Jenkins") and not g.is_safe_phrase("Ruby")   # context decides
    assert g.is_safe_phrase("Jenkins Pipeline") and g.is_safe_phrase("Python")
    assert g.name_collisions == {"jenkins", "ruby"}


def test_tool_names_are_not_client_names(tmp_path):
    (tmp_path / "companies.tsv").write_text("datadog\tclear\tE\ninfosys\tclear\tE\n")
    (tmp_path / "tech_terms.txt").write_text("Datadog\n")
    g = gz.load(tmp_path)
    assert g.companies.get("datadog") is None and g.companies.get("infosys") is not None
