"""Shared test setup: make scripts/benchmark.py importable as `scripts_benchmark`."""
import importlib.util
import sys
from pathlib import Path

_path = Path(__file__).resolve().parents[1] / "scripts" / "benchmark.py"
_spec = importlib.util.spec_from_file_location("scripts_benchmark", _path)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["scripts_benchmark"] = _mod
_spec.loader.exec_module(_mod)
