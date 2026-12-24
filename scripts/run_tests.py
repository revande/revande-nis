"""Test runner for Revande NIS."""

from __future__ import annotations

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = str(ROOT / "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import pytest

if __name__ == "__main__":
    os.chdir(ROOT)
    args = sys.argv[1:] or ["-v", str(ROOT / "tests")]
    raise SystemExit(pytest.main(args))
