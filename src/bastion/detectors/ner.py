"""NER detector: spaCy's statistical named-entity model (not an LLM).

The model reads each word in the context of its sentence and labels people,
organisations and places. It is good at names in ordinary sentences, and weak
on rare names (it labels "Priyadarshini" as a place), which is why its votes
are combined with the lists and patterns by the engine.

Only the NER component is loaded. In en_core_web_md the NER has its own internal
word encoder, so the shared tok2vec, tagger, parser and lemmatizer can all be left
out. Measured on a 500-word page: full pipeline 49.6 ms -> NER only 17.3 ms
(2.9x faster), with identical entities (guarded by tests/test_ner.py).
"""
from __future__ import annotations

from typing import Any

from bastion.types import Label, Span

MODEL = "en_core_web_md"
UNUSED_PIPES = ["tok2vec", "tagger", "parser", "attribute_ruler", "lemmatizer"]

# spaCy label -> (Bastion label, confidence)
LABEL_MAP: dict[str, tuple[Label, float]] = {
    "PERSON": (Label.NAME, 0.8),
    "GPE": (Label.ADDRESS, 0.7),
    "FAC": (Label.ADDRESS, 0.6),
    "LOC": (Label.ADDRESS, 0.55),
    "ORG": (Label.CLIENT_NAME, 0.55),
}

# Countries and states alone are not a specific address ("our team in India").
REGIONS = {
    "india", "usa", "us", "u.s.", "united states", "america", "uk", "united kingdom", "england",
    "britain", "canada", "australia", "germany", "france", "china", "japan", "singapore", "uae",
    "europe", "asia", "africa", "north america", "south america", "middle east", "apac", "emea",
    "telangana", "karnataka", "maharashtra", "tamil nadu", "kerala", "andhra pradesh", "gujarat",
    "rajasthan", "punjab", "west bengal", "uttar pradesh", "haryana", "goa",
    "california", "texas", "florida", "washington state", "new jersey", "illinois", "ohio",
    "georgia", "virginia", "massachusetts", "colorado", "arizona", "oregon", "michigan",
}


def load_model() -> Any | None:
    """Load the trimmed spaCy pipeline, or None if the model is not installed."""
    try:
        import spacy

        return spacy.load(MODEL, exclude=UNUSED_PIPES)
    except (ImportError, OSError):
        return None


class SpacyDetector:
    name = "ner"

    def __init__(self, nlp: Any) -> None:
        self.nlp = nlp

    def detect(self, text: str) -> list[Span]:
        return self._spans(text, self.nlp(text))

    def detect_many(self, texts: list[str]) -> list[list[Span]]:
        """All texts through the model in batches (faster than one at a time)."""
        return [self._spans(t, doc) for t, doc in zip(texts, self.nlp.pipe(texts, batch_size=64))]

    def _spans(self, text: str, doc: Any) -> list[Span]:
        spans: list[Span] = []
        for ent in doc.ents:
            mapped = LABEL_MAP.get(ent.label_)
            if mapped is None:
                continue
            label, conf = mapped
            start, end = ent.start_char, ent.end_char
            surface = text[start:end]
            if surface.lower().startswith("the "):
                start += 4
                surface = text[start:end]
            if label is Label.ADDRESS and surface.lower() in REGIONS:
                continue
            if end > start and surface.strip():
                spans.append(Span(start, end, label, f"ner.{ent.label_.lower()}", conf,
                                  f"spaCy model labelled it {ent.label_} from sentence context"))
        return spans
