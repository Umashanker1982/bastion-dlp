# Accuracy (Bastion 0.6.0)

Measured by `uv run python scripts/evaluate.py --set all --save` on the hand-labelled
sets in `eval/` (see `eval/README.md` for the labelling policy). The **test** set was
written before Bastion was run on it and is never used to tune rules.

### dev set: 106 sentences

| Label | Strict P | Strict R | Strict F1 | Lenient F1 | Found / total |
|---|---|---|---|---|---|
| ADDRESS | 95.2% | 100.0% | 97.6% | 97.6% | 20 / 20 |
| CLIENT_NAME | 94.4% | 100.0% | 97.1% | 97.1% | 17 / 17 |
| COMPANY_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 11 / 11 |
| DOB | 100.0% | 100.0% | 100.0% | 100.0% | 5 / 5 |
| NAME | 94.4% | 100.0% | 97.1% | 97.1% | 34 / 34 |
| SENSITIVE_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 6 / 6 |
| **All** | 95.9% | 100.0% | 97.9% | 97.9% | 93 / 93 |

- **Leak rate:** 0.00% of sensitive characters left visible (0 of 1168).
- **Trap sentences with a false alarm:** 3 of 42.
- **Sentences exactly right:** 102 of 106.
- **Time:** 162 ms for all 106 sentences (1.53 ms each).

### test set: 86 sentences

| Label | Strict P | Strict R | Strict F1 | Lenient F1 | Found / total |
|---|---|---|---|---|---|
| ADDRESS | 78.9% | 93.8% | 85.7% | 91.4% | 16 / 16 |
| CLIENT_NAME | 100.0% | 94.1% | 97.0% | 97.0% | 16 / 17 |
| COMPANY_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 7 / 7 |
| DOB | 100.0% | 100.0% | 100.0% | 100.0% | 4 / 4 |
| NAME | 90.0% | 93.1% | 91.5% | 91.5% | 27 / 29 |
| SENSITIVE_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 5 / 5 |
| **All** | 91.4% | 94.9% | 93.1% | 94.3% | 75 / 78 |

- **Leak rate:** 0.00% of sensitive characters left visible (0 of 846).
- **Trap sentences with a false alarm:** 2 of 28.
- **Sentences exactly right:** 79 of 86.
- **Time:** 130 ms for all 86 sentences (1.51 ms each).
