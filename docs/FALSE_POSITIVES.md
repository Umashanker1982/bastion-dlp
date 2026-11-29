# Handling false positives

A **false positive** is a redaction of something that isn't private. In workplace text this
matters as much as a miss: if Bastion redacts *Sprint Review*, *Marketing Director* and
*Kubernetes*, the result is unreadable and people stop using the tool.

Corporate writing is full of capitalised words that are not private. A general entity
model tags most of them, as the measurement at the end shows. Bastion stops them in seven
layers. Each layer is a small rule with tests, and every redaction keeps a reason, so a
false positive can always be traced to the rule that caused it.

## The principle: detectors are eager, the judge is careful

Detectors report everything that *might* be private, each with a confidence between 0 and 1
and a reason. The judge ([`src/bastion/judge.py`](../src/bastion/judge.py)) then removes,
trims or relabels candidates in context, and only what remains with a confidence of at least
**0.5** is redacted. Splitting the work this way keeps recall high (nothing is missed for
lack of a detector) while false alarms are handled in one place.

## Layer 1: a safe vocabulary of about 50,000 terms

Words and phrases that are never private on their own:

| Source | Examples |
|---|---|
| O*NET job titles (about 47,000, US Department of Labor) | *Marketing Director*, *Delivery Manager*, *Scrum Master* |
| Business terms (curated) | *Board*, *Sales Forecast*, *Steering Committee*, *Town Hall*, *Black Friday* |
| Software lifecycle terms (about 3,500, curated) | *Sprint Review*, *Pull Request*, *Code Freeze*, *Blue-Green Deployment*, *Kubernetes*, *Terraform* |
| GitHub Linguist (about 850) | *Python*, *TypeScript*, *Jupyter Notebook* |
| Countries, regions and states (about 500) | *India*, *Europe*, *Texas*: the policy treats only cities and smaller as addresses |

A candidate that lies inside a safe phrase is dropped, with two exceptions:
- **Shape patterns are kept.** An email address inside a meeting title is still an email
  address.
- **Safe words that are also clear names are not trusted blindly.** These are found
  automatically, for example *Jenkins* and *Kafka*, which are both tools and surnames. They
  go to the context rules in layer 4.

> "The Marketing Director will present the Sales Forecast to the Board."
> → unchanged

## Layer 2: word frequency decides how much a list hit is worth

Every name, place and company in the lists is classed as *clear* or *ambiguous* by how often
it appears as an ordinary English word (wordfreq). *Priyadarshini* is never an ordinary word,
so a list hit is enough. *Grace*, *Hunter* and *Mark* often are, so they get a low confidence
and need support from another detector or from context.

## Layer 3: weak guesses from the model are dropped

spaCy's entity model is useful, but on its own it tags capitalised phrases. Its candidates are:
- tidied (no trailing "for" or leading "the");
- dropped when they end in a department word (*Sales Group*, *Finance Systems*, *Customer Success team*);
- dropped when they look like a weekday, a holiday or another weak shape (*Monday*);
- not trusted when the model is the only voice and the phrase has no other evidence.

## Layer 4: context rules

Small rules that look at the words just before and after:

| Situation | Rule | Example |
|---|---|---|
| A tool word that is also a surname | Near tool words (*pipeline*, *cluster*, *deploy*, *on*, *via*), or in a list with other tools, it's a tool | "Trigger the **Jenkins** pipeline" → kept; "Please ask Mr. **Jenkins**" → [NAME] |
| An honorific | *Mr., Ms., Dr., Shri* mark a name and are kept outside the label | "Ms. [NAME]" |
| Greetings and imperatives at the start | Not part of the name | "Hi [NAME]," not "[NAME]" covering "Hi" |
| Name or place? | Place words before (*in*, *at*, *office*) vs subject verbs after (*merged*, *said*) | "in Tejas" vs "Tejas merged" |
| A known company vs the model's "place" guess | The company wins | *Acme Global Corp* → [CLIENT_NAME] |
| Numbers | A phone shape after *ticket*, *order*, *invoice number* is a reference, not a phone | "The ticket number is 512-555-0101" → kept |
| Money | Only with a pay or deal word nearby (*salary*, *CTC*, *offer*, *contract*, *per year*) | "lunch for $18" → kept; "salary is $128,000" → redacted |

**A safety net stops context from making things worse:** a context rule may never choose a
weak reading (below 0.5) over a strong one. Without it, one blind-set sentence turned a
correct redaction into a leak.

## Layer 5: lower-case text uses a dictionary, not frequency alone

Chat is often typed in lower case. Matching every lower-case word that appears in a name list
would redact *mark*, *reading* and *target*. Bastion uses the Hunspell spell-checker
dictionary: an ordinary English word is never matched in lower case; a word the dictionary only
knows with a capital (*rahul*, *hyderabad*, *infosys*) can be.

> "mark the release date and review the plan" → unchanged
> "we use slack and jira for the sprint board" → unchanged

## Layer 6: agreement and the threshold

Candidates that survive are combined. When two independent detectors agree, the confidence
rises (noisy-OR: 0.6 and 0.6 give 0.84). Anything still under **0.5** is not redacted.

## Layer 7: the user decides

No rule set is perfect for every company. In the app, click a redaction and choose
**Never redact**. The phrase goes to a personal allow-list on this computer (removable in
Settings) and is never redacted again. **Report a miss** records the *shape* of a mistake
(the label, the detector, and a shape such as "Xx Xx" for "Rahul Sharma"), never the words. It stays on this computer.

## Measured effect

From the ablation study ([RESEARCH.md, section 5](RESEARCH.md#5-what-each-part-contributes-ablation)),
on 78 trap sentences that contain nothing private:

| Configuration | Trap sentences with a false alarm |
|---|---|
| **Full Bastion** | **3 / 78** |
| Without the safe vocabulary | 26 / 78 |
| Without the judge (only overlap resolution) | 41 / 78 |
| Microsoft Presidio, same spaCy model | 52 / 78 |

The false-alarm layers cost nothing in recall: the leak rate stays at **0%** on all three
test sets.

## What still goes wrong

- Capitalised everyday words that are also names, at the start of a sentence: "**Grace**
  periods apply", "**Hunter** and Gatherer".
- "API" read as a company in some sentences.

These are over-redactions, the safe direction for a privacy tool, and "Never redact" fixes
them for a user in one click. Fixes would go through the development set first, as described
in [eval/README.md](../eval/README.md).

## How to investigate a false positive

```bash
uv run bastion "The Grace period ends Friday."
```

The output lists each redaction with the detector that found it and the reason. In the app,
hover over the redaction. Then add a sentence like it to `eval/dev.txt`, change the rule, and
run `uv run python scripts/evaluate.py` to check that nothing else got worse.
