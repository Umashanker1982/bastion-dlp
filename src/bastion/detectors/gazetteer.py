"""Gazetteer detector: looks capitalised words up in the name and place lists.

How it works, on one pass over the text:
1. Find runs of capitalised words ("Rahul Sharma", "New York", "Jubilee Hills").
2. Places: inside each run, take the longest word sequence found in the place list.
3. Names: inside each run, take each stretch of words found in the first-name or
   surname lists. A known first name followed by an unknown capitalised word is
   taken as first name + surname ("Priya Venkataraman").
4. Score each candidate: clear words score high, words that are also common
   English words ("Grace", "Will") score low, and a word at the start of a
   sentence scores a little lower (it is capitalised anyway).
"""
from __future__ import annotations

import re

from bastion import gazetteer as gz
from bastion.detectors.patterns import US_STATES
from bastion.types import Label, Span

_TOKEN = r"(?:[A-Z][a-z]+(?:-[A-Z]?[a-z]+)*(?:'[A-Z][a-z]+)?|[A-Z]{1,5}(?![A-Za-z]))"
RUN_RE = re.compile(rf"\b{_TOKEN}(?:[ \t]+{_TOKEN})*")
TOKEN_RE = re.compile(_TOKEN)

# Capitalised words that often follow a name but are not surnames.
NOT_SURNAMES = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "team", "and", "or", "the", "from", "with", "said",
    "says", "will", "can", "could", "would", "should", "is", "was", "has", "had", "for",
    "corp", "inc", "ltd", "llc", "group", "project", "office", "street", "road", "avenue",
}

SENTENCE_STARTERS = ".!?:;\"“(\n"

INDIAN_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat",
    "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh",
    "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan",
    "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Delhi", "NCR",
]
US_STATE_NAMES = [
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware",
    "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky",
    "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi",
    "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey", "New Mexico",
    "New York", "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania",
    "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont",
    "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming",
]
# ", TX 78701" / ", California" / ", Telangana - 500033" right after a place name.
STATE_TAIL_RE = re.compile(
    r",\s*(?:" + "|".join(US_STATES) + "|" + "|".join(sorted(US_STATE_NAMES + INDIAN_STATES, key=len, reverse=True))
    + r")\b(?:\s+\d{5}(?:-\d{4})?|\s*[-,]?\s*\d{6})?(?![A-Za-z0-9])"
)


def _sentence_initial(text: str, start: int) -> bool:
    i = start - 1
    while i >= 0 and text[i] in " \t":
        i -= 1
    return i < 0 or text[i] in SENTENCE_STARTERS


class GazetteerDetector:
    name = "gazetteer"

    def __init__(self, gazetteer: gz.Gazetteer | None = None) -> None:
        self.gz = gazetteer if gazetteer is not None else gz.default()

    def detect(self, text: str) -> list[Span]:
        spans: list[Span] = []
        for run in RUN_RE.finditer(text):
            tokens = [(m.start() + run.start(), m.end() + run.start(), m.group())
                      for m in TOKEN_RE.finditer(run.group())]
            initial = _sentence_initial(text, run.start())
            spans.extend(self._places(text, tokens, initial))
            spans.extend(self._names(tokens, initial))
        return spans

    # ------------------------------------------------------------------ places
    def _places(self, text: str, tokens: list[tuple[int, int, str]], initial: bool) -> list[Span]:
        out: list[Span] = []
        i = 0
        while i < len(tokens):
            for n in range(min(self.gz.max_place_words, len(tokens) - i), 0, -1):
                words = [t[2] for t in tokens[i:i + n]]
                hit = self.gz.places.get(" ".join(words))
                if hit is None:
                    continue
                cls, src = hit
                if n > 1:
                    conf = 0.85 if cls == "clear" else 0.5
                else:
                    conf = 0.75 if cls == "clear" else 0.35
                    if initial and i == 0:
                        conf -= 0.1
                end = tokens[i + n - 1][1]
                reason = f"Place name ({cls}) in {gz.describe_sources(src)}"
                tail = STATE_TAIL_RE.match(text, end)
                if tail:  # "Austin, TX 78701": city + state is a strong address
                    end, conf = tail.end(), 0.9
                    reason = f"Place name + state in {gz.describe_sources(src)}"
                out.append(Span(tokens[i][0], end, Label.ADDRESS, "gazetteer.place", conf, reason))
                i += n
                break
            else:
                i += 1
        return out

    # ------------------------------------------------------------------ names
    def _lookup_name(self, word: str) -> tuple[str, str, str] | None:
        """(class, sources, kind) for a word, preferring the clearer list."""
        best: tuple[str, str, str] | None = None
        for kind, lex in (("first name", self.gz.first_names), ("surname", self.gz.last_names)):
            hit = lex.get(word)
            if hit and (best is None or (hit[0] == "clear" and best[0] != "clear")):
                best = (hit[0], hit[1], kind)
        return best

    def _names(self, tokens: list[tuple[int, int, str]], initial: bool) -> list[Span]:
        out: list[Span] = []
        info = [None if t[2].isupper() else self._lookup_name(t[2]) for t in tokens]
        i = 0
        while i < len(tokens):
            if info[i] is None:
                i += 1
                continue
            j = i
            while j + 1 < len(tokens) and info[j + 1] is not None:
                j += 1
            group = info[i:j + 1]
            any_clear = any(g[0] == "clear" for g in group if g)
            sources = "".join(sorted({c for g in group if g for c in g[1]}))
            if j > i:
                conf = 0.9 if any_clear else 0.55
                reason = f"Known first name / surname combination in {gz.describe_sources(sources)}"
            else:
                cls, _, kind = group[0]  # type: ignore[misc]
                conf = 0.75 if cls == "clear" else 0.3
                if initial and i == 0:
                    conf -= 0.15
                reason = f"Known {kind} ({cls}) in {gz.describe_sources(sources)}"
                # Known first name + unknown capitalised word = first name + surname.
                nxt = j + 1
                if (cls == "clear" and kind == "first name" and nxt < len(tokens)
                        and info[nxt] is None and not tokens[nxt][2].isupper()
                        and len(tokens[nxt][2]) >= 3
                        and tokens[nxt][2].lower() not in NOT_SURNAMES
                        and self.gz.places.get(tokens[nxt][2]) is None):
                    j = nxt
                    conf = 0.85
                    reason = "Known first name followed by a capitalised surname"
            out.append(Span(tokens[i][0], tokens[j][1], Label.NAME, "gazetteer.name", round(conf, 2), reason))
            i = j + 1
        return out
