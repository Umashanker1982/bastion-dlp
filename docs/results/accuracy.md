# Accuracy (Bastion 0.11.0)

Measured by `uv run python scripts/evaluate.py --set all --save` on the hand-labelled
sets in `eval/` (see `eval/README.md` for the labelling policy and history).
- **dev**: used to develop the rules.
- **test**: written before Bastion was run on it; first scored in v0.6 (93.7% strict F1),
  its mistakes were later fixed through new dev examples, so it is now *seen*.
- **test2**: blind set written before the phase 10 changes and never used for tuning.

### dev set: 135 sentences

| Label | Strict P | Strict R | Strict F1 | Lenient F1 | Found / total |
|---|---|---|---|---|---|
| ADDRESS | 100.0% | 100.0% | 100.0% | 100.0% | 32 / 32 |
| CLIENT_NAME | 96.7% | 100.0% | 98.3% | 98.3% | 29 / 29 |
| COMPANY_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 16 / 16 |
| DOB | 100.0% | 100.0% | 100.0% | 100.0% | 7 / 7 |
| NAME | 96.0% | 100.0% | 98.0% | 98.0% | 48 / 48 |
| SENSITIVE_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 16 / 16 |
| **All** | 98.0% | 100.0% | 99.0% | 99.0% | 148 / 148 |

- **Leak rate:** 0.00% of sensitive characters left visible (0 of 1767).
- **Trap sentences with a false alarm:** 2 of 50.
- **Sentences exactly right:** 132 of 135.
- **Time:** 451 ms for all 135 sentences (3.34 ms each).

### test set: 86 sentences

| Label | Strict P | Strict R | Strict F1 | Lenient F1 | Found / total |
|---|---|---|---|---|---|
| ADDRESS | 100.0% | 100.0% | 100.0% | 100.0% | 16 / 16 |
| CLIENT_NAME | 100.0% | 100.0% | 100.0% | 100.0% | 17 / 17 |
| COMPANY_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 7 / 7 |
| DOB | 100.0% | 100.0% | 100.0% | 100.0% | 4 / 4 |
| NAME | 96.7% | 100.0% | 98.3% | 98.3% | 29 / 29 |
| SENSITIVE_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 5 / 5 |
| **All** | 98.7% | 100.0% | 99.4% | 99.4% | 78 / 78 |

- **Leak rate:** 0.00% of sensitive characters left visible (0 of 846).
- **Trap sentences with a false alarm:** 1 of 28.
- **Sentences exactly right:** 85 of 86.
- **Time:** 268 ms for all 86 sentences (3.12 ms each).

### test2 set: 53 sentences

| Label | Strict P | Strict R | Strict F1 | Lenient F1 | Found / total |
|---|---|---|---|---|---|
| ADDRESS | 100.0% | 100.0% | 100.0% | 100.0% | 13 / 13 |
| CLIENT_NAME | 90.9% | 100.0% | 95.2% | 95.2% | 10 / 10 |
| COMPANY_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 6 / 6 |
| DOB | 100.0% | 100.0% | 100.0% | 100.0% | 1 / 1 |
| NAME | 94.4% | 100.0% | 97.1% | 97.1% | 17 / 17 |
| SENSITIVE_INFO | 100.0% | 100.0% | 100.0% | 100.0% | 7 / 7 |
| **All** | 96.4% | 100.0% | 98.2% | 98.2% | 54 / 54 |

- **Leak rate:** 0.00% of sensitive characters left visible (0 of 592).
- **Trap sentences with a false alarm:** 2 of 19.
- **Sentences exactly right:** 51 of 53.
- **Time:** 162 ms for all 53 sentences (3.05 ms each).
