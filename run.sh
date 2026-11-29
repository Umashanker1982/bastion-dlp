#!/usr/bin/env bash
# Bastion: set up (first time) and run the demo. macOS / Linux.
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v uv >/dev/null 2>&1; then
  echo "uv is not installed. Install it from https://docs.astral.sh/uv/ and run this again."
  exit 1
fi
uv sync
uv run bastion "${@:---demo}"
