#!/usr/bin/env python3
"""Standalone launcher for the branded Revande NIS Firecrawl Activation Wizard.

Run directly without pip-installing first:
    python3 scripts/revande_activate.py          # Branded Revande Logo Web Portal (or ANSI TUI on SSH)
    python3 scripts/revande_activate.py --cli    # Gold ANSI Terminal Activator
    python3 scripts/revande_activate.py --status # Check activation status (never prints secrets)
"""

from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(REPO_ROOT / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from revande_nis.activator import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
