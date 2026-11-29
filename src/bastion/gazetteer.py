"""Gazetteers: the name and place lists Bastion looks words up in.

Two sources are merged at start-up:
* curated seed lists shipped with the code (seed_*.txt), always "clear";
* compiled public datasets (names_first.tsv, names_last.tsv, places.tsv), produced
  once by scripts/build_data.py. They are optional: without them Bastion still
  works on the seed lists.

Each entry has a class:
* "clear":     a name or place that is rarely an ordinary English word (Priyadarshini, Hyderabad);
* "ambiguous": also a common word (Grace, Will, Mobile), so it needs extra context.

Lookups are plain set membership on lower-case text: O(1) per word.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

DATA_DIR = Path(str(resources.files("bastion") / "data"))

SOURCE_NAMES = {
    "K": "Bastion curated list",
    "S": "US Social Security names",
    "W": "Wikidata given names",
    "C": "US Census surnames",
    "G": "GeoNames world cities",
    "I": "GeoNames India localities",
}


@dataclass
class Lexicon:
    """One list (first names, surnames or places): word -> (class, sources)."""

    entries: dict[str, tuple[str, str]] = field(default_factory=dict)

    def add(self, key: str, cls: str, sources: str) -> None:
        key = key.lower()
        old = self.entries.get(key)
        if old is None:
            self.entries[key] = (cls, sources)
            return
        merged_cls = "clear" if "clear" in (cls, old[0]) else "ambiguous"
        merged_src = "".join(sorted(set(old[1]) | set(sources)))
        self.entries[key] = (merged_cls, merged_src)

    def get(self, key: str) -> tuple[str, str] | None:
        return self.entries.get(key.lower())

    def __len__(self) -> int:
        return len(self.entries)


@dataclass
class Gazetteer:
    first_names: Lexicon
    last_names: Lexicon
    places: Lexicon
    max_place_words: int

    @property
    def sizes(self) -> dict[str, int]:
        return {"first_names": len(self.first_names), "last_names": len(self.last_names),
                "places": len(self.places)}


def describe_sources(sources: str) -> str:
    return " + ".join(SOURCE_NAMES.get(s, s) for s in sources)


def _read_seed(path: Path, lexicon: Lexicon, one_per_line: bool) -> None:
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


def load(data_dir: Path = DATA_DIR) -> Gazetteer:
    first, last, places = Lexicon(), Lexicon(), Lexicon()
    _read_tsv(data_dir / "names_first.tsv", first)
    _read_tsv(data_dir / "names_last.tsv", last)
    _read_tsv(data_dir / "places.tsv", places)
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

    max_words = max((k.count(" ") + 1 for k in places.entries), default=1)
    return Gazetteer(first, last, places, min(max_words, 4))


_cached: Gazetteer | None = None


def default() -> Gazetteer:
    global _cached
    if _cached is None:
        _cached = load()
    return _cached
