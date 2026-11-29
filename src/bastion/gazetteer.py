"""Gazetteers: the name and place lists Bastion looks words up in.

Two sources are merged at start-up:
* curated seed lists shipped with the code (seed_*.txt), always "clear";
* compiled public datasets (names_first.tsv, names_last.tsv, places.tsv,
  companies.tsv, job_titles.txt), produced once by scripts/build_data.py. They are
  optional: without them Bastion still works on the seed lists.

"Safe vocabulary" lists tell the engine what is NOT private:
* job_titles.txt (O*NET): "Marketing Director", "Project Manager";
* business_terms.txt (curated): "Sales Forecast", "Board", "Conference Room";
* tech_terms.txt (curated, the whole software lifecycle): "Kubernetes", "Sprint Review";
* tech_languages.txt (GitHub Linguist): "Python", "TypeScript", "Jupyter Notebook".
A one-word safe term that is also a known person's name (Jenkins, Carter, Ruby) is
taken out of the safe lists: only sentence context can tell which one is meant.

Each entry has a class:
* "clear":     a name or place that is rarely an ordinary English word (Priyadarshini, Hyderabad);
* "ambiguous": also a common word (Grace, Will, Mobile), so it needs extra context.

Lookups are plain set membership on lower-case text: O(1) per word.
"""
from __future__ import annotations

import gc
import hashlib
import os
import pickle
import re
import tempfile
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

DATA_DIR = Path(str(resources.files("bastion") / "data"))

# Words for safe-phrase matching: "Go/No-Go", "CI/CD", "Node.js", "C++" stay whole.
SAFE_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#./\-]*(?<![./\-])")

SOURCE_NAMES = {
    "K": "Bastion curated list",
    "S": "US Social Security names",
    "W": "Wikidata given names",
    "C": "US Census surnames",
    "G": "GeoNames world cities",
    "I": "GeoNames India localities",
    "P": "GeoNames India postal localities",
    "F": "US Census 2020 first names",
    "L": "US Census 2020 surnames",
    "D": "Wikidata people of India",
    "E": "US SEC company register",
    "B": "Wikidata companies of India",
    "T": "GitHub Linguist languages",
}


_SHARED: dict[tuple[str, str], tuple[str, str]] = {}


def _shared(value: tuple[str, str]) -> tuple[str, str]:
    """One shared copy of each (class, sources) pair: there are only a few dozen
    distinct pairs across 500,000 entries, so this saves memory and loading time."""
    return _SHARED.setdefault(value, value)


@dataclass
class Lexicon:
    """One list (first names, surnames or places): word -> (class, sources)."""

    entries: dict[str, tuple[str, str]] = field(default_factory=dict)

    def add(self, key: str, cls: str, sources: str) -> None:
        key = key.lower()
        old = self.entries.get(key)
        if old is None:
            self.entries[key] = _shared((cls, sources))
            return
        merged_cls = "clear" if "clear" in (cls, old[0]) else "ambiguous"
        merged_src = "".join(sorted(set(old[1]) | set(sources)))
        self.entries[key] = _shared((merged_cls, merged_src))

    def get(self, key: str) -> tuple[str, str] | None:
        return self.entries.get(key.lower())

    def __len__(self) -> int:
        return len(self.entries)


MAX_SAFE_WORDS = 6


