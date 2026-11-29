"""Build Bastion's name and place lists from public datasets.

Run ONCE on a computer with internet (the app itself never goes online):

    uv run python scripts/build_data.py

Downloads are cached in data_cache/ (not committed). Output goes to
src/bastion/data/: names_first.tsv, names_last.tsv, places.tsv, manifest.json.
Those files ARE committed, so everyone else gets them with the code.

Sources (all free to use; see docs/DATA_SOURCES.md):
    S  US Social Security baby names, 1880-present ........ public domain
    C  US Census 2010 surnames ............................ public domain
    W  Wikidata given names ............................... CC0
    G  GeoNames cities with population > 15,000 ........... CC BY 4.0
    I  GeoNames India (localities and towns) .............. CC BY 4.0

Every word is classified with word-frequency data (wordfreq):
    clear      rarely an ordinary English word, or used far more as a name;
    ambiguous  also a common word (Grace, Will, Mobile): needs context;
    dropped    an extremely common word (The, Of): never used.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data_cache"
OUT = ROOT / "src" / "bastion" / "data"

USER_AGENT = ("BastionDataBuild/1.0 (+https://github.com/Umashanker1982/bastion-dlp; "
              "offline PII scrubber, one-time dataset build)")

SOURCES = {
    "ssa": {"letter": "S", "url": "https://www.ssa.gov/oact/babynames/names.zip",
            "file": "ssa_names.zip", "licence": "Public domain (US Government work)"},
    "census": {"letter": "C", "url": "https://www2.census.gov/topics/genealogy/2010surnames/names.zip",
               "file": "census_surnames_2010.zip", "licence": "Public domain (US Government work)"},
    "geonames_cities": {"letter": "G", "url": "https://download.geonames.org/export/dump/cities15000.zip",
                        "file": "cities15000.zip", "licence": "CC BY 4.0, GeoNames (geonames.org)"},
    "geonames_india": {"letter": "I", "url": "https://download.geonames.org/export/dump/IN.zip",
                       "file": "IN.zip", "licence": "CC BY 4.0, GeoNames (geonames.org)"},
    "wikidata": {"letter": "W", "url": "https://query.wikidata.org/sparql",
                 "file": "wikidata_given_names_v2.json", "licence": "CC0 1.0 (Wikidata)"},
}

# Wikidata classes: given name, male given name, female given name, unisex given name.
WIKIDATA_CLASSES = ["Q202444", "Q12308941", "Q11879590", "Q3409032"]

NAME_RE = re.compile(r"^[A-Z][A-Za-z'\-]{1,19}$")
PLACE_RE = re.compile(r"^[A-Za-z][A-Za-z .'\-]{1,40}$")

# Classification thresholds (Zipf scale: 6 = "the"-level common, 3 = rare).
DROP_ZIPF = 6.0          # names: never use words this common
CLEAR_ZIPF = 4.0         # below this, a word is rare enough to trust as a name
NAME_DOMINANCE = 1.0     # log10(people with the name) - zipf >= this -> mostly a name
PLACE_DROP_ZIPF = 5.5
BIG_CITY = 1_000_000
MIN_SSA_COUNT = 50       # total births across all years
MIN_CENSUS_COUNT = 100   # people with the surname
INDIA_FEATURES = {"PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLX"}
INDIA_MIN_POP_PPL = 50_000


# --------------------------------------------------------------------------- downloads

def download(key: str, force: bool = False) -> Path | None:
    src = SOURCES[key]
    dest = CACHE / src["file"]
    if dest.exists() and not force:
        if _valid_zip(dest):
            print(f"  [cache] {dest.name}")
            return dest
        print(f"  [cache] {dest.name} is not a valid zip file; downloading again")
        dest.unlink()
    CACHE.mkdir(exist_ok=True)
    for attempt in range(1, 4):
        try:
            print(f"  [get]   {src['url']}  (attempt {attempt})")
            req = urllib.request.Request(src["url"], headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=120) as resp:
                dest.write_bytes(resp.read())
            if not _valid_zip(dest):
                size = dest.stat().st_size
                dest.unlink()
                raise ValueError(f"server sent {size:,} bytes that are not a zip file (probably a block page)")
            print(f"          {dest.stat().st_size / 1e6:.1f} MB")
            return dest
        except Exception as exc:  # network errors of any kind
            print(f"          failed: {type(exc).__name__}: {exc}")
            time.sleep(2 * attempt)
    print(f"  !! Could not download {key}. Open this link in a web browser:\n"
          f"     {src['url']}\n     and save it as: {dest}\n     then run this script again.")
    return None


def _valid_zip(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 1000 and zipfile.is_zipfile(path)


WIKIDATA_PAGE = 10_000


def fetch_wikidata(force: bool = False) -> Path | None:
    dest = CACHE / SOURCES["wikidata"]["file"]
    if dest.exists() and not force:
        print(f"  [cache] {dest.name}")
        return dest
    CACHE.mkdir(exist_ok=True)
    labels: set[str] = set()
    for cls in WIKIDATA_CLASSES:
        offset = 0
        while True:
            query = ("SELECT ?label WHERE { ?item wdt:P31 wd:%s ; rdfs:label ?label . "
                     "FILTER(LANG(?label) = \"en\") } ORDER BY ?label LIMIT %d OFFSET %d"
                     % (cls, WIKIDATA_PAGE, offset))
            url = SOURCES["wikidata"]["url"] + "?" + urllib.parse.urlencode({"query": query, "format": "json"})
            rows = None
            for attempt in range(1, 4):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                               "Accept": "application/sparql-results+json"})
                    with urllib.request.urlopen(req, timeout=180) as resp:
                        rows = json.loads(resp.read().decode("utf-8"))["results"]["bindings"]
                    break
                except Exception as exc:
                    print(f"  [get]   Wikidata {cls} rows {offset:,}+ failed (attempt {attempt}): "
                          f"{type(exc).__name__}")
                    time.sleep(5 * attempt)
            if rows is None:
                print(f"  !! Wikidata {cls}: stopped at {offset:,} rows")
                break
            labels.update(r["label"]["value"] for r in rows)
            print(f"  [get]   Wikidata given names {cls}: rows {offset:,} to {offset + len(rows):,}")
            if len(rows) < WIKIDATA_PAGE:
                break
            offset += WIKIDATA_PAGE
            time.sleep(1)  # be polite to the public query service
    if not labels:
        print("  !! Wikidata unavailable; continuing without it.")
        return None
    dest.write_text(json.dumps(sorted(labels)), encoding="utf-8")
    return dest


# --------------------------------------------------------------------------- parsers (tested)

def parse_ssa(path: Path) -> dict[str, int]:
    """yobYYYY.txt files with lines 'Name,Sex,Count' -> total count per name."""
    totals: dict[str, int] = {}
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if not re.match(r"yob\d{4}\.txt$", Path(info.filename).name):
                continue
            for line in zf.read(info).decode("utf-8", "replace").splitlines():
                parts = line.split(",")
                if len(parts) == 3 and parts[2].isdigit():
                    totals[parts[0]] = totals.get(parts[0], 0) + int(parts[2])
    return totals


def parse_census(path: Path) -> dict[str, int]:
    """Names_2010Census.csv with columns name,rank,count,... -> count per surname."""
    out: dict[str, int] = {}
    with zipfile.ZipFile(path) as zf:
        member = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        reader = csv.DictReader(io.StringIO(zf.read(member).decode("utf-8", "replace")))
        for row in reader:
            name = (row.get("name") or "").strip()
            count = (row.get("count") or "").strip()
            if name and count.isdigit() and name.isalpha():
                out[name.title()] = int(count)
    return out


def parse_geonames(path: Path, features: set[str] | None, min_pop_ppl: int,
                   alternates_min_pop: int) -> dict[str, int]:
    """GeoNames dump rows -> {place name: population}.

    features: keep only these feature codes (plus PPL with population >= min_pop_ppl);
    None keeps every row. Alternate spellings are kept only for big places.
    """
    out: dict[str, int] = {}
    with zipfile.ZipFile(path) as zf:
        member = next(n for n in zf.namelist() if n.endswith(".txt") and "readme" not in n.lower())
        for line in zf.read(member).decode("utf-8", "replace").splitlines():
            cols = line.split("\t")
            if len(cols) < 15:
                continue
            code = cols[7]
            pop = int(cols[14]) if cols[14].isdigit() else 0
            if features is not None and code not in features and not (code == "PPL" and pop >= min_pop_ppl):
                continue
            names = {cols[1], cols[2]}
            if pop >= alternates_min_pop:
                names.update(a for a in cols[3].split(",") if len(a) >= 4)
            for name in names:
                name = name.strip()
                if PLACE_RE.match(name) and name.count(" ") < 4:
                    out[name] = max(out.get(name, 0), pop)
    return out


# --------------------------------------------------------------------------- classification

def _zipf(word: str) -> float:
    from wordfreq import zipf_frequency

    return zipf_frequency(word.lower(), "en")


def classify_name(name: str, people: int) -> str | None:
    """'clear', 'ambiguous', or None (drop). `people` = how many people have it (0 if unknown)."""
    if not NAME_RE.match(name):
        return None
    z = _zipf(name)
    if z >= DROP_ZIPF:
        return None
    if z < CLEAR_ZIPF:
        return "clear"
    if people > 0 and math.log10(people) - z >= NAME_DOMINANCE:
        return "clear"
    return "ambiguous"


def classify_place(name: str, population: int) -> str | None:
    if " " in name:
        return "clear"
    z = _zipf(name)
    if z >= PLACE_DROP_ZIPF:
        return None
    if population >= BIG_CITY or z < CLEAR_ZIPF:
        return "clear"
    return "ambiguous"


def merge(table: dict[str, tuple[str, set[str]]], name: str, cls: str, letter: str) -> None:
    key = name.lower()
    if key in table:
        old_cls, letters = table[key]
        table[key] = ("clear" if "clear" in (old_cls, cls) else "ambiguous", letters | {letter})
    else:
        table[key] = (cls, {letter})


def write_tsv(path: Path, table: dict[str, tuple[str, set[str]]], title: str) -> None:
    lines = [f"# {title}. Built by scripts/build_data.py. Columns: name, class, sources.",
             "# Sources: S=US SSA, C=US Census, W=Wikidata, G=GeoNames cities, I=GeoNames India."]
    lines += [f"{k}\t{cls}\t{''.join(sorted(src))}" for k, (cls, src) in sorted(table.items())]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- main

def _safe(label: str, fn, path: Path | None, *args):
    """Run a parser; a broken file is reported and skipped, never a crash."""
    if path is None:
        return None
    try:
        return fn(path, *args)
    except Exception as exc:
        print(f"  !! {label}: could not read {path.name} ({type(exc).__name__}: {exc}); skipped")
        return None


def build(force: bool = False) -> int:
    print("Bastion data build\n==================\nDownloading (cached in data_cache/):")
    ssa = download("ssa", force)
    census = download("census", force)
    cities = download("geonames_cities", force)
    india = download("geonames_india", force)
    wiki = fetch_wikidata(force)

    first: dict[str, tuple[str, set[str]]] = {}
    last: dict[str, tuple[str, set[str]]] = {}
    places: dict[str, tuple[str, set[str]]] = {}
    used: dict[str, int] = {}

    print("\nProcessing:")
    ssa_counts = _safe("SSA", parse_ssa, ssa) or {}
    for name, count in ssa_counts.items():
        if count >= MIN_SSA_COUNT and (cls := classify_name(name, count)):
            merge(first, name, cls, "S")
    if ssa_counts:
        used["ssa"] = len(ssa_counts)
    print(f"  SSA names read: {len(ssa_counts):,}")

    if wiki:
        labels = json.loads(wiki.read_text(encoding="utf-8"))
        for name in labels:
            if cls := classify_name(name, ssa_counts.get(name, 0)):
                merge(first, name, cls, "W")
        used["wikidata"] = len(labels)
        print(f"  Wikidata given names read: {len(labels):,}")

    counts = _safe("Census", parse_census, census)
    if counts:
        for name, count in counts.items():
            if count >= MIN_CENSUS_COUNT and (cls := classify_name(name, count)):
                merge(last, name, cls, "C")
        used["census"] = len(counts)
        print(f"  Census surnames read: {len(counts):,}")

    rows = _safe("GeoNames cities", parse_geonames, cities, None, 0, BIG_CITY)
    if rows:
        for name, pop in rows.items():
            if cls := classify_place(name, pop):
                merge(places, name, cls, "G")
        used["geonames_cities"] = len(rows)
        print(f"  GeoNames city names read: {len(rows):,}")

    rows = _safe("GeoNames India", parse_geonames, india, INDIA_FEATURES, INDIA_MIN_POP_PPL, BIG_CITY)
    if rows:
        for name, pop in rows.items():
            if cls := classify_place(name, pop):
                merge(places, name, cls, "I")
        used["geonames_india"] = len(rows)
        print(f"  GeoNames India names read: {len(rows):,}")

    if not (first or last or places):
        print("\nNothing was downloaded, so nothing was written. Check your internet and try again.")
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    write_tsv(OUT / "names_first.tsv", first, "First names")
    write_tsv(OUT / "names_last.tsv", last, "Surnames")
    write_tsv(OUT / "places.tsv", places, "Places")

    def counts(t: dict[str, tuple[str, set[str]]]) -> dict[str, int]:
        return {"total": len(t), "clear": sum(1 for c, _ in t.values() if c == "clear"),
                "ambiguous": sum(1 for c, _ in t.values() if c == "ambiguous")}

    manifest = {
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "thresholds": {"drop_zipf": DROP_ZIPF, "clear_zipf": CLEAR_ZIPF,
                       "name_dominance": NAME_DOMINANCE, "place_drop_zipf": PLACE_DROP_ZIPF,
                       "big_city": BIG_CITY, "min_ssa_count": MIN_SSA_COUNT,
                       "min_census_count": MIN_CENSUS_COUNT},
        "inputs_read": used,
        "outputs": {"names_first": counts(first), "names_last": counts(last), "places": counts(places)},
        "sources": {k: {"url": v["url"], "licence": v["licence"], "used": k in used}
                    for k, v in SOURCES.items()},
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print("\nWritten to src/bastion/data/:")
    for name, c in manifest["outputs"].items():
        print(f"  {name:<12} {c['total']:>8,}  (clear {c['clear']:,}, ambiguous {c['ambiguous']:,})")
    size = sum((OUT / f).stat().st_size for f in ("names_first.tsv", "names_last.tsv", "places.tsv"))
    print(f"  total size   {size / 1e6:.1f} MB")
    missing = [k for k in SOURCES if k not in used]
    if missing:
        print(f"\nNot used (download failed): {', '.join(missing)}. Re-run later to add them.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="download again even if cached")
    sys.exit(build(parser.parse_args().force))
