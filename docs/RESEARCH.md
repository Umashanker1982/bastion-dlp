# Research notes: how Bastion detects sensitive text without an LLM

This document explains the method, how it was measured, what each part contributes, how it
compares with other tools, and where it still falls short. Every number comes from a script
in this repository and can be reproduced; the files in [`docs/results/`](results) are the
latest run on the developer's laptop.

## 1. The problem

The brief: redact names, addresses, client and organisation names, internal company
information, dates of birth and other sensitive details from workplace text,
**100% offline**, with **no LLM at runtime**, in **under 1 second for 500 words**, and
handle false positives well. The brief's own sample must come out exactly as given.

Two things make this harder than general named-entity recognition:

1. **Corporate text is full of capitalised words that are not private**: *Board*,
   *Sales Forecast*, *Sprint Review*, *Kubernetes*, *Marketing Director*. A model that
   tags capitalised phrases redacts most of them.
2. **The brief's categories are not standard NER categories**: *Project Chronos* and
   *Titan v2* (internal code names), *prod-db-07* (a server), a salary next to a pay word.
   General tools have no idea these are secret.

## 2. Method: evidence from several detectors, weighed by a judge

```
text ─┬─ patterns     shapes: addresses, emails, phones, SSN, cards (Luhn), Aadhaar (Verhoeff),
      │               salaries, code names, servers, dates of birth            ~1 ms / 500 words
      ├─ gazetteer    name and place lists (13 public datasets, 420,000 entries) ~1 ms
      ├─ companies    company list (SEC, Wikidata India, curated)               ~1 ms
      ├─ lowercase    the same lists, for text typed without capitals           ~2 ms
      └─ ner          spaCy en_core_web_md, NER component only                 ~18 ms
                         │
                      judge   safe vocabulary · weak model spans · context · agreement ·
                              resolve overlaps · merge street + city            ~1-4 ms
                         │
                      [NAME] [ADDRESS] [CLIENT_NAME] [COMPANY_INFO] [DOB] [SENSITIVE_INFO]
```

- **Detectors are eager**: each reports everything that *might* be private, with a
  confidence and a reason.
- **The judge is a set of small, fixed, testable rules** (no machine learning) that weigh
  that evidence in context. For example:
  - "the Jenkins pipeline" is a tool, while "Mr. Jenkins" is a person;
  - "in Tejas" is a place, while "Tejas merged the fix" is a person;
  - a known company beats the model's guess that it is a city;
  - two independent detectors agreeing raise the confidence (noisy-OR).
- Every redaction keeps a human-readable reason, shown in the app on hover.
- **The only statistical model is spaCy's NER**, a small CNN of about 40 MB. It isn't a
  language model and doesn't generate text. Only its NER component is loaded, which makes
  it 2.9× faster with identical output (a test guards this).

## 3. Data

Thirteen public datasets are combined once, at build time, with DuckDB (about 5 s); the
app reads the compact result. See [DATA_SOURCES.md](DATA_SOURCES.md) for every source and
licence. Three ideas matter:

- **Word frequency decides how much a list hit is worth.** *Priyadarshini* is never an
  ordinary word; *Grace* often is. Each entry is classed *clear* or *ambiguous* using
  wordfreq.
- **A spell-checker dictionary decides what is safe in lower case.** Hunspell lists
  ordinary words in lower case (*mark*, *reading*, *target*) and proper nouns with a
  capital. So *rahul*, *hyderabad* and *infosys* can be matched in lower-case chat,
  while *mark the date* cannot.
- **A safe vocabulary of about 50,000 terms**: O*NET job titles, business terms, the
  software lifecycle and GitHub Linguist language names. A word that is both a tool and
  a surname (Jenkins, Kafka) is left to sentence context.

A data bug found by measuring: SEC company names often end with a state code
("BANK OF AMERICA CORP /DE/"), and the first cleaner rejected them, which silently
dropped **567 companies (7%)**, including Bank of America and Wells Fargo. It is fixed
and covered by tests.

## 4. How accuracy was measured

Hand-labelled sentences in [`eval/`](../eval), with a written labelling policy:

| Set | Sentences | Role |
|---|---|---|
| `dev` | 135 | Rules were developed here. Every new rule started as a dev example. |
| `test` | 86 | Written before Bastion was run on it. First score (v0.6): **93.7% strict F1, 0% leak**. Its mistakes were later fixed through *different* dev sentences, so it is now "seen". |
| `test2` | 53 | **Blind.** Written before the phase 10 changes, scored once, reported as-is. |

