"""Minimal command line. A full CLI (Typer + Rich) comes in phase 9.

    bastion "text to redact"     redact a text
    bastion --demo               the brief's sample, with timings and reasons
    bastion --guard-test         prove the Offline Guard blocks the network
    bastion --app                open the desktop app (same as bastion-app)
"""
from __future__ import annotations

import sys
import time

from bastion import __version__
from bastion import gazetteer, guard
from bastion.engine import default_engine

SAMPLE = (
    "During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter "
    "confirmed that Acme Global Corp signed the contract for Project Chronos. The engineering "
    "team in Hyderabad will migrate the Titan v2 database before handing over access to Priyadarshini."
)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("-V", "--version"):
        print(f"Bastion {__version__}")
        return 0
    if args and args[0] == "--app":
        from bastion.app.main import main as app_main

        return app_main(args[1:])
    guard.arm(guard.default_log_path())  # before anything else is loaded
    if args and args[0] == "--guard-test":
        return guard_test()
    text = " ".join(args) if args and args[0] != "--demo" else SAMPLE

    t = time.perf_counter()
    engine = default_engine()
    engine.run("warm up")
    startup_ms = (time.perf_counter() - t) * 1000
    sizes = gazetteer.default().sizes

    result = engine.run(text)
    print(f"Bastion {__version__}")
    print(f"Detectors: {', '.join(engine.detector_names)}  ·  start-up {startup_ms:.0f} ms "
          f"(lists from {gazetteer.load_source})")
    print(f"Offline  : guard armed, {len(guard.blocked_attempts())} network attempts blocked so far")
    print("Lists    : " + ", ".join(f"{k.replace('_', ' ')} {v:,}" for k, v in sizes.items()))
    print()
    print("Input : " + text)
    print("Output: " + result.text)
    print()
    print(f"Found {len(result.spans)}:")
    for s in result.spans:
        print(f"  {s.label.tag:<16} {text[s.start:s.end]!r:<32} {s.source:<26} {s.confidence:.2f}")
        print(f"  {'':<16} why: {s.reason}")
    stages = " · ".join(f"{k} {v:.2f}" for k, v in result.timings_ms.items())
    print(f"\nTime  : {result.elapsed_ms:.2f} ms  ({stages})")
    return 0


def guard_test() -> int:
    print(f"Bastion {__version__}: Offline Guard self-test")
    print("Trying three reserved test addresses (none can reach a real service):\n")
    results = guard.self_test()
    for r in results:
        mark = "BLOCKED" if r.blocked else "NOT BLOCKED"
        print(f"  {mark:<12} {r.name:<36} {r.target:<32} {r.ms:>6.2f} ms")
        print(f"  {'':<12} {r.detail}")
    ok = all(r.blocked for r in results)
    print("\n" + ("PASS: Bastion cannot reach the network. Other programs on this computer are not affected."
                  if ok else "FAIL: at least one attempt was not blocked by the guard."))
    print(f"Log: {guard.default_log_path()}")
    return 0 if ok else 1
