# Speed (Bastion 0.6.0)

Measured by `uv run python scripts/benchmark.py --save` on Windows 11, Intel64 Family 6 Model 154 Stepping 3, GenuineIntel, 16 logical CPUs, Python 3.12.16. Times are per text, after start-up.

| Test | Median | 95th percentile | Slowest | Brief's limit |
|---|---|---|---|---|
| Brief's sample (45 words) | 2.56 ms | 6.64 ms | 53.71 ms | 1,000 ms |
| One page (500 words) | 27.23 ms | 33.54 ms | 37.39 ms | 1,000 ms |

**A 500-word page is redacted about 37x faster than the brief's 1,000 ms limit.**

Where the time goes on a 500-word page: patterns 0.99 ms, gazetteer 1.08 ms, companies 0.55 ms, ner 17.53 ms, judge 3.82 ms, apply 0.11 ms.

## 100 pages (50,000 words)

- One page at a time: 2,461 ms
- As a batch: 1,903 ms, which is **52.5 pages per second** (26,271 words per second)

## Start-up (once, when the app opens)

- Name, place and company lists: 420 ms from the text files, 164 ms from the binary cache
- spaCy language model: 1827 ms
- Ready for the first redaction: 2566 ms (3285 ms without the cache)
- The app window opens before this finishes: loading runs in the background.
