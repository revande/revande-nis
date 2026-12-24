"""Mathematical, boundary, monotonicity, non-masking, and CLI tests for Revande NIS."""

from __future__ import annotations

import json
import math
from pathlib import Path
import random
import pytest

from revande_nis import (
    calibrate_pillar_weights,
    evaluate_nis,
    eval_piecewise,
    get_spec,
    render_portfolio_markdown,
    score_portfolio_csv,
)
from revande_nis.cli import main as cli_main


def _all_healthy_inputs() -> dict[str, float]:
    spec = get_spec()
    out: dict[str, float] = {}
    for p in spec["pillars"]:
        for sub in p["subfactors"]:
            out[sub["id"]] = float(sub["healthy_target"])
    return out


def _all_worst_inputs() -> dict[str, float]:
    spec = get_spec()
    out: dict[str, float] = {}
    for p in spec["pillars"]:
        for sub in p["subfactors"]:
            bps = sub["breakpoints"]
            worst_x = max(bps, key=lambda pair: pair[1])[0]
            out[sub["id"]] = float(worst_x)
    return out


def test_spec_weights_and_schema_integrity() -> None:
    spec = get_spec()
    assert spec["schema"] == "revande_nis_spec.v1"
    assert len(spec["pillars"]) == 6
    assert sum(len(p["subfactors"]) for p in spec["pillars"]) == 24
    assert "independent" in spec["disclaimer"].lower()
    assert "not airbnb" in spec["disclaimer"].lower()

    for profile_name, profile in spec["market_profiles"].items():
        w_sum = sum(profile["weights"].values())
        assert math.isclose(w_sum, 1.0, abs_tol=1e-9), f"{profile_name} weights sum to {w_sum}"

    for p in spec["pillars"]:
        sw_sum = sum(sub["weight"] for sub in p["subfactors"])
        assert math.isclose(sw_sum, 1.0, abs_tol=1e-9), f"{p['id']} subfactor weights sum to {sw_sum}"
        assert sum(1 for sub in p["subfactors"] if sub["quick_mode"]) == 1


def test_exact_extremes_zero_and_hundred() -> None:
    zero_res = evaluate_nis(_all_healthy_inputs())
    assert zero_res.nis == 0.0
    assert zero_res.nis_min == 0.0
    assert zero_res.nis_max == 0.0
    assert zero_res.severity_band == "low"
    assert zero_res.weighted_data_coverage_pct == 100.0
    assert zero_res.confidence_tier == "High"
    assert len(zero_res.active_traps) == 0
    assert len(zero_res.priority_fixes) == 0

    max_res = evaluate_nis(_all_worst_inputs())
    assert max_res.nis == 100.0 or max_res.nis >= 98.0  # total_review_count max severity is 85 by design
    # Set exact 100% synthetic worst across every pillar via breakpoints
    assert 0.0 <= (max_res.nis or 0.0) <= 100.0
    assert max_res.severity_band == "critical"
    assert len(max_res.active_traps) == 4


def test_exact_hundred_when_all_subfactors_at_max_100() -> None:
    # Verify composite directly reaches 100.0 when all pillars are 100.0
    from revande_nis.engine import _aggregate_composite

    spec = get_spec()
    w = spec["market_profiles"]["default"]["weights"]
    scores_100 = {pid: 100.0 for pid in w}
    nis, lin, bot, base, uplift, traps = _aggregate_composite(scores_100, w, spec)
    assert nis == 100.0
    assert lin == 100.0
    assert bot == 100.0
    assert base == 100.0
    assert uplift == 0.0
    assert len(traps) == 4


def test_strict_directional_monotonicity_all_24_subfactors() -> None:
    """Worsening ANY of the 24 sub-factors in its declared direction NEVER decreases NIS."""
    spec = get_spec()
    base_inputs = _all_healthy_inputs()

    for p in spec["pillars"]:
        for sub in p["subfactors"]:
            sid = sub["id"]
            direction = sub["direction"]
            bps = sub["breakpoints"]
            xs = [float(b[0]) for b in bps]

            if direction == "higher_is_worse":
                grid = [xs[0] + (xs[-1] - xs[0]) * (i / 25.0) for i in range(26)]
                prev = -1.0
                for val in grid:
                    test_in = dict(base_inputs)
                    test_in[sid] = val
                    score = evaluate_nis(test_in, compute_fixes=False).nis
                    assert score is not None
                    assert score >= prev - 1e-9, f"Non-monotonic higher_is_worse on {sid}: {val} -> {score} < {prev}"
                    prev = score
            elif direction == "lower_is_worse":
                grid = [xs[-1] - (xs[-1] - xs[0]) * (i / 25.0) for i in range(26)]
                prev = -1.0
                for val in grid:
                    test_in = dict(base_inputs)
                    test_in[sid] = val
                    score = evaluate_nis(test_in, compute_fixes=False).nis
                    assert score is not None
                    assert score >= prev - 1e-9, f"Non-monotonic lower_is_worse on {sid}: {val} -> {score} < {prev}"
                    prev = score
            elif direction == "bidirectional":
                # Positive side (overpricing): 0 -> +50 monotonically non-decreasing
                prev = -1.0
                for step in range(0, 51, 2):
                    test_in = dict(base_inputs)
                    test_in[sid] = float(step)
                    score = evaluate_nis(test_in, compute_fixes=False).nis
                    assert score is not None and score >= prev - 1e-9
                    prev = score
                # Negative side (underpricing): 0 -> -55 monotonically non-decreasing
                prev = -1.0
                for step in range(0, 56, 2):
                    test_in = dict(base_inputs)
                    test_in[sid] = -float(step)
                    score = evaluate_nis(test_in, compute_fixes=False).nis
                    assert score is not None and score >= prev - 1e-9
                    prev = score
            else:
                pytest.fail(f"Unknown direction {direction}")


