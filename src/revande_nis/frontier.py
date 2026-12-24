"""Frontier Decision-Intelligence Functions for Revande NIS MCP & Python SDK.

Pure Python stdlib (zero external dependencies, <=25 MiB cold RSS):
1. `optimize_fix_plan`: Exact combinatorial effort-budgeted subset optimizer &
   non-dominated Pareto frontier over degraded subfactors, capturing super-additive
   Noisy-OR compound-trap deactivations that greedy 1-by-1 rankings miss.
2. `compare_listings`: Exact head-to-head Shapley attribution diff between two
   listings (Listing vs Comp, or Before vs After remediation) with machine-exact
   efficiency (`sum(delta_shapley) == delta_nis`).
3. `estimate_revenue_at_risk`: Transparent, parameterized operator scenario model
   translating NIS and fix bundles into monthly/annual revenue exposure and payback
   envelopes without fabricating Airbnb conversion curves.
4. `diagnose_listing_playbook`: One-shot frontier super-tool fusing scoring,
   Shapley attribution, optimal fix optimization, EVOI missing measurements,
   downside shock stress testing, optional revenue-at-risk, and executive Markdown.

Independent Model Notice: Revande NIS is Revande's independent open-source
diagnostic model, not Airbnb's internal ranking algorithm.
"""

from __future__ import annotations

from collections import OrderedDict
import json
from typing import Any, Mapping, Sequence

_OPT_CACHE: "OrderedDict[tuple[Any, ...], str]" = OrderedDict()
_OPT_CACHE_MAX = 128

from .analytics import EFFORT_COST, explain_nis, stress_test_listing
from .engine import (
    _aggregate_composite_fast,
    _band_for_score_fast,
    _pillar_from_accum,
    _resolve_weights_tuple,
    canonical_round,
    eval_piecewise,
    evaluate_nis,
)
from .spec_loader import get_compiled_spec, get_spec

# Helpful agent alias hints when callers pass common shorthand instead of canonical IDs
SUBFACTOR_ALIASES: dict[str, str] = {
    "min_stay_nights": "min_stay_excess_nights",
    "minimum_stay": "min_stay_excess_nights",
    "minimum_stay_nights": "min_stay_excess_nights",
    "response_time_minutes": "response_time_hours",
    "response_time": "response_time_hours",
    "instant_book": "instant_book_friction",
    "instant_book_enabled": "instant_book_friction",
    "cancellation_rate": "host_cancellation_rate_pct",
    "cleaning_fee_pct": "cleaning_fee_share_pct",
    "rating": "overall_rating",
    "reviews": "total_review_count",
    "photos": "photo_count",
    "adr_gap": "adr_vs_comp_pct",
    "revpar_index": "revpar_index_pct",
    "pace_30d": "forward_30d_pace_gap_pct",
    "pace_60d": "forward_60d_pace_gap_pct",
}


def suggest_subfactor_corrections(unknown_keys: Sequence[str]) -> dict[str, str]:
    """Return canonical subfactor suggestions for common shorthand/legacy keys."""
    out: dict[str, str] = {}
    for k in unknown_keys:
        if k in SUBFACTOR_ALIASES:
            out[k] = SUBFACTOR_ALIASES[k]
    return out


