"""Standalone machine-checked formal verification runner for Revande NIS (Z3 + SymPy + Spec)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import sympy as sp
import z3

from revande_nis import get_spec, get_spec_sha256, validate_spec


def run_all_proofs() -> dict:
    t0 = time.perf_counter()
    spec = get_spec()
    errs = validate_spec(spec)
    assert not errs, f"Spec validation failed: {errs}"

    proofs = {}

    # 1. Z3 Boundedness + Exact Extremes
    B, Psi = z3.Reals("B Psi")
    NIS = B + (100 - B) * Psi
    s1 = z3.Solver()
    s1.add(B >= 0, B <= 100, Psi >= 0, Psi <= 1, z3.Or(NIS < 0, NIS > 100))
    proofs["z3_theorem_1_boundedness"] = "PROVED_UNSAT" if s1.check() == z3.unsat else "FAILED"

    s2 = z3.Solver()
    s2.add(z3.Or(z3.And(B == 0, Psi == 0, NIS != 0), z3.And(B == 100, Psi >= 0, Psi <= 1, NIS != 100)))
    proofs["z3_theorem_2_exact_extremes"] = "PROVED_UNSAT" if s2.check() == z3.unsat else "FAILED"

    # 2. Z3 Monotonicity + Compositional Noisy-OR Induction (exact for arbitrary K traps)
    B1, B2, P1, P2 = z3.Reals("B1 B2 P1 P2")
    s3 = z3.Solver()
    s3.add(0 <= B1, B1 <= B2, B2 <= 100, 0 <= P1, P1 <= P2, P2 <= 1)
    s3.add(B2 + (100 - B2) * P2 < B1 + (100 - B1) * P1)
    proofs["z3_theorem_3a_composite_monotonicity"] = "PROVED_UNSAT" if s3.check() == z3.unsat else "FAILED"

    # Base step: for any gamma in (0, 1) and 0 <= u <= v <= 1, 0 < 1-gamma*v <= 1-gamma*u <= 1
    g, u, v = z3.Reals("g u v")
    s3b_base = z3.Solver()
    s3b_base.add(g > 0, g < 1, 0 <= u, u <= v, v <= 1)
    s3b_base.add(z3.Or(1 - g * v <= 0, 1 - g * v > 1 - g * u, 1 - g * u > 1))
    # Inductive step: for any 0 <= q1 <= q2 <= 1 and 0 <= f1 <= f2 <= 1, 0 <= q1*f1 <= q2*f2 <= 1
    q1, q2, f1, f2 = z3.Reals("q1 q2 f1 f2")
    s3b_ind = z3.Solver()
    s3b_ind.add(0 <= q1, q1 <= q2, q2 <= 1, 0 <= f1, f1 <= f2, f2 <= 1)
    s3b_ind.add(z3.Or(q1 * f1 < 0, q1 * f1 > q2 * f2, q2 * f2 > 1))
    ok_3b = (s3b_base.check() == z3.unsat) and (s3b_ind.check() == z3.unsat)
    proofs["z3_theorem_3b_noisy_or_induction"] = "PROVED_UNSAT" if ok_3b else "FAILED"

    # 3. Z3 Non-Compensatory Single-Pillar Non-Masking (universal w >= 0.08 + all 4 profiles)
    lam = z3.Q(42, 100)
    w_any, S_any, M4_any = z3.Reals("w_any S_any M4_any")
    s4 = z3.Solver()
    s4.add(w_any >= z3.Q(8, 100), w_any <= 1, S_any >= 95, S_any <= 100)
    s4.add(M4_any >= 0, M4_any ** 4 == w_any * (S_any ** 4))
    s4.add((1 - lam) * (w_any * S_any) + lam * M4_any < 25)
    proofs["z3_theorem_4_non_compensatory_non_masking"] = "PROVED_UNSAT" if s4.check() == z3.unsat else "FAILED"

    # 4. Z3 Universal Envelope Theorem (compositional exact proof across all W_obs in (0, 1])
    W_obs, L_obs, M_obs, M_min, M_max = z3.Reals("W_obs L_obs M_obs M_min M_max")
    W_miss = 1 - W_obs
    s5a = z3.Solver()
    s5a.add(W_obs > 0, W_obs <= 1, L_obs >= 0, L_obs <= 100)
    s5a.add(z3.Or(W_obs * L_obs < 0, W_obs * L_obs > L_obs, L_obs > W_obs * L_obs + W_miss * 100, W_obs * L_obs + W_miss * 100 > 100))
    s5b = z3.Solver()
    s5b.add(W_obs > 0, W_obs <= 1, M_obs >= 0, M_obs <= 100, M_min >= 0, M_min ** 4 == W_obs * (M_obs ** 4), M_min > M_obs)
    s5c = z3.Solver()
    s5c.add(W_obs > 0, W_obs <= 1, M_obs >= 0, M_obs <= 100, M_max >= 0, M_max ** 4 == W_obs * (M_obs ** 4) + W_miss * (100 ** 4), z3.Or(M_obs > M_max, M_max > 100))
    lam_b, lm, lo, lx, mm, mo, mx = z3.Reals("lam_b lm lo lx mm mo mx")
    s5d = z3.Solver()
    s5d.add(lam_b >= 0, lam_b <= 1, 0 <= lm, lm <= lo, lo <= lx, lx <= 100, 0 <= mm, mm <= mo, mo <= mx, mx <= 100)
    bmin_e, bobs_e, bmax_e = (1 - lam_b) * lm + lam_b * mm, (1 - lam_b) * lo + lam_b * mo, (1 - lam_b) * lx + lam_b * mx
    s5d.add(z3.Or(bmin_e < 0, bmin_e > bobs_e, bobs_e > bmax_e, bmax_e > 100))
    ok_5 = all(slv.check() == z3.unsat for slv in (s5a, s5b, s5c, s5d))
    proofs["z3_theorem_5_universal_envelope"] = "PROVED_UNSAT" if ok_5 else "FAILED"

    # 5. SymPy Exact Symbolic Calculus Proofs (fast polynomial cancellation, zero heuristic hangs)
    S = sp.symbols("S1:7", positive=True)
    w = sp.symbols("w1:7", positive=True)
    l_sym = sp.Symbol("lam", positive=True)
    g1, g2, g3, g4 = sp.symbols("g1 g2 g3 g4", positive=True)
    L_sym = sum(w[i] * S[i] for i in range(6))
    Z4 = sum(w[i] * S[i] ** 4 for i in range(6))
    M4_sym = Z4 ** sp.Rational(1, 4)
    B_sym = (1 - l_sym) * L_sym + l_sym * M4_sym

    # Euler homogeneity for M4
    euler_expr = sum(S[i] * sp.diff(M4_sym, S[i]) for i in range(6)) - M4_sym
    euler_ok = sp.cancel(euler_expr * Z4 ** sp.Rational(3, 4)) == 0

    # Exact closed-form d(B)/d(S_i) and d(B)/d(w_i)
    grad_b_s_ok = all(
        sp.cancel((sp.diff(B_sym, S[i]) - ((1 - l_sym) * w[i] + l_sym * w[i] * (S[i] ** 3) * Z4 ** sp.Rational(-3, 4))) * Z4 ** sp.Rational(3, 4)) == 0
        for i in range(6)
    )
    grad_b_w_ok = all(
        sp.cancel((sp.diff(B_sym, w[i]) - ((1 - l_sym) * S[i] + l_sym * sp.Rational(1, 4) * (S[i] ** 4) * Z4 ** sp.Rational(-3, 4))) * Z4 ** sp.Rational(3, 4)) == 0
        for i in range(6)
    )

    # Exact closed-form d(Q)/d(S_i) and d(NIS)/d(S_i), d(NIS)/d(w_i) via denominator-free product rule
    traps = [(0, 1, g1), (0, 5, g2), (2, 5, g3), (4, 3, g4)]
    factors = [1 - gk * ((S[ia] - 35) / 65) * ((S[ib] - 35) / 65) for ia, ib, gk in traps]
    Q_sym = sp.Integer(1)
    for fac in factors:
        Q_sym *= fac

    grad_q_s_ok = True
    for i in range(6):
        closed_dq = sp.Integer(0)
        for t_idx, (ia, ib, gk) in enumerate(traps):
            if i == ia or i == ib:
                other = ib if i == ia else ia
                other_prod = sp.Integer(1)
                for j_idx, fac in enumerate(factors):
                    if j_idx != t_idx:
                        other_prod *= fac
                closed_dq -= other_prod * gk * ((S[other] - 35) / 65) / 65
        if sp.expand(sp.diff(Q_sym, S[i]) - closed_dq) != 0:
            grad_q_s_ok = False
            break

    # Composite rule NIS = 100 - (100 - B)*Q => dNIS = Q*dB - (100 - B)*dQ = Q*dB + (100 - B)*dPsi
    B_var, Q_var, dB_var, dQ_var = sp.symbols("B_var Q_var dB_var dQ_var")
    nis_comp_ok = (
        sp.expand(sp.diff(B_var + (100 - B_var) * (1 - Q_var), B_var) - Q_var) == 0
        and sp.expand(sp.diff(B_var + (100 - B_var) * (1 - Q_var), Q_var) + (100 - B_var)) == 0
    )

    proofs["sympy_theorem_6_euler_homogeneity"] = "PROVED_SYMBOLIC_ZERO" if euler_ok else "FAILED"
    proofs["sympy_theorem_7_exact_dNIS_dS"] = "PROVED_SYMBOLIC_ZERO" if (grad_b_s_ok and grad_q_s_ok and nis_comp_ok) else "FAILED"
    proofs["sympy_theorem_8_exact_dNIS_dw"] = "PROVED_SYMBOLIC_ZERO" if (grad_b_w_ok and nis_comp_ok) else "FAILED"

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    all_ok = all(v.startswith("PROVED") for v in proofs.values())
    return {
        "status": "ALL_PROVED" if all_ok else "FAILED",
        "spec_version": spec["version"],
        "spec_sha256": get_spec_sha256(),
        "elapsed_ms": elapsed_ms,
        "proofs": proofs,
    }


def main() -> int:
    report = run_all_proofs()
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "ALL_PROVED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
