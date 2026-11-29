"""The judge: turns the detectors' candidate spans into the final redactions.

Detectors are deliberately eager: each reports everything that *might* be private,
with a confidence. The judge weighs that evidence with the sentence around it, in
six small, explainable steps (every step it applies is added to the span's reason).
First, model spans with a stray lower-case word at an edge are trimmed
("Sprint Review for" -> "Sprint Review").

1. Safe vocabulary   drop list/model guesses that are, or sit inside, a job title,
                     business term or tech term ("Sprint Review", "Azure Kubernetes Service").
2. Weak model spans  drop model spans that read like a clause, not a name
                     ("Board will Review the Sales Forecast"), and unknown short
                     acronyms the model calls an organisation ("CAB", "QBR").
3. Context           a word that is both a tool and a name is a tool when the sentence
                     says so ("the Jenkins pipeline", "we use Docker, Kafka and Slack"),
                     and a person when a title says so ("Mr. Jenkins"); a capitalised
                     first word followed by "the/a/your" is a verb ("Mark the date").
4. Agreement         when independent detectors agree on the same words, confidence
                     rises (noisy-OR): an "ambiguous" list hit plus the model's vote
                     is enough. A known company beats the model's "person" guess.
5. Resolve           pick a non-overlapping set: longest span, then highest confidence.
6. Merge             a street address followed by its city becomes one [ADDRESS]
                     ("450 Lexington Ave, New York").

No machine-learning model is involved here: these are fixed, testable rules, and the
whole step takes well under a millisecond on a 500-word page.
"""
from __future__ import annotations

import re
from dataclasses import replace

from bastion import gazetteer as gz
from bastion.detectors.patterns import DEPARTMENT_WORDS
from bastion.types import Label, Span

# Candidates below this confidence are dropped after the judge has weighed them.
MIN_CONFIDENCE = 0.5

HONORIFICS = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "madam", "shri", "smt", "sri",
              "kumari", "km"}
DETERMINERS = {"the", "a", "an", "your", "my", "our", "this", "that", "these", "those", "all",
               "every", "his", "her", "their", "its", "each", "some", "any"}
# Lower-case words allowed inside an organisation or place name ("Bank of America").
NAME_CONNECTORS = {"of", "and", "&", "de", "la", "le", "du", "da", "del", "van", "von", "der", "den",
                   "for", "the", "on", "in", "at", "y", "e", "bin", "al"}
# A tool name followed by one of these is the tool ("the Jenkins pipeline").
TECH_NOUNS = {
    "pipeline", "pipelines", "job", "jobs", "build", "builds", "cluster", "clusters", "topic", "topics",
    "server", "servers", "container", "containers", "image", "images", "instance", "instances",
    "workspace", "workspaces", "channel", "channels", "dashboard", "dashboards", "broker", "brokers",
    "queue", "queues", "stream", "streams", "consumer", "consumers", "producer", "producers", "plugin",
    "plugins", "config", "configuration", "file", "files", "agent", "agents", "node", "nodes", "app",
    "apps", "api", "apis", "sdk", "cli", "version", "versions", "release", "releases", "repo", "repos",
    "repository", "account", "accounts", "license", "licence", "licenses", "integration", "integrations",
    "setup", "deployment", "deployments", "service", "services", "logs", "log", "alerts", "alert",
    "message", "messages", "thread", "threads", "board", "boards", "ticket", "tickets", "query", "queries",
    "table", "tables", "schema", "script", "scripts", "code", "stack", "upgrade", "migration", "compose",
    "hub", "registry", "daemon", "desktop", "engine", "cloud", "connector", "connectors", "bot", "bots",
    "webhook", "webhooks", "token", "tokens", "secret", "secrets", "key", "keys", "job's", "partition",
    "partitions", "cache", "index", "indexes", "notebook", "notebooks", "runner", "runners", "task", "tasks",
    "operator", "operators", "chart", "charts", "controller", "controllers", "driver", "drivers", "executor",
    "executors", "streaming", "sql", "ui", "shell", "session", "sessions", "worker", "workers", "master", "plugin's",
    "pod", "pods", "deployment's", "provider", "providers", "module", "modules", "playbook", "playbooks", "collection",
    "collections", "workflow", "workflows", "trigger", "triggers", "endpoint", "endpoints", "request", "requests",
}
# A tool name right after one of these is the tool ("we use Docker", "deploy via Helm").
TECH_VERBS = {
    "use", "uses", "used", "using", "via", "run", "runs", "running", "ran", "deploy", "deploys",
    "deployed", "deploying", "install", "installs", "installed", "installing", "configure", "configured",
    "configuring", "upgrade", "upgraded", "upgrading", "restart", "restarted", "restarting", "enable",
    "enabled", "disable", "disabled", "migrate", "migrated", "migrating", "integrate", "integrated",
    "containerize", "containerized", "dockerize", "dockerized", "host", "hosted", "monitor", "monitored",
    "posted", "post", "ping", "pinged", "message", "dm", "dm'd", "learn", "learning", "know", "knows",
}
# "on Slack", "in Jira", "via Helm": a tool name after these is the tool.
TECH_PREPOSITIONS = {"on", "in", "into", "via", "over", "through"}  # not "to"/"from": "send it to Jenkins"
# Verbs that start an instruction and are also first names ("Ping Rahul ...").
IMPERATIVE_VERBS = {"ping", "message", "call", "email", "mail", "text", "ask", "tell", "cc", "dm",
                    "remind", "invite", "thank", "meet", "contact", "page", "loop", "tag", "notify",
                    "use", "try", "run", "open", "check", "install", "restart", "deploy", "update", "upgrade"}
