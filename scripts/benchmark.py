"""Speed benchmark: the brief's sample, a 500-word page, and 100 pages.

    uv run python scripts/benchmark.py            # print results
    uv run python scripts/benchmark.py --save     # also write docs/results/speed.{md,json}

The brief's limit is 1,000 ms for a 500-word text. Every number here is measured on
this computer, after start-up (start-up is measured separately).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs" / "results"
LIMIT_MS = 1000.0
SAMPLE = (
    "During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter "
    "confirmed that Acme Global Corp signed the contract for Project Chronos. The engineering "
    "team in Hyderabad will migrate the Titan v2 database before handing over access to Priyadarshini."
)


def pages(words_per_page: int, count: int) -> list[str]:
    """Realistic pages built from the labelled sentences in eval/ (each page different)."""
    from bastion.evaluation import load_set

    sentences = [e.text for name in ("dev", "test") for e in load_set(ROOT / "eval" / f"{name}.txt")]
    out, i = [], 0
    for _ in range(count):
        words: list[str] = []
        while len(words) < words_per_page:
            words.extend(sentences[i % len(sentences)].split())
            i += 1
        out.append(" ".join(words[:words_per_page]))
    return out


def stats(ms: list[float]) -> dict[str, float]:
    ms = sorted(ms)
    return {"median_ms": round(statistics.median(ms), 2), "p95_ms": round(ms[int(0.95 * (len(ms) - 1))], 2),
            "max_ms": round(ms[-1], 2), "runs": len(ms)}


def startup() -> dict[str, float]:
    """Start-up in fresh processes: lists from text, lists from cache, model, total."""
    code = (
        "import time,json;t=time.perf_counter();from bastion import gazetteer as gz;g=gz.default();"
        "t1=time.perf_counter();from bastion.detectors.ner import load_model;m=load_model();"
        "t2=time.perf_counter();from bastion.engine import default_engine;default_engine().run('x');"
        "t3=time.perf_counter();print(json.dumps({'lists_ms':(t1-t)*1e3,'model_ms':(t2-t1)*1e3,"
        "'first_redaction_ms':(t3-t)*1e3,'lists_from':gz.load_source}))"
    )
    def run(env_extra: dict[str, str]) -> dict:
        env = {**os.environ, **env_extra}
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
        return json.loads(out.stdout.strip().splitlines()[-1])

    run({})  # make sure the cache exists
    cold = run({"BASTION_NO_CACHE": "1"})
    warm = min((run({}) for _ in range(3)), key=lambda r: r["first_redaction_ms"])
    return {"lists_text_ms": round(cold["lists_ms"]), "lists_cache_ms": round(warm["lists_ms"]),
            "model_ms": round(warm["model_ms"]), "ready_ms": round(warm["first_redaction_ms"]),
            "ready_without_cache_ms": round(cold["first_redaction_ms"])}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--quick", action="store_true", help="fewer runs (used by the tests)")
    a = ap.parse_args()

    from bastion import __version__
    from bastion.engine import default_engine

    engine = default_engine()
    runs = 20 if a.quick else 200

    sample = stats([engine.run(SAMPLE).elapsed_ms for _ in range(runs)])
    page = pages(500, 1)[0]
    for _ in range(5):
        engine.run(page)
    page500 = stats([engine.run(page).elapsed_ms for _ in range(runs // 4)])

    book = pages(500, 100)
    t = time.perf_counter()
    for p in book:
        engine.run(p)
    one_by_one_ms = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    engine.run_many(book)
    batch_ms = (time.perf_counter() - t) * 1000

    stage = engine.run(page).timings_ms
    result = {
        "version": __version__,
        "machine": {"system": f"{platform.system()} {platform.release()}", "cpu": platform.processor() or platform.machine(),
                    "python": platform.python_version(), "cpus": os.cpu_count()},
        "limit_ms": LIMIT_MS,
        "sample": sample,
        "page_500_words": page500,
        "page_500_words_stages_ms": {k: round(v, 2) for k, v in stage.items()},
        "hundred_pages": {"words": 50_000, "one_by_one_ms": round(one_by_one_ms), "batch_ms": round(batch_ms),
                          "words_per_second": round(50_000 / (batch_ms / 1000)),
                          "pages_per_second": round(100 / (batch_ms / 1000), 1)},
        "startup": {} if a.quick else startup(),
    }
    result["times_faster_than_limit"] = round(LIMIT_MS / page500["median_ms"])

    md = render(result)
    print(md)
    if a.save:
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / "speed.md").write_text(md + "\n", encoding="utf-8", newline="\n")
        (RESULTS / "speed.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"\nSaved to {RESULTS.relative_to(ROOT)}/speed.md and speed.json")
    return 0


def render(r: dict) -> str:
    m, s, p, h, st = r["machine"], r["sample"], r["page_500_words"], r["hundred_pages"], r["startup"]
    lines = [
        f"# Speed (Bastion {r['version']})", "",
        f"Measured by `uv run python scripts/benchmark.py --save` on {m['system']}, {m['cpu']}, "
        f"{m['cpus']} logical CPUs, Python {m['python']}. Times are per text, after start-up.", "",
        "| Test | Median | 95th percentile | Slowest | Brief's limit |",
        "|---|---|---|---|---|",
        f"| Brief's sample (45 words) | {s['median_ms']} ms | {s['p95_ms']} ms | {s['max_ms']} ms | 1,000 ms |",
        f"| One page (500 words) | {p['median_ms']} ms | {p['p95_ms']} ms | {p['max_ms']} ms | 1,000 ms |",
        "",
        f"**A 500-word page is redacted about {r['times_faster_than_limit']}x faster than the brief's 1,000 ms limit.**",
        "",
        "Where the time goes on a 500-word page: "
        + ", ".join(f"{k} {v} ms" for k, v in r["page_500_words_stages_ms"].items()) + ".",
        "",
        "## 100 pages (50,000 words)", "",
        f"- One page at a time: {h['one_by_one_ms']:,} ms",
        f"- As a batch: {h['batch_ms']:,} ms, which is **{h['pages_per_second']} pages per second** "
        f"({h['words_per_second']:,} words per second)",
    ]
    if st:
        lines += ["", "## Start-up (once, when the app opens)", "",
                  f"- Name, place and company lists: {st['lists_text_ms']} ms from the text files, "
                  f"{st['lists_cache_ms']} ms from the binary cache",
                  f"- spaCy language model: {st['model_ms']} ms",
                  f"- Ready for the first redaction: {st['ready_ms']} ms "
                  f"({st['ready_without_cache_ms']} ms without the cache)",
                  "- The app window opens before this finishes: loading runs in the background."]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