@dataclass
class Gazetteer:
    first_names: Lexicon
    last_names: Lexicon
    places: Lexicon
    max_place_words: int
    companies: Lexicon = field(default_factory=Lexicon)
    max_company_words: int = 1
    job_titles: frozenset[str] = frozenset()      # lower case
    business_terms: frozenset[str] = frozenset()  # lower case
    tech_terms: frozenset[str] = frozenset()      # lower case (curated + Linguist)
    name_collisions: frozenset[str] = frozenset()  # safe words that are also names
    tech_collisions: frozenset[str] = frozenset()  # tech words that are also names (Jenkins, Kafka)
    regions: frozenset[str] = frozenset()  # countries, continents, states: never an address alone
    # Entries safe to match in lower case ("rahul", "hyderabad", "infosys"), by kind.
    lowercase: dict[str, frozenset[str]] = field(default_factory=dict)

    @property
    def sizes(self) -> dict[str, int]:
        return {"first_names": len(self.first_names), "last_names": len(self.last_names),
                "places": len(self.places), "companies": len(self.companies),
                "job_titles": len(self.job_titles), "business_terms": len(self.business_terms),
                "tech_terms": len(self.tech_terms),
                "lowercase_safe": sum(len(v) for v in self.lowercase.values())}

    def safe_spans(self, text: str) -> list[tuple[int, int]]:
        """(start, end) of every safe phrase in the text, longest match first.
        "deploy to Azure Kubernetes Service" -> the span of "Azure Kubernetes Service"."""
        words = [(m.start(), m.end()) for m in SAFE_WORD_RE.finditer(text)]
        out: list[tuple[int, int]] = []
        i = 0
        while i < len(words):
            for n in range(min(MAX_SAFE_WORDS, len(words) - i), 0, -1):
                start, end = words[i][0], words[i + n - 1][1]
                if self.is_safe_phrase(text[start:end]):
                    out.append((start, end))
                    i += n
                    break
            else:
                i += 1
        return out

    def is_safe_phrase(self, phrase: str) -> bool:
        """True for a job title, business term or tech term ("Marketing Director", "Kubernetes")."""
        key = " ".join(phrase.lower().split())
        return key in self.job_titles or key in self.business_terms or key in self.tech_terms


def describe_sources(sources: str) -> str:
    return " + ".join(SOURCE_NAMES.get(s, s) for s in sources)


def _read_seed(path: Path, lexicon: Lexicon, one_per_line: bool) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for item in ([line] if one_per_line else line.split()):
            lexicon.add(item, "clear", "K")


def _read_tsv(path: Path, lexicon: Lexicon) -> None:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if not line or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3:
                lexicon.add(parts[0], parts[1], parts[2])


def _read_phrases(path: Path) -> frozenset[str]:
    if not path.exists():
        return frozenset()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(" ".join(line.lower().split()))
    return frozenset(out)


def load(data_dir: Path = DATA_DIR) -> Gazetteer:
    first, last, places, companies = Lexicon(), Lexicon(), Lexicon(), Lexicon()
    _read_tsv(data_dir / "names_first.tsv", first)
    _read_tsv(data_dir / "names_last.tsv", last)
    _read_tsv(data_dir / "places.tsv", places)
    _read_tsv(data_dir / "companies.tsv", companies)
    _read_seed(data_dir / "seed_companies.txt", companies, one_per_line=True)
    _read_seed(data_dir / "seed_first_names.txt", first, one_per_line=False)
    _read_seed(data_dir / "seed_last_names.txt", last, one_per_line=False)
    _read_seed(data_dir / "seed_places.txt", places, one_per_line=True)

    # A one-word place that is also a common first name (Austin, Washington, Jordan)
    # cannot be trusted on its own: mark it ambiguous. Context decides later.
    for key, (cls, src) in list(places.entries.items()):
        if " " not in key and cls == "clear":
            fn = first.get(key)
            if fn is not None and fn[0] == "clear":
                places.entries[key] = ("ambiguous", src)

    job_titles = _read_phrases(data_dir / "job_titles.txt")
    business_terms = _read_phrases(data_dir / "business_terms.txt")
    tech_terms = _read_phrases(data_dir / "tech_terms.txt") | _read_phrases(data_dir / "tech_languages.txt")

    # A one-word safe term that is also a clear person's name ("Jenkins", "Carter", "Ruby")
    # is not safe on its own. Phase 4 decides from context ("the Jenkins pipeline").
    def is_clear_name(word: str) -> bool:
        return any((hit := lex.get(word)) is not None and hit[0] == "clear" for lex in (first, last))

    collisions = frozenset(t for t in job_titles | business_terms | tech_terms
                           if " " not in t and is_clear_name(t))
    tech_collisions = collisions & tech_terms
    job_titles, business_terms, tech_terms = (job_titles - collisions, business_terms - collisions,
                                              tech_terms - collisions)

    # A company that is also a safe term ("Strategy", "Datadog") is a tool or a word, not a client.
    for key in list(companies.entries):
        if key in job_titles or key in business_terms or key in tech_terms:
            del companies.entries[key]

    lowercase: dict[str, set[str]] = {"first": set(), "last": set(), "place": set(), "company": set()}
    lc_path = data_dir / "lowercase.tsv"
    if lc_path.exists():
        for line in lc_path.read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                kind, _, key = line.partition("\t")
                if kind in lowercase and key:
                    lowercase[kind].add(key)
    # Never in lower case: anything that is also a safe word ("python", "spark", "kafka").
    for kind in lowercase:
        lowercase[kind] -= job_titles | business_terms | tech_terms | collisions
    regions = _read_phrases(data_dir / "regions.txt")
    lowercase["place"] -= regions

    max_words = max((k.count(" ") + 1 for k in places.entries), default=1)
    max_company = max((k.count(" ") + 1 for k in companies.entries), default=1)
    return Gazetteer(first, last, places, min(max_words, 4), companies=companies,
                     max_company_words=min(max_company, 6), job_titles=job_titles,
                     business_terms=business_terms, tech_terms=tech_terms, name_collisions=collisions,
                     tech_collisions=tech_collisions, regions=regions,
                     lowercase={k: frozenset(v) for k, v in lowercase.items()})