# "in Tejas" is a place; "Tejas merged the fix" is a person.
# ("to" and "from" are left out: "send it to Priya", "Neha from Infosys".)
PLACE_BEFORE = {"in", "at", "near", "around", "across", "visit", "visiting", "visited", "based", "office", "offices",
                "branch", "city", "towards", "outside", "inside", "relocated", "relocating", "moved"}
# A word that usually follows a person who is the subject: "Tejas merged", "Divya is pairing".
SUBJECT_VERBS = {"is", "was", "will", "has", "had", "can", "could", "would", "should", "said", "says", "joined", "merged", "fixed", "asked", "sent", "wrote", "owns", "approved", "added", "pushed",
                 "rolled", "shared", "presented", "reviewed", "confirmed", "called", "emailed", "replied", "agreed",
                 "left", "leads", "led", "manages", "managed", "built", "deployed", "found", "raised", "reported"}
# "Sales Group", "Finance Systems", "Platform Team": internal departments.
DEPARTMENT_TAILS = {"group", "team", "teams", "systems", "services", "solutions", "department", "dept",
                    "division", "unit", "office", "ops", "operations", "org", "organisation",
                    "organization", "function", "practice", "desk", "cell", "squad", "pod", "guild"}
WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
GREETINGS = {"hi", "hello", "hey", "dear", "thanks", "thank", "thx", "cheers", "regards", "welcome",
             "congrats", "congratulations", "morning", "evening", "afternoon", "bye", "yo", "hiya", "greetings"}
LIST_SEPARATORS = {",", "and", "or", "&", "/", ", and", ", or", "or the", "and the"}
STREET_SOURCES = ("pattern.us_street", "pattern.indian_address", "pattern.building")
ADDRESS_GAP_RE = re.compile(r"^[ \t]*,?[ \t]*$")
WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#.'\-]*(?<![.'\-])")
SENTENCE_END = ".!?:;\n\"“("


def _note(span: Span, why: str, **changes: object) -> Span:
    return replace(span, reason=f"{span.reason}; {why}", **changes)  # type: ignore[arg-type]


def _family(span: Span) -> str:
    """Detectors that count as independent evidence: pattern, gazetteer lists, ner."""
    return span.source.split(".")[0] if not span.source.startswith("gazetteer.") else span.source


# ----------------------------------------------------------------------------------- 0. tidy model spans

