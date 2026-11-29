"""Pattern detector: finds sensitive text that has a recognisable SHAPE.

Covers: US street addresses, Indian plot/flat addresses, building names,
companies with legal suffixes (Corp, Ltd, Pvt Ltd...), internal project names,
versioned code names (Titan v2), internal servers and links, @handles, emails,
phone numbers and dates of birth.

Every regex is compiled once at import time. Each rule can run a small
post-check (`refine`) that trims or rejects a match, which is where most
false-positive handling for patterns lives.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from bastion.types import Label, Span

# --------------------------------------------------------------------------- word lists

US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH "
    "NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()

# Common USPS street suffixes (Publication 28), long and short forms.
STREET_SUFFIXES = (
    "Avenue Ave Street St Road Rd Boulevard Blvd Drive Dr Lane Ln Way Court Ct Place Pl "
    "Terrace Ter Parkway Pkwy Highway Hwy Circle Cir Trail Trl Pike Row Expressway Expy Marg"
).split()

ORG_STRONG = [
    r"Pvt\.?\s+Ltd", r"Private\s+Limited", r"Corp(?:oration)?", r"Inc(?:orporated)?", r"LLC",
    r"L\.L\.C", r"LLP", r"Ltd", r"Limited", r"GmbH", r"PLC", r"plc", r"S\.A", r"AG",
]
ORG_WEAK = [
    "Company", "Co", "Holdings", "Technologies", "Solutions", "Systems", "Labs", "Industries",
    "Enterprises", "Group", "Bank", "Partners", "Ventures", "Capital", "Consulting", "Networks",
    "Software", "Pharmaceuticals", "Pharma", "Logistics", "Analytics",
]

BUILDING_SUFFIXES = [
    r"Towers?", r"Tech\s+Park", r"IT\s+Park", r"Business\s+Park", r"Building", r"Plaza",
    r"Complex", r"Mall", r"Centre", r"Center", r"Heights", r"Residency", r"Apartments",
    r"Enclave", r"Arcade", r"Chambers",
]

# Words that may start a capitalised run but are not part of a name.
LEADING_STOPWORDS = {
    "the", "our", "their", "your", "his", "her", "its", "this", "that", "these", "those",
    "a", "an", "and", "or", "with", "at", "by", "from", "for", "to", "of", "in", "on",
    "yesterday", "today", "tomorrow", "when", "while", "after", "before", "then", "also",
    "both", "all", "new", "old", "dear", "hi", "hello", "thanks", "please", "meanwhile",
}

# "Data Center", "Call Centre": generic phrases, not real buildings.
GENERIC_BUILDING_WORDS = {
    "data", "call", "customer", "service", "support", "shopping", "test", "testing", "operations",
    "command", "control", "training", "help", "contact", "distribution", "fulfilment",
    "fulfillment", "processing", "innovation", "research", "development", "computer",
    "community", "business", "health", "sports", "fitness", "medical", "learning", "resource",
    "resources", "security", "network", "office", "excellence", "competence", "delivery",
}

# "Sales Group", "Finance Systems": internal departments, not client companies.
DEPARTMENT_WORDS = {
    "sales", "marketing", "finance", "financial", "legal", "hr", "engineering", "product",
    "support", "operations", "it", "admin", "administration", "procurement", "security",
    "research", "data", "design", "risk", "compliance", "audit", "accounts", "payroll",
    "infrastructure", "platform", "devops", "qa", "quality", "customer", "service", "services",
    "strategy", "management", "executive", "leadership", "internal", "global", "regional",
}

# "Project Manager" is a job, not a project.
PROJECT_NOT_NAMES = {
    "manager", "management", "lead", "leader", "plan", "planning", "team", "office", "status",
    "update", "updates", "kickoff", "review", "meeting", "scope", "charter", "owner", "sponsor",
    "board", "budget", "timeline", "schedule", "report", "goals", "phase", "director",
}

# Public products and generic words that look like "Name vN" but are not secrets.
VERSION_NOT_SECRET = {
    "python", "windows", "ios", "android", "java", "node", "ubuntu", "macos", "office", "excel",
    "chrome", "firefox", "safari", "bluetooth", "usb", "http", "https", "tls", "ssl", "wifi",
    "gpt", "claude", "llama", "gemini", "version", "release", "phase", "step", "chapter",
    "section", "page", "figure", "table", "room", "level", "grade", "class", "model", "round",
    "series", "season", "episode", "part", "volume", "vol", "iphone", "galaxy", "pixel",
    "postgres", "postgresql", "mysql", "redis", "kafka", "spark", "react", "angular", "vue",
    "django", "flask", "spacy", "numpy", "pandas", "docker", "kubernetes", "terraform",
}

SERVER_ENV_WORDS = {
    "prod", "production", "dev", "stg", "stage", "staging", "uat", "qa", "test", "db", "sql",
    "srv", "server", "app", "api", "web", "k8s", "node", "cache", "redis", "kafka", "etl",
    "vm", "host", "gw", "lb", "proxy", "bastion", "jump", "mail", "smtp", "ftp", "batch",
}

MONTHS = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
)

# --------------------------------------------------------------------------- regex pieces

_CAP = r"[A-Z][A-Za-z0-9'&.\-]*"           # a capitalised word (Acme, O'Neil, Johnson-Smith)
_CAP_RUN = rf"{_CAP}(?:\s+(?:{_CAP}|&))*"   # Acme Global, Johnson & Johnson


def _alt(words: list[str] | tuple[str, ...]) -> str:
    return "(?:" + "|".join(words) + ")"


US_STREET_RE = re.compile(
    r"\b\d{1,6}[A-Za-z]?\s+"                                     # 742
    r"(?:(?:N|S|E|W|North|South|East|West)\.?\s+)?"              # optional direction
    r"(?:[A-Z][A-Za-z'.\-]*|\d+(?:st|nd|rd|th))"                 # Evergreen / 5th
    r"(?:\s+(?:[A-Z][A-Za-z'.\-]*|\d+(?:st|nd|rd|th))){0,3}"     # more name words
    rf"\s+{_alt(STREET_SUFFIXES)}\b\.?"                          # Terrace / Ave.
    r"(?:,?\s+(?:Apt|Apartment|Suite|Ste|Unit|Floor|Fl)\.?\s*#?\s*[A-Za-z0-9-]+)?"
    rf"(?:,\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){{0,2}},?\s+{_alt(US_STATES)}\b"   # , Austin, TX
    r"(?:\s+\d{5}(?:-\d{4})?)?)?"                                # 78701
)

_IN_ANCHOR = (
    r"(?:(?:Plot|Flat|House|Door|Survey|Shop|Villa|Block)(?:\s+No\.?)?|H\.?\s?No\.?|D\.?\s?No\.?)"
    r"\s*#?\s*\d+[A-Za-z]?(?:[/-]\d+[A-Za-z]?)*"
)
_IN_SEGMENT = r"[A-Z][A-Za-z.'\-]*(?:\s+(?:[A-Z][A-Za-z.'\-]*|\d+(?:st|nd|rd|th)?|of))*"
INDIAN_ADDRESS_RE = re.compile(
    rf"\b{_IN_ANCHOR}(?:,\s*{_IN_SEGMENT}){{1,5}}(?:\s*[-,]?\s*\d{{6}}\b)?"
)

BUILDING_RE = re.compile(rf"\b(?:{_CAP}\s+){{1,3}}{_alt(BUILDING_SUFFIXES)}\b")

ORG_RE = re.compile(
    rf"\b(?:{_CAP}\s+|&\s+){{1,4}}(?P<suffix>{_alt(ORG_STRONG)}|{_alt(ORG_WEAK)})\b\.?"
)

PROJECT_RE = re.compile(
    r"\b(?:Project|Operation|Initiative|Program(?:me)?|Codename|Code\s+name)\s+"
    r"(?P<name>[A-Z][A-Za-z0-9\-]*)(?:\s+(?:v|V)\d+(?:\.\d+)*)?"
)

_PROJECT_NOUNS = r"(?:Architecture|Platform|Service|Engine|API|Pipeline|Portal|Framework|Stack|Migration|Database)"
VERSIONED_RE = re.compile(
    rf"\b(?P<name>[A-Z][A-Za-z0-9]+)(?:[ \-](?:v|V)\d+(?:\.\d+)*|\s+\d+\.\d+)\b"
    rf"(?:\s+{_PROJECT_NOUNS}\b)?"
)

SERVER_RE = re.compile(r"\b(?=[a-z0-9\-]*\d)[a-z][a-z0-9]*(?:-[a-z0-9]+){1,5}\b")
INTERNAL_HOST_RE = re.compile(
    r"\b(?:https?://)?[a-z0-9][a-z0-9.\-]*\.(?:internal|corp|local|lan|intranet|intra)\b"
    r"(?:[/:][^\s,;)\]]*[^\s,;)\].!?:'\"])?"   # a path, but not a sentence's final "."
)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
HANDLE_RE = re.compile(r"(?<![\w.@])@[A-Za-z0-9_](?:[A-Za-z0-9_.]{0,28}[A-Za-z0-9_])?")

PHONE_RES = [
    re.compile(r"(?<!\w)\+\d{1,3}[\s.\-]?(?:\(?\d{1,5}\)?[\s.\-]?){1,4}\d{2,5}\b"),  # +91 98765 43210
    re.compile(r"(?<!\w)\(\d{3}\)\s?\d{3}[\s.\-]\d{4}\b"),                            # (512) 555-0142
    re.compile(r"\b\d{3}[.\-]\d{3}[.\-]\d{4}\b"),                                     # 512-555-0142
    re.compile(r"\b[6-9]\d{4}[\s\-]?\d{5}\b"),                                       # 98765 43210
]

_NUM_DATE = r"\d{1,2}[/.\-]\d{1,2}[/.\-](?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2}"
_TEXT_DATE = (
    rf"\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{MONTHS},?\s+\d{{4}}"
    rf"|{MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}"
)
DOB_RE = re.compile(
    r"\b(?:born(?:\s+on)?|DOB|D\.O\.B\.?|date\s+of\s+birth|birth\s*date|birthday)"
    r"\s*(?:is|was|:|-|=)?\s*(?:on\s+)?"
    rf"(?P<date>{_NUM_DATE}|{_TEXT_DATE})",
    re.IGNORECASE,
)
BORN_YEAR_RE = re.compile(r"\bborn\s+in\s+(?P<date>(?:19|20)\d{2})\b", re.IGNORECASE)

# --------------------------------------------------------------------------- money and ID numbers

_AMOUNT = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_SCALE = r"(?:\s?(?:k|K|M|mn|bn|B|million|billion|thousand|lakhs?|lacs?|crores?|cr|Cr|L)\b)?"
_PERIOD = (r"(?:\s?(?:/|per|an?)\s?(?:year|yr|annum|month|mo|hour|hr|week|day)\b"
           r"|\s?(?:LPA|lpa|PA|p\.a\.)(?![A-Za-z]))?")
MONEY_RE = re.compile(
    rf"(?:(?:US|CA|AU|S)?\$|₹|€|£|\b(?:USD|INR|EUR|GBP|CAD|AUD|SGD|Rs\.?|INR\.?))\s?(?:{_AMOUNT}){_SCALE}{_PERIOD}"
    rf"|\b(?:{_AMOUNT})\s?(?:lakhs?|lacs?|crores?|LPA|lpa|USD|INR|dollars|rupees|bucks)\b{_PERIOD}"
)
# Pay words: a money amount near one of these is someone's pay (personal).
SALARY_CLUES = re.compile(
    r"\b(?:salar(?:y|ies)|pay(?:roll|check|cheque|slip)?|paid\s+(?:him|her|them)|compensation|comp|ctc|package|"
    r"bonus(?:es)?|hike|raise|increment|stipend|wages?|earns?|earning|income|base|lpa|per\s+annum|"
    r"offer(?:ed)?|rsus?|equity|take[-\s]home|in[-\s]hand|gross|net\s+pay|hourly|rate)\b",
    re.IGNORECASE)
# Business words: a money amount near one of these is a confidential company figure.
DEAL_CLUES = re.compile(
    r"\b(?:deal|contract|revenue|budget|invoice[ds]?|purchase\s+order|po|quote[ds]?|valuation|funding|"
    r"arr|mrr|sow|bid|renewal|licen[cs]e|fees?|worth|spend|margin|profit|sales|payment|acv|tcv|"
    r"pipeline|forecast|penalty|settlement)\b",
    re.IGNORECASE)
SSN_RE = re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
CARD_RE = re.compile(r"\b(?:\d[ \-]?){12,18}\d\b")
BANK_ACCOUNT_RE = re.compile(
    r"\b(?:account|acct|a/c)\.?\s*(?:no\.?|number|num|#)?\s*[:#\-]?\s*(?P<num>\d[\d\- ]{5,20}\d)\b",
    re.IGNORECASE)
PAN_RE = re.compile(r"\b[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]\b")        # Indian PAN (4th letter = holder type)
AADHAAR_RE = re.compile(r"(?<![\d][ \-])(?<!\d)[2-9]\d{3}[ \-]\d{4}[ \-]\d{4}(?![ \-]?\d)")  # 4-4-4
PAY_PERIOD_RE = re.compile(r"(?:/|per|an?)\s?(?:year|yr|annum|month|mo|hour|hr|week|day)\b|LPA|lpa|p\.a\.", re.IGNORECASE)

# Verhoeff checksum, used by Aadhaar numbers: random 12-digit numbers fail it 9 times in 10.
_VD = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
       [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
       [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
       [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_VP = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
       [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
       [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def _verhoeff(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VD[c][_VP[i % 8][int(ch)]]
    return c == 0


def _refine_aadhaar(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    return (m.start(), m.end(), -1.0) if _verhoeff(re.sub(r"\D", "", m.group())) else None


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def _money_context(text: str, m: re.Match[str]) -> str:
    """The words around an amount, within the same sentence."""
    left = text[max(0, m.start() - 70):m.start()]
    left = re.split(r"[.!?;\n](?:\s|$)", left)[-1]
    right = text[m.end():m.end() + 40]
    right = re.split(r"[.!?;\n](?:\s|$)", right)[0]
    return f"{left} {right}"


def _refine_salary(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    """Pay: a pay word nearby, or the amount itself is a rate ("$85/hour", "18 LPA")."""
    if PAY_PERIOD_RE.search(m.group()) or SALARY_CLUES.search(_money_context(text, m)):
        return m.start(), m.end(), -1.0
    return None


def _refine_deal(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    return (m.start(), m.end(), -1.0) if DEAL_CLUES.search(_money_context(text, m)) else None


def _refine_card(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    digits = re.sub(r"\D", "", m.group())
    return (m.start(), m.end(), -1.0) if 13 <= len(digits) <= 19 and _luhn(digits) else None


# --------------------------------------------------------------------------- rules

Refine = Callable[[str, re.Match[str]], tuple[int, int, float] | None]


@dataclass(frozen=True)
class Rule:
    name: str
    label: Label
    regex: re.Pattern[str]
    confidence: float
    reason: str
    group: str | int = 0
    refine: Refine | None = None


def _trim_leading_stopwords(text: str, start: int, end: int) -> int | None:
    """Move `start` past leading words like 'The' or 'Yesterday'. None if nothing is left."""
    pos = start
    for word in re.finditer(r"\S+", text[start:end]):
        if word.group().lower().strip(",.") in LEADING_STOPWORDS:
            pos = start + word.end()
            while pos < end and text[pos].isspace():
                pos += 1
        else:
            break
    return pos if pos < end else None


def _refine_building(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    start = _trim_leading_stopwords(text, m.start(), m.end())
    if start is None:
        return None
    words = text[start:m.end()].split()
    if len(words) < 2:
        return None
    name_words = [w.lower() for w in words[:-1] if w.lower() not in ("tech", "it", "business")]
    if name_words and all(w in GENERIC_BUILDING_WORDS for w in name_words):
        return None
    return start, m.end(), -1.0


def _refine_drop_full_stop(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    """Addresses never end with a sentence full stop."""
    end = m.end()
    if text[end - 1:end] == ".":
        end -= 1
    return m.start(), end, -1.0


def _refine_org(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    start = _trim_leading_stopwords(text, m.start(), m.end())
    if start is None or len(text[start:m.end()].split()) < 2:
        return None
    suffix = m.group("suffix")
    strong = any(re.fullmatch(p, suffix) for p in ORG_STRONG)
    if not strong:
        name_words = [w.lower().strip(",.&") for w in text[start:m.end()].split()[:-1]]
        if all(w in DEPARTMENT_WORDS or not w for w in name_words):
            return None
    end = m.end()
    if text[end - 1:end] == "." and not strong and suffix != "Co":
        end -= 1  # sentence full stop, not part of the name
    return start, end, 0.9 if strong else 0.7


def _refine_project(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    if m.group("name").lower() in PROJECT_NOT_NAMES:
        return None
    return m.start(), m.end(), -1.0


def _refine_versioned(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    if m.group("name").lower() in VERSION_NOT_SECRET:
        return None
    return m.start(), m.end(), -1.0


def _refine_server(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    parts = set(m.group().split("-"))
    return (m.start(), m.end(), -1.0) if parts & SERVER_ENV_WORDS else None


# "order number 123-456-7890", "ticket #512-555-0142": a reference number, not a phone.
REFERENCE_BEFORE = re.compile(
    r"\b(?:order|invoice|ticket|ref|reference|po|tracking|case|serial|sku|id|incident|request|"
    r"booking|confirmation|claim|policy|account)\s*(?:no\.?|number|num|#|id)?\s*(?:is|was|:|=|-)?\s*$",
    re.IGNORECASE)


def _refine_phone(text: str, m: re.Match[str]) -> tuple[int, int, float] | None:
    digits = sum(ch.isdigit() for ch in m.group())
    if not 10 <= digits <= 15 or REFERENCE_BEFORE.search(text[max(0, m.start() - 30):m.start()]):
        return None
    return m.start(), m.end(), -1.0


RULES: tuple[Rule, ...] = (
    Rule("pattern.us_street", Label.ADDRESS, US_STREET_RE, 0.9,
         "Street number + name + street type (Ave, St, Terrace...)", refine=_refine_drop_full_stop),
    Rule("pattern.indian_address", Label.ADDRESS, INDIAN_ADDRESS_RE, 0.9,
         "Indian address marker (Plot, Flat, H.No...) + locality", refine=_refine_drop_full_stop),
    Rule("pattern.building", Label.ADDRESS, BUILDING_RE, 0.7,
         "Name ending in a building word (Tower, Tech Park, Plaza...)", refine=_refine_building),
    Rule("pattern.org_suffix", Label.CLIENT_NAME, ORG_RE, 0.8,
         "Name ending in a company suffix (Corp, Inc, Ltd, Pvt Ltd...)", refine=_refine_org),
    Rule("pattern.project", Label.COMPANY_INFO, PROJECT_RE, 0.9,
         "Internal project name (Project / Operation / Initiative + name)", refine=_refine_project),
    Rule("pattern.versioned_codename", Label.COMPANY_INFO, VERSIONED_RE, 0.8,
         "Code name with a version (Titan v2)", refine=_refine_versioned),
    Rule("pattern.internal_host", Label.COMPANY_INFO, INTERNAL_HOST_RE, 0.95,
         "Internal link or host (.internal, .corp, .local...)"),
    Rule("pattern.server", Label.COMPANY_INFO, SERVER_RE, 0.85,
         "Server name with an environment word (prod-db-07)", refine=_refine_server),
    Rule("pattern.email", Label.SENSITIVE_INFO, EMAIL_RE, 0.95, "Email address"),
    Rule("pattern.handle", Label.SENSITIVE_INFO, HANDLE_RE, 0.85, "Social or chat @handle"),
    *(Rule(f"pattern.phone_{i}", Label.SENSITIVE_INFO, rx, 0.85, "Phone number", refine=_refine_phone)
      for i, rx in enumerate(PHONE_RES)),
    Rule("pattern.salary", Label.SENSITIVE_INFO, MONEY_RE, 0.9,
         "Money amount next to a pay word (salary, CTC, bonus, offer...)", refine=_refine_salary),
    Rule("pattern.deal_value", Label.COMPANY_INFO, MONEY_RE, 0.75,
         "Money amount next to a business word (deal, revenue, invoice, budget...)", refine=_refine_deal),
    Rule("pattern.ssn", Label.SENSITIVE_INFO, SSN_RE, 0.95, "US Social Security number format"),
    Rule("pattern.card", Label.SENSITIVE_INFO, CARD_RE, 0.95,
         "Payment card number (passes the Luhn checksum)", refine=_refine_card),
    Rule("pattern.bank_account", Label.SENSITIVE_INFO, BANK_ACCOUNT_RE, 0.9,
         "Number after 'account / acct / a/c'", group="num"),
    Rule("pattern.pan", Label.SENSITIVE_INFO, PAN_RE, 0.9, "Indian PAN card number format"),
    Rule("pattern.aadhaar", Label.SENSITIVE_INFO, AADHAAR_RE, 0.9,
         "Indian Aadhaar number (4-4-4 digits, passes the Verhoeff checksum)", refine=_refine_aadhaar),
    Rule("pattern.dob", Label.DOB, DOB_RE, 0.95,
         "Date next to a birth clue (born, DOB, date of birth)", group="date"),
    Rule("pattern.born_year", Label.DOB, BORN_YEAR_RE, 0.7,
         "Birth year after 'born in'", group="date"),
)


class PatternDetector:
    """Runs every pattern rule over the text and returns candidate spans."""

    name = "patterns"

    def __init__(self, rules: tuple[Rule, ...] = RULES) -> None:
        self.rules = rules

    def detect(self, text: str) -> list[Span]:
        spans: list[Span] = []
        for rule in self.rules:
            for m in rule.regex.finditer(text):
                start, end = m.span(rule.group)
                confidence = rule.confidence
                if rule.refine is not None:
                    refined = rule.refine(text, m)
                    if refined is None:
                        continue
                    r_start, r_end, conf = refined
                    if rule.group == 0:  # refinements adjust whole-match rules only
                        start, end = r_start, r_end
                    if conf >= 0:  # -1 means "keep the rule's confidence"
                        confidence = conf
                while end > start and text[end - 1] in " ,":
                    end -= 1
                if end > start:
                    spans.append(Span(start, end, rule.label, rule.name, confidence, rule.reason))
        return spans