# ----------------------------------------------------------------------------- fast start-up cache
#
# Reading ~500,000 entries from the text lists takes about 0.2-0.8 s. A binary copy
# (pickle) of the loaded lists takes about a quarter of that. The copy lives in the
# user's own cache folder and is rebuilt automatically whenever the lists or Bastion
# change. Any problem with it (missing, damaged, read-only disk) falls back to the text
# lists, so the cache can only make start-up faster, never break it.
# Set BASTION_NO_CACHE=1 to switch it off.

CACHE_FORMAT = 4


def cache_dir() -> Path:
    from bastion.paths import cache_dir as _cache_dir

    return _cache_dir()


def _fingerprint(data_dir: Path) -> str:
    """Changes whenever any list file, the cache format or Bastion's code changes."""
    from bastion import __version__

    h = hashlib.sha256(f"{CACHE_FORMAT}|{__version__}|{Path(__file__).stat().st_mtime_ns}".encode())
    for f in sorted(data_dir.iterdir()):
        if f.suffix in (".tsv", ".txt"):
            st = f.stat()
            h.update(f"{f.name}|{st.st_size}|{st.st_mtime_ns}".encode())
    return h.hexdigest()[:24]


def load_cached(data_dir: Path = DATA_DIR) -> tuple[Gazetteer, str]:
    """Load the lists, from the binary cache when it is valid. Returns (lists, how)."""
    if os.environ.get("BASTION_NO_CACHE"):
        return load(data_dir), "text (cache off)"
    try:
        path = cache_dir() / f"lists-{_fingerprint(data_dir)}.pickle"
    except OSError:
        return load(data_dir), "text"
    if path.exists():
        gc.disable()  # half the unpickling time is the garbage collector scanning new objects
        try:
            with path.open("rb") as fh:
                g = pickle.load(fh)
            if isinstance(g, Gazetteer):
                return g, "cache"
        except Exception:
            pass
        finally:
            gc.enable()
    g = load(data_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob("lists-*.pickle"):
            old.unlink(missing_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            pickle.dump(g, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)  # atomic: never a half-written cache
    except Exception:
        pass
    return g, "text (cache written)"


_cached: Gazetteer | None = None
load_source = "not loaded"


def default() -> Gazetteer:
    global _cached, load_source
    if _cached is None:
        _cached, load_source = load_cached()
    return _cached
