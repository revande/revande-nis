"""Exact Analytical Nonlinear Simplex Weight Calibrator (Zero External Dependencies).

Allows property managers and researchers to calibrate custom NIS pillar weights
from historical listing outcomes (e.g., 100 - RevPAR_index clipped to 0-100) by
optimizing the FULL nonlinear NIS model (M_4 bottleneck + Noisy-OR compound traps)
directly on the constrained probability simplex {w_i >= min_weight, sum(w_i) = 1}.

Key capabilities:
- Exact analytical gradient d(NIS)/d(w_i) with quotient-rule support for missing pillars
- Spectral Projected Gradient (Barzilai-Borwein + Armijo backtracking) with KKT residual
- Optional Huber robust loss & automatic CV-selected L2 shrinkage ("auto")
- Out-of-sample K-fold / Leave-One-Out Cross-Validation gate (prevents small-N overfitting)
- Deterministic paired bootstrap 95% confidence intervals per pillar weight
- Pure-Python 6x6 Jacobi spectral condition-number identifiability diagnostics
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import random
from typing import Any, Mapping, Sequence

from .analytics import composite_value_and_gradients
from .engine import _pillar_from_accum, _sanitize_inputs, eval_piecewise
from .spec_loader import CompiledSpec, compile_spec, get_compiled_spec


@dataclass(frozen=True, slots=True)
class CalibrationResult:
    weights: dict[str, float]
    prior_weights: dict[str, float]
    sample_size: int
    prior_rmse: float
    calibrated_rmse: float
    rmse_improvement: float
    regularization_l2: float
    note: str
    # Round 2 nonlinear & epistemic calibration diagnostics (additive, backward-compatible)
    prior_cv_rmse: float = 0.0
    calibrated_cv_rmse: float = 0.0
    cv_folds: int = 0
    loss_kind: str = "mse"
    iterations: int = 0
    kkt_residual: float = 0.0
    weight_ci_95: dict[str, tuple[float, float]] = None  # type: ignore[assignment]
    identifiability_status: str = "well_identified"
    jacobian_condition_number: float = 1.0
    pillar_stds: dict[str, float] = None  # type: ignore[assignment]
    accepted_over_prior: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _project_simplex(vec: Sequence[float], min_weight: float = 0.04) -> list[float]:
    """Exact Euclidean projection onto {w_i >= min_weight, sum(w_i) = 1.0}."""
    n = len(vec)
    if min_weight * n >= 1.0 - 1e-15:
        return [1.0 / n] * n
    shifted = [v - min_weight for v in vec]
    budget = 1.0 - min_weight * n
    u = sorted(shifted, reverse=True)
    cssv = 0.0
    rho = -1
    for i, ui in enumerate(u):
        cssv += ui
        t = (cssv - budget) / (i + 1)
        if ui - t > 0.0:
            rho = i
    if rho == -1:
        return [1.0 / n] * n
    theta = (sum(u[: rho + 1]) - budget) / (rho + 1)
    proj = [max(0.0, v - theta) + min_weight for v in shifted]
    # Exact sum-to-1 cleanup within machine precision
    s = sum(proj)
    return [v / s for v in proj]


def _jacobi_eigenvalues_symmetric(mat: list[list[float]], max_sweeps: int = 40) -> list[float]:
    """Pure-Python cyclic Jacobi eigenvalue solver for small symmetric KxK Gram matrices."""
    n = len(mat)
    a = [row[:] for row in mat]
    for _ in range(max_sweeps):
        max_off = 0.0
        for p in range(n):
            for q in range(p + 1, n):
                apq = a[p][q]
                if abs(apq) > max_off:
                    max_off = abs(apq)
                if abs(apq) <= 1e-14:
                    continue
                app = a[p][p]
                aqq = a[q][q]
                tau = (aqq - app) / (2.0 * apq)
                t = (1.0 / (tau + math.sqrt(1.0 + tau * tau))) if tau >= 0.0 else (-1.0 / (-tau + math.sqrt(1.0 + tau * tau)))
                c = 1.0 / math.sqrt(1.0 + t * t)
                s = t * c
                a[p][p] = app - t * apq
                a[q][q] = aqq + t * apq
                a[p][q] = 0.0
                a[q][p] = 0.0
                for r in range(n):
                    if r == p or r == q:
                        continue
                    arp = a[r][p]
                    arq = a[r][q]
                    a[r][p] = a[p][r] = c * arp - s * arq
                    a[r][q] = a[q][r] = s * arp + c * arq
        if max_off <= 1e-13:
            break
    return sorted(a[i][i] for i in range(n))


def _precompute_dataset(
    records: Sequence[Mapping[str, Any]],
    target_key: str,
    cspec: CompiledSpec,
) -> tuple[list[tuple[list[float], list[bool], float]], list[float]]:
    """Extract per-record (pillar_scores, obs_mask, target) with zero missing-pillar imputation."""
    k = len(cspec.pillars)
    sub_p = cspec.sub_p
    sub_lam = cspec.sub_lam
    rows: list[tuple[list[float], list[bool], float]] = []
    col_vals: list[list[float]] = [[] for _ in range(k)]

    for idx, rec in enumerate(records):
        if target_key not in rec or rec[target_key] is None:
            raise ValueError(f"Record {idx} missing required target_key '{target_key}'")
        raw_y = rec[target_key]
        if isinstance(raw_y, bool):
            raise TypeError(f"Boolean target value not allowed in record {idx}")
        y = float(raw_y)
        if not math.isfinite(y) or not (0.0 <= y <= 100.0):
            raise ValueError(f"Target '{target_key}' must be finite in [0, 100], got {y}")

        clean_inputs, _ = _sanitize_inputs(rec, cspec, strict_bounds=False)
        scores = [0.0] * k
        mask = [False] * k
        for cp in cspec.pillars:
            i = cp.idx
            s_w = 0.0
            s_sum = 0.0
            s_pow = 0.0
            for cs in cp.subfactors:
                if cs.id in clean_inputs:
                    sev = eval_piecewise(clean_inputs[cs.id], cs.breakpoints)
                    s_w += cs.weight
                    s_sum += cs.weight * sev
                    if sev > 0.0:
                        s_pow += cs.weight * (sev ** sub_p)
            if s_w > 0.0:
                p_sc = _pillar_from_accum(s_sum, s_pow, s_w, sub_p, sub_lam)
                scores[i] = p_sc
                mask[i] = True
                col_vals[i].append(p_sc)

        if not any(mask):
            raise ValueError(f"Record {idx} has zero observed NIS subfactor inputs")
        rows.append((scores, mask, y))

    stds: list[float] = []
    for vals in col_vals:
        if len(vals) < 2:
            stds.append(0.0)
        else:
            mean = sum(vals) / len(vals)
            var = sum((v - mean) ** 2 for v in vals) / len(vals)
            stds.append(math.sqrt(var))

    return rows, stds


def _eval_obj_and_grad(
    w: Sequence[float],
    rows: Sequence[tuple[list[float], list[bool], float]],
    prior_vec: Sequence[float],
    cspec: CompiledSpec,
    *,
    reg_l2: float,
    loss_kind: str,
    huber_delta: float,
) -> tuple[float, list[float], float]:
    """Return (objective_value, exact_grad_w, rmse) on the true nonlinear NIS model."""
    k = len(w)
    n = len(rows)
    grad = [0.0] * k
    loss_sum = 0.0
    se_sum = 0.0
    inv_scale2 = 1.0 / (100.0 * 100.0)
    delta_s = huber_delta / 100.0

    for scores, mask, y in rows:
        w_obs = 0.0
        for i in range(k):
            if mask[i]:
                w_obs += w[i]
        if w_obs <= 0.0:
            continue
        inv_wobs = 1.0 / w_obs
        norm_w = [(w[i] * inv_wobs if mask[i] else 0.0) for i in range(k)]

        pred, _, _, _, _, _, d_nis_d_normw = composite_value_and_gradients(
            scores, norm_w, mask, cspec
        )
        err = pred - y
        se_sum += err * err

        if loss_kind == "huber":
            r = err / 100.0
            abs_r = abs(r)
            if abs_r <= delta_s:
                loss_sum += 0.5 * r * r
                d_loss_d_pred = r / 100.0
            else:
                loss_sum += delta_s * (abs_r - 0.5 * delta_s)
                d_loss_d_pred = (delta_s if r > 0.0 else -delta_s) / 100.0
        else:
            loss_sum += 0.5 * (err * err) * inv_scale2
            d_loss_d_pred = err * inv_scale2

        # Exact quotient-rule Jacobian projection onto global simplex weights w
        dot_wg = 0.0
        for i in range(k):
            if mask[i]:
                dot_wg += norm_w[i] * d_nis_d_normw[i]
        factor = d_loss_d_pred * inv_wobs
        for i in range(k):
            if mask[i]:
                grad[i] += factor * (d_nis_d_normw[i] - dot_wg)

    inv_n = 1.0 / n
    obj = loss_sum * inv_n
    for i in range(k):
        diff_p = w[i] - prior_vec[i]
        obj += 0.5 * reg_l2 * diff_p * diff_p
        grad[i] = grad[i] * inv_n + reg_l2 * diff_p

    rmse = math.sqrt(se_sum * inv_n)
    return obj, grad, rmse


def _rmse_only(
    w: Sequence[float],
    rows: Sequence[tuple[list[float], list[bool], float]],
    cspec: CompiledSpec,
) -> float:
    k = len(w)
    se = 0.0
    for scores, mask, y in rows:
        w_obs = sum(w[i] for i in range(k) if mask[i])
        if w_obs <= 0.0:
            continue
        inv_w = 1.0 / w_obs
        norm_w = [(w[i] * inv_w if mask[i] else 0.0) for i in range(k)]
        pred = composite_value_and_gradients(scores, norm_w, mask, cspec)[0]
        err = pred - y
        se += err * err
    return math.sqrt(se / len(rows))


def _solve_nonlinear_spg(
    rows: Sequence[tuple[list[float], list[bool], float]],
    prior_vec: Sequence[float],
    cspec: CompiledSpec,
    *,
    reg_l2: float,
    min_weight: float,
    max_iters: int,
    loss_kind: str,
    huber_delta: float,
    w_init: Sequence[float] | None = None,
) -> tuple[list[float], float, int, float]:
    """Spectral Projected Gradient (Barzilai-Borwein + Armijo backtracking) on simplex."""
    k = len(prior_vec)
    w = _project_simplex(w_init if w_init is not None else prior_vec, min_weight=min_weight)
    obj, grad, rmse = _eval_obj_and_grad(
        w, rows, prior_vec, cspec, reg_l2=reg_l2, loss_kind=loss_kind, huber_delta=huber_delta
    )
    alpha = 1.0
    best_w = list(w)
    best_obj = obj
    best_rmse = rmse
    kkt = 0.0
    iters_done = 0

    for it in range(1, max_iters + 1):
        iters_done = it
        # Exact KKT projected-gradient optimality residual
        pg_step = _project_simplex([w[i] - grad[i] for i in range(k)], min_weight=min_weight)
        kkt = math.sqrt(sum((pg_step[i] - w[i]) ** 2 for i in range(k)))
        if kkt <= 1e-7:
            break

        # Direction along projected spectral step
        d_target = _project_simplex([w[i] - alpha * grad[i] for i in range(k)], min_weight=min_weight)
        d = [d_target[i] - w[i] for i in range(k)]
        gtd = sum(grad[i] * d[i] for i in range(k))
        if gtd >= -1e-15:
            # Fallback to steepest projected direction
            d = [pg_step[i] - w[i] for i in range(k)]
            gtd = sum(grad[i] * d[i] for i in range(k))
            if gtd >= -1e-15:
                break

        # Armijo backtracking line search along convex simplex segment
        step = 1.0
        accepted = False
        new_w = w
        new_obj = obj
        new_grad = grad
        new_rmse = rmse
        for _ in range(18):
            cand_w = [w[i] + step * d[i] for i in range(k)]
            c_obj, c_grad, c_rmse = _eval_obj_and_grad(
                cand_w, rows, prior_vec, cspec, reg_l2=reg_l2, loss_kind=loss_kind, huber_delta=huber_delta
            )
            if c_obj <= obj + 1e-4 * step * gtd + 1e-14:
                new_w, new_obj, new_grad, new_rmse = cand_w, c_obj, c_grad, c_rmse
                accepted = True
                break
            step *= 0.5

        if not accepted:
            break

        # Barzilai-Borwein spectral step length update
        s_vec = [new_w[i] - w[i] for i in range(k)]
        y_vec = [new_grad[i] - grad[i] for i in range(k)]
        sy = sum(s_vec[i] * y_vec[i] for i in range(k))
        ss = sum(s_vec[i] * s_vec[i] for i in range(k))
        yy = sum(y_vec[i] * y_vec[i] for i in range(k))
        if sy > 1e-15:
            alpha = (ss / sy) if (it % 2 == 1) else (sy / max(yy, 1e-15))
            alpha = max(1e-3, min(1e4, alpha))
        else:
            alpha = 1.0

        w, obj, grad, rmse = new_w, new_obj, new_grad, new_rmse
        if obj < best_obj:
            best_w = list(w)
            best_obj = obj
            best_rmse = rmse

    return best_w, best_rmse, iters_done, kkt


def _compute_jacobian_condition(
    w: Sequence[float],
    rows: Sequence[tuple[list[float], list[bool], float]],
    cspec: CompiledSpec,
) -> float:
    """Compute condition number of the KxK Jacobian Gram matrix J^T J on the simplex tangent space."""
    k = len(w)
    gram = [[0.0] * k for _ in range(k)]
    for scores, mask, _ in rows:
        w_obs = sum(w[i] for i in range(k) if mask[i])
        if w_obs <= 0.0:
            continue
        inv_w = 1.0 / w_obs
        norm_w = [(w[i] * inv_w if mask[i] else 0.0) for i in range(k)]
        _, _, _, _, _, _, dg = composite_value_and_gradients(scores, norm_w, mask, cspec)
        dot_wg = sum(norm_w[i] * dg[i] for i in range(k) if mask[i])
        j_row = [((dg[i] - dot_wg) * inv_w if mask[i] else 0.0) for i in range(k)]
        for a in range(k):
            ja = j_row[a]
            if ja == 0.0:
                continue
            for b in range(a, k):
                gram[a][b] += ja * j_row[b]
    for a in range(k):
        for b in range(a + 1, k):
            gram[b][a] = gram[a][b]

    eigs = _jacobi_eigenvalues_symmetric(gram)
    # Note: one eigenvalue is structurally 0 along the sum(w)=1 normal direction;
    # inspect the remaining K-1 tangent eigenvalues!
    tangent_eigs = eigs[1:] if len(eigs) > 1 else eigs
    max_eig = max(tangent_eigs) if tangent_eigs else 0.0
    min_eig = min(tangent_eigs) if tangent_eigs else 0.0
    if max_eig <= 1e-12:
        return float("inf")
    if min_eig <= 1e-12:
        return 1e9
    return math.sqrt(max_eig / min_eig)


def _cross_validate(
    rows: Sequence[tuple[list[float], list[bool], float]],
    prior_vec: Sequence[float],
    cspec: CompiledSpec,
    *,
    reg_l2: float,
    min_weight: float,
    max_iters: int,
    loss_kind: str,
    huber_delta: float,
    folds: int,
) -> tuple[float, float]:
    n = len(rows)
    if folds < 2 or n < 4:
        r_prior = _rmse_only(prior_vec, rows, cspec)
        w_fit, r_fit, _, _ = _solve_nonlinear_spg(
            rows,
            prior_vec,
            cspec,
            reg_l2=reg_l2,
            min_weight=min_weight,
            max_iters=max_iters,
            loss_kind=loss_kind,
            huber_delta=huber_delta,
        )
        return r_prior, r_fit

    actual_folds = min(folds, n)
    se_prior = 0.0
    se_cal = 0.0
    for f in range(actual_folds):
        val_rows = [rows[idx] for idx in range(n) if idx % actual_folds == f]
        train_rows = [rows[idx] for idx in range(n) if idx % actual_folds != f]
        if not val_rows or not train_rows:
            continue
        w_fold, _, _, _ = _solve_nonlinear_spg(
            train_rows,
            prior_vec,
            cspec,
            reg_l2=reg_l2,
            min_weight=min_weight,
            max_iters=min(max_iters, 120),
            loss_kind=loss_kind,
            huber_delta=huber_delta,
        )
        for row in val_rows:
            p_err = _rmse_only(prior_vec, [row], cspec)
            c_err = _rmse_only(w_fold, [row], cspec)
            se_prior += p_err * p_err
            se_cal += c_err * c_err

    return math.sqrt(se_prior / n), math.sqrt(se_cal / n)


def calibrate_pillar_weights(
    records: Sequence[Mapping[str, Any]],
    *,
    target_key: str = "observed_negative_impact",
    regularization_l2: float | str = 0.05,
    min_weight: float = 0.05,
    max_iters: int = 200,
    learning_rate: float = 0.002,  # Retained for backward API compatibility (SPG uses adaptive BB steps)
    loss: str = "mse",
    huber_delta: float = 10.0,
    cv_folds: int | None = None,
    require_cv_improvement: bool = True,
    bootstrap_samples: int = 40,
    bootstrap_seed: int = 20261222,
    spec: dict[str, Any] | None = None,
) -> CalibrationResult:
    """Fit custom simplex pillar weights directly on the nonlinear NIS model.

    Args:
        records: Historical listing dicts containing subfactor values + `target_key` (0-100).
        target_key: Key holding observed commercial negative impact (0-100).
        regularization_l2: Non-negative L2 shrinkage toward default prior, or `"auto"` for CV selection.
        min_weight: Lower bound on every pillar weight (simplex floor).
        max_iters: Maximum SPG iterations.
        loss: `"mse"` (default) or `"huber"` (robust to outlier listings).
        huber_delta: Huber transition threshold in NIS points (default 10.0).
        cv_folds: Cross-validation fold count (default: LOOCV for N<=15, 5-fold for N>15; 0 to disable).
        require_cv_improvement: If True (and N>=6, cv_folds>=2), only accept calibrated weights when
            out-of-sample CV RMSE does not degrade vs transparent priors.
        bootstrap_samples: Deterministic paired bootstrap resamples for 95% weight CIs (0 to disable).
        spec: Optional custom spec dict.
    """
    _ = learning_rate  # Kept in signature for strict v1.0.0 backward compatibility
    if loss not in {"mse", "huber"}:
        raise ValueError(f"Unsupported loss '{loss}'. Expected 'mse' or 'huber'.")
    if len(records) < 3:
        raise ValueError("Calibration requires at least 3 historical listing records.")

    cspec = compile_spec(spec, validate=True) if spec is not None else get_compiled_spec()
    pillar_ids = [cp.id for cp in cspec.pillars]
    k = len(pillar_ids)
    prior_vec = list(cspec.market_profiles["default"])
    prior_map = {pillar_ids[i]: round(prior_vec[i], 6) for i in range(k)}

    rows, stds = _precompute_dataset(records, target_key, cspec)
    n = len(rows)

    resolved_folds = (
        cv_folds
        if cv_folds is not None
        else (0 if n < 5 else (n if n <= 12 else 5))
    )

    if regularization_l2 == "auto":
        grid = (0.0005, 0.005, 0.02, 0.08, 0.3, 1.0)
        best_l2 = 0.05
        best_cv = float("inf")
        for cand_l2 in grid:
            _, cand_cv = _cross_validate(
                rows,
                prior_vec,
                cspec,
                reg_l2=cand_l2,
                min_weight=min_weight,
                max_iters=max_iters,
                loss_kind=loss,
                huber_delta=huber_delta,
                folds=max(resolved_folds, 3 if n >= 4 else 0),
            )
            if cand_cv < best_cv:
                best_cv = cand_cv
                best_l2 = cand_l2
        reg_val = best_l2
    else:
        reg_val = float(regularization_l2)
        if not math.isfinite(reg_val) or reg_val < 0.0:
            raise ValueError(f"regularization_l2 must be finite and >= 0, got {regularization_l2}")

    prior_rmse = _rmse_only(prior_vec, rows, cspec)
    w_fit, fit_rmse, iters, kkt = _solve_nonlinear_spg(
        rows,
        prior_vec,
        cspec,
        reg_l2=reg_val,
        min_weight=min_weight,
        max_iters=max_iters,
        loss_kind=loss,
        huber_delta=huber_delta,
    )

    if resolved_folds >= 2 and n >= 4:
        prior_cv, cal_cv = _cross_validate(
            rows,
            prior_vec,
            cspec,
            reg_l2=reg_val,
            min_weight=min_weight,
            max_iters=max_iters,
            loss_kind=loss,
            huber_delta=huber_delta,
            folds=resolved_folds,
        )
    else:
        prior_cv, cal_cv = prior_rmse, fit_rmse

    accepted = True
    if fit_rmse > prior_rmse + 1e-12:
        accepted = False
        w_out = list(prior_vec)
        out_rmse = prior_rmse
        note = "Prior weights already matched or outperformed fitted weights on full nonlinear NIS; retained prior."
    elif require_cv_improvement and resolved_folds >= 2 and n >= 6 and cal_cv > prior_cv + 1e-9:
        accepted = False
        w_out = list(prior_vec)
        out_rmse = prior_rmse
        note = (
            f"Calibrated weights improved in-sample RMSE ({prior_rmse:.3f} -> {fit_rmse:.3f}) "
            f"but degraded {resolved_folds}-fold out-of-sample CV RMSE ({prior_cv:.3f} -> {cal_cv:.3f}); "
            "retained transparent practitioner prior to prevent overfitting."
        )
    else:
        w_out = list(w_fit)
        out_rmse = fit_rmse
        note = (
            f"Nonlinear SPG simplex calibration improved fit (RMSE {prior_rmse:.3f} -> {fit_rmse:.3f}, "
            f"CV RMSE {prior_cv:.3f} -> {cal_cv:.3f}) with L2={reg_val} shrinkage toward transparent priors."
        )

    # Identifiability diagnostics (5 simplex degrees of freedom for 6 pillars)
    cond_num = _compute_jacobian_condition(w_out, rows, cspec)
    min_std = min(stds)
    if n >= 18 and cond_num < 50.0 and min_std >= 4.0:
        ident_status = "well_identified"
    elif n >= 10 and cond_num < 250.0 and min_std >= 2.0:
        ident_status = "moderate"
    else:
        ident_status = "under_identified"

    # Deterministic paired bootstrap 95% confidence intervals
    ci_map: dict[str, tuple[float, float]] = {}
    if bootstrap_samples > 0 and n >= 5:
        rng = random.Random(bootstrap_seed)
        boot_cols: list[list[float]] = [[] for _ in range(k)]
        for _ in range(bootstrap_samples):
            sample_rows = [rows[rng.randrange(n)] for _ in range(n)]
            wb, _, _, _ = _solve_nonlinear_spg(
                sample_rows,
                prior_vec,
                cspec,
                reg_l2=reg_val,
                min_weight=min_weight,
                max_iters=min(max_iters, 60),
                loss_kind=loss,
                huber_delta=huber_delta,
                w_init=w_out,
            )
            for j in range(k):
                boot_cols[j].append(wb[j])
        for j, pid in enumerate(pillar_ids):
            col = sorted(boot_cols[j])
            lo_idx = max(0, int(math.floor(0.025 * (len(col) - 1))))
            hi_idx = min(len(col) - 1, int(math.ceil(0.975 * (len(col) - 1))))
            ci_map[pid] = (round(col[lo_idx], 6), round(col[hi_idx], 6))
    else:
        for j, pid in enumerate(pillar_ids):
            ci_map[pid] = (round(w_out[j], 6), round(w_out[j], 6))

    final_weights = {pillar_ids[i]: round(w_out[i], 6) for i in range(k)}
    drift = 1.0 - sum(final_weights.values())
    final_weights[pillar_ids[0]] = round(final_weights[pillar_ids[0]] + drift, 6)

    return CalibrationResult(
        weights=final_weights,
        prior_weights=prior_map,
        sample_size=n,
        prior_rmse=round(prior_rmse, 4),
        calibrated_rmse=round(out_rmse, 4),
        rmse_improvement=round(prior_rmse - out_rmse, 4),
        regularization_l2=reg_val,
        note=note,
        prior_cv_rmse=round(prior_cv, 4),
        calibrated_cv_rmse=round(cal_cv, 4),
        cv_folds=resolved_folds,
        loss_kind=loss,
        iterations=iters,
        kkt_residual=round(kkt, 8),
        weight_ci_95=ci_map,
        identifiability_status=ident_status,
        jacobian_condition_number=round(min(cond_num, 1e9), 4),
        pillar_stds={pillar_ids[i]: round(stds[i], 4) for i in range(k)},
        accepted_over_prior=accepted,
    )
