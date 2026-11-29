"""spaCy NER detector: label mapping (no model needed) and the real model (when installed)."""
import pytest
import spacy

from bastion.detectors.ner import MODEL, UNUSED_PIPES, SpacyDetector, load_model
from bastion.types import Label


def fake_nlp(patterns):
    """A blank English pipeline whose 'entities' come from fixed rules."""
    nlp = spacy.blank("en")
    ruler = nlp.add_pipe("entity_ruler")
    ruler.add_patterns([{"label": lab, "pattern": text} for text, lab in patterns])
    return nlp


def test_label_mapping():
    det = SpacyDetector(fake_nlp([("Rahul Sharma", "PERSON"), ("Hyderabad", "GPE"),
                                  ("Acme Global", "ORG"), ("Cyber Towers", "FAC"), ("Monday", "DATE")]))
    text = "Rahul Sharma of Acme Global met in Cyber Towers, Hyderabad on Monday."
    got = [(text[s.start:s.end], s.label) for s in det.detect(text)]
    assert got == [("Rahul Sharma", Label.NAME), ("Acme Global", Label.CLIENT_NAME),
                   ("Cyber Towers", Label.ADDRESS), ("Hyderabad", Label.ADDRESS)]


def test_countries_and_states_alone_are_not_addresses():
    det = SpacyDetector(fake_nlp([("India", "GPE"), ("Texas", "GPE"), ("Pune", "GPE")]))
    text = "Teams in India, Texas and Pune."
    assert [text[s.start:s.end] for s in det.detect(text)] == ["Pune"]


def test_leading_the_is_trimmed():
    det = SpacyDetector(fake_nlp([("the Acme Group", "ORG")]))
    text = "We signed with the Acme Group today."
    assert [text[s.start:s.end] for s in det.detect(text)] == ["Acme Group"]


model = load_model()
needs_model = pytest.mark.skipif(model is None, reason=f"{MODEL} is not installed")


@needs_model
def test_real_model_finds_people_and_places():
    text = "Barack Obama visited Paris with Emily Carter."
    got = {(text[s.start:s.end], s.label) for s in SpacyDetector(model).detect(text)}
    assert ("Barack Obama", Label.NAME) in got
    assert ("Paris", Label.ADDRESS) in got


@needs_model
def test_trimmed_pipeline_gives_identical_entities():
    """The 2.9x speed-up (NER only) must never change what the model finds."""
    full = spacy.load(MODEL)
    texts = [
        "During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter "
        "confirmed that Acme Global Corp signed the contract for Project Chronos.",
        "Sarah Jenkins from Infosys met the Google team in London on Tuesday.",
        "Priya moved from Pune to Bengaluru to join Wipro as a data scientist.",
    ]
    for text in texts:
        a = [(e.text, e.label_) for e in full(text).ents]
        b = [(e.text, e.label_) for e in model(text).ents]
        assert a == b, text


@needs_model
def test_only_ner_is_loaded():
    assert model.pipe_names == ["ner"]
    assert "tok2vec" in UNUSED_PIPES