def tidy_model_spans(text: str, candidates: list[Span]) -> list[Span]:
    """The model sometimes includes a lower-case word at the edge of a span
    ("Sprint Review for"). Trim such words so the span can be checked properly.
    A name never includes its possessive "'s" ("Anjali Singh's" -> "Anjali Singh")."""
    out: list[Span] = []
    for s in candidates:
        if s.source.startswith("ner."):
            start, end = s.start, s.end
            while True:
                words = text[start:end].split()
                if len(words) > 1 and words[-1][0].islower():
                    end = start + len(text[start:end].rstrip()[: -len(words[-1])].rstrip())
                elif len(words) > 1 and words[0][0].islower():
                    start += len(words[0])
                    start += len(text[start:end]) - len(text[start:end].lstrip())
                else:
                    break
            if (start, end) != (s.start, s.end):
                s = _note(s, f'trimmed to "{text[start:end]}"', start=start, end=end)
        if s.label is Label.NAME and text[s.start:s.end].endswith(("'s", "’s")) and s.end - s.start > 3:
            s = replace(s, end=s.end - 2)  # "Anjali Singh's" -> "Anjali Singh"
        out.append(s)
    return out


# ----------------------------------------------------------------------------------- 1. safe words

def drop_safe(text: str, candidates: list[Span], is_safe, safe_spans: list[tuple[int, int]] | None = None) -> list[Span]:
    """Remove list and model guesses that are, or lie inside, a safe term.

    Pattern matches are kept (their shape is the evidence), except a match that sits
    strictly inside a longer safe phrase: "Senior Software" (a weak company-suffix
    match) inside the job title "Senior Software Engineer"."""
    spans = safe_spans or ()

    def inside_safe(s: Span) -> bool:
        return any(a <= s.start and s.end <= b for a, b in spans)

    def strictly_inside_safe(s: Span) -> bool:
        return any(a <= s.start and s.end <= b and (b - a) > (s.end - s.start) for a, b in spans)

    out = []
    for s in candidates:
        if s.source.startswith("pattern."):
            if s.source == "pattern.org_suffix" and strictly_inside_safe(s):
                continue
        elif is_safe(text[s.start:s.end]) or inside_safe(s):
            continue
        out.append(s)
    return out


def drop_departments(text: str, candidates: list[Span]) -> list[Span]:
    """Internal departments are not people or clients: "Sales Group", "Finance Systems".
    Names never contain a weekday: "Black Friday"."""
    out = []
    for s in candidates:
        if not s.source.startswith("pattern."):
            words = [w.lower().strip(".,") for w in text[s.start:s.end].split()]
            if len(words) > 1 and all(w in DEPARTMENT_WORDS for w in words[:-1]) and (
                    words[-1] in DEPARTMENT_TAILS or words[-1] in DEPARTMENT_WORDS):
                continue
            if s.label is Label.NAME and any(w in WEEKDAYS for w in words):
                continue
        out.append(s)
    return out


# ----------------------------------------------------------------------------------- 2. weak model spans

def drop_weak_model_spans(text: str, candidates: list[Span]) -> list[Span]:
    company_bounds = {(s.start, s.end) for s in candidates if s.source == "gazetteer.company"}
    out = []
    for s in candidates:
        if s.source.startswith("ner."):
            words = text[s.start:s.end].split()
            if any(w[0].islower() and w.lower() not in NAME_CONNECTORS for w in words):
                continue  # reads like a clause: "Board will Review the Sales Forecast"
            if (len(words) == 1 and words[0].isupper() and len(words[0]) <= 5
                    and (s.start, s.end) not in company_bounds):
                continue  # unknown short acronym: "CAB", "QBR"
        out.append(s)
    return out


# ----------------------------------------------------------------------------------- 3. context

