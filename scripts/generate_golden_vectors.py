"""Generate 100 canonical golden test vectors for Python <-> JavaScript exact parity testing."""

from __future__ import annotations

import json
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from revande_nis import evaluate_nis, get_spec, get_spec_sha256


def _pack_expected(res) -> dict:
    return {
        "nis": res.nis,
        "nis_min": res.nis_min,
        "nis_max": res.nis_max,
        "severity_band": res.severity_band,
        "pricing_regime": res.pricing_regime,
        "confidence_tier": res.confidence_tier,
        "weighted_data_coverage_pct": res.weighted_data_coverage_pct,
        "pillar_scores": {p.id: p.score for p in res.pillars},
        "active_trap_ids": [t.id for t in res.active_traps],
        "top_fix_id": res.priority_fixes[0].subfactor_id if res.priority_fixes else None,
        "top_fix_delta": res.priority_fixes[0].delta_nis if res.priority_fixes else 0.0,
        "top_fix_roi": res.priority_fixes[0].roi_points_per_effort if res.priority_fixes else 0.0,
        "ignored_unknown_keys": list(res.ignored_unknown_keys),
        "pillar_shapley": [
            {
                "pillar_id": s.pillar_id,
                "shapley_points": s.shapley_points,
                "linear_share": s.linear_share,
                "bottleneck_share": s.bottleneck_share,
                "trap_share": s.trap_share,
            }
            for s in res.pillar_shapley
        ],
    }


def main() -> int:
    spec = get_spec()
    vectors = []

    # 1. All 4 illustrative presets across all 4 market profiles (16 vectors)
    for preset in spec["illustrative_presets"]:
        for profile in spec["market_profiles"]:
            res = evaluate_nis(preset["inputs"], market_profile=profile)
            vectors.append(
                {
                    "id": f"preset_{preset['id']}_{profile}",
                    "market_profile": profile,
                    "inputs": preset["inputs"],
                    "expected": _pack_expected(res),
                }
            )

    # 2. 14 hand-crafted adversarial & boundary corner cases
    all_healthy = {
        sub["id"]: float(sub["healthy_target"])
        for p in spec["pillars"]
        for sub in p["subfactors"]
    }
    all_worst = {
        sub["id"]: float(max(sub["breakpoints"], key=lambda pair: pair[1])[0])
        for p in spec["pillars"]
        for sub in p["subfactors"]
    }
    quick_sample = {
        "adr_vs_comp_pct": 19.0,
        "conversion_rate_vs_market_ratio": 0.62,
        "min_stay_excess_nights": 2.0,
        "photo_quality_gap_score": 40.0,
        "overall_rating": 4.71,
        "revpar_index_pct": 79.0,
    }
    double_bottleneck = dict(all_healthy)
    double_bottleneck["adr_vs_comp_pct"] = 42.0
    double_bottleneck["conversion_rate_vs_market_ratio"] = 0.25

    threshold_edge = dict(all_healthy)
    threshold_edge["adr_vs_comp_pct"] = 15.667
    threshold_edge["conversion_rate_vs_market_ratio"] = 0.75

    special_cases = [
        ("empty_all_unknown", "default", {}),
        ("all_healthy_zero", "default", all_healthy),
        ("all_worst_extreme", "default", all_worst),
        ("quick_mode_all_6_pillars", "default", quick_sample),
        ("single_pillar_pricing_only", "default", {"adr_vs_comp_pct": 38.0}),
        ("single_pillar_rating_cliff", "luxury_villa", {"overall_rating": 4.35, "recent_low_review_count_90d": 2.0}),
        ("single_pillar_underpriced", "resort_seasonal", {"adr_vs_comp_pct": -40.0, "early_sellout_underpricing_gap_days": 55.0}),
        ("fee_heavy_only_regime", "urban_short_stay", {"adr_vs_comp_pct": 2.0, "cleaning_fee_share_pct": 31.0}),
        ("stale_rates_only_regime", "default", {"adr_vs_comp_pct": 0.0, "dynamic_pricing_freshness_days": 120.0}),
        ("double_bottleneck_synergy", "default", double_bottleneck),
        ("threshold_35_boundary", "default", threshold_edge),
        ("out_of_range_clamped_extremes", "default", {"adr_vs_comp_pct": 200.0, "overall_rating": 2.0, "revpar_index_pct": 10.0}),
        ("negative_pace_ahead_of_market", "resort_seasonal", {"forward_30d_pace_gap_pct": -25.0, "forward_60d_pace_gap_pct": -18.0, "revpar_index_pct": 125.0}),
        ("with_ignored_unknown_keys", "default", {"adr_vs_comp_pct": 14.0, "misspelled_metric": 99.0, "extra_field": "abc"}),
    ]
    for vid, profile, payload in special_cases:
        res = evaluate_nis(payload, market_profile=profile)
        vectors.append(
            {
                "id": vid,
                "market_profile": profile,
                "inputs": payload,
                "expected": _pack_expected(res),
            }
        )

    # 3. 70 seeded random partial/full adversarial fuzz vectors (total = 16 + 14 + 70 = 100)
    rng = random.Random(20261222)
    subs = [sub for p in spec["pillars"] for sub in p["subfactors"]]
    profiles = list(spec["market_profiles"].keys())
    for i in range(70):
        k = rng.randint(1, len(subs))
        chosen = rng.sample(subs, k)
        payload = {s["id"]: round(rng.uniform(float(s["min_valid"]), float(s["max_valid"])), 3) for s in chosen}
        profile = rng.choice(profiles)
        res = evaluate_nis(payload, market_profile=profile)
        vectors.append(
            {
                "id": f"fuzz_{i:02d}",
                "market_profile": profile,
                "inputs": payload,
                "expected": _pack_expected(res),
            }
        )

    out_path = ROOT / "spec" / "golden_vectors.json"
    out_path.write_text(
        json.dumps(
            {
                "schema": "revande_nis_golden_vectors.v1",
                "spec_version": spec["version"],
                "spec_sha256": get_spec_sha256(),
                "vector_count": len(vectors),
                "vectors": vectors,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(vectors)} golden vectors to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
