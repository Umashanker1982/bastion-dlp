# Data sources

Bastion looks words up in name and place lists. The lists are built **once**, on a
computer with internet, by `scripts/build_data.py`. The finished app never goes online.

| Code | Dataset | What we use | Licence |
|---|---|---|---|
| S | [US Social Security Administration, baby names](https://www.ssa.gov/oact/babynames/limits.html) (1880 to present) | First names, with how many people have them | Public domain (US Government work) |
| C | [US Census Bureau, 2010 surnames](https://www.census.gov/topics/population/genealogy/data/2010_surnames.html) | Surnames with 100 or more people | Public domain (US Government work) |
| W | [Wikidata](https://www.wikidata.org) given-name items (classes Q202444, Q12308941, Q11879590, Q3409032) | Given names from every culture, English labels | CC0 1.0 |
| G | [GeoNames](https://www.geonames.org) `cities15000` | Cities with more than 15,000 people | CC BY 4.0 |
| I | [GeoNames](https://www.geonames.org) `IN` (India) | Localities (PPLX), district and state seats, towns over 50,000 | CC BY 4.0 |
| K | Curated by Bastion (`seed_*.txt`) | About 320 common Indian and Western names and 90 places | MIT (this project) |
| | [wordfreq](https://github.com/rspeer/wordfreq) | Word frequencies, used **only while building** to classify words | Apache 2.0 code, CC BY-SA 4.0 data |

**Attribution.** Place data © GeoNames, licensed under CC BY 4.0.

## How words are classified

Each name or place gets a class, using its word frequency (Zipf scale, where 6 means "the"-level common and 3 means rare):

- **clear:** rare as an ordinary word (Zipf below 4.0), or used far more often as a name than as a word. Example: *Priyadarshini*, *Emily*, *Hyderabad*.
- **ambiguous:** also an everyday word. Example: *Grace*, *Young*, *Mobile*. These need extra context before Bastion redacts them.
- **dropped:** extremely common words (Zipf 6.0 or more for names, 5.5 or more for one-word places), such as *Will* or *Of*.

A one-word place that is also a common first name (*Austin*, *Jordan*) is marked ambiguous as a place.

## A dataset we chose not to use

The popular Python package `names-dataset` is built from the 2021 Facebook data leak
(personal records of 533 million people). Using leaked personal data in a privacy
tool would contradict its purpose, so Bastion uses only the official and openly
licensed sources above.

## Rebuilding

```bash
uv run python scripts/build_data.py          # uses cached downloads in data_cache/
uv run python scripts/build_data.py --force  # downloads everything again
```

The output (`src/bastion/data/names_first.tsv`, `names_last.tsv`, `places.tsv`,
`manifest.json`) is committed, so nobody else needs to run the build.
