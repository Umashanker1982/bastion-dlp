# Bastion: Offline PII & DLP Scrubber

**by Umashanker**

Bastion finds and redacts sensitive information in text (names, addresses, client companies, internal project names, job titles, handles and dates of birth) **without an LLM**, **fully offline**, in **under 1 second** for a full page.

> **Status: Phase 10 of 12.** Patterns, name, place and company lists (built with DuckDB from 13 public datasets), safe business and software vocabulary (about 50,000 terms), and spaCy NER are in place; the judge weighs every candidate in context, and the brief's sample matches exactly. Accuracy and speed are measured on hand-labelled sentence sets, including a blind set ([docs/results](docs/results)); [docs/RESEARCH.md](docs/RESEARCH.md) explains the method, the ablation study and a comparison with Microsoft Presidio. The [Offline Guard](docs/OFFLINE_GUARD.md) seals Bastion from the network: try `uv run bastion --guard-test`. The desktop app (`uv run bastion-app`) redacts as you type, opens and saves .txt, .docx and .pdf files (Word layout kept), keeps a local history of redacted text only, and can redact 100 pages live. Vault Lock protects history with the computer's own sign-in (Windows PIN, Mac or Linux password); feedback, local health numbers and a support report never include your text. This README is completed in phase 11.

## Example (the brief's verification case)

**Input**
> During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter confirmed that Acme Global Corp signed the contract for Project Chronos. The engineering team in Hyderabad will migrate the Titan v2 database before handing over access to Priyadarshini.

**Expected output**
> During yesterday's sync at [ADDRESS], [NAME] and [NAME] confirmed that [CLIENT_NAME] signed the contract for [COMPANY_INFO]. The engineering team in [ADDRESS] will migrate the [COMPANY_INFO] database before handing over access to [NAME].

## Quick start (developers)

Requires [uv](https://docs.astral.sh/uv/). It installs the right Python (3.12) automatically.

```bash
uv sync                 # set up Python 3.12 and dependencies
uv run pytest           # run the tests
uv run bastion --demo   # redact the sample text
```

Or use the run scripts: `run.bat` (Windows) or `./run.sh` (macOS / Linux).

## Data

Name and place lists come from public, openly licensed datasets. See [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

## Rules this project follows

- No large language model (LLM) at runtime, local or remote
- 100% offline while running
- Under 1 second for a 500-word page

## License

MIT. See [LICENSE](LICENSE).
