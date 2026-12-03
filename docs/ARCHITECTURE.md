# Architecture

How Bastion is built: the parts, how a redaction flows through them, and why the main
decisions were made. The research behind the method is in [RESEARCH.md](RESEARCH.md).

## Overview

```
                    ┌──────────────────────── one process, Offline Guard armed first ────────────────────────┐
                    │                                                                                         │
 desktop window ──► │  app/api.py ──► engine.py ──► detectors/ ──► judge.py ──► [LABELS]                       │
 (pywebview,        │      │              │            patterns       context rules                         │
  strict CSP)       │      │              │            gazetteer      safe vocabulary                       │
                    │      │              │            companies      agreement, threshold                  │
 command line ────► │  cli.py ────────────┤            lowercase                                            │
                    │                     │            spaCy NER                                            │
 Python ──────────► │  redact.py ─────────┘                                                                 │
                    │      │                                                                                │
                    │  documents.py   history.py   vault.py   settings.py   feedback.py   metrics.py          │
                    │      (.txt .docx .pdf)   (redacted text only, behind Vault Lock)   (all local files)    │
                    └─────────────────────────────────────────────────────────────────────────────────────────┘
                                         │
                      word lists in src/bastion/data/ (built once by scripts/build_data.py)
```

All three entry points (app, command line, Python) use the same engine, so they always give
the same result.

## The redaction pipeline

`Engine.run(text)` in [`engine.py`](../src/bastion/engine.py):

1. **Detect.** Each detector returns candidate `Span`s: start, end, label, source,
   confidence (0 to 1) and a human-readable reason.

   | Detector | File | Finds |
   |---|---|---|
   | Patterns | `detectors/patterns.py` | Shapes: US and Indian addresses, emails, phones, handles, SSN, cards (Luhn check), bank accounts, PAN, Aadhaar (Verhoeff check), salaries and deal values, project code names, versioned names, servers, internal links, dates of birth |
   | Gazetteer | `detectors/gazetteer.py` | First names, surnames and places from the word lists |
   | Companies | `detectors/companies.py` | Company names and names with a legal suffix (*Corp*, *Pvt Ltd*) |
   | Lower case | `detectors/lowercase.py` | The same lists for text typed without capitals, limited by the dictionary rule |
   | spaCy NER | `detectors/ner.py` | People, places and organisations from `en_core_web_md` (NER component only) |

2. **Judge.** [`judge.py`](../src/bastion/judge.py) runs ten steps in a fixed order:

   ```
   tidy_model_spans → drop_safe → drop_departments → drop_weak_model_spans → drop_regions
   → apply_context → settle_label_conflicts → combine_agreement → resolve → merge_addresses
   ```

   Each step is a pure function from spans to spans, tested on its own. Every change it makes
   is noted in the span's reason, which is how the app can explain any redaction.
   [FALSE_POSITIVES.md](FALSE_POSITIVES.md) explains the steps in plain words.

3. **Allow-list.** Phrases the user marked "Never redact" are removed.

4. **Apply.** Spans are replaced right to left with `[LABEL]`, so earlier positions stay valid.

`run_many` redacts many texts in one batch (spaCy's `nlp.pipe`), and `run_long` splits long
documents into pieces of about 20,000 characters, cutting only at line breaks so no name is
split. Batching gives exactly the same output as `run`; a test checks this.

## Word lists and start-up

- `scripts/build_data.py` downloads 14 public datasets once, combines them with DuckDB and
  writes compact lists to `src/bastion/data/` (committed to the repository). DuckDB is a
  build tool only; the app never uses it. See [DATA_SOURCES.md](DATA_SOURCES.md).
- `gazetteer.py` loads the lists into Python sets and dictionaries, so each lookup is a hash
  lookup. The loaded result is cached (pickled) in the user's cache folder, keyed by a
  fingerprint of the list files, so later start-ups skip the parsing.
- The app window opens at once; the engine and model load in a background thread, and the
  header shows when Bastion is ready.

## The desktop app

- **pywebview** shows a local HTML page in the system's own browser engine (WebView2 on
  Windows, WebKit on macOS and Linux). The page is passed in as a string: **no web server, no
  port** is opened.
- The page calls Python through pywebview's JavaScript bridge (`app/api.py`, class `Api`).
  Only its public methods are exposed; internal attributes are private on purpose.
- The page has a strict **Content-Security-Policy** (`default-src 'none'`, `connect-src
  'none'`, no `eval`) and builds the screen with `textContent`, never `innerHTML`, so text
  being redacted can never run as code.
- Files are passed to Python as base64 and parsed by [`documents.py`](../src/bastion/documents.py):
  - **.txt** is decoded;
  - **.docx** is redacted run by run, which keeps bold, tables, headers and footers, and its
    hidden properties (author, last modified by, comments) are cleared;
  - **.pdf** text is extracted.

  Files over 25 MB and suspicious archives (zip bombs) are refused.

