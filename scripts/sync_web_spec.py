"""Sync canonical spec/nis_v1_spec.json into package data and browser-ready web/nis-spec.js."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "spec" / "nis_v1_spec.json"
PKG_DATA_PATH = ROOT / "src" / "revande_nis" / "data" / "nis_v1_spec.json"
OUT_PATH = ROOT / "web" / "nis-spec.js"


def main() -> int:
    raw = SPEC_PATH.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    spec = json.loads(raw.decode("utf-8"))

    # 1. Mirror exact byte-identical spec into wheel package data
    PKG_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    PKG_DATA_PATH.write_bytes(raw)

    # 2. Compile browser-ready JS spec bundle
    js = (
        "/* Auto-generated from spec/nis_v1_spec.json — DO NOT EDIT BY HAND. */\n"
        f"/* spec_sha256: {sha} */\n"
        "window.REVANDE_NIS_SPEC_SHA256 = " + json.dumps(sha) + ";\n"
        "window.REVANDE_NIS_SPEC = " + json.dumps(spec, indent=2) + ";\n"
    )
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(js, encoding="utf-8")
    print(f"Synced {SPEC_PATH.name} -> {PKG_DATA_PATH} & {OUT_PATH} (sha256={sha[:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
