"""Deterministic Revande Negative Impact Score (NIS) v1.1.0 Fast Scoring Engine.

Implements:
- Piecewise-linear / monotonic convex penalty curves across 24 sub-factors & 6 pillars
- Bi-directional pricing diagnostics with explicit signed pricing regime classification
- Scale-normalized non-compensatory bottleneck composite:
  B = (1 - lambda)*L + lambda*M_p (subfactor: p=4, lambda_sub=0.35; pillar: p=4, lambda=0.42)
- Headroom-bounded Noisy-OR compound interaction traps: NIS = B + (100 - B)*Psi
- Epistemic missing-data bounds [nis_min, nis_max] satisfying the Universal Envelope Theorem
- O(1) incremental counterfactual single-factor fix-first simulator (exact delta-NIS per fix)
- Exact cooperative game-theoretic Shapley attribution across observed pillars (sum(phi) == NIS)
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict, dataclass
import math
from typing import Any, Mapping, Sequence

_EVAL_CACHE: "OrderedDict[tuple[Any, ...], NISResult]" = OrderedDict()
_EVAL_CACHE_MAX = 256

from .analytics import (
    EFFORT_COST,
    ShapleyPillarAttribution,
    compute_shapley_attribution,
)
from .spec_loader import (
    CompiledSpec,
    CompiledSubfactor,
    compile_spec,
    get_compiled_spec,
)


@dataclass(frozen=True, slots=True)
class SubfactorResult:
    id: str
    pillar_id: str
    name: str
    value: float | None
    observed: bool
    severity: float | None
    weight: float
    unit: str
    direction: str
    healthy_target: float
    effort_tier: str
    recommendation: str


@dataclass(frozen=True, slots=True)
class PillarResult:
    id: str
    name: str
    short_name: str
    weight: float
    observed: bool
    score: float | None
    score_min: float
    score_max: float
    observed_subfactors: int
    total_subfactors: int
    coverage_pct: float
    subfactors: tuple[SubfactorResult, ...]


@dataclass(frozen=True, slots=True)
class TrapActivation:
    id: str
    label: str
    pillars: tuple[str, str]
    intensity: float
    gamma: float
    contribution_points: float
    explanation: str


@dataclass(frozen=True, slots=True)
class FixSimulation:
    subfactor_id: str
    pillar_id: str
    pillar_name: str
    subfactor_name: str
    current_value: float
    target_value: float
    unit: str
    current_severity: float
    delta_nis: float
    projected_nis: float
    effort_tier: str
    roi_points_per_effort: float
    recommendation: str


@dataclass(frozen=True, slots=True)
class NISResult:
    schema: str
    spec_version: str
    spec_sha256: str
    disclaimer: str
    market_profile: str
    nis: float | None
    nis_min: float
    nis_max: float
    severity_band: str
    severity_label: str
    severity_summary: str
    linear_component: float | None
    bottleneck_component: float | None
    base_component: float | None
    compound_uplift: float | None
    pricing_regime: str
    pricing_regime_note: str
    observed_pillars: int
    total_pillars: int
    observed_subfactors: int
    total_subfactors: int
    weighted_data_coverage_pct: float
    confidence_tier: str
    pillars: tuple[PillarResult, ...]
    active_traps: tuple[TrapActivation, ...]
    priority_fixes: tuple[FixSimulation, ...]
    unknown_inputs: tuple[str, ...]
    ignored_unknown_keys: tuple[str, ...] = ()
    pillar_shapley: tuple[ShapleyPillarAttribution, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _clamp_0_100(val: float) -> float:
    if val < 0.0:
        return 0.0
    if val > 100.0:
        return 100.0
    return val


def canonical_round(val: float, digits: int) -> float:
    """Deterministic half-away-from-zero rounding matched identically in Python and JS."""
    factor = 10.0 ** digits
    if val >= 0.0:
        return math.floor(val * factor + 0.5) / factor
    return -math.floor(-val * factor + 0.5) / factor


def eval_piecewise(value: float, breakpoints: list[list[float]] | tuple[tuple[float, float], ...]) -> float:
    """Evaluate a piecewise-linear penalty curve defined by ascending (x, y) breakpoints."""
    if not breakpoints:
        raise ValueError("breakpoints must be non-empty")
    if type(value) is bool:
        raise TypeError("Boolean value is not a valid numeric input")
    x = value if type(value) is float else float(value)
    if not math.isfinite(x):
        raise ValueError(f"Non-finite input value: {value}")
    bp0 = breakpoints[0]
    if x <= bp0[0]:
        y = float(bp0[1])
        return 0.0 if y < 0.0 else (100.0 if y > 100.0 else y)
    bpl = breakpoints[-1]
    if x >= bpl[0]:
        y = float(bpl[1])
        return 0.0 if y < 0.0 else (100.0 if y > 100.0 else y)
    px, py = bp0[0], bp0[1]
    for idx in range(1, len(breakpoints)):
        x1, y1 = breakpoints[idx]
        if x <= x1:
            y = float(y1) if x1 == px else py + ((x - px) / (x1 - px)) * (y1 - py)
            return 0.0 if y < 0.0 else (100.0 if y > 100.0 else y)
        px, py = x1, y1
    y = float(bpl[1])
    return 0.0 if y < 0.0 else (100.0 if y > 100.0 else y)


def _resolve_weights_tuple(
    cspec: CompiledSpec,
    market_profile: str,
    custom_weights: Mapping[str, float] | None,
) -> tuple[str, tuple[float, ...]]:
    if custom_weights is not None:
        raw: list[float] = []
        total = 0.0
        for cp in cspec.pillars:
            v = custom_weights.get(cp.id, 0.0)
            if isinstance(v, bool):
                raise TypeError(f"Boolean custom weight not allowed for {cp.id}")
            w = float(v)
            if w < 0.0 or math.isnan(w) or math.isinf(w):
                raise ValueError(f"Invalid custom weight for {cp.id}: {w}")
            raw.append(w)
            total += w
        if total <= 0.0:
            raise ValueError("Sum of custom weights must be positive")
        return "custom", tuple(w / total for w in raw)

    if market_profile not in cspec.market_profiles:
        raise ValueError(
            f"Unknown market_profile '{market_profile}'. Available: {sorted(cspec.market_profiles)}"
        )
    return market_profile, cspec.market_profiles[market_profile]


def _sanitize_inputs(
    inputs: Mapping[str, float | int | None],
    cspec: CompiledSpec,
    *,
    strict_bounds: bool,
) -> tuple[dict[str, float], list[str]]:
    clean_inputs: dict[str, float] = {}
    ignored_keys: list[str] = []
    sub_index = cspec.subfactor_index

    for key, raw_val in inputs.items():
        if raw_val is None or raw_val == "":
            if key not in sub_index:
                ignored_keys.append(str(key))
            continue
        if key not in sub_index:
            ignored_keys.append(str(key))
            continue
        if isinstance(raw_val, bool):
            raise TypeError(f"Boolean value not allowed for numeric subfactor '{key}': {raw_val!r}")
        val = float(raw_val)
        if math.isnan(val) or math.isinf(val):
            raise ValueError(f"Non-finite value for '{key}': {raw_val}")
        meta = sub_index[key]
        if strict_bounds and not (meta.min_valid <= val <= meta.max_valid):
            raise ValueError(
                f"Value {val} for '{key}' outside valid range [{meta.min_valid}, {meta.max_valid}]"
            )
        clean_inputs[key] = val

    ignored_keys.sort()
    return clean_inputs, ignored_keys


def _aggregate_composite_fast(
    pillar_scores: Sequence[float],
    weights: Sequence[float],
    cspec: CompiledSpec,
    observed_mask: Sequence[bool] | None = None,
    *,
    collect_traps: bool = True,
) -> tuple[float, float, float, float, float, list[TrapActivation]]:
    """Fast scale-normalized composite aggregation over flat sequences."""
    k = len(pillar_scores)
    w_sum = 0.0
    max_s = 0.0
    for i in range(k):
        w = weights[i]
        if w > 0.0 and (observed_mask is None or observed_mask[i]):
            w_sum += w
            s = pillar_scores[i]
            if s > max_s:
                max_s = s
    if w_sum <= 0.0:
        return 0.0, 0.0, 0.0, 0.0, 0.0, []

    inv_w = 1.0 / w_sum
    p_norm = cspec.p_norm
    lam = cspec.lam
    threshold = cspec.compound_threshold
    denom = cspec.compound_denom

    linear = 0.0
    z_pow = 0.0
    is_p4 = p_norm == 4.0
    for i in range(k):
        w = weights[i]
        if w > 0.0 and (observed_mask is None or observed_mask[i]):
            nw = w * inv_w
            s = pillar_scores[i]
            linear += nw * s
            if s > 0.0 and max_s > 0.0:
                r = s / max_s
                if is_p4:
                    r2 = r * r
                    z_pow += nw * r2 * r2
                else:
                    z_pow += nw * (r ** p_norm)

    if max_s > 0.0 and z_pow > 0.0:
        bottleneck = max_s * (math.sqrt(math.sqrt(z_pow)) if is_p4 else (z_pow ** (1.0 / p_norm)))
    else:
        bottleneck = 0.0
    base = (1.0 - lam) * linear + lam * bottleneck

    prod_survival = 1.0
    raw_traps: list[tuple[Any, float]] = []
    for trap in cspec.traps:
        ia, ib = trap.idx_a, trap.idx_b
        if observed_mask is not None and not (observed_mask[ia] and observed_mask[ib]):
            continue
        sa = pillar_scores[ia]
        sb = pillar_scores[ib]
        if sa > threshold and sb > threshold:
            intensity = ((sa - threshold) / denom) * ((sb - threshold) / denom)
            prod_survival *= 1.0 - trap.gamma * intensity
            if collect_traps:
                raw_traps.append((trap, intensity))

    psi = 1.0 - prod_survival
    uplift = (100.0 - base) * psi
    nis = _clamp_0_100(base + uplift)

    if not collect_traps or not raw_traps:
        return nis, linear, bottleneck, base, uplift, []

    weight_sum = sum(t.gamma * intensity for t, intensity in raw_traps)
    traps_out: list[TrapActivation] = []
    for trap, intensity in raw_traps:
        share = (trap.gamma * intensity / weight_sum) if weight_sum > 0.0 else 0.0
        traps_out.append(
            TrapActivation(
                id=trap.id,
                label=trap.label,
                pillars=trap.pillars,
                intensity=canonical_round(intensity, 6),
                gamma=trap.gamma,
                contribution_points=canonical_round(uplift * share, 4),
                explanation=trap.explanation,
            )
        )
    return nis, linear, bottleneck, base, uplift, traps_out


def _aggregate_composite(
    pillar_scores: Mapping[str, float],
    weights: Mapping[str, float],
    spec: dict[str, Any],
    observed_mask: Mapping[str, bool] | None = None,
) -> tuple[float, float, float, float, float, list[TrapActivation]]:
    """Backward-compatible dict-based composite aggregation wrapper."""
    cspec = compile_spec(spec, validate=False)
    scores_vec = [float(pillar_scores.get(cp.id, 0.0)) for cp in cspec.pillars]
    w_vec = [float(weights.get(cp.id, 0.0)) for cp in cspec.pillars]
    mask_vec = (
        [bool(observed_mask.get(cp.id, False)) for cp in cspec.pillars]
        if observed_mask is not None
        else None
    )
    return _aggregate_composite_fast(scores_vec, w_vec, cspec, mask_vec, collect_traps=True)


def _classify_pricing_regime(inputs: Mapping[str, float | None]) -> tuple[str, str]:
    adr_diff = inputs.get("adr_vs_comp_pct")
    early_gap = inputs.get("early_sellout_underpricing_gap_days")
    fee_share = inputs.get("cleaning_fee_share_pct")
    freshness = inputs.get("dynamic_pricing_freshness_days")

    if adr_diff is not None and adr_diff >= 10.0:
        if fee_share is not None and fee_share >= 22.0:
            return (
                "OVERPRICED_AND_FEE_HEAVY",
                "Nightly rate sits materially above comparable listings while guest-facing fees further inflate checkout total.",
            )
        return (
            "OVERPRICED",
            "Nightly rate sits above comparable listings, risking click-to-book resistance and forward pace lag.",
        )

    if (adr_diff is not None and adr_diff <= -10.0) or (early_gap is not None and early_gap >= 21.0):
        return (
            "UNDERPRICED_EARLY_SELLOUT",
            "Pricing signals point to underpricing or early sellout ahead of market booking lead time, leaving RevPAR on the table.",
        )

    if fee_share is not None and fee_share >= 22.0:
        return (
            "FEE_HEAVY",
            "Base nightly rates appear near comps, but cleaning/fixed fees form an unusually high share of stay total.",
        )

    if freshness is not None and freshness >= 45.0:
        return (
            "STALE_RATES",
            "Rates have not been actively recalibrated recently for local events, seasonality, or booking pace.",
        )

    if adr_diff is None and early_gap is None and fee_share is None and freshness is None:
        return (
            "UNOBSERVED",
            "No pricing inputs provided yet; pricing regime cannot be classified.",
        )

    return (
        "BALANCED",
        "Observed pricing signals sit within competitive range of comparable listings.",
    )


def _contextual_recommendation(sub: CompiledSubfactor, raw_value: float) -> str:
    if sub.id == "adr_vs_comp_pct":
        if raw_value > 5.0:
            return (
                "Your ADR sits above comparable listings. Test trimming base or stalled midweek rates "
                "5-10% toward comp median while monitoring 14-30 day booking pace."
            )
        if raw_value < -5.0:
            return (
                "Your ADR sits below comparable listings (underpricing signal). Step rates up 5-10% "
                "on fastest-filling weekends and far-out peak dates rather than discounting."
            )
    return sub.recommendation


def _band_for_score_fast(cspec: CompiledSpec, score: float | None) -> tuple[str, str, str]:
    if score is None:
        return (
            "unscored",
            "Insufficient Data",
            "Enter at least one listing signal to compute an observed Negative Impact Score.",
        )
    for bid, label, summary, lo, hi in cspec.severity_bands:
        if lo <= score < hi:
            return bid, label, summary
    bid, label, summary, _, _ = cspec.severity_bands[-1]
    return bid, label, summary


def _confidence_tier(observed_pillars: int, weighted_coverage_pct: float) -> str:
    if observed_pillars == 6 and weighted_coverage_pct >= 75.0:
        return "High"
    if observed_pillars >= 4 and weighted_coverage_pct >= 30.0:
        return "Moderate"
    return "Preliminary"


def _pillar_from_accum(obs_sum: float, obs_pow: float, obs_w: float, sub_p: float, sub_lam: float) -> float:
    if obs_w <= 0.0:
        return 0.0
    lin = obs_sum / obs_w
    if obs_pow > 0.0:
        ratio = obs_pow / obs_w
        m = math.sqrt(math.sqrt(ratio)) if sub_p == 4.0 else (ratio ** (1.0 / sub_p))
    else:
        m = 0.0
    return _clamp_0_100((1.0 - sub_lam) * lin + sub_lam * m)


def evaluate_nis(
    inputs: Mapping[str, float | int | None],
    *,
    market_profile: str = "default",
    custom_weights: Mapping[str, float] | None = None,
    strict_bounds: bool = False,
    compute_fixes: bool = True,
    compute_shapley: bool = True,
    spec: dict[str, Any] | None = None,
) -> NISResult:
    """Evaluate the Revande Negative Impact Score (0-100) for a listing.

    Args:
        inputs: Mapping of subfactor_id -> numeric value (None or omitted = unknown).
        market_profile: One of default, urban_short_stay, resort_seasonal, luxury_villa.
        custom_weights: Optional mapping of pillar_id -> non-negative weight override.
        strict_bounds: If True, raises ValueError when an input exceeds spec [min_valid, max_valid].
        compute_fixes: If True, computes O(1)-incremental counterfactual delta-NIS fix simulations.
        compute_shapley: If True, computes exact cooperative Shapley pillar attribution.
        spec: Optional custom spec dict (validated and compiled on demand; default uses cached CompiledSpec).
    """
    cspec = compile_spec(spec, validate=True) if spec is not None else get_compiled_spec()
    profile_name, weights = _resolve_weights_tuple(cspec, market_profile, custom_weights)
    clean_inputs, ignored_keys = _sanitize_inputs(inputs, cspec, strict_bounds=strict_bounds)

    cache_key: tuple[Any, ...] | None = None
    if spec is None and custom_weights is None and not ignored_keys:
        cache_key = (profile_name, compute_fixes, compute_shapley, tuple(sorted(clean_inputs.items())))
        hit = _EVAL_CACHE.get(cache_key)
        if hit is not None:
            _EVAL_CACHE.move_to_end(cache_key)
            return hit

    k = len(cspec.pillars)
    sub_p = cspec.sub_p
    sub_lam = cspec.sub_lam

    pillar_results: list[PillarResult] = []
    obs_scores = [0.0] * k
    min_scores = [0.0] * k
    max_scores = [100.0] * k
    obs_mask = [False] * k
    p_sum = [0.0] * k
    p_pow = [0.0] * k
    p_w = [0.0] * k

    weighted_coverage = 0.0
    unknown_inputs: list[str] = []
    # Track actionable observed subfactors for O(1) counterfactuals
    actionable_subs: list[tuple[CompiledSubfactor, float, float, str]] = []

    for cp in cspec.pillars:
        i = cp.idx
        sub_results: list[SubfactorResult] = []
        sub_obs_weight = 0.0
        sub_obs_sum = 0.0
        sub_obs_pow = 0.0
        obs_count = 0
        pw_i = weights[i]

        for cs in cp.subfactors:
            sid = cs.id
            sw = cs.weight
            if sid in clean_inputs:
                val = clean_inputs[sid]
                sev = eval_piecewise(val, cs.breakpoints)
                sub_obs_weight += sw
                sub_obs_sum += sw * sev
                if sev > 0.0:
                    sub_obs_pow += sw * (sev ** sub_p)
                obs_count += 1
                weighted_coverage += pw_i * sw
                rec = _contextual_recommendation(cs, val)
                if sev > 1e-9:
                    actionable_subs.append((cs, val, sev, rec))
                sub_results.append(
                    SubfactorResult(
                        id=sid,
                        pillar_id=cp.id,
                        name=cs.name,
                        value=val,
                        observed=True,
                        severity=sev,
                        weight=sw,
                        unit=cs.unit,
                        direction=cs.direction,
                        healthy_target=cs.healthy_target,
                        effort_tier=cs.effort_tier,
                        recommendation=rec,
                    )
                )
            else:
                unknown_inputs.append(sid)
                sub_results.append(
                    SubfactorResult(
                        id=sid,
                        pillar_id=cp.id,
                        name=cs.name,
                        value=None,
                        observed=False,
                        severity=None,
                        weight=sw,
                        unit=cs.unit,
                        direction=cs.direction,
                        healthy_target=cs.healthy_target,
                        effort_tier=cs.effort_tier,
                        recommendation=cs.recommendation,
                    )
                )

        p_w[i] = sub_obs_weight
        p_sum[i] = sub_obs_sum
        p_pow[i] = sub_obs_pow

        if sub_obs_weight > 0.0:
            missing_w = max(0.0, 1.0 - sub_obs_weight)
            p_obs = _pillar_from_accum(sub_obs_sum, sub_obs_pow, sub_obs_weight, sub_p, sub_lam)

            min_lin = sub_obs_sum
            min_m = (sub_obs_pow ** (1.0 / sub_p)) if sub_obs_pow > 0.0 else 0.0
            p_min = _clamp_0_100((1.0 - sub_lam) * min_lin + sub_lam * min_m)

            max_lin = sub_obs_sum + missing_w * 100.0
            max_pow = sub_obs_pow + missing_w * (100.0 ** sub_p)
            max_m = (max_pow ** (1.0 / sub_p)) if max_pow > 0.0 else 0.0
            p_max = _clamp_0_100((1.0 - sub_lam) * max_lin + sub_lam * max_m)

            obs_scores[i] = p_obs
            min_scores[i] = p_min
            max_scores[i] = p_max
            obs_mask[i] = True
            p_score_out: float | None = p_obs
        else:
            obs_scores[i] = 0.0
            min_scores[i] = 0.0
            max_scores[i] = 100.0
            obs_mask[i] = False
            p_score_out = None

        pillar_results.append(
            PillarResult(
                id=cp.id,
                name=cp.name,
                short_name=cp.short_name,
                weight=pw_i,
                observed=obs_mask[i],
                score=p_score_out,
                score_min=min_scores[i],
                score_max=max_scores[i],
                observed_subfactors=obs_count,
                total_subfactors=len(cp.subfactors),
                coverage_pct=canonical_round(sub_obs_weight * 100.0, 2),
                subfactors=tuple(sub_results),
            )
        )

    observed_pillars = sum(1 for v in obs_mask if v)
    observed_subfactors = len(clean_inputs)
    total_subfactors = len(cspec.subfactors)

    nis_min, _, _, _, _, _ = _aggregate_composite_fast(
        min_scores, weights, cspec, observed_mask=None, collect_traps=False
    )
    nis_max, _, _, _, _, _ = _aggregate_composite_fast(
        max_scores, weights, cspec, observed_mask=None, collect_traps=False
    )

    shapley_attrs: tuple[ShapleyPillarAttribution, ...] = ()
    if observed_pillars == 0:
        nis_val: float | None = None
        linear_val: float | None = None
        bottleneck_val: float | None = None
        base_val: float | None = None
        uplift_val: float | None = None
        traps: list[TrapActivation] = []
    else:
        nis_val, linear_val, bottleneck_val, base_val, uplift_val, traps = _aggregate_composite_fast(
            obs_scores, weights, cspec, observed_mask=obs_mask, collect_traps=True
        )
        if compute_shapley:
            w_obs_sum = sum(weights[i] for i in range(k) if obs_mask[i])
            norm_w = [(weights[i] / w_obs_sum if obs_mask[i] else 0.0) for i in range(k)]
            shapley_attrs, _ = compute_shapley_attribution(obs_scores, norm_w, obs_mask, cspec)

    band_id, band_label, band_summary = _band_for_score_fast(cspec, nis_val)
    pricing_regime, pricing_regime_note = _classify_pricing_regime(clean_inputs)
    coverage_pct = canonical_round(weighted_coverage * 100.0, 2)
    conf_tier = _confidence_tier(observed_pillars, coverage_pct)

    # O(1) incremental counterfactuals: mutate only the single affected pillar!
    fixes: list[FixSimulation] = []
    if compute_fixes and nis_val is not None and actionable_subs:
        cf_scores = list(obs_scores)
        for cs, val, sev, rec in actionable_subs:
            i = cs.pillar_idx
            sw = cs.weight
            # Setting subfactor to healthy_target reduces its severity from `sev` to 0.0
            new_sum = max(0.0, p_sum[i] - sw * sev)
            new_pow = max(0.0, p_pow[i] - sw * (sev ** sub_p))
            old_p = cf_scores[i]
            cf_scores[i] = _pillar_from_accum(new_sum, new_pow, p_w[i], sub_p, sub_lam)
            cf_nis, _, _, _, _, _ = _aggregate_composite_fast(
                cf_scores, weights, cspec, observed_mask=obs_mask, collect_traps=False
            )
            cf_scores[i] = old_p

            delta = max(0.0, nis_val - cf_nis)
            cp = cspec.pillars[i]
            effort_cost = EFFORT_COST[cs.effort_tier]
            fixes.append(
                FixSimulation(
                    subfactor_id=cs.id,
                    pillar_id=cp.id,
                    pillar_name=cp.name,
                    subfactor_name=cs.name,
                    current_value=val,
                    target_value=cs.healthy_target,
                    unit=cs.unit,
                    current_severity=canonical_round(sev, 4),
                    delta_nis=canonical_round(delta, 4),
                    projected_nis=canonical_round(cf_nis, 4),
                    effort_tier=cs.effort_tier,
                    roi_points_per_effort=canonical_round(delta / effort_cost, 4),
                    recommendation=rec,
                )
            )
        fixes.sort(key=lambda item: (-item.delta_nis, -item.current_severity, item.subfactor_id))

    res_obj = NISResult(
        schema="revande_nis_result.v1",
        spec_version=cspec.version,
        spec_sha256=cspec.spec_sha256,
        disclaimer=cspec.disclaimer,
        market_profile=profile_name,
        nis=canonical_round(nis_val, 6) if nis_val is not None else None,
        nis_min=canonical_round(nis_min, 6),
        nis_max=canonical_round(nis_max, 6),
        severity_band=band_id,
        severity_label=band_label,
        severity_summary=band_summary,
        linear_component=canonical_round(linear_val, 6) if linear_val is not None else None,
        bottleneck_component=canonical_round(bottleneck_val, 6) if bottleneck_val is not None else None,
        base_component=canonical_round(base_val, 6) if base_val is not None else None,
        compound_uplift=canonical_round(uplift_val, 6) if uplift_val is not None else None,
        pricing_regime=pricing_regime,
        pricing_regime_note=pricing_regime_note,
        observed_pillars=observed_pillars,
        total_pillars=k,
        observed_subfactors=observed_subfactors,
        total_subfactors=total_subfactors,
        weighted_data_coverage_pct=coverage_pct,
        confidence_tier=conf_tier,
        pillars=tuple(pillar_results),
        active_traps=tuple(traps),
        priority_fixes=tuple(fixes),
        unknown_inputs=tuple(unknown_inputs),
        ignored_unknown_keys=tuple(ignored_keys),
        pillar_shapley=shapley_attrs,
    )
    if cache_key is not None:
        _EVAL_CACHE[cache_key] = res_obj
        if len(_EVAL_CACHE) > _EVAL_CACHE_MAX:
            _EVAL_CACHE.popitem(last=False)
    return res_obj
