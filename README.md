# Bastion: Offline PII & DLP Scrubber

[![CI](https://github.com/Umashanker1982/bastion-dlp/actions/workflows/ci.yml/badge.svg)](https://github.com/Umashanker1982/bastion-dlp/actions/workflows/ci.yml)

Developed by **Uma Shanker**

Bastion finds and redacts sensitive information in workplace text: names, addresses,
client companies, internal project names and servers, dates of birth, and details such as
emails, phone numbers, salaries and ID numbers. It works **without an LLM**, **fully
offline**, and redacts a 500-word page in about **50 ms**.

It comes as a desktop app (type or paste, or open a `.txt`, `.docx` or `.pdf`), a command
line tool and a Python library.

## Results

Measured on the developer's laptop (Windows 11) with the scripts in this repository. See
[docs/RESEARCH.md](docs/RESEARCH.md) for the method and [docs/results](docs/results) for the raw output.

| | Requirement | Bastion |
|---|---|---|
| LLM at runtime | none | **none**: patterns, public word lists, rules and a small spaCy NER model |
| Network | 100% offline | **enforced** by the [Offline Guard](docs/OFFLINE_GUARD.md), which blocks and logs any connection attempt |
| Speed | under 1 s per 500 words | **52 ms** median, 19× under the limit |
| The brief's sample | exact output | **exact match**, checked by a test on every commit |
| Accuracy, blind test set | | **98.2% F1**, 100% recall, **0% leaked characters** |
| False alarms on business text | handled well | 3 of 78 trap sentences; Microsoft Presidio on the same model: 52 of 78 |

## The brief's sample

**Input**
> During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter confirmed that Acme Global Corp signed the contract for Project Chronos. The engineering team in Hyderabad will migrate the Titan v2 database before handing over access to Priyadarshini.

**Output**
> During yesterday's sync at [ADDRESS], [NAME] and [NAME] confirmed that [CLIENT_NAME] signed the contract for [COMPANY_INFO]. The engineering team in [ADDRESS] will migrate the [COMPANY_INFO] database before handing over access to [NAME].

| Label | What it covers |
|---|---|
| `[NAME]` | People's names, including lower-case chat ("rahul") |
| `[ADDRESS]` | Street addresses, cities and localities (not countries or states) |
| `[CLIENT_NAME]` | Client and partner organisations |
| `[COMPANY_INFO]` | Project code names, versioned code names, internal servers and links, deal values |
| `[DOB]` | Dates of birth |
| `[SENSITIVE_INFO]` | Emails, phone numbers, handles, salaries, SSNs, card, bank, PAN and Aadhaar numbers |

## Download

Ready-to-run apps for **Windows**, **macOS** (Apple silicon) and **Linux** are on the
[Releases page](https://github.com/Umashanker1982/bastion-dlp/releases/latest). Unzip and run;
nothing else to install. Each build passes a self-test before it is published.
First-run steps for each system are in [docs/INSTALL.md](docs/INSTALL.md).

## Run from source

Bastion needs [uv](https://docs.astral.sh/uv/), which installs the right Python (3.12) by itself.

```bash
git clone https://github.com/Umashanker1982/bastion-dlp.git
cd bastion-dlp
uv sync                      # Python 3.12 and every dependency (one time, needs internet)
uv run bastion-app           # the desktop app
```

After `uv sync`, Bastion never needs the internet again.

**Command line**

```bash
uv run bastion --demo                                   # the brief's sample, with timings and reasons
uv run bastion "Call Rahul on 98450 12345 tomorrow"     # redact any text
uv run bastion --guard-test                             # prove the network is blocked
```

On Windows, `run.bat` does the setup and runs the demo; on macOS and Linux, `./run.sh`.

**Python**

```python
from bastion import redact, redact_detailed

redact("Emily Carter from Infosys called.")      # '[NAME] from [CLIENT_NAME] called.'
result = redact_detailed("Emily Carter called.")
for span in result.spans:                        # each redaction with its label and reason
    print(span.label.tag, span.reason)
```

## The desktop app

- **Redacts as you type**, with each redaction underlined; hover to see why it was redacted.
- **Open, drag or drop** `.txt`, `.docx` and `.pdf` files (up to 25 MB). Word files are
  saved with their layout and formatting, and the author and other hidden properties are removed.
- **Copy or save** the result as `.txt` or `.docx`.
- **Not sensitive? Click a redaction → "Never redact".** Missed something? **Report a miss.**
  Both stay on this computer, and reports keep only the shape of the text, never the words.
- **History** of past redactions. Only redacted text is stored, never the original.
- **Vault Lock** protects the history with the computer's own sign-in (Windows PIN, macOS or
  Linux password) and locks after a few idle minutes. Turning protection off or down needs an unlock.
- **Settings → Health** shows local speed numbers and runs a 100-page benchmark.
- **Help & support** creates a support report with the text scrubbed by Bastion itself.

Everything Bastion keeps (settings, history, logs) stays in your user folder:
`%LOCALAPPDATA%\Bastion` on Windows, `~/Library/Application Support/Bastion` on macOS and
`~/.local/share/bastion` on Linux.

## How it works

```
text ─┬─ patterns   emails, phones, addresses, IDs, salaries, code names, servers, dates of birth
      ├─ lists      names, places and companies from 14 public datasets
      ├─ lowercase  the same lists for text typed without capitals
      └─ spaCy NER  a small (40 MB) entity model, not a language model
               │
           the judge   safe vocabulary · context rules · agreement · overlaps
               │
           [NAME] [ADDRESS] [CLIENT_NAME] [COMPANY_INFO] [DOB] [SENSITIVE_INFO]
```

Each detector reports everything that **might** be private, with a confidence and a reason.
The judge, a set of small fixed rules, then decides in context. It knows that "the Jenkins
pipeline" is a tool and "Mr. Jenkins" a person, that "Sprint Review" is a meeting, and that two
detectors agreeing make a finding stronger. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
and [docs/RESEARCH.md](docs/RESEARCH.md).

## Handling false positives

Corporate text is full of capitalised words that are not private: job titles, meetings, tools,
departments, holidays. Bastion handles them in layers: a safe vocabulary of about 50,000 terms,
frequency-aware word lists, context rules, a confidence threshold, and finally the user's own
"Never redact" list. Measurement shows that without these layers, 41 of 78 business sentences
get false redactions; with them, 3. See [docs/FALSE_POSITIVES.md](docs/FALSE_POSITIVES.md).

## Documentation

| Document | What it covers |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | Downloading, opening and checking the app on Windows, macOS and Linux; building it yourself |
| [docs/RESEARCH.md](docs/RESEARCH.md) | The research: method, data, how accuracy was measured, ablation, comparison with Presidio, speed, limitations |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the code is organised, the redaction pipeline, the app, security and design decisions |
| [docs/FALSE_POSITIVES.md](docs/FALSE_POSITIVES.md) | Every layer that prevents over-redaction, with examples and measured effect |
| [docs/OFFLINE_GUARD.md](docs/OFFLINE_GUARD.md) | How the network is blocked inside Bastion, and how to test it |
| [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) | The 14 public datasets, how they are combined, and their licences |
| [eval/README.md](eval/README.md) | The labelled test sets, the labelling policy and the evaluation protocol |

## Reproducing the numbers

```bash
uv run python scripts/evaluate.py --set all --save     # accuracy on dev, test and blind test2
uv run python scripts/benchmark.py --save              # speed
uv run python scripts/ablation.py --save               # what each part contributes
uv sync --group research
uv run python scripts/compare_tools.py --save          # Bastion vs Microsoft Presidio vs spaCy
```

## Development

```bash
uv run pytest            # about 340 tests, including accuracy and speed budgets
```

CI runs the tests and the demo on Windows, macOS and Linux for every push, plus a secret scan
(gitleaks). Pushing a version tag (`v1.0.0`) runs the Release workflow, which builds the app on
all three systems with PyInstaller, self-tests each build and publishes them. The word lists in `src/bastion/data/` are built once from public downloads with
`uv run python scripts/build_data.py` (see [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md)); the
app reads the finished lists and never downloads anything.

```
src/bastion/
  engine.py       runs the detectors and the judge; batching and long texts
  judge.py        the context rules that decide what is private
  detectors/      patterns, name/place lists, companies, lower case, spaCy NER
  gazetteer.py    loads the word lists (with a start-up cache)
  guard.py        the Offline Guard
  documents.py    .txt, .docx and .pdf in and out
  app/            the desktop app (pywebview), its API and web page
  history.py, vault.py, settings.py, feedback.py, metrics.py
packaging/        the downloadable app: PyInstaller spec and launcher (with --self-test)
scripts/          data build, evaluation, benchmark, ablation, tool comparison, app build
eval/             hand-labelled test sets
tests/            pytest suite
```

## Limitations

English only; capitalised everyday words that are also names ("Grace period") can be
over-redacted; PDF output is text rather than a redacted PDF. The full list is in
[docs/RESEARCH.md, section 9](docs/RESEARCH.md#9-limitations-and-future-work).

## Licence

MIT. See [LICENSE](LICENSE). The word lists come from public datasets with their own
licences and attributions (US Government public domain, Wikidata CC0, GeoNames CC BY 4.0,
O*NET CC BY 4.0, SCOWL/Hunspell, GitHub Linguist MIT); see [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).