class _Words:
    """The words of the text with their positions, for looking left and right."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.items = [(m.start(), m.end()) for m in WORD_RE.finditer(text)]
        self.index_at = {start: i for i, (start, _) in enumerate(self.items)}

    def word(self, i: int) -> str:
        a, b = self.items[i]
        return self.text[a:b]

    def gap(self, i: int, j: int) -> str:
        """Text strictly between word i and word j (i < j)."""
        return self.text[self.items[i][1]:self.items[j][0]]

    def index_of(self, span: Span) -> tuple[int, int] | None:
        first = self.index_at.get(span.start)
        if first is None:
            return None
        last = first
        while last + 1 < len(self.items) and self.items[last + 1][0] < span.end:
            last += 1
        return first, last


def _sentence_initial(text: str, start: int) -> bool:
    i = start - 1
    while i >= 0 and text[i] in " \t":
        i -= 1
    return i < 0 or text[i] in SENTENCE_END


def _has_honorific(w: _Words, first: int) -> bool:
    return first > 0 and w.word(first - 1).lower().rstrip(".") in HONORIFICS


def _list_neighbour(w: _Words, i: int, step: int) -> int | None:
    """The word next to word i in a list ("A, B and C"), skipping "and"/"or", or None."""
    j = i + step
    if not 0 <= j < len(w.items):
        return None
    between = w.gap(min(i, j), max(i, j))
    if w.word(j).lower() in ("and", "or"):
        k = j + step
        if not 0 <= k < len(w.items):
            return None
        between = " ".join([w.gap(min(j, k), max(j, k)), w.word(j), between] if step < 0
                           else [between, w.word(j), w.gap(min(j, k), max(j, k))])
        j = k
    sep = " ".join(between.replace(",", " , ").split()).replace(" ,", ",").lower()
    return j if sep in LIST_SEPARATORS else None


def _direct_tech_evidence(w: _Words, i: int) -> str | None:
    """A tool noun after the word, or a tool verb / preposition before it."""
    if i + 1 < len(w.items) and w.gap(i, i + 1).strip() == "":
        nxt = w.word(i + 1)
        if nxt.lower() in TECH_NOUNS:
            return f'followed by "{nxt}"'
    if i > 0 and w.gap(i - 1, i).strip() == "":
        prev = w.word(i - 1)
        if prev.lower() in TECH_VERBS or prev.lower() in TECH_PREPOSITIONS:
            return f'after "{prev}"'
    return None


def tool_words(w: _Words, g: gz.Gazetteer) -> dict[int, str]:
    """Words that are both a tool and a name (Jenkins, Kafka, Slack) and that this
    sentence uses as a tool: {word index: why}.

    Evidence starts from a tool noun/verb next to the word ("the Jenkins pipeline",
    "we use Docker") and then spreads along a list ("Docker, Kafka and Slack"), but
    only from real evidence: "Slack and Ruby are my colleagues" stays two names."""
    ambiguous = {i for i in range(len(w.items))
                 if w.word(i).lower() in g.tech_collisions and not _has_honorific(w, i)}
    tools: dict[int, str] = {}
    for i in ambiguous:
        why = _direct_tech_evidence(w, i)
        if why:
            tools[i] = why
    changed = True
    while changed:
        changed = False
        for i in ambiguous - tools.keys():
            for j in (_list_neighbour(w, i, -1), _list_neighbour(w, i, +1)):
                if j is None:
                    continue
                # the neighbour is a tool, a tech term, or itself right after a tool verb
                # ("uses Salesforce and Slack")
                if j in tools or w.word(j).lower() in g.tech_terms or _direct_tech_evidence(w, j):
                    tools[i] = f'listed with "{w.word(j)}"'
                    changed = True
                    break
    return tools


def apply_context(text: str, candidates: list[Span], g: gz.Gazetteer) -> list[Span]:
    w = _Words(text)
    tools = tool_words(w, g)
    out: list[Span] = []
    for s in candidates:
        if s.source.startswith("pattern."):
            out.append(s)
            continue
        idx = w.index_of(s)
        if idx is None:
            out.append(s)
            continue
        first, last = idx
        starts_sentence = _sentence_initial(text, s.start)

        # 1. Trim words that are not part of a name: "Hi Sarah", "Ping Rahul", "Use Postman".
        if first < last and s.label is Label.NAME and w.word(first).lower() in GREETINGS:
            s = _note(s, f'"{w.word(first)}" is a greeting, not part of the name', start=w.items[first + 1][0])
            first += 1
        elif (first < last and s.label is Label.NAME and starts_sentence
                and w.word(first).lower() in IMPERATIVE_VERBS):
            s = _note(s, f'"{w.word(first)}" is an instruction, not part of the name', start=w.items[first + 1][0])
            first += 1

        # 2. A title makes it a person: "Mr. Jenkins", "Dr. Kafka".
        if first == last and _has_honorific(w, first):
            if s.label is not Label.NAME:
                s = replace(s, label=Label.NAME)
            out.append(_note(s, f'after the title "{w.word(first - 1)}"', confidence=max(s.confidence, 0.9)))
            continue

        # 3. A tool here, not a person: "the Jenkins pipeline", "Use Postman".
        if first == last and (first in tools or (
                w.word(first).lower() in g.tech_collisions and first > 0
                and w.word(first - 1).lower() in IMPERATIVE_VERBS | TECH_VERBS)):
            continue

        # 4. A verb at the start of an instruction: "Mark the date".
        if (first == last and s.label is Label.NAME and starts_sentence
                and last + 1 < len(w.items) and w.word(last + 1).lower() in DETERMINERS
                and w.gap(last, last + 1).strip() == ""):
            continue

        out.append(s)
    return out


def _place_context(w: _Words, first: int) -> bool:
    return first > 0 and w.word(first - 1).lower() in PLACE_BEFORE


def _subject_context(w: _Words, last: int) -> bool:
    return (last + 1 < len(w.items) and w.gap(last, last + 1).strip() == ""
            and w.word(last + 1).lower() in SUBJECT_VERBS)


def drop_regions(text: str, candidates: list[Span], regions: frozenset[str]) -> list[Span]:
    """A country, continent or state alone is not an address ("our India team")."""
    return [s for s in candidates if s.label is not Label.ADDRESS or s.source.startswith("pattern.")
            or " ".join(text[s.start:s.end].split()).lower() not in regions]


def _name_or_place(w: _Words, group: list[Span]) -> tuple[Label, str]:
    """Same words found as a name and as a place. In order:
    1. a place word before it ("in Tejas") -> place;
    2. a verb right after it ("Tejas merged", "Divya is") -> person;
    3. a list hit beats a guess by the model alone ("access to Priyadarshini": name list vs model);
    4. if both are backed by lists, follow the model's vote; otherwise the higher confidence."""
    idx = w.index_of(group[0])
    if idx is not None and _place_context(w, idx[0]):
        return Label.ADDRESS, "a place here (after a place word)"
    if idx is not None and _subject_context(w, idx[1]):
        return Label.NAME, "a person here (followed by a verb)"
    listed = {s.label for s in group if s.source.startswith("gazetteer.")}
    if len(listed & {Label.NAME, Label.ADDRESS}) == 1:
        label = next(iter(listed & {Label.NAME, Label.ADDRESS}))
        return label, "the word list outweighs the model's guess"
    model = {s.label for s in group if s.source.startswith("ner.")} & {Label.NAME, Label.ADDRESS}
    if len(model) == 1:
        return next(iter(model)), "the language model's reading of the sentence"
    best = max((s for s in group if s.label in (Label.NAME, Label.ADDRESS)), key=lambda s: s.confidence)
    return best.label, "the stronger evidence"


