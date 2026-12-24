"""Exact Analytical Calculus, Cooperative Shapley Attribution, Multi-Fix Synergy & EVOI Analytics.

Implements mathematically exact diagnostics over Revande NIS without Monte Carlo noise:
1. Exact scale-normalized M_p power-mean and closed-form analytical partial derivatives
   d(NIS)/d(S_i), d(NIS)/d(s_{i,m}), d(NIS)/d(x_{i,m}), and d(NIS)/d(w_i).
2. Exact Cooperative Game-Theoretic Shapley Value attribution over observed pillars
   with guaranteed Efficiency (sum(phi_i) == NIS to <1e-12), Null-Player, Symmetry,
   and exact three-way mechanical decomposition (linear + bottleneck + trap shares).
3. Optimal Sequential Multi-Fix Remediation Roadmap (impact-first and effort-ROI-first)
   plus exact pairwise super-additivity synergy detector.
4. Epistemic Information Gain (EVOI) ranking of missing sub-factors by guaranteed
   and expected collapse of the [nis_min, nis_max] uncertainty interval.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict, dataclass
import math
from typing import Any, Mapping, Sequence

_EXPLAIN_CACHE: "OrderedDict[tuple[Any, ...], NISExplanation]" = OrderedDict()
_STRESS_CACHE: "OrderedDict[tuple[Any, ...], tuple[StressScenario, ...]]" = OrderedDict()
_ANALYTICS_CACHE_MAX = 128

from .spec_loader import CompiledSpec, CompiledSubfactor, get_compiled_spec

EFFORT_COST: dict[str, float] = {
    "quick_win": 1.0,
    "operational": 2.5,
    "structural": 5.0,
}

# Precomputed factorials and bitmask tables for fast exact Shapley (m <= 6 covers 100% of NIS)
_FACT: tuple[int, ...] = tuple(math.factorial(i) for i in range(13))
_POPCOUNT_64: tuple[int, ...] = tuple(bin(m).count("1") for m in range(64))
_LSB_BIT_64: tuple[int, ...] = tuple(((m & -m).bit_length() - 1) if m > 0 else 0 for m in range(64))
_PREV_MASK_64: tuple[int, ...] = tuple((m ^ (m & -m)) if m > 0 else 0 for m in range(64))
_COAL_W_BY_M: tuple[tuple[float, ...], ...] = tuple(
    tuple((_FACT[c] * _FACT[m - c - 1]) / float(_FACT[m]) for c in range(m)) if m > 0 else ()
    for m in range(13)
)


@dataclass(frozen=True, slots=True)
class ShapleyPillarAttribution:
    pillar_id: str
    pillar_name: str
    pillar_score: float
    weight: float
    shapley_points: float
    share_of_nis_pct: float
    linear_share: float
    bottleneck_share: float
    trap_share: float


@dataclass(frozen=True, slots=True)
class SubfactorSensitivity:
    subfactor_id: str
    pillar_id: str
    subfactor_name: str
    value: float
    severity: float
    unit: str
    d_nis_d_severity: float
    d_nis_d_input: float
    d_nis_d_pillar: float


@dataclass(frozen=True, slots=True)
class RemediationStep:
    step: int
    subfactor_id: str
    pillar_id: str
    subfactor_name: str
    effort_tier: str
    effort_cost: float
    current_value: float
    target_value: float
    marginal_delta_nis: float
    cumulative_delta_nis: float
    projected_nis: float
    projected_band: str
    roi_points_per_effort: float


@dataclass(frozen=True, slots=True)
class SynergyPair:
    subfactor_a: str
    subfactor_b: str
    delta_a: float
    delta_b: float
    joint_delta: float
    synergy_bonus: float
    kind: str  # "super_additive" | "redundant"


@dataclass(frozen=True, slots=True)
class MeasurementGain:
    subfactor_id: str
    pillar_id: str
    pillar_name: str
    subfactor_name: str
    pillar_weight: float
    subfactor_weight: float
    current_width: float
    expected_width_reduction: float
    minimax_width_reduction: float
    max_width_reduction: float
    width_if_healthy: float
    width_if_moderate: float
    width_if_severe: float


@dataclass(frozen=True, slots=True)
class StressScenario:
    id: str
    label: str
    mutations: dict[str, float]
    baseline_nis: float | None
    stressed_nis: float | None
    delta_nis: float
    band_before: str
    band_after: str
    new_traps_triggered: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NISExplanation:
    nis: float | None
    nis_min: float
    nis_max: float
    uncertainty_width: float
    shapley_attributions: tuple[ShapleyPillarAttribution, ...]
    shapley_efficiency_error: float
    pillar_gradients: dict[str, float]
    weight_gradients: dict[str, float]
    subfactor_sensitivities: tuple[SubfactorSensitivity, ...]
    remediation_plan_impact: tuple[RemediationStep, ...]
    remediation_plan_roi: tuple[RemediationStep, ...]
    synergy_pairs: tuple[SynergyPair, ...]
    next_best_measurements: tuple[MeasurementGain, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def scale_norm_power_mean(values: Sequence[float], weights: Sequence[float], p: float) -> float:
    """Overflow/underflow-safe weighted power mean M_p = (sum w_i * v_i^p)^(1/p)."""
    max_v = 0.0
    for v, w in zip(values, weights, strict=True):
        if w > 0.0 and v > max_v:
            max_v = v
    if max_v <= 0.0:
        return 0.0
    z = 0.0
    for v, w in zip(values, weights, strict=True):
        if w > 0.0 and v > 0.0:
            z += w * ((v / max_v) ** p)
    if z <= 0.0:
        return 0.0
    return max_v * (math.sqrt(math.sqrt(z)) if p == 4.0 else (z ** (1.0 / p)))


def eval_piecewise_and_slope(
    value: float,
    breakpoints: tuple[tuple[float, float], ...],
) -> tuple[float, float]:
    """Return (severity, exact piecewise right/interior derivative df/dx)."""
    x = float(value)
    if math.isnan(x) or math.isinf(x):
        raise ValueError(f"Non-finite input value: {value}")
    if x < breakpoints[0][0]:
        return max(0.0, min(100.0, breakpoints[0][1])), 0.0
    if x > breakpoints[-1][0]:
        return max(0.0, min(100.0, breakpoints[-1][1])), 0.0

    n = len(breakpoints)
    for idx in range(n - 1):
        x0, y0 = breakpoints[idx]
        x1, y1 = breakpoints[idx + 1]
        if x0 <= x <= x1:
            if x == x1 and idx < n - 2:
                # Prefer right-hand segment derivative at interior knot unless last segment
                continue
            if x1 == x0:
                return max(0.0, min(100.0, y1)), 0.0
            slope = (y1 - y0) / (x1 - x0)
            y = y0 + (x - x0) * slope
            if y < 0.0:
                return 0.0, 0.0
            if y > 100.0:
                return 100.0, 0.0
            return y, slope
    return max(0.0, min(100.0, breakpoints[-1][1])), 0.0


def composite_value_and_gradients(
    scores: Sequence[float],
    norm_weights: Sequence[float],
    active_mask: Sequence[bool],
    cspec: CompiledSpec,
) -> tuple[float, float, float, float, float, list[float], list[float]]:
    """Compute exact (nis, linear, bottleneck, base, uplift, d_nis_d_S, d_nis_d_w).

    `norm_weights` must sum to 1.0 over active indices and be 0.0 on inactive indices.
    Returns exact analytical partial derivatives d(NIS)/d(S_i) and d(NIS)/d(w_i)
    (unconstrained partial w.r.t. w_i holding other w_j fixed; simplex projection
    is handled by callers such as the nonlinear calibrator).
    """
    k = len(scores)
    p_norm = cspec.p_norm
    lam = cspec.lam
    threshold = cspec.compound_threshold
    denom = cspec.compound_denom

    linear = 0.0
    max_s = 0.0
    for i in range(k):
        w = norm_weights[i]
        if w > 0.0:
            s = scores[i]
            linear += w * s
            if s > max_s:
                max_s = s

    if max_s <= 0.0:
        bottleneck = 0.0
        z = 0.0
    else:
        z = 0.0
        for i in range(k):
            w = norm_weights[i]
            if w > 0.0 and scores[i] > 0.0:
                z += w * ((scores[i] / max_s) ** p_norm)
        bottleneck = max_s * (math.sqrt(math.sqrt(z)) if p_norm == 4.0 else (z ** (1.0 / p_norm))) if z > 0.0 else 0.0

    base = (1.0 - lam) * linear + lam * bottleneck

    # Compound traps
    q_surv = 1.0
    trap_data: list[tuple[int, int, float, float, float, float]] = []
    for trap in cspec.traps:
        ia, ib = trap.idx_a, trap.idx_b
        if not (active_mask[ia] and active_mask[ib]):
            continue
        sa, sb = scores[ia], scores[ib]
        if sa > threshold and sb > threshold:
            ua = (sa - threshold) / denom
            ub = (sb - threshold) / denom
            intensity = ua * ub
            factor = 1.0 - trap.gamma * intensity
            q_surv *= factor
            trap_data.append((ia, ib, trap.gamma, ua, ub, factor))

    psi = 1.0 - q_surv
    uplift = (100.0 - base) * psi
    nis = max(0.0, min(100.0, base + uplift))

    # Exact partial derivatives d(B)/d(S_i) and d(B)/d(w_i)
    d_b_ds = [0.0] * k
    d_b_dw = [0.0] * k
    z_pow = (z ** ((1.0 - p_norm) / p_norm)) if z > 0.0 else 0.0

    for i in range(k):
        w = norm_weights[i]
        s = scores[i]
        if w > 0.0:
            if max_s > 0.0 and s > 0.0:
                r = s / max_s
                dm_ds = w * (r ** (p_norm - 1.0)) * z_pow
                dm_dw = (max_s / p_norm) * z_pow * (r ** p_norm)
            else:
                dm_ds = 0.0
                dm_dw = 0.0
            d_b_ds[i] = (1.0 - lam) * w + lam * dm_ds
            d_b_dw[i] = (1.0 - lam) * s + lam * dm_dw
        elif active_mask[i]:
            # Derivative w.r.t. w_i even at w_i = 0
            if max_s > 0.0 and s > 0.0:
                r = s / max_s
                dm_dw = (max_s / p_norm) * z_pow * (r ** p_norm)
            else:
                dm_dw = 0.0
            d_b_dw[i] = (1.0 - lam) * s + lam * dm_dw

    # Exact partial derivatives d(Psi)/d(S_i)
    d_psi_ds = [0.0] * k
    for ia, ib, gamma, ua, ub, factor in trap_data:
        coeff = q_surv * (gamma / factor) / denom
        d_psi_ds[ia] += coeff * ub
        d_psi_ds[ib] += coeff * ua

    headroom = 100.0 - base
    d_nis_ds = [q_surv * d_b_ds[i] + headroom * d_psi_ds[i] for i in range(k)]
    d_nis_dw = [q_surv * d_b_dw[i] for i in range(k)]

    return nis, linear, bottleneck, base, uplift, d_nis_ds, d_nis_dw


def compute_shapley_attribution(
    pillar_scores: Sequence[float],
    norm_weights: Sequence[float],
    active_mask: Sequence[bool],
    cspec: CompiledSpec,
) -> tuple[tuple[ShapleyPillarAttribution, ...], float]:
    """Exact O(2^K * K) Cooperative Shapley Value decomposition over observed pillars.

    Satisfies:
      - Efficiency: sum_i shapley_points_i == NIS_obs (error < 1e-12)
      - Null-player: S_i == 0 => shapley_points_i == 0
      - Linearity: shapley_points == linear_share + bottleneck_share + trap_share
    """
    active_indices = [i for i, ok in enumerate(active_mask) if ok and norm_weights[i] > 0.0]
    m = len(active_indices)
    if m == 0:
        return (), 0.0

    p_norm = cspec.p_norm
    lam = cspec.lam
    threshold = cspec.compound_threshold
    denom = cspec.compound_denom

    # Pre-index active traps within active_indices bitspace (0..m-1)
    pos_map = {orig_i: bit_pos for bit_pos, orig_i in enumerate(active_indices)}
    local_traps: list[tuple[int, int, float, float]] = []
    for trap in cspec.traps:
        if trap.idx_a in pos_map and trap.idx_b in pos_map:
            sa = pillar_scores[trap.idx_a]
            sb = pillar_scores[trap.idx_b]
            if sa > threshold and sb > threshold:
                u = ((sa - threshold) / denom) * ((sb - threshold) / denom)
                local_traps.append(
                    (1 << pos_map[trap.idx_a], 1 << pos_map[trap.idx_b], trap.gamma * u, u)
                )

    w_loc = [norm_weights[i] for i in active_indices]
    s_loc = [pillar_scores[i] for i in active_indices]
    is_p4 = p_norm == 4.0
    ws_lin = [w_loc[j] * s_loc[j] for j in range(m)]
    if is_p4:
        ws_pow = [w_loc[j] * (s_loc[j] * s_loc[j]) * (s_loc[j] * s_loc[j]) for j in range(m)]
    else:
        ws_pow = [w_loc[j] * (s_loc[j] ** p_norm) for j in range(m)]

    num_masks = 1 << m
    v_total = [0.0] * num_masks
    v_base = [0.0] * num_masks
    lin_acc = [0.0] * num_masks
    pow_acc = [0.0] * num_masks

    use_static = m <= 6
    popcount = _POPCOUNT_64 if use_static else tuple(bin(mask).count("1") for mask in range(num_masks))
    one_minus_lam = 1.0 - lam
    inv_p = 1.0 / p_norm
    sqrt = math.sqrt

    for mask in range(1, num_masks):
        if use_static:
            bit = _LSB_BIT_64[mask]
            prev = _PREV_MASK_64[mask]
        else:
            lsb = mask & -mask
            bit = lsb.bit_length() - 1
            prev = mask ^ lsb
        lin_v = lin_acc[prev] + ws_lin[bit]
        pow_v = pow_acc[prev] + ws_pow[bit]
        lin_acc[mask] = lin_v
        pow_acc[mask] = pow_v

        if pow_v > 0.0:
            bot_v = sqrt(sqrt(pow_v)) if is_p4 else (pow_v ** inv_p)
        else:
            bot_v = 0.0
        base_v = one_minus_lam * lin_v + lam * bot_v
        v_base[mask] = base_v

        if local_traps:
            q_surv = 1.0
            for ba, bb, gu, _ in local_traps:
                if (mask & ba) and (mask & bb):
                    q_surv *= (1.0 - gu)
            v_total[mask] = base_v + (100.0 - base_v) * (1.0 - q_surv)
        else:
            v_total[mask] = base_v

    full_nis = v_total[num_masks - 1]
    coal_w = _COAL_W_BY_M[m]

    attributions: list[ShapleyPillarAttribution] = []
    phi_sum = 0.0

    for j, orig_i in enumerate(active_indices):
        bit_mask = 1 << j
        phi_tot = 0.0
        phi_b = 0.0
        for mask in range(num_masks):
            if mask & bit_mask:
                continue
            w_c = coal_w[popcount[mask]]
            with_j = mask | bit_mask
            phi_tot += w_c * (v_total[with_j] - v_total[mask])
            phi_b += w_c * (v_base[with_j] - v_base[mask])

        lin_share = (1.0 - lam) * ws_lin[j]
        bot_share = phi_b - lin_share
        trap_share = phi_tot - phi_b
        phi_sum += phi_tot

        cp = cspec.pillars[orig_i]
        share_pct = (phi_tot / full_nis * 100.0) if full_nis > 1e-12 else 0.0
        attributions.append(
            ShapleyPillarAttribution(
                pillar_id=cp.id,
                pillar_name=cp.name,
                pillar_score=round(pillar_scores[orig_i], 6),
                weight=round(norm_weights[orig_i], 6),
                shapley_points=round(phi_tot, 6),
                share_of_nis_pct=round(share_pct, 4),
                linear_share=round(lin_share, 6),
                bottleneck_share=round(bot_share, 6),
                trap_share=round(trap_share, 6),
            )
        )

    attributions.sort(key=lambda a: (-a.shapley_points, a.pillar_id))
    efficiency_err = abs(full_nis - phi_sum)
    return tuple(attributions), efficiency_err


def _pillar_score_from_accum(
    sub_obs_sum: float,
    sub_obs_pow: float,
    sub_obs_weight: float,
    sub_p: float,
    sub_lam: float,
) -> float:
    if sub_obs_weight <= 0.0:
        return 0.0
    obs_lin = sub_obs_sum / sub_obs_weight
    obs_m = ((sub_obs_pow / sub_obs_weight) ** (1.0 / sub_p)) if sub_obs_pow > 0.0 else 0.0
    val = (1.0 - sub_lam) * obs_lin + sub_lam * obs_m
    return 0.0 if val < 0.0 else (100.0 if val > 100.0 else val)


def _pillar_minmax_from_accum(
    sub_obs_sum: float,
    sub_obs_pow: float,
    sub_obs_weight: float,
    sub_p: float,
    sub_lam: float,
) -> tuple[float, float]:
    missing_w = max(0.0, 1.0 - sub_obs_weight)
    min_lin = sub_obs_sum
    min_m = (sub_obs_pow ** (1.0 / sub_p)) if sub_obs_pow > 0.0 else 0.0
    p_min = (1.0 - sub_lam) * min_lin + sub_lam * min_m

    max_lin = sub_obs_sum + missing_w * 100.0
    max_pow = sub_obs_pow + missing_w * (100.0 ** sub_p)
    max_m = (max_pow ** (1.0 / sub_p)) if max_pow > 0.0 else 0.0
    p_max = (1.0 - sub_lam) * max_lin + sub_lam * max_m
    return (
        0.0 if p_min < 0.0 else (100.0 if p_min > 100.0 else p_min),
        0.0 if p_max < 0.0 else (100.0 if p_max > 100.0 else p_max),
    )


def _fast_composite_nis(
    scores: Sequence[float],
    weights: Sequence[float],
    active_mask: Sequence[bool] | None,
    cspec: CompiledSpec,
) -> float:
    k = len(scores)
    w_sum = 0.0
    for i in range(k):
        if weights[i] > 0.0 and (active_mask is None or active_mask[i]):
            w_sum += weights[i]
    if w_sum <= 0.0:
        return 0.0
    inv_w = 1.0 / w_sum

    p_norm = cspec.p_norm
    lam = cspec.lam
    threshold = cspec.compound_threshold
    denom = cspec.compound_denom

    linear = 0.0
    mp_inner = 0.0
    for i in range(k):
        w = weights[i]
        if w > 0.0 and (active_mask is None or active_mask[i]):
            nw = w * inv_w
            s = scores[i]
            linear += nw * s
            if s > 0.0:
                mp_inner += nw * (s ** p_norm)

    bottleneck = (mp_inner ** (1.0 / p_norm)) if mp_inner > 0.0 else 0.0
    base = (1.0 - lam) * linear + lam * bottleneck

    q_surv = 1.0
    for trap in cspec.traps:
        ia, ib = trap.idx_a, trap.idx_b
        if active_mask is not None and not (active_mask[ia] and active_mask[ib]):
            continue
        sa, sb = scores[ia], scores[ib]
        if sa > threshold and sb > threshold:
            q_surv *= 1.0 - trap.gamma * ((sa - threshold) / denom) * ((sb - threshold) / denom)

    nis = base + (100.0 - base) * (1.0 - q_surv)
    return 0.0 if nis < 0.0 else (100.0 if nis > 100.0 else nis)


def _band_id_fast(cspec: CompiledSpec, score: float) -> str:
    for bid, _, _, lo, hi in cspec.severity_bands:
        if lo <= score < hi:
            return bid
    return cspec.severity_bands[-1][0]


def explain_nis(
    inputs: Mapping[str, float | int | None],
    *,
    market_profile: str = "default",
    custom_weights: Mapping[str, float] | None = None,
    target_nis: float = 25.0,
    max_roadmap_steps: int = 8,
    spec: dict[str, Any] | None = None,
) -> NISExplanation:
    """Compute complete analytical explanation: Shapley, gradients, sequential roadmap, synergy pairs, EVOI."""
    from .engine import _resolve_weights_tuple, _sanitize_inputs
    from .spec_loader import compile_spec

    cspec = compile_spec(spec, validate=True) if spec is not None else get_compiled_spec()
    _, weights = _resolve_weights_tuple(cspec, market_profile, custom_weights)
    clean_inputs, _ = _sanitize_inputs(inputs, cspec, strict_bounds=False)

    exp_key: tuple[Any, ...] | None = None
    if spec is None and custom_weights is None:
        exp_key = (market_profile, float(target_nis), int(max_roadmap_steps), tuple(sorted(clean_inputs.items())))
        hit = _EXPLAIN_CACHE.get(exp_key)
        if hit is not None:
            _EXPLAIN_CACHE.move_to_end(exp_key)
            return hit

    k = len(cspec.pillars)
    sub_p = cspec.sub_p
    sub_lam = cspec.sub_lam

    # Accumulate per-pillar state
    p_sum = [0.0] * k
    p_pow = [0.0] * k
    p_w = [0.0] * k
    p_obs = [False] * k
    obs_scores = [0.0] * k
    min_scores = [0.0] * k
    max_scores = [100.0] * k

    sub_sev: dict[str, float] = {}
    sub_slope: dict[str, float] = {}
    unobserved_subs: list[CompiledSubfactor] = []

    for cp in cspec.pillars:
        i = cp.idx
        for cs in cp.subfactors:
            if cs.id in clean_inputs:
                val = clean_inputs[cs.id]
                sev, slope = eval_piecewise_and_slope(val, cs.breakpoints)
                sub_sev[cs.id] = sev
                sub_slope[cs.id] = slope
                p_w[i] += cs.weight
                p_sum[i] += cs.weight * sev
                if sev > 0.0:
                    p_pow[i] += cs.weight * (sev ** sub_p)
            else:
                unobserved_subs.append(cs)
        if p_w[i] > 0.0:
            p_obs[i] = True
            obs_scores[i] = _pillar_score_from_accum(p_sum[i], p_pow[i], p_w[i], sub_p, sub_lam)
            min_scores[i], max_scores[i] = _pillar_minmax_from_accum(p_sum[i], p_pow[i], p_w[i], sub_p, sub_lam)
        else:
            p_obs[i] = False
            obs_scores[i] = 0.0
            min_scores[i] = 0.0
            max_scores[i] = 100.0

    nis_min = _fast_composite_nis(min_scores, weights, None, cspec)
    nis_max = _fast_composite_nis(max_scores, weights, None, cspec)
    cur_width = max(0.0, nis_max - nis_min)

    # 1. Next-Best Measurements (EVOI interval shrinkage) — works even when 0 observed!
    evoi_list: list[MeasurementGain] = []
    if cur_width > 1e-12:
        for cs in unobserved_subs:
            i = cs.pillar_idx
            sw = cs.weight
            widths: list[float] = []
            for hypothetical_sev in (0.0, 50.0, 100.0):
                n_w = p_w[i] + sw
                n_sum = p_sum[i] + sw * hypothetical_sev
                n_pow = p_pow[i] + (sw * (hypothetical_sev ** sub_p) if hypothetical_sev > 0.0 else 0.0)
                pmi, pma = _pillar_minmax_from_accum(n_sum, n_pow, n_w, sub_p, sub_lam)
                old_mi, old_ma = min_scores[i], max_scores[i]
                min_scores[i], max_scores[i] = pmi, pma
                c_min = _fast_composite_nis(min_scores, weights, None, cspec)
                c_max = _fast_composite_nis(max_scores, weights, None, cspec)
                min_scores[i], max_scores[i] = old_mi, old_ma
                widths.append(max(0.0, c_max - c_min))

            reds = [max(0.0, cur_width - w_val) for w_val in widths]
            cp = cspec.pillars[i]
            evoi_list.append(
                MeasurementGain(
                    subfactor_id=cs.id,
                    pillar_id=cp.id,
                    pillar_name=cp.name,
                    subfactor_name=cs.name,
                    pillar_weight=round(weights[i], 6),
                    subfactor_weight=round(sw, 6),
                    current_width=round(cur_width, 6),
                    expected_width_reduction=round(sum(reds) / 3.0, 6),
                    minimax_width_reduction=round(min(reds), 6),
                    max_width_reduction=round(max(reds), 6),
                    width_if_healthy=round(widths[0], 6),
                    width_if_moderate=round(widths[1], 6),
                    width_if_severe=round(widths[2], 6),
                )
            )
        evoi_list.sort(
            key=lambda g: (-g.expected_width_reduction, -g.minimax_width_reduction, g.subfactor_id)
        )

    if not any(p_obs):
        return NISExplanation(
            nis=None,
            nis_min=round(nis_min, 6),
            nis_max=round(nis_max, 6),
            uncertainty_width=round(cur_width, 6),
            shapley_attributions=(),
            shapley_efficiency_error=0.0,
            pillar_gradients={},
            weight_gradients={},
            subfactor_sensitivities=(),
            remediation_plan_impact=(),
            remediation_plan_roi=(),
            synergy_pairs=(),
            next_best_measurements=tuple(evoi_list),
        )

    w_obs_sum = sum(weights[i] for i in range(k) if p_obs[i])
    norm_w = [(weights[i] / w_obs_sum if p_obs[i] else 0.0) for i in range(k)]

    # 2. Exact Analytical Gradients
    nis_val, _, _, _, _, d_nis_ds, d_nis_dw = composite_value_and_gradients(
        obs_scores, norm_w, p_obs, cspec
    )
    pillar_grads = {cspec.pillars[i].id: round(d_nis_ds[i], 8) for i in range(k) if p_obs[i]}
    weight_grads = {cspec.pillars[i].id: round(d_nis_dw[i], 8) for i in range(k) if p_obs[i]}

    # 3. Exact Subfactor Sensitivities (chain rule)
    sensitivities: list[SubfactorSensitivity] = []
    for cp in cspec.pillars:
        i = cp.idx
        if not p_obs[i]:
            continue
        inv_pw = 1.0 / p_w[i]
        m_sub = ((p_pow[i] * inv_pw) ** (1.0 / sub_p)) if p_pow[i] > 0.0 else 0.0
        for cs in cp.subfactors:
            if cs.id not in sub_sev:
                continue
            sev = sub_sev[cs.id]
            u_norm = cs.weight * inv_pw
            if m_sub > 0.0 and sev > 0.0:
                d_s_d_sub = (1.0 - sub_lam) * u_norm + sub_lam * u_norm * ((sev / m_sub) ** (sub_p - 1.0))
            else:
                d_s_d_sub = (1.0 - sub_lam) * u_norm
            d_nis_d_sub = d_nis_ds[i] * d_s_d_sub
            d_nis_d_x = d_nis_d_sub * sub_slope[cs.id]
            sensitivities.append(
                SubfactorSensitivity(
                    subfactor_id=cs.id,
                    pillar_id=cp.id,
                    subfactor_name=cs.name,
                    value=clean_inputs[cs.id],
                    severity=round(sev, 6),
                    unit=cs.unit,
                    d_nis_d_severity=round(d_nis_d_sub, 8),
                    d_nis_d_input=round(d_nis_d_x, 8),
                    d_nis_d_pillar=round(d_nis_ds[i], 8),
                )
            )
    sensitivities.sort(key=lambda s: (-abs(s.d_nis_d_severity), s.subfactor_id))

    # 4. Exact Cooperative Shapley Attribution
    shapley_attrs, shapley_err = compute_shapley_attribution(obs_scores, norm_w, p_obs, cspec)

    # 5. Optimal Sequential Remediation Roadmaps (impact-first & effort-ROI-first)
    def _build_greedy_roadmap(mode: str) -> tuple[RemediationStep, ...]:
        cur_sum = list(p_sum)
        cur_pow = list(p_pow)
        cur_scores = list(obs_scores)
        cur_nis = nis_val
        remaining = {
            sid: sub_sev[sid]
            for sid in sub_sev
            if sub_sev[sid] > 1e-9
        }
        steps: list[RemediationStep] = []
        cum_delta = 0.0

        for step_num in range(1, max_roadmap_steps + 1):
            if not remaining or cur_nis <= target_nis:
                break
            best_choice: tuple[float, float, str, float, float] | None = None
            for sid, sev in remaining.items():
                cs = cspec.subfactor_index[sid]
                i = cs.pillar_idx
                sw = cs.weight
                new_sum = max(0.0, cur_sum[i] - sw * sev)
                new_pow = max(0.0, cur_pow[i] - sw * (sev ** sub_p))
                old_s = cur_scores[i]
                cur_scores[i] = _pillar_score_from_accum(new_sum, new_pow, p_w[i], sub_p, sub_lam)
                cand_nis = _fast_composite_nis(cur_scores, weights, p_obs, cspec)
                cur_scores[i] = old_s

                delta = max(0.0, cur_nis - cand_nis)
                cost = EFFORT_COST[cs.effort_tier]
                metric = delta if mode == "impact" else (delta / cost)
                cand = (metric, delta, sid, cand_nis, cost)
                if best_choice is None or cand[0] > best_choice[0] + 1e-12 or (
                    abs(cand[0] - best_choice[0]) <= 1e-12
                    and (
                        cand[1] > best_choice[1] + 1e-12
                        or (abs(cand[1] - best_choice[1]) <= 1e-12 and cand[2] < best_choice[2])
                    )
                ):
                    best_choice = cand

            if best_choice is None or best_choice[1] <= 1e-9:
                break
            _, delta, sid, next_nis, cost = best_choice
            cs = cspec.subfactor_index[sid]
            i = cs.pillar_idx
            sev = remaining.pop(sid)
            cur_sum[i] = max(0.0, cur_sum[i] - cs.weight * sev)
            cur_pow[i] = max(0.0, cur_pow[i] - cs.weight * (sev ** sub_p))
            cur_scores[i] = _pillar_score_from_accum(cur_sum[i], cur_pow[i], p_w[i], sub_p, sub_lam)
            cur_nis = next_nis
            cum_delta += delta

            steps.append(
                RemediationStep(
                    step=step_num,
                    subfactor_id=sid,
                    pillar_id=cs.pillar_id,
                    subfactor_name=cs.name,
                    effort_tier=cs.effort_tier,
                    effort_cost=cost,
                    current_value=clean_inputs[sid],
                    target_value=cs.healthy_target,
                    marginal_delta_nis=round(delta, 6),
                    cumulative_delta_nis=round(cum_delta, 6),
                    projected_nis=round(cur_nis, 6),
                    projected_band=_band_id_fast(cspec, cur_nis),
                    roi_points_per_effort=round(delta / cost, 6),
                )
            )
        return tuple(steps)

    plan_impact = _build_greedy_roadmap("impact")
    plan_roi = _build_greedy_roadmap("roi")

    # 6. Exact Pairwise Synergy Detector (top 8 actionable subfactors -> up to 28 O(1) pairs)
    actionable = [sid for sid, sev in sub_sev.items() if sev > 1e-9]
    single_deltas: dict[str, float] = {}
    for sid in actionable:
        cs = cspec.subfactor_index[sid]
        i = cs.pillar_idx
        sev = sub_sev[sid]
        old_s = obs_scores[i]
        obs_scores[i] = _pillar_score_from_accum(
            max(0.0, p_sum[i] - cs.weight * sev),
            max(0.0, p_pow[i] - cs.weight * (sev ** sub_p)),
            p_w[i],
            sub_p,
            sub_lam,
        )
        single_deltas[sid] = max(0.0, nis_val - _fast_composite_nis(obs_scores, weights, p_obs, cspec))
        obs_scores[i] = old_s

    top_ids = sorted(actionable, key=lambda s: (-single_deltas[s], s))[:8]
    synergy_pairs: list[SynergyPair] = []
    for idx_a in range(len(top_ids)):
        for idx_b in range(idx_a + 1, len(top_ids)):
            sa_id, sb_id = top_ids[idx_a], top_ids[idx_b]
            csa, csb = cspec.subfactor_index[sa_id], cspec.subfactor_index[sb_id]
            ia, ib = csa.pillar_idx, csb.pillar_idx
            seva, sevb = sub_sev[sa_id], sub_sev[sb_id]

            old_a, old_b = obs_scores[ia], obs_scores[ib]
            if ia == ib:
                obs_scores[ia] = _pillar_score_from_accum(
                    max(0.0, p_sum[ia] - csa.weight * seva - csb.weight * sevb),
                    max(0.0, p_pow[ia] - csa.weight * (seva ** sub_p) - csb.weight * (sevb ** sub_p)),
                    p_w[ia],
                    sub_p,
                    sub_lam,
                )
            else:
                obs_scores[ia] = _pillar_score_from_accum(
                    max(0.0, p_sum[ia] - csa.weight * seva),
                    max(0.0, p_pow[ia] - csa.weight * (seva ** sub_p)),
                    p_w[ia],
                    sub_p,
                    sub_lam,
                )
                obs_scores[ib] = _pillar_score_from_accum(
                    max(0.0, p_sum[ib] - csb.weight * sevb),
                    max(0.0, p_pow[ib] - csb.weight * (sevb ** sub_p)),
                    p_w[ib],
                    sub_p,
                    sub_lam,
                )

            joint_delta = max(0.0, nis_val - _fast_composite_nis(obs_scores, weights, p_obs, cspec))
            obs_scores[ia] = old_a
            obs_scores[ib] = old_b

            bonus = joint_delta - (single_deltas[sa_id] + single_deltas[sb_id])
            if abs(bonus) >= 0.05:
                synergy_pairs.append(
                    SynergyPair(
                        subfactor_a=sa_id,
                        subfactor_b=sb_id,
                        delta_a=round(single_deltas[sa_id], 6),
                        delta_b=round(single_deltas[sb_id], 6),
                        joint_delta=round(joint_delta, 6),
                        synergy_bonus=round(bonus, 6),
                        kind="super_additive" if bonus > 0.0 else "redundant",
                    )
                )

    synergy_pairs.sort(key=lambda sp: (-sp.synergy_bonus, sp.subfactor_a, sp.subfactor_b))

    exp_obj = NISExplanation(
        nis=round(nis_val, 6),
        nis_min=round(nis_min, 6),
        nis_max=round(nis_max, 6),
        uncertainty_width=round(cur_width, 6),
        shapley_attributions=shapley_attrs,
        shapley_efficiency_error=shapley_err,
        pillar_gradients=pillar_grads,
        weight_gradients=weight_grads,
        subfactor_sensitivities=tuple(sensitivities),
        remediation_plan_impact=plan_impact,
        remediation_plan_roi=plan_roi,
        synergy_pairs=tuple(synergy_pairs),
        next_best_measurements=tuple(evoi_list),
    )
    if exp_key is not None:
        _EXPLAIN_CACHE[exp_key] = exp_obj
        if len(_EXPLAIN_CACHE) > _ANALYTICS_CACHE_MAX:
            _EXPLAIN_CACHE.popitem(last=False)
    return exp_obj


def score_numeric_batch(
    records: Sequence[Mapping[str, float | int | None]],
    *,
    market_profile: str = "default",
    custom_weights: Mapping[str, float] | None = None,
    spec: dict[str, Any] | None = None,
) -> list[tuple[float | None, float, float]]:
    """Zero-allocation high-throughput batch scorer returning (nis, nis_min, nis_max) tuples.

    Eliminates per-listing dataclass instantiation overhead for large-scale portfolio
    screening, Monte Carlo sensitivity sweeps, and hyperparameter grids while preserving
    exact parity with `evaluate_nis`.
    """
    from .engine import _aggregate_composite_fast, _resolve_weights_tuple, canonical_round, eval_piecewise
    from .spec_loader import compile_spec

    cspec = compile_spec(spec, validate=True) if spec is not None else get_compiled_spec()
    _, weights = _resolve_weights_tuple(cspec, market_profile, custom_weights)

    k = len(cspec.pillars)
    sub_p = cspec.sub_p
    sub_lam = cspec.sub_lam
    one_minus_sub = 1.0 - sub_lam
    is_sub_p4 = sub_p == 4.0
    pow100 = 100.0 ** sub_p
    sqrt = math.sqrt
    pillars = cspec.pillars

    out: list[tuple[float | None, float, float]] = []
    obs_scores = [0.0] * k
    min_scores = [0.0] * k
    max_scores = [100.0] * k
    obs_mask = [False] * k

    for rec in records:
        any_obs = False
        for i in range(k):
            cp = pillars[i]
            s_w = 0.0
            s_sum = 0.0
            s_pow = 0.0
            for cs in cp.subfactors:
                raw_val = rec.get(cs.id)
                if raw_val is None or raw_val == "":
                    continue
                if isinstance(raw_val, bool):
                    raise TypeError(f"Boolean value not allowed for '{cs.id}'")
                sev = eval_piecewise(raw_val, cs.breakpoints)
                sw = cs.weight
                s_w += sw
                s_sum += sw * sev
                if sev > 0.0:
                    if is_sub_p4:
                        s2 = sev * sev
                        s_pow += sw * s2 * s2
                    else:
                        s_pow += sw * (sev ** sub_p)

            if s_w > 0.0:
                any_obs = True
                obs_mask[i] = True
                obs_lin = s_sum / s_w
                if s_pow > 0.0:
                    ratio = s_pow / s_w
                    obs_m = sqrt(sqrt(ratio)) if is_sub_p4 else (ratio ** (1.0 / sub_p))
                    min_m = sqrt(sqrt(s_pow)) if is_sub_p4 else (s_pow ** (1.0 / sub_p))
                else:
                    obs_m = 0.0
                    min_m = 0.0
                p_obs = one_minus_sub * obs_lin + sub_lam * obs_m
                p_min = one_minus_sub * s_sum + sub_lam * min_m
                miss_w = 1.0 - s_w
                if miss_w < 0.0:
                    miss_w = 0.0
                max_pow = s_pow + miss_w * pow100
                max_m = (sqrt(sqrt(max_pow)) if is_sub_p4 else (max_pow ** (1.0 / sub_p))) if max_pow > 0.0 else 0.0
                p_max = one_minus_sub * (s_sum + miss_w * 100.0) + sub_lam * max_m
                obs_scores[i] = 0.0 if p_obs < 0.0 else (100.0 if p_obs > 100.0 else p_obs)
                min_scores[i] = 0.0 if p_min < 0.0 else (100.0 if p_min > 100.0 else p_min)
                max_scores[i] = 0.0 if p_max < 0.0 else (100.0 if p_max > 100.0 else p_max)
            else:
                obs_mask[i] = False
                obs_scores[i] = 0.0
                min_scores[i] = 0.0
                max_scores[i] = 100.0

        n_min = _aggregate_composite_fast(min_scores, weights, cspec, None, collect_traps=False)[0]
        n_max = _aggregate_composite_fast(max_scores, weights, cspec, None, collect_traps=False)[0]
        if any_obs:
            n_obs = _aggregate_composite_fast(obs_scores, weights, cspec, obs_mask, collect_traps=False)[0]
            out.append((canonical_round(n_obs, 6), canonical_round(n_min, 6), canonical_round(n_max, 6)))
        else:
            out.append((None, canonical_round(n_min, 6), canonical_round(n_max, 6)))

    return out


def stress_test_listing(
    inputs: Mapping[str, float | int | None],
    *,
    market_profile: str = "default",
    custom_weights: Mapping[str, float] | None = None,
    spec: dict[str, Any] | None = None,
) -> tuple[StressScenario, ...]:
    """Run 5 standardized STR operational shock scenarios to measure listing fragility & trap tipping risk."""
    from .engine import evaluate_nis

    stress_key: tuple[Any, ...] | None = None
    if spec is None and custom_weights is None:
        stress_key = (market_profile, tuple(sorted((str(k), v) for k, v in inputs.items() if v is not None)))
        s_hit = _STRESS_CACHE.get(stress_key)
        if s_hit is not None:
            _STRESS_CACHE.move_to_end(stress_key)
            return s_hit

    base = evaluate_nis(
        inputs,
        market_profile=market_profile,
        custom_weights=custom_weights,
        compute_fixes=False,
        compute_shapley=False,
        spec=spec,
    )
    base_traps = {t.id for t in base.active_traps}
    base_clean = {
        sr.id: sr.value
        for pr in base.pillars
        for sr in pr.subfactors
        if sr.observed and sr.value is not None
    }

    shocks: list[tuple[str, str, dict[str, float]]] = [
        (
            "adr_overprice_shock_+15pp",
            "ADR Drift +15pp Above Comps",
            {"adr_vs_comp_pct": base_clean.get("adr_vs_comp_pct", 0.0) + 15.0},
        ),
        (
            "adr_underprice_shock_-15pp",
            "ADR Underpricing Shock -15pp vs Comps",
            {"adr_vs_comp_pct": base_clean.get("adr_vs_comp_pct", 0.0) - 15.0},
        ),
        (
            "one_bad_review_shock",
            "One Recent <=3-Star Review (-0.12 Rating)",
            {
                "overall_rating": max(1.0, base_clean.get("overall_rating", 4.92) - 0.12),
                "recent_low_review_count_90d": base_clean.get("recent_low_review_count_90d", 0.0) + 1.0,
            },
        ),
        (
            "min_stay_tighten_+2n",
            "Tighten Minimum Stay by +2 Nights",
            {"min_stay_excess_nights": base_clean.get("min_stay_excess_nights", 0.0) + 2.0},
        ),
        (
            "cleaning_fee_hike_+10pp",
            "Cleaning Fee Share Hike +10pp",
            {"cleaning_fee_share_pct": base_clean.get("cleaning_fee_share_pct", 10.0) + 10.0},
        ),
    ]

    scenarios: list[StressScenario] = []
    for sid, label, muts in shocks:
        mutated = dict(inputs)
        mutated.update(muts)
        sr = evaluate_nis(
            mutated,
            market_profile=market_profile,
            custom_weights=custom_weights,
            compute_fixes=False,
            compute_shapley=False,
            spec=spec,
        )
        new_traps = tuple(sorted(t.id for t in sr.active_traps if t.id not in base_traps))
        delta = (
            round((sr.nis - base.nis), 6)
            if (sr.nis is not None and base.nis is not None)
            else 0.0
        )
        scenarios.append(
            StressScenario(
                id=sid,
                label=label,
                mutations={k: round(v, 4) for k, v in muts.items()},
                baseline_nis=base.nis,
                stressed_nis=sr.nis,
                delta_nis=delta,
                band_before=base.severity_band,
                band_after=sr.severity_band,
                new_traps_triggered=new_traps,
            )
        )
    scenarios.sort(key=lambda sc: (-sc.delta_nis, sc.id))
    out_sc = tuple(scenarios)
    if stress_key is not None:
        _STRESS_CACHE[stress_key] = out_sc
        if len(_STRESS_CACHE) > _ANALYTICS_CACHE_MAX:
            _STRESS_CACHE.popitem(last=False)
    return out_sc
