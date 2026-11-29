# Data sources

Bastion looks words up in name, place and company lists, and in safe-vocabulary lists of words that are never private. The lists are built **once**,
on a computer with internet, by `scripts/build_data.py`. The finished app never goes online.

## Pipeline (v2)

```
raw downloads (data_cache/)  ->  DuckDB: clean, combine, score with SQL
                             ->  Parquet copies (data_cache/clean/, for research and inspection)
                             ->  compact lists (src/bastion/data/, committed, loaded by the app)
```

DuckDB is an in-process analytics database (no server). It combines several hundred
thousand rows from a dozen sources, keeps one row per word with every source that
listed it, and classifies each word, in about 3 seconds. Word frequencies are
computed once per distinct word in Python and joined in SQL; an earlier version that
called Python from inside each SQL row took 160 seconds for the same result.

The app itself does **not** use DuckDB. At start-up it reads the compact lists into
Python dictionaries (about 0.2 to 0.3 seconds), so every lookup is a constant-time
hash lookup costing well under a microsecond.

Every source can be switched off for experiments, for example
`uv run python scripts/build_data.py --disable sec,onet`. The switches used, row
counts and thresholds are recorded in `src/bastion/data/manifest.json`.

## Sources

| Code | Dataset | What we use | Licence |
|---|---|---|---|
| S | [US Social Security Administration, baby names](https://www.ssa.gov/oact/babynames/limits.html) (1880 to present) | First names given to 50 or more babies, with counts | Public domain (US Government work) |
| F | [US Census Bureau, 2020 Census names](https://www.census.gov/topics/population/genealogy/data/2020_names.html), first names table | 53,615 first names with counts (includes *Priyadarshini*, *Venkatesh*) | Public domain (US Government work) |
| C | US Census Bureau, *Frequently Occurring Surnames from the 2010 Census*, downloaded from the [DataLumos](https://www.datalumos.org) archive (ICPSR) because census.gov blocked the download | Surnames with 100 or more people | Public domain (US Government work) |
| L | [US Census Bureau, 2020 Census names](https://www.census.gov/topics/population/genealogy/data/2020_names.html), last names table | 156,621 surnames with counts (includes *Sharma*, *Iyer*, *Reddy*) | Public domain (US Government work) |
| W | [Wikidata](https://www.wikidata.org) given-name items (classes Q202444, Q12308941, Q11879590, Q3409032) | Given names from every culture, English labels | CC0 1.0 |
| D | [Wikidata](https://www.wikidata.org) people with Indian citizenship (P27 = Q668) | Their given names (P735) and family names (P734), with how many people have each | CC0 1.0 |
| G | [GeoNames](https://www.geonames.org) `cities15000` | Cities with more than 15,000 people | CC BY 4.0 |
| I | [GeoNames](https://www.geonames.org) `IN` (India) | Localities (PPLX), district and state seats, towns over 50,000 | CC BY 4.0 |
| P | [GeoNames postal codes](https://download.geonames.org/export/zip/) `IN` | Post-office localities. Trusted on their own only in large urban districts (Hyderabad, Bengaluru, Mumbai, ...); elsewhere they are often villages named after people, so they need context | CC BY 4.0 |
| E | [US SEC company tickers](https://www.sec.gov/files/company_tickers.json) | About 10,400 listed companies, legal suffix removed (*MICROSOFT CORP* → *Microsoft*) | Public domain (US Government work) |
| B | [Wikidata](https://www.wikidata.org) businesses and companies in India (P17 = Q668) | Indian company names | CC0 1.0 |
| O | [O*NET 31.0 Database](https://www.onetcenter.org/database.html), *Job Titles* | About 47,000 job titles (*Marketing Director*), used as **safe** vocabulary | CC BY 4.0 |
| T | [GitHub Linguist](https://github.com/github-linguist/linguist) `languages.yml` | About 850 programming languages and file formats (*Python*, *TypeScript*, *Jupyter Notebook*), used as **safe** vocabulary | MIT |
| K | Curated by Bastion (`seed_*.txt`, `business_terms.txt`, `tech_terms.txt`) | About 320 names, 90 places, 100 companies, 450 business terms and corporate jargon, and about 3,000 software terms (see below) | MIT (this project) |
| | [wordfreq](https://github.com/rspeer/wordfreq) | Word frequencies, used **only while building** to classify words | Apache 2.0 code, CC BY-SA 4.0 data |

**Attribution.**
Place data © GeoNames, licensed under CC BY 4.0.
This product includes information from the O*NET 31.0 Database by the U.S. Department of
Labor, Employment and Training Administration (USDOL/ETA), used under the CC BY 4.0 licence.
USDOL/ETA has not approved, endorsed, or tested these modifications.

## How words are classified

Each name, place or company gets a class, using its word frequency (Zipf scale, where 6 means "the"-level common and 3 means rare):

- **clear:** rare as an ordinary word (Zipf below 4.0), or, for names, used far more often as a name than as a word (log10 of the number of people minus Zipf is 1.0 or more). Example: *Priyadarshini*, *Emily*, *Hyderabad*, *Infosys*.
- **ambiguous:** also an everyday word. Example: *Grace*, *Young*, *Mobile*, *Apple*, *Target*. These need extra context before Bastion redacts them.
- **dropped:** extremely common words (Zipf 6.0 or more for names, 5.5 or more for one-word places and companies), such as *Will* or *Of*.

Two cross-checks run when the app loads the lists:

- A one-word place that is also a common first name (*Austin*, *Jordan*) is ambiguous as a place.
- A company whose name is exactly a job title or business term (*Strategy*) is removed.

## Safe vocabulary

Corporate text is full of capitalised words that are not private: *Board*, *Sales
Forecast*, *Main Conference Room*, *QBR*, *Customer Success*, *Marketing Director*.
Software teams add hundreds more: *Kubernetes*, *Sprint Review*, *Blue-Green
Deployment*, *Azure Kubernetes Service*, *Root Cause Analysis*, *Hypercare*.

The safe vocabulary has four parts:

- O*NET job titles (about 47,000);
- `business_terms.txt`: meetings, documents, departments, metrics and corporate slang;
- `tech_terms.txt`: the whole software lifecycle, in 24 sections: Agile and Scrum,
  requirements and design, architecture patterns, frontend, backend, mobile, databases,
  data engineering and AI/ML, cloud (general, AWS, Azure, Google Cloud and others),
  DevOps and CI/CD, containers and Kubernetes, infrastructure as code, monitoring and
  SRE, testing and QA tools, security and compliance, networking and operating systems,
  developer tools, release and deployment, ITSM and production support, industry
  domains (fintech, healthtech, e-commerce, SAP, Salesforce, mainframe ...),
  engineering roles, and everyday engineering jargon (*LGTM*, *Do the Needful*);
- GitHub Linguist language names.

Bastion never redacts a list or model guess that is exactly one of these, or that lies
inside one ("Azure Kubernetes" inside "Azure Kubernetes Service"). Matches found by
shape (an email, a street address, *Project Chronos*) are kept, because their shape
is the evidence.

**Words that are both.** A one-word safe term that is also a real person's name
(*Jenkins*, *Kafka*, *Julia*, *Ruby*, *Carter*, *Mason*) is taken out of the safe
lists when the app loads (about 850 words). It could be either, so sentence context
decides (phase 4): "the Jenkins pipeline" is a tool, "Mr. Jenkins" is a person.
A company whose name is a safe term (*Datadog*) is treated as a tool, not a client.

## Datasets we chose not to use

- The popular Python package `names-dataset` is built from the 2021 Facebook data leak
  (personal records of 533 million people). Using leaked personal data in a privacy
  tool would contradict its purpose.
- GLEIF (the global register of legal entities, 2.5 million names) is mostly small
  holding companies and funds. Its names are long and legalistic, rarely how people
  write a client's name in a message, and the file is large. The SEC list and the
  Wikidata list of Indian companies cover the companies people actually mention.

## Rebuilding

Some sites block scripts, so a few files are downloaded by hand in a browser and saved
in `data_cache/` under these names:

| Save as | From |
|---|---|
| `ssa_names.zip` | https://www.ssa.gov/oact/babynames/names.zip |
| `census2020_first_names.xlsx` | Census 2020 names page, *First names* table |
| `census2020_last_names.xlsx` | Census 2020 names page, *Last names* table |
| `census_surnames_2010.zip` | DataLumos, *Frequently Occurring Surnames from the 2010 Census* |
| `sec_company_tickers.json` | https://www.sec.gov/files/company_tickers.json |
| `onet_job_titles.csv` | O*NET 31.0 Database, *Job Titles* (CSV) |

GeoNames, Wikidata and GitHub Linguist are downloaded by the script itself.

```bash
uv run python scripts/build_data.py                  # uses cached downloads in data_cache/
uv run python scripts/build_data.py --force          # downloads again
uv run python scripts/build_data.py --disable onet   # leave a source out
```

The output (`src/bastion/data/names_first.tsv`, `names_last.tsv`, `places.tsv`,
`companies.tsv`, `job_titles.txt`, `tech_languages.txt`, `manifest.json`) is committed, so nobody else needs
to run the build.