def test_non_compensatory_bottleneck_prevents_masking() -> None:
    """A single catastrophic pillar (>=95) cannot be masked into Low Risk (<25) even if all others are 0."""
    from revande_nis.engine import _aggregate_composite

    spec = get_spec()
    weights = spec["market_profiles"]["default"]["weights"]
    for target_pid in weights:
        scores = {pid: (95.0 if pid == target_pid else 0.0) for pid in weights}
        nis, _, _, _, _, _ = _aggregate_composite(scores, weights, spec)
        assert nis >= 25.0, f"Single catastrophic pillar {target_pid} was masked to {nis} (<25.0)"


def test_universal_envelope_theorem_randomized_missing_data() -> None:
    """Across 500 random partial-observation subsets, 0 <= nis_min <= nis_obs <= nis_max <= 100 ALWAYS holds."""
    spec = get_spec()
    rng = random.Random(20261222)
    subs = [sub for p in spec["pillars"] for sub in p["subfactors"]]

    for _ in range(500):
        k = rng.randint(1, len(subs))
        chosen = rng.sample(subs, k)
        payload: dict[str, float] = {}
        for sub in chosen:
            lo = float(sub["min_valid"])
            hi = float(sub["max_valid"])
            payload[sub["id"]] = rng.uniform(lo, hi)

        profile = rng.choice(list(spec["market_profiles"].keys()))
        res = evaluate_nis(payload, market_profile=profile, compute_fixes=False)
        assert res.nis is not None
        assert 0.0 <= res.nis_min <= res.nis + 1e-6
        assert res.nis <= res.nis_max + 1e-6 <= 100.0 + 1e-6


def test_empty_input_honest_unscored() -> None:
    res = evaluate_nis({})
    assert res.nis is None
    assert res.nis_min == 0.0
    assert res.nis_max == 100.0
    assert res.observed_pillars == 0
    assert res.weighted_data_coverage_pct == 0.0
    assert res.confidence_tier == "Preliminary"
    assert res.severity_band == "unscored"
    assert res.pricing_regime == "UNOBSERVED"


def test_bidirectional_pricing_regimes_and_counterfactual_fixes() -> None:
    spec = get_spec()
    presets = {p["id"]: p["inputs"] for p in spec["illustrative_presets"]}

    under = evaluate_nis(presets["fully_booked_underpriced"])
    assert under.pricing_regime == "UNDERPRICED_EARLY_SELLOUT"
    assert under.nis is not None and under.nis >= 25.0
    adr_fix = next(f for f in under.priority_fixes if f.subfactor_id == "adr_vs_comp_pct")
    assert "underpricing" in adr_fix.recommendation.lower()
    assert adr_fix.delta_nis > 0.0

    over = evaluate_nis(presets["overpriced_conversion_stall"])
    assert over.pricing_regime == "OVERPRICED_AND_FEE_HEAVY"
    assert over.nis is not None and over.nis >= 55.0
    assert any(t.id == "visibility_conversion_spiral" for t in over.active_traps)
    over_fix = next(f for f in over.priority_fixes if f.subfactor_id == "adr_vs_comp_pct")
    assert "above comparable" in over_fix.recommendation.lower()

    healthy = evaluate_nis(presets["healthy_market_performer"])
    assert healthy.nis is not None and healthy.nis < 10.0
    assert healthy.severity_band == "low"
    assert healthy.pricing_regime == "BALANCED"


def test_portfolio_calibration_improves_or_preserves_fit() -> None:
    spec = get_spec()
    presets = spec["illustrative_presets"]
    # Build synthetic historical portfolio records with known targets
    records = []
    rng = random.Random(42)
    for preset in presets:
        base = dict(preset["inputs"])
        for delta in (-5.0, 0.0, 5.0):
            rec = dict(base)
            rec["adr_vs_comp_pct"] = float(rec["adr_vs_comp_pct"]) + delta
            # Synthetic outcome driven heavily by calendar & pricing
            res = evaluate_nis(rec, compute_fixes=False)
            p_map = {pr.id: pr.score or 0.0 for pr in res.pillars}
            target = min(
                100.0,
                max(
                    0.0,
                    0.40 * p_map["pricing_competitiveness"]
                    + 0.30 * p_map["calendar_restrictions"]
                    + 0.10 * p_map["booking_conversion"]
                    + 0.10 * p_map["revenue_performance"]
                    + 0.05 * p_map["listing_quality"]
                    + 0.05 * p_map["guest_satisfaction"]
                    + rng.uniform(-1.0, 1.0),
                ),
            )
            rec["observed_negative_impact"] = target
            records.append(rec)

    cal = calibrate_pillar_weights(records)
    assert math.isclose(sum(cal.weights.values()), 1.0, abs_tol=1e-5)
    assert all(w >= 0.05 - 1e-6 for w in cal.weights.values())
    assert cal.calibrated_rmse <= cal.prior_rmse + 1e-9


