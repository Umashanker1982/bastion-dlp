# Ablation study (Bastion 0.11.0)

Each row switches one part off; dev + test sets together (221 sentences), strict F1 and leak rate as in `accuracy.md`. The blind set `eval/test2.txt` is not used here.

| Part | Configuration | Strict F1 | Change | Leak rate | Trap false alarms | ms / sentence |
|---|---|---|---|---|---|---|
| Detectors | Bastion (everything on) | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.72 |
| Detectors | without patterns | 73.4% | -25.8 pts | 26.41% | 3 / 78 | 3.19 |
| Detectors | without gazetteer | 93.6% | -5.6 pts | 1.45% | 3 / 78 | 3.18 |
| Detectors | without companies | 94.2% | -4.9 pts | 1.34% | 4 / 78 | 3.40 |
| Detectors | without lowercase | 94.3% | -4.9 pts | 8.42% | 3 / 78 | 3.35 |
| Detectors | without ner | 95.8% | -3.3 pts | 0.27% | 3 / 78 | 0.39 |
| Detectors | patterns only (regular expressions) | 49.0% | -50.1 pts | 52.47% | 0 / 78 | 0.19 |
| Detectors | spaCy model only (en_core_web_md NER) | 58.7% | -40.4 pts | 40.68% | 4 / 78 | 2.93 |
| Judge | without the judge (only overlap resolution) | 72.9% | -26.3 pts | 0.15% | 41 / 78 | 3.07 |
| Datasets | without US Social Security names | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.24 |
| Datasets | without Census 2020 first names | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.31 |
| Datasets | without Census 2010 surnames | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.01 |
| Datasets | without Census 2020 surnames | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.59 |
| Datasets | without Wikidata given names | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.60 |
| Datasets | without Wikidata people of India | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.68 |
| Datasets | without GeoNames world cities | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.82 |
| Datasets | without GeoNames India localities | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.20 |
| Datasets | without GeoNames India postal | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.65 |
| Datasets | without SEC company register | 99.1% | +0.0 pts | 0.00% | 4 / 78 | 3.52 |
| Datasets | without Wikidata companies of India | 99.1% | +0.0 pts | 0.00% | 3 / 78 | 3.18 |
| Datasets | without Bastion curated lists | 97.8% | -1.3 pts | 0.69% | 3 / 78 | 3.65 |
| Datasets | without safe vocabulary (jobs, business, tech) | 89.5% | -9.6 pts | 0.00% | 26 / 78 | 3.04 |
| Datasets | without the lower-case list (Hunspell rule) | 94.7% | -4.4 pts | 6.74% | 3 / 78 | 2.94 |