def optimize_fix_plan(
    inputs: Mapping[str, Any],
    *,
    market_profile: str = "default",
    max_effort_points: float = 4.0,
    max_fixes: int = 4,
    allowed_effort_tiers: Sequence[str] | None = None,
    locked_subfactors: Sequence[str] = (),
    max_candidates: int = 12,
) -> dict[str, Any]:
    """Find the globally optimal effort-budgeted fix bundle and exact Pareto frontier.

    Unlike greedy 1-at-a-time ranking, exact combinatorial search over degraded
    editable subfactors detects super-additive Noisy-OR compound-trap deactivations
    where fixing 2+ pillars simultaneously unlocks a much larger NIS drop than
    the sum of individual single-factor fixes.
    """
    spec = get_spec()
    sub_meta = {
        sub["id"]: sub
        for p in spec["pillars"]
        for sub in p["subfactors"]
    }
    allowed_tiers = set(allowed_effort_tiers) if allowed_effort_tiers else {"quick_win", "operational", "structural"}
    locked = set(locked_subfactors or ())
    opt_key = (
        market_profile,
        float(max_effort_points),
        int(max_fixes),
        tuple(sorted(allowed_tiers)),
        tuple(sorted(locked)),
        int(max_candidates),
        tuple(sorted((str(k), v) for k, v in inputs.items() if v is not None)),
    )
    cached_opt = _OPT_CACHE.get(opt_key)
    if cached_opt is not None:
        _OPT_CACHE.move_to_end(opt_key)
        return json.loads(cached_opt)

    base_res = evaluate_nis(inputs, market_profile=market_profile, compute_fixes=True, compute_shapley=False)
    if base_res.nis is None:
        return {
            "ok": True,
            "market_profile": market_profile,
            "baseline_nis": None,
            "optimal_bundle": None,
            "pareto_frontier": [],
            "greedy_baseline": None,
            "superadditive_advantage_over_greedy": 0.0,
            "note": "No observed metrics supplied; cannot optimize fixes without at least one observed metric.",
            "disclaimer": spec["disclaimer"],
        }

    base_nis = float(base_res.nis)
    base_trap_ids = {t.id for t in base_res.active_traps}
    cspec = get_compiled_spec()
    _, weights = _resolve_weights_tuple(cspec, market_profile, None)
    sub_p, sub_lam = cspec.sub_p, cspec.sub_lam
    indiv_by_id = {fx.subfactor_id: max(0.0, float(fx.delta_nis)) for fx in base_res.priority_fixes}
    pidx_map = {cp.id: i for i, cp in enumerate(cspec.pillars)}
    sub_c = {cs.id: cs for cp in cspec.pillars for cs in cp.subfactors}

    kp = len(cspec.pillars)
    p_sum, p_pow, p_w, p_base = [0.0] * kp, [0.0] * kp, [0.0] * kp, [0.0] * kp
    p_mask = [False] * kp

    candidates: list[dict[str, Any]] = []
    for pillar in base_res.pillars:
        pi = pidx_map[pillar.id]
        p_mask[pi] = bool(pillar.observed)
        if pillar.observed and pillar.score is not None:
            p_base[pi] = float(pillar.score)
        for sf in pillar.subfactors:
            if not sf.observed or sf.severity is None:
                continue
            cs, sev = sub_c[sf.id], float(sf.severity)
            sw = cs.weight
            sev4 = (sev * sev) * (sev * sev) if sub_p == 4.0 else (sev ** sub_p)
            p_sum[pi] += sw * sev
            p_pow[pi] += sw * sev4
            p_w[pi] += sw
            if sev <= 1.0 or sf.id in locked:
                continue
            meta = sub_meta[sf.id]
            tier = str(meta.get("effort_tier", "operational"))
            if tier not in allowed_tiers:
                continue
            cost = float(EFFORT_COST.get(tier, 2.5))
            if cost > float(max_effort_points) + 1e-9:
                continue
            t_val = float(meta["healthy_target"])
            t_sev = eval_piecewise(t_val, cs.breakpoints)
            t_sev4 = (t_sev * t_sev) * (t_sev * t_sev) if sub_p == 4.0 else (t_sev ** sub_p)
            candidates.append(
                {
                    "subfactor_id": sf.id,
                    "subfactor_name": meta["name"],
                    "pillar_id": pillar.id,
                    "pillar_idx": pi,
                    "delta_sum": sw * (t_sev - sev),
                    "delta_pow": sw * (t_sev4 - sev4),
                    "effort_tier": tier,
                    "effort_cost": cost,
                    "current_severity": round(sev, 2),
                    "target_value": t_val,
                    "individual_delta_nis": round(indiv_by_id.get(sf.id, 0.0), 4),
                }
            )

    candidates.sort(key=lambda c: (-c["individual_delta_nis"], -c["current_severity"], c["effort_cost"], c["subfactor_id"]))
    pool = candidates[: max(1, min(int(max_candidates), 14))]
    max_k = max(1, min(int(max_fixes), len(pool), 6))
    max_eff = float(max_effort_points) + 1e-9

    best_raw: dict[float, tuple[float, int, tuple[int, ...], float]] = {}
    evaluated_bundles = 0
    n_pool = len(pool)
    p_cost = [c["effort_cost"] for c in pool]
    p_pi = [c["pillar_idx"] for c in pool]
    p_ds = [c["delta_sum"] for c in pool]
    p_dp = [c["delta_pow"] for c in pool]
    dsum, dpow, t_scores = [0.0] * kp, [0.0] * kp, list(p_base)
    chosen: list[int] = []

    def _dfs(start: int, rem: float, depth: int, used: float) -> None:
        nonlocal evaluated_bundles
        if depth > 0:
            evaluated_bundles += 1
            proj_raw, _, _, _, _, _ = _aggregate_composite_fast(t_scores, weights, cspec, p_mask, collect_traps=False)
            proj_nis = canonical_round(proj_raw, 6)
            jdelta = round(max(0.0, base_nis - proj_nis), 4)
            ek = round(used, 2)
            prev = best_raw.get(ek)
            if prev is None or (jdelta, -depth) > (prev[0], -prev[1]):
                best_raw[ek] = (jdelta, depth, tuple(chosen), proj_nis)
        if depth >= max_k:
            return
        for idx in range(start, n_pool):
            cc = p_cost[idx]
            if cc <= rem:
                pi = p_pi[idx]
                old_score = t_scores[pi]
                dsum[pi] += p_ds[idx]
                dpow[pi] += p_dp[idx]
                t_scores[pi] = _pillar_from_accum(max(0.0, p_sum[pi] + dsum[pi]), max(0.0, p_pow[pi] + dpow[pi]), p_w[pi], sub_p, sub_lam)
                chosen.append(idx)
                _dfs(idx + 1, rem - cc, depth + 1, used + cc)
                chosen.pop()
                dsum[pi] -= p_ds[idx]
                dpow[pi] -= p_dp[idx]
                t_scores[pi] = old_score

    _dfs(0, max_eff, 0, 0.0)

    best_by_effort: dict[float, dict[str, Any]] = {}
    for ek, (jdelta, k_cnt, idxs, proj_nis) in best_raw.items():
        combo = [pool[i] for i in idxs]
        ts = list(p_base)
        dm: dict[int, float] = {}
        pm: dict[int, float] = {}
        for c in combo:
            pi = c["pillar_idx"]
            dm[pi] = dm.get(pi, 0.0) + c["delta_sum"]
            pm[pi] = pm.get(pi, 0.0) + c["delta_pow"]
        for pi in dm:
            ts[pi] = _pillar_from_accum(max(0.0, p_sum[pi] + dm[pi]), max(0.0, p_pow[pi] + pm[pi]), p_w[pi], sub_p, sub_lam)
        _, _, _, _, _, traps = _aggregate_composite_fast(ts, weights, cspec, p_mask, collect_traps=True)
        _, proj_band_label, _ = _band_for_score_fast(cspec, proj_nis)
        indiv_sum = sum(c["individual_delta_nis"] for c in combo)
        best_by_effort[ek] = {
            "subfactors": [c["subfactor_id"] for c in combo],
            "subfactor_names": [c["subfactor_name"] for c in combo],
            "effort_used": ek,
            "fix_count": k_cnt,
            "baseline_nis": round(base_nis, 4),
            "projected_nis": round(proj_nis, 4),
            "projected_band": proj_band_label,
            "exact_delta_nis": jdelta,
            "sum_individual_deltas": round(indiv_sum, 4),
            "synergy_bonus": round(jdelta - indiv_sum, 4),
            "roi_per_effort_point": round(jdelta / max(0.5, ek), 4),
            "deactivated_traps": sorted(base_trap_ids - {t.id for t in traps}),
            "target_values": {c["subfactor_id"]: c["target_value"] for c in combo},
        }

    # Build strict non-dominated Pareto frontier (strictly increasing delta_nis with effort)
    pareto_frontier: list[dict[str, Any]] = []
    running_best = -1.0
    optimal_bundle: dict[str, Any] | None = None
    for effort in sorted(best_by_effort):
        rec = best_by_effort[effort]
        if rec["exact_delta_nis"] > running_best + 1e-6:
            running_best = rec["exact_delta_nis"]
            pareto_frontier.append(rec)
            optimal_bundle = rec

    # Compare against naive greedy ROI baseline under the same budget
    greedy_chosen: list[dict[str, Any]] = []
    rem_effort = float(max_effort_points)
    greedy_order = sorted(
        pool,
        key=lambda c: (-(c["individual_delta_nis"] / max(0.5, c["effort_cost"])), -c["individual_delta_nis"], c["subfactor_id"]),
    )
    for c in greedy_order:
        if len(greedy_chosen) >= max_k:
            break
        if c["effort_cost"] <= rem_effort + 1e-9:
            greedy_chosen.append(c)
            rem_effort = round(rem_effort - c["effort_cost"], 2)

    greedy_baseline: dict[str, Any] | None = None
    advantage = 0.0
    if greedy_chosen:
        g_inputs = dict(inputs)
        for c in greedy_chosen:
            g_inputs[c["subfactor_id"]] = c["target_value"]
        g_res = evaluate_nis(g_inputs, market_profile=market_profile, compute_fixes=False, compute_shapley=False)
        g_delta = max(0.0, base_nis - float(g_res.nis or 0.0))
        greedy_baseline = {
            "subfactors": [c["subfactor_id"] for c in greedy_chosen],
            "effort_used": sum(c["effort_cost"] for c in greedy_chosen),
            "exact_delta_nis": round(g_delta, 4),
            "projected_nis": round(float(g_res.nis or 0.0), 4),
        }
        if optimal_bundle is not None:
            advantage = round(max(0.0, optimal_bundle["exact_delta_nis"] - g_delta), 4)

    out_dict = {
        "ok": True,
        "market_profile": market_profile,
        "budget": {
            "max_effort_points": int(max_effort_points),
            "max_fixes": int(max_fixes),
            "allowed_effort_tiers": sorted(allowed_tiers),
            "locked_subfactors": sorted(locked),
        },
        "baseline_nis": round(base_nis, 4),
        "baseline_band": base_res.severity_label,
        "candidates_considered": len(pool),
        "bundles_evaluated": evaluated_bundles,
        "optimal_bundle": optimal_bundle,
        "pareto_frontier": pareto_frontier,
        "greedy_baseline": greedy_baseline,
        "superadditive_advantage_over_greedy": advantage,
        "disclaimer": spec["disclaimer"],
    }
    _OPT_CACHE[opt_key] = json.dumps(out_dict)
    if len(_OPT_CACHE) > _OPT_CACHE_MAX:
        _OPT_CACHE.popitem(last=False)
    return out_dict