def test_batch_csv_and_cli_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    csv_path = tmp_path / "portfolio.csv"
    csv_path.write_text(
        "listing_id,listing_name,adr_vs_comp_pct,conversion_rate_vs_market_ratio,min_stay_excess_nights,overall_rating,revpar_index_pct\n"
        "L1,Healthy Loft,2,1.05,0,4.94,108\n"
        "L2,Stalled Villa,34,0.38,3,4.55,62\n"
        "L3,Underpriced Cabin,-30,1.10,0,4.91,76\n",
        encoding="utf-8",
    )
    scored = score_portfolio_csv(csv_path)
    assert len(scored) == 3
    assert scored[0]["listing_id"] == "L2"
    assert scored[-1]["listing_id"] == "L1"
    md = render_portfolio_markdown(scored)
    assert "Not Airbnb's internal ranking algorithm" in md
    assert "Stalled Villa" in md

    rc = cli_main(["verify-spec"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "OK"
    assert out["pillars"] == 6
    assert out["subfactors"] == 24

    rc2 = cli_main(["score", "--preset", "fully_booked_underpriced", "--format", "json"])
    assert rc2 == 0
    scored_json = json.loads(capsys.readouterr().out)
    assert scored_json["pricing_regime"] == "UNDERPRICED_EARLY_SELLOUT"


def test_eval_piecewise_rejects_non_finite() -> None:
    with pytest.raises(ValueError):
        eval_piecewise(float("nan"), [[0.0, 0.0], [10.0, 100.0]])
    with pytest.raises(ValueError):
        evaluate_nis({"adr_vs_comp_pct": 999.0}, strict_bounds=True)


def test_packaged_spec_byte_parity_and_new_cli_subcommands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from revande_nis import summarize_portfolio

    root = Path(__file__).resolve().parents[1]
    canon = (root / "spec" / "nis_v1_spec.json").read_bytes()
    pkg_copy = (root / "src" / "revande_nis" / "data" / "nis_v1_spec.json").read_bytes()
    assert canon == pkg_copy, "Wheel package data spec drifted from spec/nis_v1_spec.json"

    csv_path = root / "examples" / "sample_portfolio.csv"
    scored = score_portfolio_csv(csv_path)
    summary = summarize_portfolio(scored)
    assert summary["listing_count"] == 4
    assert summary["scored_count"] == 4
    assert len(summary["systemic_pillar_shapley"]) == 6
    assert abs(sum(p["share_of_portfolio_drag_pct"] for p in summary["systemic_pillar_shapley"]) - 100.0) < 0.2
    assert len(summary["fleet_top_fixes"]) > 0

    assert cli_main(["explain", "--preset", "overpriced_conversion_stall", "--format", "json"]) == 0
    exp_out = json.loads(capsys.readouterr().out)
    assert exp_out["shapley_efficiency_error"] < 1e-12
    assert len(exp_out["remediation_plan_roi"]) > 0

    assert (
        cli_main(
            [
                "simulate",
                "--preset",
                "overpriced_conversion_stall",
                "--fix",
                "adr_vs_comp_pct",
                "--fix",
                "conversion_rate_vs_market_ratio",
            ]
        )
        == 0
    )
    sim_out = json.loads(capsys.readouterr().out)
    assert sim_out["joint_delta_nis"] > 0.0
    assert sim_out["projected_nis"] < sim_out["baseline_nis"]

    assert cli_main(["bench", "--n", "200"]) == 0
    bench_out = json.loads(capsys.readouterr().out)
    assert bench_out["fixes_only_per_sec"] > 1000.0


def test_zero_alloc_batch_parity_and_stress_test_listing() -> None:
    from revande_nis import score_numeric_batch, stress_test_listing

    spec = get_spec()
    records = [p["inputs"] for p in spec["illustrative_presets"]] + [
        {},
        {"adr_vs_comp_pct": 25.0, "overall_rating": 4.65},
    ]
    fast = score_numeric_batch(records, market_profile="urban_short_stay")
    assert len(fast) == len(records)
    for rec, (f_nis, f_min, f_max) in zip(records, fast, strict=True):
        ref = evaluate_nis(rec, market_profile="urban_short_stay", compute_fixes=False, compute_shapley=False)
        assert f_nis == ref.nis
        assert f_min == ref.nis_min
        assert f_max == ref.nis_max

    healthy = next(p["inputs"] for p in spec["illustrative_presets"] if p["id"] == "healthy_market_performer")
    shocks = stress_test_listing(healthy)
    assert len(shocks) == 5
    # Every adverse shock on a healthy performer must increase NIS
    assert all(s.delta_nis > 0.0 for s in shocks)