def settle_label_conflicts(text: str, candidates: list[Span]) -> list[Span]:
    """Same words, different labels:
    * a known company beats the model's place guess ("Capgemini" is a client, not a city);
    * a name or a place is decided by context: "in Tejas" is a place, "Tejas merged" a person."""
    w = _Words(text)
    by_bounds: dict[tuple[int, int], list[Span]] = {}
    for s in candidates:
        by_bounds.setdefault((s.start, s.end), []).append(s)
    out: list[Span] = []
    for (start, end), group in by_bounds.items():
        labels = {s.label for s in group}
        if len(labels) > 1:
            if any(s.source == "gazetteer.company" for s in group):
                group = [s for s in group if not (s.label is Label.ADDRESS and s.source.startswith("ner."))]
            labels = {s.label for s in group}
            if labels >= {Label.NAME, Label.ADDRESS}:
                keep, why = _name_or_place(w, group)
                # Safety net: never choose a label too weak to be redacted over one that is not,
                # or a context rule could turn a redaction into a leak.
                strength = {lab: max(s.confidence for s in group if s.label is lab)
                            for lab in (Label.NAME, Label.ADDRESS)}
                other = Label.ADDRESS if keep is Label.NAME else Label.NAME
                if strength[keep] < MIN_CONFIDENCE <= strength[other]:
                    keep, why = other, "the only reading strong enough to act on"
                group = [_note(s, why) if s.label is keep else s for s in group if s.label is keep
                         or s.label not in (Label.NAME, Label.ADDRESS)]
        out.extend(group)
    return out