## The downloadable app

[`scripts/build_app.py`](../scripts/build_app.py) uses PyInstaller
([`packaging/bastion.spec`](../packaging/bastion.spec)) to bundle Python, Bastion, the word lists
and the spaCy model into one folder per system. A folder rather than a single file, because a
single file would unpack about 700 MB on every launch.

- **Window engine:** WebView2 on Windows and WebKit on macOS come with the system. On Linux,
  Qt WebEngine is bundled, so users need no GTK or WebKit packages; unused Qt parts (QML,
  Qt Quick 3D, translations) are left out, saving about 140 MB.
- **No eval, even in pywebview's own scripts.** pywebview builds its JavaScript stubs with
  `new Function` and returns results through `eval`. Qt WebEngine applies the page's
  Content-Security-Policy to those too, so the app hung at "Loading model". `app/main.py`
  swaps both for eval-free equivalents instead of weakening the CSP, and a test fails if a
  pywebview upgrade changes the code being swapped.
- **Self-test:** `Bastion --self-test` checks the built app without a window: the guard blocks
  the network, the brief's sample is exact, a Word file is redacted, the window toolkit loads
  and the Vault Lock code is present. The build fails if any check fails.
- **Release workflow** ([`.github/workflows/release.yml`](../.github/workflows/release.yml)):
  on a version tag, builds on Windows, macOS and Ubuntu 22.04 (an older base, so the Linux
  app runs on older distributions too), self-tests each build, and publishes a GitHub Release
  with SHA-256 checksums.
- The apps are not code-signed (that needs paid certificates), so Windows and macOS ask for
  confirmation the first time; [INSTALL.md](INSTALL.md) shows how.

## Security and privacy

| Concern | Protection |
|---|---|
| Text leaving the computer | The [Offline Guard](OFFLINE_GUARD.md) uses Python audit hooks (PEP 578) to block DNS, connections and network programs, ignores proxy settings, and logs any attempt. It is armed before anything else loads. |
| The window's browser engine | No server, strict CSP, nothing loaded from outside; private mode. |
| Original text on disk | Never written. History stores only redacted text. |
| Someone at an unlocked computer | Vault Lock: the operating system's own sign-in (Windows Hello PIN through `UserConsentVerifier`, macOS LocalAuthentication, Linux `pkexec`). It fails closed, locks after idle minutes, and weakening a setting needs an unlock. |
| Feedback and support | Reports store the shape of the text ("Xx Xx"), never the words; the support report is scrubbed by Bastion itself. |
| Secrets in the repository | gitleaks runs on every push. |

Bastion's files live in the user's folder, never in the install folder (`paths.py`):
`%LOCALAPPDATA%\Bastion` on Windows, `~/Library/Application Support/Bastion` on macOS,
`~/.local/share/bastion` on Linux. `BASTION_HOME` overrides this for tests and portable use.

## Design decisions

| Decision | Why | Alternative considered |
|---|---|---|
| Several eager detectors + one rule-based judge | Recall comes from many sources; false alarms are handled in one testable place. Every decision can be explained. | A single model: no explanations, and the ablation shows the model alone leaks 40% |
| spaCy `en_core_web_md`, NER only | 40 MB, CPU-only, about 20 ms per page; loading only NER is 2.9× faster with identical output | A transformer (GLiNER): 10-50× slower and hundreds of MB, with no measured accuracy gap to close |
| Public datasets, built once | Reproducible, licensed, offline at runtime | Hand-made lists: small and biased |
| Word frequency and a dictionary to grade list hits | Separates *Priyadarshini* from *Grace* and *mark* without hand-made exceptions | Fixed stop lists |
| pywebview with an inline page | Native window, no server or open port, small | Electron: ships a whole browser; a local web server: an open port |
| Audit hooks for the Offline Guard | Covers every library in the process, including ones Bastion doesn't control | Trusting libraries not to connect: Presidio tried to download a list during testing |
| One process, no multi-core by default | The model would load once per process, and worker processes would sit outside the guard | Measured 1.7× on 2 cores; not worth the risk at 52 ms per page |

## Testing

About 340 pytest tests in `tests/`:

- **unit tests** for every pattern, judge step, list rule and the guard;
- **the brief's sample**, which must match exactly;
- **quality budgets**: minimum F1, maximum leak rate and maximum false alarms on each
  evaluation set, plus a speed budget, so a change that makes Bastion worse fails CI;
- **app tests** that call the app's API the way the page does, and check the page itself
  (strict CSP, nothing loaded from outside, no `innerHTML`);
- **Vault Lock tests** with a stand-in for the operating system's sign-in;
- **document tests** that unpack every part of a saved `.docx` to prove no original text remains.

CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs the tests and the demo on
Windows, macOS and Linux, plus gitleaks, on every push.