Three views of quality, because a missed name costs more than an extra label:

- **strict:** exact words and label;
- **lenient:** overlapping words and the same label;
- **leak rate:** the share of sensitive characters left visible under any label.

Trap sentences containing nothing sensitive count false alarms. Label corrections are
allowed only when a gold label broke the written policy, and every one is logged in
`eval/README.md`.

### Blind result (test2)

| Run | Strict precision | Strict recall | Strict F1 | Leak rate | Trap false alarms |
|---|---|---|---|---|---|
| First scoring (development sandbox, without the GeoNames files) | 96.2% | 98.1% | 97.1% | 1.03% | 0 / 19 |
| **Official: laptop, all 14 datasets, after 2 logged label corrections*** | **96.4%** | **100.0%** | **98.2%** | **0.00%** | 2 / 19 |

\* "The Pune office", "Our Dallas team": the policy says a city is an address, the same slip
as "our Austin office" in the first test set.

**Every sensitive item in the blind set was found, and no sensitive character leaked.** The
lower-case city *mumbai* missed in the sandbox is caught with the full GeoNames data. The
cost is two over-redactions out of 19 trap sentences. Over-redaction is the safe direction
for a privacy tool, and section 9 lists its causes.

The sets are small (274 sentences in total), so differences of one or two items are within
noise. They are best read as "no structural blind spots", not as a precise accuracy figure.

## 5. What each part contributes (ablation)

[`scripts/ablation.py`](../scripts/ablation.py) switches off one part at a time and scores the dev and test sets
together (221 sentences). These are the official laptop results; the full table is in
[`results/ablation.md`](results/ablation.md).

| Switched off | Strict F1 | Leak rate | Trap false alarms |
|---|---|---|---|
| Nothing (full Bastion) | 99.1% | 0.00% | 3 / 78 |
| The judge (only overlap resolution) | 72.9% | 0.15% | **41 / 78** |
| Safe vocabulary | 89.5% | 0.00% | **26 / 78** |
| Patterns | 73.4% | **26.4%** | 3 / 78 |
| Lower-case detector | 94.3% | **8.4%** | 3 / 78 |
| Name and place lists | 93.6% | 1.5% | 3 / 78 |
| Company list | 94.2% | 1.3% | 4 / 78 |
| spaCy model | 95.8% | 0.3% | 3 / 78 |
| Only the patterns ("regex only") | 49.0% | 52.5% | 0 / 78 |
| Only the spaCy model ("NER only") | 58.7% | 40.7% | 4 / 78 |

What this shows:

- **The judge and the safe vocabulary are what keep false alarms low.** Without them, half
  the business sentences get redacted.
- **Patterns, the lists and the lower-case detector are what keep leaks at zero.**
- **No single technique is enough.** Regex alone leaks half, and the model alone leaks 40%.
- **The model is the most expensive part and, once the rest is in place, adds the least**
  (F1 99.1% vs 95.8% without it). That's useful to know if speed ever matters more (see 7).
- **Removing any single public dataset changes nothing on these sets.** Most entries are
  listed by several sources (Rahul Sharma is in four), so the datasets back each other up.
  Removing the curated list costs 1.3 points, because it holds the brief's own examples.
  The datasets matter for names nobody wrote into the dev set, which the blind set's 100%
  recall reflects.

## 6. Comparison with other tools

[`scripts/compare_tools.py`](../scripts/compare_tools.py) runs the same sentences through the same
scorer, on the same machine, with the network sealed. To keep it fair:

- Microsoft Presidio uses **the same spaCy model** as Bastion;
- its labels are mapped generously (DATE_TIME → DOB, URL → COMPANY_INFO, ...).

| Tool | Strict F1 | Leak rate | Trap false alarms | 500 words (laptop) |
|---|---|---|---|---|
| **Bastion** | **99.1%*** | **0.00%** | 3 / 78 | 52 ms |
| Microsoft Presidio (same spaCy model) | 48.8% | 19.8% | 52 / 78 | 136 ms |
| spaCy NER alone | 58.7% | 40.7% | 4 / 78 | 41 ms |

\* Bastion was developed on these sentences, so its row is optimistic. The blind set above is the fair
Bastion figure. The gaps in the other tools are structural rather than tuning:

- **Presidio finds no internal company information at all** (0% on code names and servers).
- **It raises false alarms on most business-vocabulary traps.**
- **spaCy alone finds no contact details or dates of birth.**

**An unplanned finding:** during the comparison, Presidio's URL recognizer (through the
`tldextract` library) tried to download the public-suffix list from publicsuffix.org and then GitHub, on both the
sandbox and the laptop. **Bastion's Offline Guard blocked every attempt** and logged the line
that tried. This is exactly the kind of
hidden library network use the guard exists for.

## 7. Speed

From [`results/speed.md`](results/speed.md), on the developer's laptop (Windows 11, Intel, 16 logical CPUs):

| | Median | Slowest |
|---|---|---|
| The brief's sample (45 words) | 6.6 ms | 23 ms |
| One 500-word page | **52 ms**, 19× under the 1,000 ms limit | 68 ms |
| 100 pages (50,000 words), batched | 4.3 s, 23 pages per second | |
| App start-up | ready in about 5.6 s; the window opens at once, and loading runs in the background | |

On the same laptop, earlier sessions measured 27 ms per 500-word page. The difference is
uniform across every stage, including plain regular expressions that did not change, so it
reflects the machine's state during the session (power and thermal limits), not the code.
The development sandbox (2 CPUs, Linux) shows 30 ms throughout. Either way, the brief's
limit is met with at least a 19× margin, and the CI speed budget (250 ms) guards against
real slowdowns.

**Multi-core was measured and deliberately left off.** Two spaCy processes made large
batches 1.7× faster even on a 2-core machine. Two reasons to keep a single process:

- On Windows and macOS each extra process reloads the model (about 2 s), which only pays
  off for hundreds of pages, far beyond the brief's 500 words.
- The worker processes would start outside the Offline Guard.

A future batch mode could start workers that arm the guard first.

**A transformer model (GLiNER, BERT-style NER) was held back on purpose.** It was planned
only if measurement showed an accuracy gap. The blind set shows no NER-shaped gap. The
remaining errors are lower-case and labelling-policy cases a bigger model would not fix,
and a transformer would cost 10-50× the time and hundreds of MB.

## 8. Engineering issues found by testing (all fixed, all covered by tests)

| Found by | Issue |
|---|---|
| Offline Guard self-test | A request reached the internet through a **proxy running on the computer itself** (common on company laptops). The guard now switches off all proxy settings inside Bastion. |
| Windows CI run | Windows reports a new program differently from macOS and Linux, so `curl` launched on Windows was not recognised. Both forms are now checked. |
| Browser-engine test of the UI | A hidden dialog with `display:grid` still covered the window and **blocked every click**. `[hidden]` now always wins. |
| Hand testing | All-lower-case chat leaked names and cities, which led to the dictionary-based lower-case detector. |
| Data checks | 567 SEC companies were dropped by state codes such as "/DE/". |
| Blind-set run | A context rule chose a weak "name" reading over a strong "place" reading and **turned a redaction into a leak**. A safety net now forbids that. |
| Compact Word check | A `.docx` is compressed, so "searching the file" for names proves nothing. The test now unpacks every part. |

## 9. Limitations and future work

- **English only.** The model can flag words in other scripts unpredictably. That errs on
  the side of redacting, but it is not reliable redaction of non-English text.
- **Capitalised everyday words that are also names**, at the start of a sentence: "**Grace**
  period", "**Hunter** and Gatherer". These are the remaining false alarms on the laptop, together
  with "API" read as a company. They are over-redactions, not leaks.
- **Lower-case names that are ordinary English words** (*mark*, *grace*, *hunter*) are
  not redacted in lower-case text. This is a deliberate trade-off; capitalised, they are caught.
- **Lower-case cities need population data or two place lists.** A small lower-case town
  can be missed.
- **Context rules are local** (the words just before and after). A sentence like "Ask
  Jordan about Jordan" cannot be fully resolved.
- **PDF output is text, not a redacted PDF.** Drawing over a PDF's pages is out of scope.
- **The app window's browser engine is a separate process** that the Python guard cannot
  see. It is sealed by a strict Content-Security-Policy and loads nothing from outside. An
  operating-system firewall rule adds a second layer (see OFFLINE_GUARD.md).
- **The evaluation sets are small and written by the developer.** A larger set written by
  other people would give tighter numbers.
