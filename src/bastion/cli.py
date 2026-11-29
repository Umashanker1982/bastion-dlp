"""Minimal command line. A full CLI (Typer + Rich) comes in phase 9."""
from __future__ import annotations

import sys

from bastion import __version__
from bastion.redact import redact_detailed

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
    text = " ".join(args) if args and args[0] != "--demo" else SAMPLE
    result = redact_detailed(text)
    print(f"Bastion {__version__}")
    print("Input : " + text)
    print("Output: " + result.text)
    print()
    print(f"Found {len(result.spans)}:")
    for s in result.spans:
        print(f"  {s.label.tag:<16} {text[s.start:s.end]!r:<32} {s.source} ({s.confidence:.2f})")
    stages = " · ".join(f"{k} {v:.3f}" for k, v in result.timings_ms.items())
    print(f"\nTime  : {result.elapsed_ms:.3f} ms  ({stages})")
    return 0
