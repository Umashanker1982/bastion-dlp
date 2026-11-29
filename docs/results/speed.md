# Speed (Bastion 0.11.0)

Measured by `uv run python scripts/benchmark.py --save` on Windows 11, Intel64 Family 6 Model 154 Stepping 3, GenuineIntel, 16 logical CPUs, Python 3.12.16. Times are per text, after start-up.

| Test | Median | 95th percentile | Slowest | Brief's limit |
|---|---|---|---|---|
| Brief's sample (45 words) | 6.64 ms | 12.65 ms | 23.25 ms | 1,000 ms |
| One page (500 words) | 52.39 ms | 56.0 ms | 67.84 ms | 1,000 ms |

**A 500-word page is redacted about 19x faster than the brief's 1,000 ms limit.**

Where the time goes on a 500-word page: patterns 2.95 ms, gazetteer 2.94 ms, companies 0.95 ms, lowercase 2.45 ms, ner 35.88 ms, judge 6.27 ms, apply 0.1 ms.

## 100 pages (50,000 words)

- One page at a time: 5,042 ms
- As a batch: 4,277 ms, which is **23.4 pages per second** (11,691 words per second)

## Start-up (once, when the app opens)

- Name, place and company lists: 1041 ms from the text files, 313 ms from the binary cache
- spaCy language model: 3683 ms
- Ready for the first redaction: 5618 ms (6249 ms without the cache)
- The app window opens before this finishes: loading runs in the background.
