# Comparison (Bastion 0.11.0)

Same 221 sentences (eval dev + test), same scorer, same machine, network sealed.
Presidio uses the same spaCy model as Bastion; its labels are mapped generously (see `scripts/compare_tools.py`).

| Tool | Strict precision | Strict recall | Strict F1 | Leak rate | Trap false alarms | 500 words (median) |
|---|---|---|---|---|---|---|
| Bastion | 98.3% | 100.0% | 99.1% | 0.00% | 3 / 78 | 52.4 ms |
| Microsoft Presidio (same spaCy model) | 39.0% | 65.0% | 48.8% | 19.82% | 52 / 78 | 135.6 ms |
| spaCy NER alone (en_core_web_md) | 69.3% | 50.9% | 58.7% | 40.68% | 4 / 78 | 40.8 ms |

Recall by label (share of each kind of sensitive item found with the exact words and label):

| Tool | NAME | ADDRESS | CLIENT_NAME | COMPANY_INFO | DOB | SENSITIVE_INFO |
|---|---|---|---|---|---|---|
| Bastion | 100% | 100% | 100% | 100% | 100% | 100% |
| Microsoft Presidio (same spaCy model) | 77% | 67% | 76% | 0% | 100% | 48% |
| spaCy NER alone (en_core_web_md) | 77% | 54% | 65% | 0% | 0% | 0% |

Note: Bastion's rules were developed on the dev set, so these sets favour it. The fair Bastion-only number is the blind set in `accuracy.md`; this table shows where general-purpose tools fall short on the brief's categories (client names, internal project names, lower-case chat, business vocabulary).