def compare_listings(
    inputs_a: Mapping[str, Any],
    inputs_b: Mapping[str, Any],
    *,
    label_a: str = "Listing A (Baseline)",
    label_b: str = "Listing B (Comparison)",
    market_profile: str = "default",
) -> dict[str, Any]:
    """Exact head-to-head Shapley attribution diff between Listing A and Listing B."""
    spec = get_spec()
    res_a = evaluate_nis(inputs_a, market_profile=market_profile, compute_fixes=False, compute_shapley=True)
    res_b = evaluate_nis(inputs_b, market_profile=market_profile, compute_fixes=False, compute_shapley=True)

    nis_a = float(res_a.nis) if res_a.nis is not None else None
    nis_b = float(res_b.nis) if res_b.nis is not None else None
    delta_nis = round(nis_b - nis_a, 4) if (nis_a is not None and nis_b is not None) else None

    shap_a = {s.pillar_id: s for s in res_a.pillar_shapley}
    shap_b = {s.pillar_id: s for s in res_b.pillar_shapley}
    pillar_diffs: list[dict[str, Any]] = []
    for p in spec["pillars"]:
        pid = p["id"]
        pa = shap_a.get(pid)
        pb = shap_b.get(pid)
        val_a = float(pa.shapley_points) if pa is not None else 0.0
        val_b = float(pb.shapley_points) if pb is not None else 0.0
        pillar_diffs.append(
            {
                "pillar_id": pid,
                "pillar_name": p["name"],
                "shapley_a": round(val_a, 4),
                "shapley_b": round(val_b, 4),
                "delta_shapley_b_minus_a": round(val_b - val_a, 4),
            }
        )
    pillar_diffs.sort(key=lambda d: -abs(d["delta_shapley_b_minus_a"]))

    sf_a = {sf.id: sf for p in res_a.pillars for sf in p.subfactors}
    sf_b = {sf.id: sf for p in res_b.pillars for sf in p.subfactors}
    subfactor_diffs: list[dict[str, Any]] = []
    for p in spec["pillars"]:
        for sm in p["subfactors"]:
            sid = sm["id"]
            sa = sf_a.get(sid)
            sb = sf_b.get(sid)
            if sa and sb and sa.observed and sb.observed and sa.severity is not None and sb.severity is not None:
                diff = round(float(sb.severity) - float(sa.severity), 2)
                if abs(diff) >= 0.5:
                    subfactor_diffs.append(
                        {
                            "subfactor_id": sid,
                            "subfactor_name": sm["name"],
                            "pillar_id": p["id"],
                            "raw_a": sa.value,
                            "raw_b": sb.value,
                            "severity_a": round(float(sa.severity), 2),
                            "severity_b": round(float(sb.severity), 2),
                            "severity_delta_b_minus_a": diff,
                        }
                    )
    subfactor_diffs.sort(key=lambda d: -abs(d["severity_delta_b_minus_a"]))

    traps_a = {t.id for t in res_a.active_traps}
    traps_b = {t.id for t in res_b.active_traps}

    shapley_diff_sum = round(sum(d["delta_shapley_b_minus_a"] for d in pillar_diffs), 4)
    efficiency_check_error = (
        round(abs(shapley_diff_sum - delta_nis), 6) if delta_nis is not None else None
    )

    if delta_nis is None:
        verdict = "insufficient_data"
    elif delta_nis < -1.0:
        verdict = f"{label_b} has lower estimated negative impact by {abs(delta_nis):.1f} NIS points."
    elif delta_nis > 1.0:
        verdict = f"{label_a} has lower estimated negative impact by {abs(delta_nis):.1f} NIS points."
    else:
        verdict = "Both listings have nearly identical estimated negative impact (within 1.0 NIS point)."

    return {
        "ok": True,
        "market_profile": market_profile,
        "label_a": label_a,
        "label_b": label_b,
        "summary_a": {
            "nis": res_a.nis,
            "bounds": [res_a.nis_min, res_a.nis_max],
            "severity_label": res_a.severity_label,
            "pricing_regime": res_a.pricing_regime,
            "coverage_pct": res_a.weighted_data_coverage_pct,
        },
        "summary_b": {
            "nis": res_b.nis,
            "bounds": [res_b.nis_min, res_b.nis_max],
            "severity_label": res_b.severity_label,
            "pricing_regime": res_b.pricing_regime,
            "coverage_pct": res_b.weighted_data_coverage_pct,
        },
        "delta_nis_b_minus_a": delta_nis,
        "shapley_diff_sum": shapley_diff_sum,
        "shapley_efficiency_error": efficiency_check_error,
        "traps_activated_in_b": sorted(traps_b - traps_a),
        "traps_deactivated_in_b": sorted(traps_a - traps_b),
        "pillar_shapley_diffs": pillar_diffs,
        "top_subfactor_drivers": subfactor_diffs[:10],
        "verdict": verdict,
        "disclaimer": spec["disclaimer"],
    }