# ----------------------------------------------------------------------------------- 4. agreement

def combine_agreement(candidates: list[Span]) -> list[Span]:
    """Same words, same label, independent detectors: confidence = 1 - prod(1 - c)."""
    groups: dict[tuple[int, int, Label], list[Span]] = {}
    for s in candidates:
        groups.setdefault((s.start, s.end, s.label), []).append(s)
    company_bounds = {(s.start, s.end) for s in candidates if s.source == "gazetteer.company"}

    out: list[Span] = []
    for (start, end, label), group in groups.items():
        if label is Label.NAME and (start, end) in company_bounds and all(
                s.source in ("ner.person", "gazetteer.name") for s in group):
            continue  # a known company beats a "person" guess: "Salesforce"
        best = max(group, key=lambda s: s.confidence)
        families = {_family(s) for s in group}
        if len(families) > 1:
            miss = 1.0
            for fam in families:
                miss *= 1.0 - max(s.confidence for s in group if _family(s) == fam)
            others = sorted({s.source for s in group} - {best.source})
            best = _note(best, f"confirmed by {', '.join(others)}", confidence=round(1.0 - miss, 3))
        out.append(best)
    return out


# ----------------------------------------------------------------------------------- 5. resolve

def resolve(candidates: list[Span], min_confidence: float = MIN_CONFIDENCE) -> list[Span]:
    """Pick a non-overlapping set: longer spans win, then higher confidence.
    Deterministic: ties are broken by position and detector name."""
    kept = [s for s in candidates if s.confidence >= min_confidence]
    ordered = sorted(kept, key=lambda s: (-s.length, -s.confidence, s.start, s.source))
    chosen: list[Span] = []
    for span in ordered:
        if not any(span.overlaps(c) for c in chosen):
            chosen.append(span)
    return sorted(chosen, key=lambda s: s.start)


# ----------------------------------------------------------------------------------- 6. merge

def merge_addresses(text: str, spans: list[Span]) -> list[Span]:
    """A street-level address followed (", " or " ") by another address part is one
    address: "450 Lexington Ave, New York". Lists of cities stay separate."""
    out: list[Span] = []
    for s in spans:
        prev = out[-1] if out else None
        if (prev is not None and prev.label is Label.ADDRESS and s.label is Label.ADDRESS
                and prev.source.startswith(STREET_SOURCES)
                and ADDRESS_GAP_RE.match(text[prev.end:s.start])):
            out[-1] = replace(prev, end=s.end, confidence=max(prev.confidence, s.confidence),
                              reason=f"{prev.reason}; joined with the city/area that follows")
            continue
        out.append(s)
    return out


# ----------------------------------------------------------------------------------- all steps

def judge(text: str, candidates: list[Span], g: gz.Gazetteer) -> list[Span]:
    spans = tidy_model_spans(text, candidates)
    spans = drop_safe(text, spans, g.is_safe_phrase, g.safe_spans(text))
    spans = drop_departments(text, spans)
    spans = drop_weak_model_spans(text, spans)
    spans = drop_regions(text, spans, g.regions)
    spans = apply_context(text, spans, g)
    spans = settle_label_conflicts(text, spans)
    spans = combine_agreement(spans)
    spans = resolve(spans)
    return merge_addresses(text, spans)
