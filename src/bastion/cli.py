"""Minimal command line for phase 1. A full CLI (Typer + Rich) comes in phase 9."""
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
    print(f"Bastion {__version__}  (phase 1: detection not built yet)")
    print("Input : " + text)
    print("Output: " + result.text)
    print(f"Time  : {result.elapsed_ms:.2f} ms")
    return 0
