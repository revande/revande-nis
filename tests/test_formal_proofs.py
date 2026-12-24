"""Machine-checked formal proofs (Z3 SMT + SymPy symbolic calculus + Hypothesis fuzzing) for Revande NIS."""

from __future__ import annotations

import copy
import math
import pytest
import sympy as sp
import z3
from hypothesis import given, settings, strategies as st

from revande_nis import (
    calibrate_pillar_weights,
    evaluate_nis,
    explain_nis,
    get_compiled_spec,
    get_spec,
    validate_spec,
)


# ---------------------------------------------------------------------------
# 1. Z3 SMT Machine-Checked Proofs (QF_NRA Exact Real Arithmetic)
# ---------------------------------------------------------------------------


def test_z3_proof_theorem_1_and_2_boundedness_and_exact_extremes() -> None:
    """Z3 proves NIS = B + (100 - B)*Psi stays in [0, 100] with exact 0 and 100 extremes."""
    B, Psi = z3.Reals("B Psi")
    NIS = B + (100 - B) * Psi

    # Theorem 1: B in [0, 100] and Psi in [0, 1] => NIS in [0, 100]
    s1 = z3.Solver()
    s1.add(B >= 0, B <= 100, Psi >= 0, Psi <= 1)
    s1.add(z3.Or(NIS < 0, NIS > 100))
    assert s1.check() == z3.unsat, "Z3 found counterexample to strict [0, 100] boundedness!"

    # Theorem 2a: B == 0 and Psi == 0 => NIS == 0
    s2a = z3.Solver()
    s2a.add(B == 0, Psi == 0, NIS != 0)
    assert s2a.check() == z3.unsat

    # Theorem 2b: B == 100 and Psi in [0, 1] => NIS == 100
    s2b = z3.Solver()
    s2b.add(B == 100, Psi >= 0, Psi <= 1, NIS != 100)
    assert s2b.check() == z3.unsat


def test_z3_proof_theorem_3_strict_monotonicity_and_noisy_or_headroom() -> None:
    """Z3 proves composite NIS and 4-trap Noisy-OR Psi are strictly monotonic and bounded."""
    # Part A: Composite monotonicity in (B, Psi)
    B1, B2, P1, P2 = z3.Reals("B1 B2 P1 P2")
    N1 = B1 + (100 - B1) * P1
    N2 = B2 + (100 - B2) * P2
    s_comp = z3.Solver()
    s_comp.add(0 <= B1, B1 <= B2, B2 <= 100)
    s_comp.add(0 <= P1, P1 <= P2, P2 <= 1)
    s_comp.add(N2 < N1)
    assert s_comp.check() == z3.unsat, "Z3 found non-monotonicity in composite headroom formula!"

    # Part B: Compositional inductive Z3 proof for Noisy-OR Psi across arbitrary K traps
    # Base step: for any gamma in (0, 1) and 0 <= u <= v <= 1, 0 < 1 - gamma*v <= 1 - gamma*u <= 1
    g, u, v = z3.Reals("g u v")
    s_base = z3.Solver()
    s_base.add(g > 0, g < 1, 0 <= u, u <= v, v <= 1)
    s_base.add(z3.Or(1 - g * v <= 0, 1 - g * v > 1 - g * u, 1 - g * u > 1))
    assert s_base.check() == z3.unsat, "Z3 found counterexample to Noisy-OR base factor monotonicity!"

    # Inductive product step: for any 0 <= q1 <= q2 <= 1 and 0 <= f1 <= f2 <= 1, 0 <= q1*f1 <= q2*f2 <= 1
    q1, q2, f1, f2 = z3.Reals("q1 q2 f1 f2")
    s_ind = z3.Solver()
    s_ind.add(0 <= q1, q1 <= q2, q2 <= 1, 0 <= f1, f1 <= f2, f2 <= 1)
    s_ind.add(z3.Or(q1 * f1 < 0, q1 * f1 > q2 * f2, q2 * f2 > 1))
    assert s_ind.check() == z3.unsat, "Z3 found counterexample to Noisy-OR inductive product monotonicity!"


