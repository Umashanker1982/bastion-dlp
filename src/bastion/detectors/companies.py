"""Company detector: looks word sequences up in the company list.

The list (companies.tsv + seed_companies.txt) holds core company names with the
legal suffix removed ("Microsoft", "Goldman Sachs", "Tata Consultancy Services").
The detector scans the text word by word and, at each word that starts with a
capital letter or digit, tries the longest sequence first (up to 6 words). A
match must also end on a capitalised word, so "Apple pie" is not "Apple Pie Inc".

If a legal suffix follows the match ("Infosys Ltd", "Microsoft Corporation") it is
included in the span and the confidence goes up.

Confidence (the engine keeps 0.5 and above; Phase 4 adds context on top):
    curated or rare name, several words   0.92   (beats a first-name + surname guess:
                                                 "Goldman Sachs" is the bank, not a person)
    curated or rare name, one word        0.65   (0.55 at the start of a sentence)
    also a common English word            0.35   ("Apple", "Target": needs context)
"""
from __future__ import annotations

import re

from bastion import gazetteer as gz
from bastion.detectors.gazetteer import _sentence_initial
from bastion.types import Label, Span

WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9&.'\-]*(?<![.'\-])|&")
LEGAL_SUFFIX_RE = re.compile(
    r",?\s+(?:Inc|Incorporated|Corp|Corporation|Co|Company|Ltd|Limited|LLC|PLC|LLP|LP|"
    r"Pvt\.?\s+Ltd|Private\s+Limited|Holdings|Group|AG|SA|NV|SE|GmbH)\b\.?"
)


def _capital(word: str) -> bool:
    return word[0].isupper() or word[0].isdigit()


class CompanyDetector:
    name = "companies"

    def __init__(self, gazetteer: gz.Gazetteer | None = None) -> None:
        self.gz = gazetteer if gazetteer is not None else gz.default()

    def detect(self, text: str) -> list[Span]:
        lex = self.gz.companies
        if not lex.entries:
            return []
        words = [(m.start(), m.end(), m.group()) for m in WORD_RE.finditer(text)]
        out: list[Span] = []
        i = 0
        while i < len(words):
            if not _capital(words[i][2]):
                i += 1
                continue
            for n in range(min(self.gz.max_company_words, len(words) - i), 0, -1):
                last = words[i + n - 1]
                if not _capital(last[2]):
                    continue
                start, end = words[i][0], last[1]
                surface = text[start:end]
                if "\n" in surface:
                    continue
                hit = lex.get(" ".join(surface.split()))
                if hit is None:
                    continue
                cls, src = hit
                if cls == "clear":
                    conf = 0.92 if n > 1 else 0.65
                    if n == 1 and _sentence_initial(text, start):
                        conf -= 0.1
                else:
                    conf = 0.35
                reason = f"Company ({cls}) in {gz.describe_sources(src)}"
                suffix = LEGAL_SUFFIX_RE.match(text, end)
                if suffix:
                    end = suffix.end()
                    conf = max(conf, 0.85)
                    reason += " + legal suffix"
                out.append(Span(start, end, Label.CLIENT_NAME, "gazetteer.company", round(conf, 2), reason))
                while i < len(words) and words[i][0] < end:
                    i += 1
                break
            else:
                i += 1
        return out
