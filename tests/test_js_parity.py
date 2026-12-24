"""Cross-runtime Python <-> JavaScript exact parity test suite across 100 golden vectors."""

from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def test_python_javascript_exact_parity_all_100_golden_vectors() -> None:
    node = shutil.which("node")
    assert node is not None, "node binary is required for cross-runtime JS parity verification"

    script = r"""
const fs = require('fs');
const path = require('path');
const root = process.argv[1];
const spec = JSON.parse(fs.readFileSync(path.join(root, 'spec', 'nis_v1_spec.json'), 'utf8'));
const golden = JSON.parse(fs.readFileSync(path.join(root, 'spec', 'golden_vectors.json'), 'utf8'));
const engine = require(path.join(root, 'web', 'nis-engine.js'));

const results = golden.vectors.map((v) => {
  const res = engine.evaluateNIS(v.inputs, { spec, marketProfile: v.market_profile });
  const pScores = {};
  for (const p of res.pillars) pScores[p.id] = p.score;
  return {
    id: v.id,
    nis: res.nis,
    nis_min: res.nis_min,
    nis_max: res.nis_max,
    severity_band: res.severity_band,
    pricing_regime: res.pricing_regime,
    confidence_tier: res.confidence_tier,
    weighted_data_coverage_pct: res.weighted_data_coverage_pct,
    pillar_scores: pScores,
    active_trap_ids: res.active_traps.map((t) => t.id),
    top_fix_id: res.priority_fixes.length ? res.priority_fixes[0].subfactor_id : null,
    top_fix_delta: res.priority_fixes.length ? res.priority_fixes[0].delta_nis : 0.0,
    top_fix_roi: res.priority_fixes.length ? res.priority_fixes[0].roi_points_per_effort : 0.0,
    ignored_unknown_keys: res.ignored_unknown_keys,
    pillar_shapley: res.pillar_shapley.map((s) => ({
      pillar_id: s.pillar_id,
      shapley_points: s.shapley_points,
      linear_share: s.linear_share,
      bottleneck_share: s.bottleneck_share,
      trap_share: s.trap_share,
    })),
  };
});
process.stdout.write(JSON.stringify(results));
"""
    proc = subprocess.run(
        [node, "-e", script, str(ROOT)],
        capture_output=True,
        text=True,
        check=True,
    )
    js_results = {row["id"]: row for row in json.loads(proc.stdout)}
    golden = json.loads((ROOT / "spec" / "golden_vectors.json").read_text(encoding="utf-8"))

    assert len(js_results) == len(golden["vectors"]) == 100
    max_nis_diff = 0.0
    max_shap_diff = 0.0

    for vec in golden["vectors"]:
        vid = vec["id"]
        exp = vec["expected"]
        got = js_results[vid]

        if exp["nis"] is None:
            assert got["nis"] is None, f"{vid}: expected None"
        else:
            diff = abs(float(exp["nis"]) - float(got["nis"]))
            max_nis_diff = max(max_nis_diff, diff)
            assert diff < 1e-6, f"{vid}: NIS mismatch py={exp['nis']} js={got['nis']}"

        assert abs(float(exp["nis_min"]) - float(got["nis_min"])) < 1e-6, f"{vid}: nis_min mismatch"
        assert abs(float(exp["nis_max"]) - float(got["nis_max"])) < 1e-6, f"{vid}: nis_max mismatch"
        assert exp["severity_band"] == got["severity_band"], f"{vid}: band mismatch"
        assert exp["pricing_regime"] == got["pricing_regime"], f"{vid}: pricing_regime mismatch"
        assert exp["confidence_tier"] == got["confidence_tier"], f"{vid}: confidence_tier mismatch"
        assert abs(float(exp["weighted_data_coverage_pct"]) - float(got["weighted_data_coverage_pct"])) < 1e-6
        assert exp["active_trap_ids"] == got["active_trap_ids"], f"{vid}: traps mismatch"
        assert exp["top_fix_id"] == got["top_fix_id"], f"{vid}: top_fix_id mismatch"
        assert abs(float(exp["top_fix_delta"]) - float(got["top_fix_delta"])) < 1e-4
        assert abs(float(exp["top_fix_roi"]) - float(got["top_fix_roi"])) < 1e-4
        assert exp["ignored_unknown_keys"] == got["ignored_unknown_keys"], f"{vid}: ignored keys mismatch"

        assert len(exp["pillar_shapley"]) == len(got["pillar_shapley"]), f"{vid}: shapley length mismatch"
        for ps, gs in zip(exp["pillar_shapley"], got["pillar_shapley"], strict=True):
            assert ps["pillar_id"] == gs["pillar_id"], f"{vid}: shapley order mismatch"
            for field in ("shapley_points", "linear_share", "bottleneck_share", "trap_share"):
                sd = abs(float(ps[field]) - float(gs[field]))
                max_shap_diff = max(max_shap_diff, sd)
                assert sd < 1e-6, f"{vid}: shapley {field} mismatch py={ps[field]} js={gs[field]}"

        for pid, pval in exp["pillar_scores"].items():
            gval = got["pillar_scores"][pid]
            if pval is None:
                assert gval is None
            else:
                assert math.isclose(float(pval), float(gval), abs_tol=1e-9)

    assert max_nis_diff < 1e-6
    assert max_shap_diff < 1e-6