def estimate_revenue_at_risk(
    inputs: Mapping[str, Any],
    *,
    annual_revenue_usd: float | None = None,
    nightly_rate_usd: float | None = None,
    occupancy_pct: float | None = None,
    available_nights_per_year: int = 365,
    fix_subfactors: Sequence[str] | None = None,
    max_effort_points: int = 4,
    fix_cost_usd: float | None = None,
    elasticity_per_10_nis: tuple[float, float, float] = (0.015, 0.030, 0.050),
    market_profile: str = "default",
) -> dict[str, Any]:
    """Transparent parameterized scenario envelope for NIS revenue exposure & fix payback.

    Strictly epistemic: requires owner-supplied revenue/rate inputs and explicitly
    states all elasticity assumptions (never claims empirical Airbnb guarantees).
    """
    spec = get_spec()
    if annual_revenue_usd is not None:
        base_annual_rev = float(annual_revenue_usd)
        rev_source = "owner_supplied_annual_revenue"
    elif nightly_rate_usd is not None and occupancy_pct is not None:
        occ = float(occupancy_pct)
        if occ > 1.0:
            occ = occ / 100.0
        base_annual_rev = float(nightly_rate_usd) * max(0.0, min(1.0, occ)) * float(available_nights_per_year)
        rev_source = "derived_from_nightly_rate_and_occupancy"
    else:
        raise ValueError(
            "Provide either `annual_revenue_usd` or both `nightly_rate_usd` and `occupancy_pct`."
        )
    if base_annual_rev <= 0:
        raise ValueError("Baseline annual revenue must be strictly positive.")

    base_res = evaluate_nis(inputs, market_profile=market_profile, compute_fixes=False, compute_shapley=False)
    if base_res.nis is None:
        raise ValueError("At least one valid NIS metric is required to model revenue-at-risk.")
    base_nis = float(base_res.nis)

    # Determine target fix bundle (explicit or auto-optimized)
    if fix_subfactors:
        sub_targets = {sub["id"]: float(sub["healthy_target"]) for p in spec["pillars"] for sub in p["subfactors"]}
        patched = dict(inputs)
        chosen: list[str] = []
        for sid in fix_subfactors:
            if sid not in sub_targets:
                raise ValueError(f"Unknown subfactor_id in fix_subfactors: '{sid}'")
            patched[sid] = sub_targets[sid]
            chosen.append(sid)
        proj_res = evaluate_nis(patched, market_profile=market_profile, compute_fixes=False, compute_shapley=False)
        proj_nis = float(proj_res.nis or 0.0)
        delta_nis = max(0.0, base_nis - proj_nis)
        bundle_info = {"mode": "caller_specified", "subfactors": chosen, "delta_nis": round(delta_nis, 4)}
    else:
        opt = optimize_fix_plan(inputs, market_profile=market_profile, max_effort_points=max_effort_points)
        best = opt.get("optimal_bundle")
        if best:
            proj_nis = float(best["projected_nis"])
            delta_nis = float(best["exact_delta_nis"])
            bundle_info = {
                "mode": "auto_optimized_pareto",
                "subfactors": best["subfactors"],
                "effort_used": best["effort_used"],
                "delta_nis": round(delta_nis, 4),
            }
        else:
            proj_nis = base_nis
            delta_nis = 0.0
            bundle_info = {"mode": "none_needed", "subfactors": [], "delta_nis": 0.0}

    def _scenario_block(nis_points: float, label: str, beta_10: float) -> dict[str, Any]:
        # Conservative cap at 45% total uplift so extreme scenarios stay realistic
        lift_pct = min(0.45, max(0.0, (nis_points / 10.0) * beta_10))
        annual_usd = round(base_annual_rev * lift_pct, 2)
        monthly_usd = round(annual_usd / 12.0, 2)
        payback_m = None
        if fix_cost_usd is not None and fix_cost_usd > 0 and monthly_usd > 0:
            payback_m = round(float(fix_cost_usd) / monthly_usd, 2)
        return {
            "scenario": label,
            "assumed_lift_per_10_nis_pct": round(beta_10 * 100.0, 2),
            "implied_revenue_lift_pct": round(lift_pct * 100.0, 2),
            "monthly_usd": monthly_usd,
            "annual_usd": annual_usd,
            "payback_months": payback_m,
        }

    # Total exposure above healthy threshold (NIS 15) vs recoverable via fix bundle
    excess_nis = max(0.0, base_nis - 15.0)
    names = ("conservative", "base", "upside")
    exposure = [_scenario_block(excess_nis, nm, b) for nm, b in zip(names, elasticity_per_10_nis, strict=True)]
    fix_recovery = [_scenario_block(delta_nis, nm, b) for nm, b in zip(names, elasticity_per_10_nis, strict=True)]

    return {
        "ok": True,
        "is_parameterized_scenario_model": True,
        "epistemic_notice": (
            "Parameterized operator sensitivity envelope based on explicit elasticity assumptions — "
            "NOT an empirical Airbnb revenue forecast or guarantee. Adjust `elasticity_per_10_nis` "
            "to match your market's historical responsiveness."
        ),
        "baseline_economics": {
            "annual_revenue_usd": round(base_annual_rev, 2),
            "monthly_revenue_usd": round(base_annual_rev / 12.0, 2),
            "source": rev_source,
        },
        "nis_context": {
            "baseline_nis": round(base_nis, 4),
            "projected_nis_after_fixes": round(proj_nis, 4),
            "excess_nis_above_healthy_15": round(excess_nis, 4),
            "fix_bundle": bundle_info,
        },
        "total_exposure_envelope": exposure,
        "fix_bundle_recovery_envelope": fix_recovery,
        "disclaimer": spec["disclaimer"],
    }