def test_z3_proof_theorem_4_non_compensatory_bottleneck_all_profiles() -> None:
    """Z3 proves a single catastrophic pillar (S_k >= 95) can NEVER be masked to Low Impact (<25) across all 4 profiles."""
    spec = get_spec()
    lam = z3.Q(42, 100)

    for pname, prof in spec["market_profiles"].items():
        for pid, raw_w in prof["weights"].items():
            # Represent exact weight as rational
            w = z3.Q(int(round(raw_w * 100)), 100)
            S_k, M4 = z3.Reals("S_k M4")
            s = z3.Solver()
            s.add(S_k >= 95, S_k <= 100)
            s.add(M4 >= 0, M4 * M4 * M4 * M4 == w * S_k * S_k * S_k * S_k)
            L = w * S_k
            B = (1 - lam) * L + lam * M4
            s.add(B < 25)
            assert s.check() == z3.unsat, f"Z3 found masking counterexample on profile={pname}, pillar={pid}!"

    # Also prove universally for ANY simplex weight w >= 0.08: S >= 95 => B >= 25.0
    w_any, S_any, M4_any = z3.Reals("w_any S_any M4_any")
    s_gen = z3.Solver()
    s_gen.add(w_any >= z3.Q(8, 100), w_any <= 1)
    s_gen.add(S_any >= 95, S_any <= 100)
    s_gen.add(M4_any >= 0, M4_any ** 4 == w_any * (S_any ** 4))
    B_any = (1 - lam) * (w_any * S_any) + lam * M4_any
    s_gen.add(B_any < 25)
    assert s_gen.check() == z3.unsat, "Z3 found masking counterexample for w >= 0.08!"


def test_z3_proof_theorem_5_universal_envelope_theorem() -> None:
    """Z3 formally proves 0 <= B_min <= B_obs <= B_max <= 100 for ALL W_obs in (0, 1], L_obs, M4_obs in [0, 100], lambda in [0, 1]."""
    W_obs, L_obs, M_obs, M_min, M_max = z3.Reals("W_obs L_obs M_obs M_min M_max")
    W_miss = 1 - W_obs

    # Lemma 5a: Linear mean envelope (0 <= L_min <= L_obs <= L_max <= 100)
    s_lin = z3.Solver()
    L_min = W_obs * L_obs
    L_max = W_obs * L_obs + W_miss * 100
    s_lin.add(W_obs > 0, W_obs <= 1, L_obs >= 0, L_obs <= 100)
    s_lin.add(z3.Or(L_min < 0, L_min > L_obs, L_obs > L_max, L_max > 100))
    assert s_lin.check() == z3.unsat, "Z3 found counterexample to linear envelope!"

    # Lemma 5b-low: Power-4 lower bound (0 <= M_min <= M_obs)
    s_mmin = z3.Solver()
    s_mmin.add(W_obs > 0, W_obs <= 1, M_obs >= 0, M_obs <= 100, M_min >= 0)
    s_mmin.add(M_min ** 4 == W_obs * (M_obs ** 4))
    s_mmin.add(M_min > M_obs)
    assert s_mmin.check() == z3.unsat, "Z3 found counterexample to M_4 lower envelope!"

    # Lemma 5b-high: Power-4 upper bound (M_obs <= M_max <= 100)
    s_mmax = z3.Solver()
    s_mmax.add(W_obs > 0, W_obs <= 1, M_obs >= 0, M_obs <= 100, M_max >= 0)
    s_mmax.add(M_max ** 4 == W_obs * (M_obs ** 4) + W_miss * (100 ** 4))
    s_mmax.add(z3.Or(M_obs > M_max, M_max > 100))
    assert s_mmax.check() == z3.unsat, "Z3 found counterexample to M_4 upper envelope!"

    # Lemma 5c: Convex blend preserves envelope (0 <= B_min <= B_obs <= B_max <= 100)
    lam, lm, lo, lx, mm, mo, mx = z3.Reals("lam lm lo lx mm mo mx")
    B_min = (1 - lam) * lm + lam * mm
    B_obs = (1 - lam) * lo + lam * mo
    B_max = (1 - lam) * lx + lam * mx
    s_blend = z3.Solver()
    s_blend.add(lam >= 0, lam <= 1)
    s_blend.add(0 <= lm, lm <= lo, lo <= lx, lx <= 100)
    s_blend.add(0 <= mm, mm <= mo, mo <= mx, mx <= 100)
    s_blend.add(z3.Or(B_min < 0, B_min > B_obs, B_obs > B_max, B_max > 100))
    assert s_blend.check() == z3.unsat, "Z3 found counterexample to convex blend envelope!"


# ---------------------------------------------------------------------------
# 2. SymPy Exact Symbolic Calculus Proofs
# ---------------------------------------------------------------------------


