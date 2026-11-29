# Evaluation sets

Hand-labelled sentences used to measure Bastion's accuracy.

| File | Purpose | Rule |
|---|---|---|
| `test2.txt` | Blind test set 2 | Written on 2026-11-29 before the phase 10 changes; scored once, reported as-is. Two items (lower-case "bank of america", "facebook") were known from hand testing, so they are not truly blind. |
| `dev.txt` | Development set | Mistakes on it may be studied and used to improve Bastion. |
| `test.txt` | Held-out test set | Written before Bastion was run on it. Scored once per release and reported as-is; **never** used to tune rules. |

## Format

One example per line. Lines starting with `#` are comments, `## ` lines start a
category. Sensitive text is marked `[[text|LABEL]]`; everything else must stay as it is.

```
[[Rahul Sharma|NAME]] will visit [[450 Lexington Ave, New York|ADDRESS]] on Monday.
```

Labels: `NAME`, `ADDRESS`, `CLIENT_NAME`, `COMPANY_INFO`, `DOB`, `SENSITIVE_INFO`.

## Labelling policy

- **NAME**: a person's name, without the title ("Mr. [[Jenkins|NAME]]"). A name inside a possessive is marked without the "'s".
- **ADDRESS**: a street address (with its city, as one span), a city, district or locality. Not a country or a state on its own ("our India team").
- **CLIENT_NAME**: an organisation or company outside the team, including well-known ones (Microsoft, Infosys).
- **COMPANY_INFO**: internal secrets: project code names, versioned code names, internal servers, hosts and internal links.
- **DOB**: a date of birth (only when the text says it is one).
- **SENSITIVE_INFO**: email addresses, phone numbers and chat handles.
- **Not sensitive**: job titles, departments, tools and technologies, meetings, documents, days, months, public products, countries and states.

## Protocol and history

1. Rules are improved **only** from mistakes on `dev.txt`.
2. `test.txt` is scored with `scripts/evaluate.py --set test`. Its mistakes are listed so they
   can be understood, but they are not used to change rules. When a release fixes a kind of
   mistake first seen there, new, different examples of that kind are added to `dev.txt`, and
   the next test score is reported as "test set, seen before", next to a fresh blind set.
3. Label corrections (a gold label that broke the labelling policy above) are allowed in both
   sets and are listed here.

| Date | Set | Change |
|---|---|---|
| 2026-11-29 | dev | Goa is a state, not an address; "our Chennai team": Chennai is a city (address); "221B Baker Street, London" is one address. |
| 2026-11-29 | test | "our Austin office": Austin is a city (address); "10 Downing Street, London" is one address. Corrected after the first scoring run, before any rule change. |
| 2026-11-29 | test2 | After its single scoring run: "The Pune office", "Our Dallas team": a city is an address (same policy slip as "our Austin office" in test). Scores before and after this correction are both reported in docs/RESEARCH.md. |