def diagnose_listing_playbook(
    inputs: Mapping[str, Any],
    *,
    listing_label: str = "Airbnb Listing",
    market_profile: str = "default",
    max_effort_points: int = 4,
    annual_revenue_usd: float | None = None,
    nightly_rate_usd: float | None = None,
    occupancy_pct: float | None = None,
) -> dict[str, Any]:
    """One-shot frontier diagnostic super-tool returning complete JSON + executive Markdown playbook."""
    spec = get_spec()
    scored = evaluate_nis(inputs, market_profile=market_profile, compute_fixes=True, compute_shapley=True)
    explained = explain_nis(inputs, market_profile=market_profile)
    optimized = optimize_fix_plan(inputs, market_profile=market_profile, max_effort_points=max_effort_points)
    shocks = stress_test_listing(inputs, market_profile=market_profile)
    worst_shock = max(shocks, key=lambda s: s.delta_nis) if shocks else None

    rev_envelope = None
    if annual_revenue_usd is not None or (nightly_rate_usd is not None and occupancy_pct is not None):
        rev_envelope = estimate_revenue_at_risk(
            inputs,
            annual_revenue_usd=annual_revenue_usd,
            nightly_rate_usd=nightly_rate_usd,
            occupancy_pct=occupancy_pct,
            max_effort_points=max_effort_points,
            market_profile=market_profile,
        )

    top_evoi = [
        {
            "subfactor_id": mg.subfactor_id,
            "subfactor_name": mg.subfactor_name,
            "pillar_id": mg.pillar_id,
            "expected_width_reduction": mg.expected_width_reduction,
        }
        for mg in explained.next_best_measurements[:3]
    ]

    # Render crisp plain-English executive Markdown playbook (zero math jargon for hosts)
    from .focus_presenter import (
        PILLAR_PLAIN,
        PLAIN_DISCLAIMER,
        REGIME_PLAIN,
        TRAP_PLAIN,
        _plain_band,
        _plain_shock_label,
        _plain_sub_action,
        _plain_sub_name,
        _plain_sub_question,
    )

    opt_b = optimized.get("optimal_bundle")
    band_lbl, band_meaning = _plain_band(scored.nis)
    s_disp = f"{round(scored.nis)} / 100" if scored.nis is not None else "Not scored yet"
    lo_hi = (
        f"{round(scored.nis_min)} to {round(scored.nis_max)}"
        if scored.nis_min is not None and scored.nis_max is not None
        else "N/A"
    )
    regime_text = REGIME_PLAIN.get(str(scored.pricing_regime or ""), "Balanced pricing check.")
    trap_notes = [TRAP_PLAIN.get(t.id, t.label) for t in scored.active_traps]

    md_lines = [
        f"# Airbnb Listing Action Plan — {listing_label}",
        "",
        f"> **{PLAIN_DISCLAIMER}**",
        "",
        f"- **Listing Drag Score:** **{s_disp}** — **{band_lbl}** (lower is better; {band_meaning})",
        f"- **Likely Score Range:** **{lo_hi}** ({round(scored.weighted_data_coverage_pct)}% of listing signals checked)",
        f"- **Pricing Read:** {regime_text}",
    ]
    if trap_notes:
        md_lines.append(f"- **Double-Drag Warning:** {' '.join(trap_notes)}")

    md_lines.extend(["", "## 1. What Is Holding Bookings Back Most"])
    for s in sorted(scored.pillar_shapley, key=lambda x: -x.shapley_points):
        if s.shapley_points <= 0.1:
            continue
        pname = (PILLAR_PLAIN.get(s.pillar_id) or {}).get("name") or s.pillar_name
        md_lines.append(f"- **{pname}**: adds about **{round(s.shapley_points)} drag points**")

    md_lines.extend(["", "## 2. Your Best First Move"])
    if opt_b:
        fix_labels = ", ".join(_plain_sub_name(sid).lower() for sid in opt_b["subfactors"])
        md_lines.append(
            f"- **Focus first on:** {fix_labels}"
        )
        md_lines.append(
            f"- **Expected Score Drop:** **{round(opt_b['baseline_nis'])}** down to **{round(opt_b['projected_nis'])} out of 100** "
            f"(**-{round(opt_b['exact_delta_nis'])} points**)"
        )
        if opt_b.get("subfactors"):
            md_lines.append(f"- **Step 1 today:** {_plain_sub_action(opt_b['subfactors'][0])}")
    else:
        md_lines.append("- No urgent fixes stood out from the details we checked.")

    if top_evoi:
        md_lines.extend(["", "## 3. Quick Questions That Will Sharpen This Score"])
        for mg in top_evoi:
            md_lines.append(f"- {_plain_sub_question(str(mg['subfactor_id']))}")

    if worst_shock is not None:
        md_lines.extend(["", "## 4. Your #1 Watch-Out"])
        s_lbl = _plain_shock_label(worst_shock.id, worst_shock.label)
        stressed_val = float(worst_shock.stressed_nis) if worst_shock.stressed_nis is not None else 0.0
        md_lines.append(
            f"- **{s_lbl}** would raise your drag score by **+{round(worst_shock.delta_nis)} points** "
            f"(to **{round(stressed_val)} / 100**)."
        )

    if rev_envelope is not None:
        base_rec = rev_envelope["fix_bundle_recovery_envelope"][1]
        md_lines.extend(["", "## 5. What Fixing This Could Be Worth (What-If Scenario, Not a Guarantee)"])
        md_lines.append(
            f"- **Middle Scenario:** around **${base_rec['monthly_usd']:,.0f}/month** "
            f"(**${base_rec['annual_usd']:,.0f}/year**)"
        )

    return {
        "ok": True,
        "listing_label": listing_label,
        "market_profile": market_profile,
        "evaluation": scored.to_dict(),
        "optimal_fix_plan": optimized,
        "top_evoi_missing_metrics": top_evoi,
        "worst_shock_scenario": {
            "id": worst_shock.id,
            "label": worst_shock.label,
            "stressed_nis": worst_shock.stressed_nis,
            "delta_nis": worst_shock.delta_nis,
            "new_traps_triggered": list(worst_shock.new_traps_triggered),
        }
        if worst_shock is not None
        else None,
        "revenue_at_risk_scenario": rev_envelope,
        "markdown_playbook": "\n".join(md_lines),
        "disclaimer": spec["disclaimer"],
    }