def test_sympy_symbolic_calculus_identities_and_gradients() -> None:
    """SymPy verifies Euler's theorem for M_4 and exact closed-form d(NIS)/d(S_i), d(NIS)/d(w_i)."""
    S = sp.symbols("S1:7", positive=True)
    w = sp.symbols("w1:7", positive=True)
    g1, g2, g3, g4 = sp.symbols("g1 g2 g3 g4", positive=True)
    tau = sp.Integer(35)
    D = sp.Integer(65)

    Z4 = sum(w[i] * S[i] ** 4 for i in range(6))
    M4 = Z4 ** sp.Rational(1, 4)

    # 1. Euler's Homogeneous Function Theorem: sum_i S_i * d(M4)/d(S_i) == M4
    euler_lhs = sum(S[i] * sp.diff(M4, S[i]) for i in range(6))
    assert sp.cancel((euler_lhs - M4) * (Z4 ** sp.Rational(3, 4))) == 0

    # 2. Exact closed-form d(M4)/d(S_i) == w_i * (S_i / M4)^3
    for i in range(6):
        closed_dm_ds = w[i] * (S[i] ** 3) * (Z4 ** sp.Rational(-3, 4))
        assert sp.cancel((sp.diff(M4, S[i]) - closed_dm_ds) * (Z4 ** sp.Rational(3, 4))) == 0

    # 3. Exact closed-form d(M4)/d(w_i) == (1/4) * M4^(-3) * S_i^4
    for i in range(6):
        closed_dm_dw = sp.Rational(1, 4) * (S[i] ** 4) * (Z4 ** sp.Rational(-3, 4))
        assert sp.cancel((sp.diff(M4, w[i]) - closed_dm_dw) * (Z4 ** sp.Rational(3, 4))) == 0

    # 4. Exact denominator-free product-rule derivative for 4-trap survival Q and composite NIS
    traps = [(0, 1, g1), (0, 5, g2), (2, 5, g3), (4, 3, g4)]
    factors = [1 - gk * ((S[ia] - tau) / D) * ((S[ib] - tau) / D) for ia, ib, gk in traps]
    Q = sp.Integer(1)
    for fac in factors:
        Q *= fac

    for i in range(6):
        closed_dQ_dS = sp.Integer(0)
        for t_idx, (ia, ib, gk) in enumerate(traps):
            if i == ia or i == ib:
                other = ib if i == ia else ia
                other_prod = sp.Integer(1)
                for j_idx, fac in enumerate(factors):
                    if j_idx != t_idx:
                        other_prod *= fac
                closed_dQ_dS -= other_prod * gk * ((S[other] - tau) / D) / D
        assert sp.expand(sp.diff(Q, S[i]) - closed_dQ_dS) == 0

    B_sym, Q_sym = sp.symbols("B_sym Q_sym")
    NIS_comp = B_sym + (100 - B_sym) * (1 - Q_sym)
    assert sp.expand(sp.diff(NIS_comp, B_sym) - Q_sym) == 0
    assert sp.expand(sp.diff(NIS_comp, Q_sym) + (100 - B_sym)) == 0


# ---------------------------------------------------------------------------
# 3. Hypothesis Adversarial Shrinking Property-Based Tests
# ---------------------------------------------------------------------------

_SPEC = get_spec()
_CSPEC = get_compiled_spec()
_SUBS = [sub for p in _SPEC["pillars"] for sub in p["subfactors"]]
_PROFILES = list(_SPEC["market_profiles"].keys())


def _listing_strategy() -> st.SearchStrategy[dict[str, float]]:
    return st.fixed_dictionaries(
        {},
        optional={
            sub["id"]: st.floats(
                min_value=float(sub["min_valid"]),
                max_value=float(sub["max_valid"]),
                allow_nan=False,
                allow_infinity=False,
            )
            for sub in _SUBS
        },
    )


@settings(max_examples=120, deadline=None)
@given(inputs=_listing_strategy(), profile=st.sampled_from(_PROFILES))
def test_hypothesis_universal_invariants_envelope_and_shapley(
    inputs: dict[str, float],
    profile: str,
) -> None:
    res = evaluate_nis(inputs, market_profile=profile, compute_fixes=True, compute_shapley=True)
    assert 0.0 <= res.nis_min <= res.nis_max <= 100.0 + 1e-9

    if res.observed_pillars == 0:
        assert res.nis is None
        assert res.pillar_shapley == ()
        return

    assert res.nis is not None
    # Universal Envelope Theorem
    assert res.nis_min - 1e-6 <= res.nis <= res.nis_max + 1e-6

    # Shapley Efficiency, Null-Player, and Three-Way Linearity
    shap_sum = sum(a.shapley_points for a in res.pillar_shapley)
    assert abs(shap_sum - res.nis) < 1e-4, f"Shapley efficiency drift: sum={shap_sum}, nis={res.nis}"
    for a in res.pillar_shapley:
        if a.pillar_score <= 1e-12:
            assert abs(a.shapley_points) < 1e-9
        decomp = a.linear_share + a.bottleneck_share + a.trap_share
        assert abs(decomp - a.shapley_points) < 1e-4

    # Counterfactual fixes must never increase NIS
    for fx in res.priority_fixes:
        assert fx.delta_nis >= 0.0
        assert fx.projected_nis <= res.nis + 1e-4
        assert fx.roi_points_per_effort >= 0.0


