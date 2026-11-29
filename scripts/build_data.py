"""Bastion data pipeline v2: build name, place, company and job-title lists.

Run ONCE on a computer with internet (the app itself never goes online):

    uv run python scripts/build_data.py                    # everything available
    uv run python scripts/build_data.py --disable census2020_last,sec
    uv run python scripts/build_data.py --force            # download again

Pipeline:  raw files (data_cache/)  ->  DuckDB (clean, combine, score with SQL)
           ->  Parquet (data_cache/clean/, for inspection and research)
           ->  compact TSV lists (src/bastion/data/, committed, loaded by the app)

Some sites block scripts. Those files are downloaded by hand in a browser and
copied into data_cache/ under the names listed in MANUAL_FILES below.

Every word is classified with word-frequency data (wordfreq, Zipf scale):
    clear      rarely an ordinary English word, or used far more as a name;
    ambiguous  also a common word (Grace, Will, Mobile, Apple): needs context;
    dropped    extremely common words (The, Of): never used.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data_cache"
CLEAN = CACHE / "clean"
OUT = ROOT / "src" / "bastion" / "data"

USER_AGENT = ("BastionDataBuild/2.0 (+https://github.com/Umashanker1982/bastion-dlp; "
              "offline PII scrubber, one-time dataset build)")

# letter: shown in the app's explanations ("found in US Census 2020 + Wikidata")
SOURCES: dict[str, dict[str, str]] = {
    "ssa": {"letter": "S", "kind": "first", "file": "ssa_names.zip",
            "url": "https://www.ssa.gov/oact/babynames/names.zip",
            "licence": "Public domain (US Government work)", "how": "browser"},
    "census2020_first": {"letter": "F", "kind": "first", "file": "census2020_first_names.xlsx",
                         "url": "https://www.census.gov/topics/population/genealogy/data/2020_names.html",
                         "licence": "Public domain (US Government work)", "how": "browser"},
    "wikidata_given": {"letter": "W", "kind": "first", "file": "wikidata_given_names_v2.json",
                       "url": "https://query.wikidata.org/sparql", "licence": "CC0 1.0 (Wikidata)",
                       "how": "script"},
    "wikidata_india": {"letter": "D", "kind": "first+last", "file": "wikidata_india_names.json",
                       "url": "https://query.wikidata.org/sparql", "licence": "CC0 1.0 (Wikidata)",
                       "how": "script"},
    "census2010_last": {"letter": "C", "kind": "last", "file": "census_surnames_2010.zip",
                        "url": "https://www.datalumos.org (Frequently Occurring Surnames from the 2010 Census)",
                        "licence": "Public domain (US Government work)", "how": "browser"},
    "census2020_last": {"letter": "L", "kind": "last", "file": "census2020_last_names.xlsx",
                        "url": "https://www.census.gov/topics/population/genealogy/data/2020_names.html",
                        "licence": "Public domain (US Government work)", "how": "browser"},
    "geonames_cities": {"letter": "G", "kind": "place", "file": "cities15000.zip",
                        "url": "https://download.geonames.org/export/dump/cities15000.zip",
                        "licence": "CC BY 4.0, GeoNames (geonames.org)", "how": "script"},
    "geonames_india": {"letter": "I", "kind": "place", "file": "IN.zip",
                       "url": "https://download.geonames.org/export/dump/IN.zip",
                       "licence": "CC BY 4.0, GeoNames (geonames.org)", "how": "script"},
    "geonames_postal_india": {"letter": "P", "kind": "place", "file": "IN_postal.zip",
                              "url": "https://download.geonames.org/export/zip/IN.zip",
                              "licence": "CC BY 4.0, GeoNames (geonames.org)", "how": "script"},
    "sec": {"letter": "E", "kind": "company", "file": "sec_company_tickers.json",
            "url": "https://www.sec.gov/files/company_tickers.json",
            "licence": "Public domain (US Government work)", "how": "browser"},
    "wikidata_india_companies": {"letter": "B", "kind": "company", "file": "wikidata_india_companies.json",
                                 "url": "https://query.wikidata.org/sparql", "licence": "CC0 1.0 (Wikidata)",
                                 "how": "script"},
    "onet": {"letter": "O", "kind": "job_title", "file": "onet_job_titles.csv",
             "url": "https://www.onetcenter.org/database.html (O*NET 31.0, Job Titles)",
             "licence": "CC BY 4.0, O*NET 31.0 Database, US Department of Labor", "how": "browser"},
    "hunspell": {"letter": "H", "kind": "dictionary", "file": "hunspell_en_US.dic",
                 "url": "https://raw.githubusercontent.com/wooorm/dictionaries/main/dictionaries/en/index.dic",
                 "licence": "SCOWL licence (permissive, attribution), Copyright 2000-2018 Kevin Atkinson",
                 "how": "script"},
    "linguist": {"letter": "T", "kind": "tech", "file": "linguist_languages.yml",
                 "url": "https://raw.githubusercontent.com/github-linguist/linguist/main/lib/linguist/languages.yml",
                 "licence": "MIT, GitHub Linguist", "how": "script"},
}
MANUAL_FILES = {k: v["file"] for k, v in SOURCES.items() if v["how"] == "browser"}

NAME_RE = re.compile(r"^[A-Z][A-Za-z'\-]{1,19}$")
PLACE_RE = re.compile(r"^[A-Za-z][A-Za-z .'\-]{1,40}$")

# Classification thresholds (Zipf: 6 = as common as "the", 3 = rare).
DROP_ZIPF = 6.0          # names: never use words this common
CLEAR_ZIPF = 4.0         # below this a word is rare enough to trust
NAME_DOMINANCE = 1.0     # log10(people) - zipf >= this -> mostly used as a name
PLACE_DROP_ZIPF = 5.5
COMPANY_DROP_ZIPF = 5.5
BIG_CITY = 1_000_000
MIN_SSA_COUNT = 50
MIN_SURNAME_COUNT = 100
INDIA_FEATURES = {"PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLX"}
INDIA_MIN_POP_PPL = 50_000

# Postal localities in these districts are trusted on their own; elsewhere
# (mostly villages, often named after people) they need context.
URBAN_DISTRICTS = (
    "hyderabad", "rangareddy", "ranga reddy", "medchal", "bangalore", "bengaluru", "mumbai", "thane",
    "pune", "chennai", "kancheepuram", "chengalpattu", "tiruvallur", "kolkata", "delhi", "gurgaon",
    "gurugram", "gautam buddha nagar", "ghaziabad", "faridabad", "ahmedabad", "jaipur", "lucknow",
    "ernakulam", "coimbatore", "visakhapatnam", "nagpur", "indore", "chandigarh", "bhopal", "surat",
    "vadodara", "patna", "khordha", "mysore", "mysuru",
)

COMPANY_SUFFIX_RE = re.compile(
    r"[\s,]+(?:inc|incorporated|corp|corporation|co|company|ltd|limited|llc|l\.l\.c|plc|lp|l\.p|"
    r"llp|n\.?v|s\.?a|ag|se|holdings?|group|trust|bancorp|the|/[a-z]{2,3}|de|cl\s+a|class\s+a|com)\.?$",
    re.IGNORECASE,
)

WIKIDATA_PAGE = 10_000
# given name, male given name, female given name, unisex given name
WIKIDATA_NAME_CLASSES = ["Q202444", "Q12308941", "Q11879590", "Q3409032"]
# business, company, public company, enterprise
WIKIDATA_COMPANY_CLASSES = ["Q4830453", "Q783794", "Q891723", "Q6881511"]


# =============================================================================== downloads

def _valid_zip(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 1000 and zipfile.is_zipfile(path)


def _valid_file(key: str, path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 1000:
        return False
    return _valid_zip(path) if path.suffix in (".zip", ".xlsx") else True


def _http_get(url: str, accept: str | None = None, timeout: int = 180) -> bytes:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
        return resp.read()


def obtain(key: str, force: bool) -> Path | None:
    """Return the cached file for a source, downloading it if a script may."""
    src = SOURCES[key]
    dest = CACHE / src["file"]
    if dest.exists() and not force:
        if _valid_file(key, dest):
            print(f"  [cache]  {key:<26} {dest.name}")
            return dest
        print(f"  [bad]    {key:<26} {dest.name} is damaged; removing it")
        dest.unlink()
    if src["how"] == "browser":
        print(f"  [manual] {key:<26} not found. Download it in a browser from:\n"
              f"             {src['url']}\n             and save it as data_cache/{src['file']}")
        return None
    if key.startswith("wikidata"):
        return fetch_wikidata(key, dest)
    CACHE.mkdir(exist_ok=True)
    if not src["file"].endswith(".zip"):
        try:
            dest.write_bytes(_http_get(src["url"], timeout=120))
            print(f"  [get]    {key:<26} {dest.stat().st_size / 1e6:.1f} MB")
            return dest
        except Exception as exc:
            print(f"  [skip]   {key:<26} could not download ({type(exc).__name__}: {exc})")
            return None
    for attempt in range(1, 4):
        try:
            dest.write_bytes(_http_get(src["url"], timeout=180))
            if not _valid_zip(dest):
                size = dest.stat().st_size
                dest.unlink()
                raise ValueError(f"got {size:,} bytes that are not a zip file (probably a block page)")
            print(f"  [get]    {key:<26} {dest.stat().st_size / 1e6:.1f} MB")
            return dest
        except Exception as exc:
            print(f"  [retry]  {key:<26} attempt {attempt}: {type(exc).__name__}: {exc}")
            time.sleep(3 * attempt)
    print(f"  [skip]   {key:<26} could not download {src['url']}")
    return None


def _sparql(query: str) -> list[dict] | None:
    url = SOURCES["wikidata_given"]["url"] + "?" + urllib.parse.urlencode({"query": query, "format": "json"})
    for attempt in range(1, 6):
        try:
            return json.loads(_http_get(url, "application/sparql-results+json", 300).decode("utf-8"))["results"]["bindings"]
        except urllib.error.HTTPError as exc:
            wait = int(exc.headers.get("Retry-After", "0") or 0) or 20 * attempt
            print(f"           Wikidata busy (HTTP {exc.code}); waiting {wait}s")
            time.sleep(wait)
        except Exception as exc:
            print(f"           Wikidata error ({type(exc).__name__}); retrying")
            time.sleep(10 * attempt)
    return None


def _paged_labels(where: str, label: str) -> list[str]:
    out: list[str] = []
    offset = 0
    while True:
        rows = _sparql(f"SELECT ?{label} WHERE {{ {where} }} ORDER BY ?{label} LIMIT {WIKIDATA_PAGE} OFFSET {offset}")
        if rows is None:
            print(f"           stopped at {offset:,} rows")
            break
        out.extend(r[label]["value"] for r in rows)
        if len(rows) < WIKIDATA_PAGE:
            break
        offset += WIKIDATA_PAGE
        time.sleep(3)  # be polite to the public service
    return out


def fetch_wikidata(key: str, dest: Path) -> Path | None:
    CACHE.mkdir(exist_ok=True)
    print(f"  [get]    {key:<26} from the Wikidata query service (several minutes)")
    data: dict[str, object]
    if key == "wikidata_given":
        labels: set[str] = set()
        for cls in WIKIDATA_NAME_CLASSES:
            got = _paged_labels(f"?i wdt:P31 wd:{cls} ; rdfs:label ?l . FILTER(LANG(?l) = \"en\")", "l")
            print(f"           class {cls}: {len(got):,} labels")
            labels.update(got)
        data = {"labels": sorted(labels)}
    elif key == "wikidata_india":
        data = {}
        for prop, name in (("P735", "given"), ("P734", "family")):
            rows = _sparql(
                "SELECT ?l (COUNT(?p) AS ?n) WHERE { ?p wdt:P27 wd:Q668 ; wdt:%s ?x . "
                "?x rdfs:label ?l . FILTER(LANG(?l) = \"en\") } GROUP BY ?l" % prop)
            data[name] = {r["l"]["value"]: int(r["n"]["value"]) for r in rows or []}
            print(f"           Indian {name} names: {len(data[name]):,}")
    else:  # wikidata_india_companies
        labels = set()
        for cls in WIKIDATA_COMPANY_CLASSES:
            got = _paged_labels(f"?i wdt:P31 wd:{cls} ; wdt:P17 wd:Q668 ; rdfs:label ?l . "
                                f"FILTER(LANG(?l) = \"en\")", "l")
            print(f"           class {cls}: {len(got):,} labels")
            labels.update(got)
        data = {"labels": sorted(labels)}
    if not any(data.values()):
        print(f"  [skip]   {key:<26} nothing received")
        return None
    dest.write_text(json.dumps(data), encoding="utf-8")
    return dest


# =============================================================================== parsers (tested)

def parse_ssa(path: Path) -> dict[str, int]:
    """yobYYYY.txt lines 'Name,Sex,Count' -> total people per name."""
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


def parse_census2010(path: Path) -> dict[str, int]:
    """Names_2010Census.csv (name,rank,count,...) -> people per surname."""
    out: dict[str, int] = {}
    with zipfile.ZipFile(path) as zf:
        member = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        for row in csv.DictReader(io.StringIO(zf.read(member).decode("utf-8", "replace"))):
            name, count = (row.get("name") or "").strip(), (row.get("count") or "").strip()
            if name and count.isdigit() and name.isalpha():
                out[name.title()] = int(count)
    return out


def parse_census2020(path: Path) -> dict[str, int]:
    """2020 Census Excel table: a title row, a blank row, a header row, then
    NAME, RANK, FREQUENCY (COUNT), ...; ends with an 'ALL OTHER NAMES' total."""
    import openpyxl

    out: dict[str, int] = {}
    ws = openpyxl.load_workbook(path, read_only=True).worksheets[0]
    header_seen = False
    for row in ws.iter_rows(values_only=True):
        if not header_seen:
            header_seen = bool(row and isinstance(row[0], str) and row[0].strip().upper().endswith("NAME")
                               and len(row) > 2 and "COUNT" in str(row[2]).upper())
            continue
        name, count = row[0], row[2] if len(row) > 2 else None
        if isinstance(name, str) and name.isalpha() and isinstance(count, (int, float)) and count > 0:
            out[name.title()] = int(count)
    return out


def parse_geonames(path: Path, features: set[str] | None, min_pop_ppl: int,
                   alternates_min_pop: int) -> dict[str, int]:
    """GeoNames dump -> {place: population}. Alternate spellings only for big places."""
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


_POST_OFFICE_SUFFIX = re.compile(r"\s+(?:B\.?O|S\.?O|H\.?O|G\.?P\.?O|P\.?O)\.?$", re.IGNORECASE)


def parse_geonames_postal(path: Path) -> dict[str, bool]:
    """GeoNames postal codes for India -> {locality: is_in_an_urban_district}."""
    out: dict[str, bool] = {}
    with zipfile.ZipFile(path) as zf:
        member = next(n for n in zf.namelist() if n.endswith(".txt") and "readme" not in n.lower())
        for line in zf.read(member).decode("utf-8", "replace").splitlines():
            cols = line.split("\t")
            if len(cols) < 6:
                continue
            name = _POST_OFFICE_SUFFIX.sub("", cols[2].strip())
            district = cols[5].lower()
            if PLACE_RE.match(name) and name.count(" ") < 4:
                urban = any(u in district for u in URBAN_DISTRICTS)
                out[name] = out.get(name, False) or urban
    return out


def normalize_company(title: str) -> str | None:
    """'MICROSOFT CORP' -> 'Microsoft'; 'Meta Platforms, Inc.' -> 'Meta Platforms'."""
    # "BANK OF AMERICA CORP /DE/", "WELLS FARGO & COMPANY/MN", "AIB Group plc/ADR": the SEC adds the
    # state of incorporation or listing type. Before this was stripped, 567 companies were lost.
    t = re.sub(r"(?:\s*/[A-Za-z]{2,4}/?)+\s*$", "", title.strip())
    for _ in range(4):  # strip stacked suffixes: "Holdings, Inc."
        new = COMPANY_SUFFIX_RE.sub("", t).strip(" ,.&")
        if new == t:
            break
        t = new
    if t.isupper() or t.islower():
        small = {"of", "and", "the", "for", "de", "la", "du", "da", "del", "in", "on", "at", "&"}
        t = " ".join(w.lower() if w.lower() in small and i > 0
                     else w if len(w) <= 3 and w.isupper() and w.isalpha() and len(t.split()) > 1
                     else w.capitalize()
                     for i, w in enumerate(t.split()))
    t = re.sub(r"\s+", " ", t)
    if len(t) < 3 or not re.match(r"^[A-Za-z][A-Za-z0-9&.'\- ]+$", t) or t.count(" ") > 4:
        return None
    return t


def parse_sec(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [c for v in data.values() if (c := normalize_company(v.get("title", "")))]


def parse_onet(path: Path) -> list[str]:
    """O*NET Job Titles.csv -> job titles without '(abbreviation)' notes."""
    titles: set[str] = set()
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            for col in ("Job Title", "Title", "Short Title"):
                t = re.sub(r"\s*\([^)]*\)", "", (row.get(col) or "")).strip()
                if 3 <= len(t) <= 60:
                    titles.add(t)
    return sorted(titles)


def parse_linguist(path: Path) -> list[str]:
    """GitHub Linguist languages.yml -> language and file-format names.
    Top-level keys are the names ("Python:", "Jupyter Notebook:"); no YAML library needed."""
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([^\s#\-'\"][^:]*):\s*$", line) or re.match(r"^\"([^\"]+)\":\s*$", line)
        if m and len(m.group(1)) >= 2:
            names.append(m.group(1).strip())
    return sorted(set(names))


def parse_hunspell(path: Path) -> set[str]:
    """Hunspell .dic -> ordinary lower-case English words. Proper nouns are listed with a
    capital letter ("Rahul", "York"), so they are not included: only "mark", "grace", ..."""
    words = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
        w = line.split("/", 1)[0].strip()
        if w and w[0].islower() and w.isalpha():
            words.add(w)
    return words


# =============================================================================== DuckDB compile

def _zipf(word: str) -> float:
    from wordfreq import zipf_frequency

    return float(zipf_frequency(word.lower(), "en"))


def classify_name(name: str, people: int) -> str | None:
    """'clear', 'ambiguous', or None (drop). `people` = how many people have it (0 if unknown)."""
    if not NAME_RE.match(name):
        return None
    import math

    z = _zipf(name)
    if z >= DROP_ZIPF:
        return None
    if z < CLEAR_ZIPF or (people > 0 and math.log10(people) - z >= NAME_DOMINANCE):
        return "clear"
    return "ambiguous"


def classify_place(name: str, population: int) -> str | None:
    if " " in name:
        return "clear"
    z = _zipf(name)
    if z >= PLACE_DROP_ZIPF:
        return None
    return "clear" if population >= BIG_CITY or z < CLEAR_ZIPF else "ambiguous"


def classify_company(name: str) -> str | None:
    z = _zipf(name)
    if " " not in name and z >= COMPANY_DROP_ZIPF:
        return None
    return "clear" if z < CLEAR_ZIPF else "ambiguous"


def compile_lists(rows: dict[str, list[tuple]]) -> dict[str, list[tuple[str, str, str]]]:
    """Combine raw rows from every source with DuckDB and classify them.

    rows: {"first": [(name, people, letter)], "last": [...],
           "place": [(name, population, letter, trusted)], "company": [(name, letter)]}
    returns: {"first"|"last"|"place"|"company": [(key, class, letters)]}
    """
    import duckdb
    import pyarrow as pa

    def table(cols: list[str], data: list[tuple]) -> pa.Table:
        return pa.table({c: [r[i] for r in data] for i, c in enumerate(cols)})

    names = [(kind, *r) for kind in ("first", "last") for r in rows.get(kind, [])]
    names_t = table(["kind", "name", "people", "letter"], names)
    places_t = table(["name", "population", "letter", "trusted"], rows.get("place", []))
    companies_t = table(["name", "letter"], rows.get("company", []))
    # Word frequency for every distinct key, worked out once in Python and joined in SQL
    # (a per-row Python function inside DuckDB was 30x slower).
    keys = {r[1].lower() for r in names} | {r[0].lower() for r in rows.get("place", [])} \
        | {r[0].lower() for r in rows.get("company", [])}
    freq_t = pa.table({"fkey": list(keys), "z": [_zipf(k) for k in keys]})

    con = duckdb.connect()
    for name, t in (("names", names_t), ("places", places_t), ("companies", companies_t), ("freq", freq_t)):
        con.register(name + "_arrow", t)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM {name}_arrow")
    con.execute("CREATE MACRO zipf(k) AS (SELECT z FROM freq WHERE fkey = k)")

    # One row per (kind, lower-case name): the most people across sources, and every source letter.
    con.execute(r"""
        CREATE TABLE name_scores AS
        SELECT kind, lower(name) AS key, max(people) AS people,
               string_agg(DISTINCT letter, '' ORDER BY letter) AS letters,
               zipf(lower(name)) AS z,
               regexp_matches(arbitrary(name), '^[A-Z][A-Za-z''\-]{1,19}$') AS shape_ok
        FROM names GROUP BY kind, lower(name)
    """)
    con.execute(f"""
        CREATE TABLE name_lists AS
        SELECT kind, key, letters, people, z,
               CASE WHEN z < {CLEAR_ZIPF} THEN 'clear'
                    WHEN people > 0 AND log10(people) - z >= {NAME_DOMINANCE} THEN 'clear'
                    ELSE 'ambiguous' END AS cls
        FROM name_scores WHERE shape_ok AND z < {DROP_ZIPF}
    """)
    con.execute(f"""
        CREATE TABLE place_lists AS
        WITH p AS (
            SELECT lower(name) AS key, max(population) AS population, bool_or(trusted) AS trusted,
                   string_agg(DISTINCT letter, '' ORDER BY letter) AS letters
            FROM places GROUP BY lower(name))
        SELECT key, letters, population, zipf(key) AS z,
               CASE WHEN NOT trusted THEN 'ambiguous'
                    WHEN position(' ' IN key) > 0 THEN 'clear'
                    WHEN population >= {BIG_CITY} OR zipf(key) < {CLEAR_ZIPF} THEN 'clear'
                    ELSE 'ambiguous' END AS cls
        FROM p WHERE position(' ' IN key) > 0 OR zipf(key) < {PLACE_DROP_ZIPF}
    """)
    con.execute(f"""
        CREATE TABLE company_lists AS
        WITH c AS (SELECT lower(name) AS key, string_agg(DISTINCT letter, '' ORDER BY letter) AS letters
                   FROM companies GROUP BY lower(name))
        SELECT key, letters, zipf(key) AS z,
               CASE WHEN zipf(key) < {CLEAR_ZIPF} THEN 'clear' ELSE 'ambiguous' END AS cls
        FROM c WHERE position(' ' IN key) > 0 OR zipf(key) < {COMPANY_DROP_ZIPF}
    """)

    CLEAN.mkdir(parents=True, exist_ok=True)
    for table in ("name_lists", "place_lists", "company_lists"):
        con.execute(f"COPY {table} TO '{(CLEAN / (table + '.parquet')).as_posix()}' (FORMAT PARQUET)")

    out = {k: con.execute("SELECT key, cls, letters FROM name_lists WHERE kind = ? ORDER BY key", [k]).fetchall()
           for k in ("first", "last")}
    out["place"] = con.execute("SELECT key, cls, letters FROM place_lists ORDER BY key").fetchall()
    out["place_population"] = dict(con.execute("SELECT key, population FROM place_lists").fetchall())
    out["company"] = con.execute("SELECT key, cls, letters FROM company_lists ORDER BY key").fetchall()
    return out


# ---------------------------------------------------------------------------- lowercase-safe words
#
# People often type in lower case ("meet rahul at hyderabad"). Most lower-case words are
# ordinary English, so an entry is matched in lower case only when it clearly is not one.
# The main signal is a spell-checker dictionary (Hunspell en_US, from SCOWL), which lists
# ordinary words in lower case ("mark", "grace", "reading") and proper nouns with a
# capital ("Rahul", "York"). Word frequency and the number of sources are extra checks.
# Without the dictionary the build falls back to word frequency alone (stricter).
LC_NAME_ZIPF = 5.5           # with the dictionary: any name not an English word, unless very frequent text
LC_NAME_FALLBACK_ZIPF = 3.0  # without the dictionary: only rare words ...
LC_NAME_INDIAN_ZIPF = 3.7    # ... or rare-ish names from the Indian / curated lists
LC_PLACE_ZIPF = 3.6
LC_BIG_CITY_ZIPF = 5.5
LC_PHRASE_ZIPF = 4.0         # multi-word places ("high point" is an English phrase: 5.3)
LC_COMPANY_ZIPF = 3.0
LC_COMPANY_PHRASE_ZIPF = 3.5
# Chat words and abbreviations that are not in the dictionary but are not names either.
LC_NEVER = {"lol", "omg", "pls", "plz", "thx", "thanx", "btw", "fyi", "imo", "imho", "idk", "ttyl", "brb",
            "gonna", "wanna", "gotta", "kinda", "sorta", "yeah", "yep", "nope", "okay", "ok", "hmm",
            "haha", "hehe", "bhai", "yaar", "acha", "achha", "kya", "hai", "nahi", "haan", "ji", "na",
            "ur", "u", "r", "pm", "am", "eod", "eta", "asap", "wfh", "ooo", "pto", "etc", "aka", "vs", "via"}


def lowercase_safe(lists: dict, seeds: dict[str, set[str]], dictionary: set[str] | None = None
                   ) -> list[tuple[str, str]]:
    """[(kind, key)] of entries that may be matched in lower case."""
    out: list[tuple[str, str]] = []
    have_dict = bool(dictionary)
    english = dictionary or set()

    def is_word(key: str) -> bool:
        return key in english or key in LC_NEVER

    for kind in ("first", "last"):
        entries = {k: (c, l) for k, c, l in lists[kind]}
        for key in seeds[kind]:
            entries.setdefault(key, ("clear", "K"))
        for key, (cls, letters) in entries.items():
            if cls != "clear" or len(key) < 3 or " " in key or is_word(key):
                continue
            z = _zipf(key)
            if have_dict:
                ok = z < LC_NAME_ZIPF
            else:
                indian_or_curated = "D" in letters or "K" in letters or key in seeds[kind]
                ok = z < LC_NAME_FALLBACK_ZIPF or (z < LC_NAME_INDIAN_ZIPF and indian_or_curated)
            if ok:
                out.append((kind, key))

    pop = lists.get("place_population", {})
    places = {k: (c, l) for k, c, l in lists["place"]}
    for key in seeds["place"]:
        cls, letters = places.get(key, ("clear", ""))
        places[key] = (cls, "".join(sorted(set(letters) | {"K"})))
    for key, (cls, letters) in places.items():
        if cls != "clear" or len(key) < 3:
            continue
        z, p = _zipf(key), pop.get(key, 0) or 0
        if " " in key:
            ok = z < LC_PHRASE_ZIPF or p >= BIG_CITY or (have_dict and not all(is_word(w) for w in key.split()))
        elif is_word(key):
            ok = False
        else:
            ok = (p >= BIG_CITY and z < LC_BIG_CITY_ZIPF) or (z < LC_PLACE_ZIPF and len(set(letters)) >= 2) \
                or (have_dict and z < LC_PLACE_ZIPF and "K" in letters)
        if ok:
            out.append(("place", key))

    companies = {k: c for k, c, _ in lists["company"]}
    for key in seeds["company"]:
        companies.setdefault(key, "clear")
    for key, cls in companies.items():
        if len(key) < 4 or (cls != "clear" and " " not in key):
            continue
        z = _zipf(key)
        if " " in key:  # "bank of america": a common phrase only if every word is ordinary English
            ok = z < LC_COMPANY_PHRASE_ZIPF or (have_dict and not all(is_word(w) for w in key.split()))
        else:
            ok = not is_word(key) and (z < LC_COMPANY_ZIPF or have_dict)
        if ok:
            out.append(("company", key))
    return sorted(set(out))


def read_seeds() -> dict[str, set[str]]:
    def words(name: str, one_per_line: bool) -> set[str]:
        path = OUT / name
        if not path.exists():
            return set()
        items: set[str] = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                items.update([line.lower()] if one_per_line else line.lower().split())
        return items
    return {"first": words("seed_first_names.txt", False), "last": words("seed_last_names.txt", False),
            "place": words("seed_places.txt", True), "company": words("seed_companies.txt", True)}


def write_tsv(path: Path, rows: list[tuple[str, str, str]], title: str) -> None:
    head = [f"# {title}. Built by scripts/build_data.py (pipeline v2). Columns: name, class, sources.",
            "# Sources: " + ", ".join(f"{v['letter']}={k}" for k, v in SOURCES.items())]
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(head + [f"{k}\t{c}\t{s}" for k, c, s in rows]) + "\n")


def write_list(path: Path, items: list[str], title: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"# {title}. Built by scripts/build_data.py.\n" + "\n".join(items) + "\n")


# =============================================================================== main

def _safe(label: str, fn, *args):
    try:
        return fn(*args)
    except Exception as exc:
        print(f"  !! {label}: could not read ({type(exc).__name__}: {exc}); skipped")
        return None


def build(force: bool = False, disabled: set[str] | None = None, out: Path | None = None) -> int:
    disabled = disabled or set()
    OUT = out or globals()["OUT"]  # noqa: N806
    print("Bastion data pipeline v2\n========================\nSources (cached in data_cache/):")
    paths = {k: (None if k in disabled else obtain(k, force)) for k in SOURCES}
    for k in disabled:
        print(f"  [off]    {k}")

    rows: dict[str, list[tuple]] = {"first": [], "last": [], "place": [], "company": []}
    used: dict[str, int] = {}

    def take(key: str, n: int) -> None:
        if n:
            used[key] = n

    print("\nReading:")
    if p := paths["ssa"]:
        d = _safe("SSA", parse_ssa, p) or {}
        rows["first"] += [(n, c, "S") for n, c in d.items() if c >= MIN_SSA_COUNT]
        take("ssa", len(d))
    if p := paths["census2020_first"]:
        d = _safe("Census 2020 first names", parse_census2020, p) or {}
        rows["first"] += [(n, c, "F") for n, c in d.items()]
        take("census2020_first", len(d))
    if p := paths["wikidata_given"]:
        d = json.loads(p.read_text(encoding="utf-8"))
        labels = d["labels"] if isinstance(d, dict) else d
        rows["first"] += [(n, 0, "W") for n in labels]
        take("wikidata_given", len(labels))
    if p := paths["wikidata_india"]:
        d = json.loads(p.read_text(encoding="utf-8"))
        rows["first"] += [(n, c, "D") for n, c in d.get("given", {}).items()]
        rows["last"] += [(n, c, "D") for n, c in d.get("family", {}).items()]
        take("wikidata_india", len(d.get("given", {})) + len(d.get("family", {})))
    if p := paths["census2010_last"]:
        d = _safe("Census 2010 surnames", parse_census2010, p) or {}
        rows["last"] += [(n, c, "C") for n, c in d.items() if c >= MIN_SURNAME_COUNT]
        take("census2010_last", len(d))
    if p := paths["census2020_last"]:
        d = _safe("Census 2020 last names", parse_census2020, p) or {}
        rows["last"] += [(n, c, "L") for n, c in d.items() if c >= MIN_SURNAME_COUNT]
        take("census2020_last", len(d))
    if p := paths["geonames_cities"]:
        d = _safe("GeoNames cities", parse_geonames, p, None, 0, BIG_CITY) or {}
        rows["place"] += [(n, pop, "G", True) for n, pop in d.items()]
        take("geonames_cities", len(d))
    if p := paths["geonames_india"]:
        d = _safe("GeoNames India", parse_geonames, p, INDIA_FEATURES, INDIA_MIN_POP_PPL, BIG_CITY) or {}
        rows["place"] += [(n, pop, "I", True) for n, pop in d.items()]
        take("geonames_india", len(d))
    if p := paths["geonames_postal_india"]:
        d = _safe("GeoNames India postal", parse_geonames_postal, p) or {}
        rows["place"] += [(n, 0, "P", urban) for n, urban in d.items()]
        take("geonames_postal_india", len(d))
    if p := paths["sec"]:
        d = _safe("SEC companies", parse_sec, p) or []
        rows["company"] += [(n, "E") for n in d]
        take("sec", len(d))
    if p := paths["wikidata_india_companies"]:
        d = json.loads(p.read_text(encoding="utf-8"))
        labels = [c for x in d["labels"] if (c := normalize_company(x))]
        rows["company"] += [(n, "B") for n in labels]
        take("wikidata_india_companies", len(labels))
    titles = (_safe("O*NET job titles", parse_onet, paths["onet"]) or []) if paths["onet"] else []
    take("onet", len(titles))
    languages = (_safe("Linguist languages", parse_linguist, paths["linguist"]) or []) if paths["linguist"] else []
    take("linguist", len(languages))
    for k, n in used.items():
        print(f"  {k:<26} {n:>9,} rows")

    if not used:
        print("\nNothing could be read, so nothing was written.")
        return 1

    print("\nCombining and scoring with DuckDB ...")
    t = time.perf_counter()
    lists = compile_lists(rows)
    print(f"  done in {time.perf_counter() - t:.1f} s; Parquet copies in data_cache/clean/")

    OUT.mkdir(parents=True, exist_ok=True)
    write_tsv(OUT / "names_first.tsv", lists["first"], "First names")
    write_tsv(OUT / "names_last.tsv", lists["last"], "Surnames")
    write_tsv(OUT / "places.tsv", lists["place"], "Places")
    write_tsv(OUT / "companies.tsv", lists["company"], "Companies")
    if titles:
        write_list(OUT / "job_titles.txt", titles, "Job titles from O*NET 31.0 (CC BY 4.0)")
    english = (_safe("Hunspell dictionary", parse_hunspell, paths["hunspell"]) or set()) if paths["hunspell"] else set()
    take("hunspell", len(english))
    lower = lowercase_safe(lists, read_seeds(), english)
    with (OUT / "lowercase.tsv").open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("# Entries safe to match in lower case (rare as ordinary English words).\n"
                 "# Built by scripts/build_data.py. Columns: kind, name.\n")
        fh.write("\n".join(f"{k}\t{v}" for k, v in lower) + "\n")
    if languages:
        write_list(OUT / "tech_languages.txt", languages, "Programming languages and file formats from GitHub Linguist (MIT)")

    def counts(r: list[tuple[str, str, str]]) -> dict[str, int]:
        return {"total": len(r), "clear": sum(c == "clear" for _, c, _ in r),
                "ambiguous": sum(c == "ambiguous" for _, c, _ in r)}

    manifest = {
        "pipeline": "v2 (DuckDB + Parquet)",
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "thresholds": {"drop_zipf": DROP_ZIPF, "clear_zipf": CLEAR_ZIPF, "name_dominance": NAME_DOMINANCE,
                       "place_drop_zipf": PLACE_DROP_ZIPF, "company_drop_zipf": COMPANY_DROP_ZIPF,
                       "big_city": BIG_CITY, "min_ssa_count": MIN_SSA_COUNT,
                       "min_surname_count": MIN_SURNAME_COUNT},
        "sources": {k: {"letter": v["letter"], "licence": v["licence"], "url": v["url"],
                        "enabled": k not in disabled, "rows_read": used.get(k, 0)} for k, v in SOURCES.items()},
        "outputs": {"names_first": counts(lists["first"]), "names_last": counts(lists["last"]),
                    "places": counts(lists["place"]), "companies": counts(lists["company"]),
                    "job_titles": {"total": len(titles)}, "tech_languages": {"total": len(languages)},
                    "lowercase_safe": {"total": len(lower)}},
    }
    with (OUT / "manifest.json").open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, indent=2) + "\n")

    print(f"\nWritten to {OUT}:")
    for name, c in manifest["outputs"].items():
        extra = f"  (clear {c['clear']:,}, ambiguous {c['ambiguous']:,})" if "clear" in c else ""
        print(f"  {name:<14} {c['total']:>9,}{extra}")
    files = ["names_first.tsv", "names_last.tsv", "places.tsv", "companies.tsv", "job_titles.txt",
             "tech_languages.txt", "lowercase.tsv"]
    size = sum((OUT / f).stat().st_size for f in files if (OUT / f).exists())
    print(f"  total size   {size / 1e6:.1f} MB")
    missing = [k for k in SOURCES if k not in used and k not in disabled]
    if missing:
        print(f"\nNot used this time: {', '.join(missing)}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="download again even if cached")
    ap.add_argument("--disable", default="", help="comma-separated sources to leave out, e.g. sec,onet")
    ap.add_argument("--out", type=Path, default=None, help="write the lists here instead of src/bastion/data")
    a = ap.parse_args()
    off = {s.strip() for s in a.disable.split(",") if s.strip()}
    unknown = off - set(SOURCES)
    if unknown:
        sys.exit(f"Unknown source(s): {', '.join(sorted(unknown))}. Known: {', '.join(SOURCES)}")
    sys.exit(build(a.force, off, a.out))
