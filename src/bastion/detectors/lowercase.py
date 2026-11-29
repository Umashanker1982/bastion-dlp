"""Lower-case detector: names, places and companies typed without capital letters.

People type fast in chat: "meet rahul sharma at jubilee hills, hyderabad". The other
list detectors rely on capital letters, which keeps them precise; this one covers the
lower-case case, but only for entries that are clearly not ordinary English words.
Those were chosen once, at build time, from word-frequency data (lowercase.tsv):

    rahul, priya, sharma         rare as English words, and known names
    hyderabad, new york          big cities or rare words confirmed by 2+ place lists
    infosys, goldman sachs       rare as English words
    oracle corporation           any listed company followed by a legal suffix

So "mark the date", "reading the report" and "hit the target" stay untouched.
Only fully lower-case words are looked at; capitalised text is the other detectors' job.
"""
from __future__ import annotations

import re

from bastion import gazetteer as gz
from bastion.types import Label, Span

WORD_RE = re.compile(r"(?<![\w@./-])[a-z][a-z'\-]*[a-z](?![\w@])|(?<![\w@./-])[a-z](?![\w@./])")
LEGAL_SUFFIX = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "llc",
                "plc", "llp", "pvt", "private", "group", "holdings", "technologies", "solutions", "systems"}
# Words that may sit between a company name and its suffix ("tata consultancy services pvt ltd").
SUFFIX_FILLER = {"pvt", "private", "ltd", "limited"}
MAX_WORDS = 4
# "project neptune": a project word + a word that is not ordinary English is a code name.
PROJECT_WORDS = {"project", "operation", "initiative", "codename", "programme", "program"}
# Unambiguous company endings: "zentrix technologies pvt ltd", "northwind traders llc".
# ("ltd", "corp", "company" alone are left out: "the company", "corp comms" are ordinary English.)
STRONG_SUFFIXES = (("pvt", "ltd"), ("private", "limited"), ("inc",), ("llc",), ("llp",), ("plc",), ("gmbh",),
                   ("pvt", "ltd."), ("inc.",))
NOT_IN_COMPANY = {"the", "a", "an", "our", "their", "your", "my", "his", "her", "its", "this", "that", "these",
                  "those", "and", "or", "of", "to", "in", "at", "for", "with", "from", "by", "on", "is", "are",
                  "was", "were", "be", "will", "we", "they", "i", "you", "he", "she", "it", "invoiced", "paid",
                  "signed", "called", "joined", "left", "met", "emailed", "sent", "told", "asked", "client",
                  "vendor", "customer", "partner", "company", "firm"}


class LowercaseDetector:
    name = "lowercase"

    def __init__(self, gazetteer: gz.Gazetteer | None = None) -> None:
        self.gz = gazetteer if gazetteer is not None else gz.default()

    def detect(self, text: str) -> list[Span]:
        lc = self.gz.lowercase
        words = [(m.start(), m.end(), m.group()) for m in WORD_RE.finditer(text)]
        out: list[Span] = self._unknown_companies(text, words)
        if not lc or not any(lc.values()):
            return out
        taken = [(s.start, s.end) for s in out]
        i = 0
        while i < len(words):
            if any(a <= words[i][0] < b for a, b in taken):
                i += 1
                continue
            span = self._at(text, words, i, lc)
            if span is None:
                i += 1
                continue
            out.append(span)
            while i < len(words) and words[i][0] < span.end:
                i += 1
        return out

    def _unknown_companies(self, text: str, words: list[tuple[int, int, str]]) -> list[Span]:
        """1-3 lower-case words + an unambiguous company ending, even if the company is unknown."""
        out: list[Span] = []
        lowered = [w[2] for w in words]
        for j in range(len(words)):
            for suffix in STRONG_SUFFIXES:
                k = len(suffix)
                if tuple(lowered[j:j + k]) != suffix or j == 0:
                    continue
                if any(text[words[m][1]:words[m + 1][0]] != " " for m in range(j, j + k - 1)):
                    continue
                first = j
                while first > 0 and j - first < 3 and lowered[first - 1] not in NOT_IN_COMPANY \
                        and text[words[first - 1][1]:words[first][0]] == " ":
                    first -= 1
                if first < j:
                    end = words[j + k - 1][1]
                    out.append(Span(words[first][0], end, Label.CLIENT_NAME, "gazetteer.lower_company", 0.8,
                                    f'Name ending in "{" ".join(suffix)}", written in lower case'))
                break
        return out

    def _phrase(self, words: list[tuple[int, int, str]], i: int, n: int, text: str) -> str | None:
        """The words i..i+n-1 joined by single spaces, or None if anything but spaces separates them."""
        for k in range(i, i + n - 1):
            if text[words[k][1]:words[k + 1][0]] != " ":
                return None
        return " ".join(w[2] for w in words[i:i + n])

    def _at(self, text: str, words: list, i: int, lc: dict[str, frozenset[str]]) -> Span | None:
        if words[i][2] in PROJECT_WORDS and i + 1 < len(words) and text[words[i][1]:words[i + 1][0]] == " ":
            nxt = words[i + 1][2]
            if any(nxt in v for v in lc.values()):
                return Span(words[i][0], words[i + 1][1], Label.COMPANY_INFO, "gazetteer.lower_project", 0.8,
                            "Project word + a name that is not an ordinary English word, written in lower case")
        for n in range(min(MAX_WORDS, len(words) - i), 0, -1):
            phrase = self._phrase(words, i, n, text)
            if phrase is None:
                continue
            start, end = words[i][0], words[i + n - 1][1]

            # company + legal suffix: "oracle corporation", "zentrix technologies pvt ltd"
            if self.gz.companies.get(phrase) is not None and i + n < len(words):
                j = i + n
                if words[j][2] in LEGAL_SUFFIX and text[end:words[j][0]] in (" ", ", "):
                    while j + 1 < len(words) and words[j + 1][2] in SUFFIX_FILLER and \
                            text[words[j][1]:words[j + 1][0]] == " ":
                        j += 1
                    return Span(start, words[j][1], Label.CLIENT_NAME, "gazetteer.lower_company", 0.85,
                                "Listed company followed by a legal suffix, written in lower case")
            if phrase in lc.get("company", ()):
                return Span(start, end, Label.CLIENT_NAME, "gazetteer.lower_company", 0.7,
                            "Listed company that is not an ordinary English word, written in lower case")
            if phrase in lc.get("place", ()):
                conf = 0.75 if n > 1 else 0.65
                return Span(start, end, Label.ADDRESS, "gazetteer.lower_place", conf,
                            "Place name that is not an ordinary English word, written in lower case")
            if n == 2:
                first, last = words[i][2], words[i + 1][2]
                f_hit, l_hit = self.gz.first_names.get(first), self.gz.last_names.get(last)
                if (f_hit and l_hit and f_hit[0] == "clear" and l_hit[0] == "clear"
                        and (first in lc.get("first", ()) or last in lc.get("last", ()))):
                    return Span(start, end, Label.NAME, "gazetteer.lower_name", 0.8,
                                "Known first name + surname, written in lower case")
            if n == 1:
                w = words[i][2]
                if w in lc.get("first", ()) or w in lc.get("last", ()):
                    return Span(start, end, Label.NAME, "gazetteer.lower_name", 0.65,
                                "Known name that is not an ordinary English word, written in lower case")
        return None