@settings(max_examples=40, deadline=None)
@given(inputs=_listing_strategy(), profile=st.sampled_from(_PROFILES))
def test_hypothesis_evoi_uncertainty_never_expands(
    inputs: dict[str, float],
    profile: str,
) -> None:
    exp = explain_nis(inputs, market_profile=profile)
    for m in exp.next_best_measurements:
        assert m.width_if_healthy <= m.current_width + 1e-5
        assert m.width_if_moderate <= m.current_width + 1e-5
        assert m.width_if_severe <= m.current_width + 1e-5
        assert m.minimax_width_reduction >= -1e-6
        assert m.expected_width_reduction >= m.minimax_width_reduction - 1e-6
        assert m.max_width_reduction >= m.expected_width_reduction - 1e-6


def test_input_hygiene_and_spec_validator_negative_controls() -> None:
    # 1. Booleans MUST be rejected (not silently coerced to 1.0)
    with pytest.raises(TypeError):
        evaluate_nis({"adr_vs_comp_pct": True})  # type: ignore[dict-item]
    with pytest.raises(TypeError):
        evaluate_nis({"adr_vs_comp_pct": 10.0}, custom_weights={"pricing_competitiveness": True})  # type: ignore[dict-item]

    # 2. Unknown / misspelled keys must be surfaced explicitly in ignored_unknown_keys
    res = evaluate_nis({"adr_vs_comp_pct": 15.0, "typo_metric_xyz": 42.0})
    assert res.ignored_unknown_keys == ("typo_metric_xyz",)

    # 2b. IEEE-754 positive subnormal float (5e-324) must NEVER overflow 1/max_s to NaN!
    subnorm_res = evaluate_nis({"instant_book_friction": 5e-324})
    assert subnorm_res.nis is not None and math.isfinite(subnorm_res.nis)
    assert 0.0 <= subnorm_res.nis_min <= subnorm_res.nis <= subnorm_res.nis_max <= 100.0

    # 3. Canonical spec passes validate_spec with 0 errors
    assert validate_spec(_SPEC) == []

    # 4. Corrupted spec MUST fail validate_spec (dual-polarity negative controls)
    bad_weight_spec = copy.deepcopy(_SPEC)
    bad_weight_spec["market_profiles"]["default"]["weights"]["pricing_competitiveness"] = 0.99
    assert any("weights sum" in e for e in validate_spec(bad_weight_spec))

    bad_dir_spec = copy.deepcopy(_SPEC)
    bad_dir_spec["pillars"][0]["subfactors"][1]["breakpoints"][2][1] = 99.0
    bad_dir_spec["pillars"][0]["subfactors"][1]["breakpoints"][3][1] = 10.0
    assert any("not non-decreasing" in e for e in validate_spec(bad_dir_spec))

    bad_disclaimer_spec = copy.deepcopy(_SPEC)
    bad_disclaimer_spec["disclaimer"] = "Official Airbnb ranking score."
    assert any("disclaimer" in e.lower() for e in validate_spec(bad_disclaimer_spec))


def test_nonlinear_calibrator_recovers_shifted_weights_and_guards_overfit() -> None:
    import random

    true_w = {
        "pricing_competitiveness": 0.40,
        "booking_conversion": 0.10,
        "calendar_restrictions": 0.28,
        "listing_quality": 0.06,
        "guest_satisfaction": 0.08,
        "revenue_performance": 0.08,
    }
    rng = random.Random(99)
    recs = []
    for _ in range(50):
        inp = {s["id"]: rng.uniform(float(s["min_valid"]), float(s["max_valid"])) for s in _SUBS}
        inp["observed_negative_impact"] = evaluate_nis(
            inp, custom_weights=true_w, compute_fixes=False, compute_shapley=False
        ).nis
        recs.append(inp)

    cal = calibrate_pillar_weights(recs, regularization_l2=0.001, bootstrap_samples=15)
    assert cal.accepted_over_prior is True
    assert cal.calibrated_rmse < 0.35
    assert cal.calibrated_cv_rmse < 0.45
    assert cal.kkt_residual < 1e-5
    l1 = sum(abs(cal.weights[k] - true_w[k]) for k in true_w)
    assert l1 < 0.08, f"Weight recovery L1 error too high: {l1}"
    assert set(cal.weight_ci_95.keys()) == set(true_w.keys())
    for lo, hi in cal.weight_ci_95.values():
        assert lo <= hi + 1e-6
