# Revande Negative Impact Score (NIS) — Formal Specification v1.1.0

> **Independence Disclosure:** The Revande Negative Impact Score (NIS) is **Revande's independent, open-source diagnostic model**. It is **not** Airbnb's internal search or ranking algorithm, is not affiliated with or endorsed by Airbnb, and does not claim to reverse-engineer or disclose proprietary platform weights.

---

## 1. Purpose & Machine-Verified Mathematical Invariants

NIS evaluates observable commercial, operational, and guest-experience friction signals that can hurt a short-term rental listing's visibility, booking conversion, and net revenue.

- **Scale:** `0.0` to `100.0` (higher score = greater estimated negative impact).
- **Severity Bands:**
  - `0.0 – 24.9` — **Low Negative Impact** (healthy commercial fundamentals; tune incrementally)
  - `25.0 – 49.9` — **Moderate Negative Impact** (measurable drag; targeted fixes available)
  - `50.0 – 74.9` — **Elevated Negative Impact** (material visibility, conversion, or revenue leakage)
  - `75.0 – 100.0` — **Critical Negative Impact** (severe structural or compounding blockers)

### Core Mathematical Invariants (Machine-Verified via Z3 SMT, SymPy & Hypothesis)
1. **Strict Boundedness (Theorem 1 — Z3 UNSAT):** $\text{NIS}(x) \in [0, 100]$ for all admissible inputs (including extremes and arbitrary partial missing-data masks).
2. **Exact Theoretical Extremes & Honest Reachable Maxima (Theorem 2 — Z3 UNSAT):** All zero-friction inputs $\implies \text{NIS} = 0.0$; all pillars at `100.0` $\implies \text{NIS} = 100.0$. Domain-capped sub-factors (e.g., `instant_book_friction <= 75`, `total_review_count <= 85`, `weekend_adr_capture_ratio <= 85`) intentionally bound real-world worst-case scores cleanly below `100.0` where a single structural trait should not max out a pillar alone.
3. **Strict Partial Monotonicity (Theorem 3 — Z3 UNSAT & SymPy):** Worsening any sub-factor's severity $s_{i,m} \to s_{i,m} + \delta$ ($\delta > 0$) never decreases pillar severity $S_i$ or composite $\text{NIS}$ ($\frac{\partial \text{NIS}}{\partial S_i} \ge 0$ analytically everywhere).
4. **Non-Compensatory Bottleneck Protection (Theorem 4 — Z3 UNSAT):** Across all four market profiles (and universally for any simplex pillar weight $w_k \ge 0.08$), a single critical pillar ($S_k \ge 95$) cannot be masked into "Low Negative Impact" (`< 25.0`) even if all other five pillars score `0.0`.
5. **Universal Missing-Data Envelope Theorem (Theorem 5 — Z3 UNSAT):** Unobserved inputs are never silently imputed as average. For every non-empty observation subset $O \subseteq \{1,\dots,24\}$, every market profile, and every admissible input vector:
   $$0 \le \text{nis}_{\min} \le \text{nis}_{\text{obs}} \le \text{nis}_{\max} \le 100$$
6. **Bi-Directional Pricing Awareness:** Pricing Competitiveness penalizes *both* overpricing/fee friction *and* underpricing/early-sellout drag, outputting an explicit signed `pricing_regime` (`OVERPRICED`, `OVERPRICED_AND_FEE_HEAVY`, `UNDERPRICED_EARLY_SELLOUT`, `FEE_HEAVY`, `STALE_RATES`, `BALANCED`, `UNOBSERVED`).
7. **Exact Cooperative Shapley Attribution (Theorem 7):** Observed pillar Shapley values $\phi_i$ satisfy **Efficiency** ($\sum_{i \in O} \phi_i = \text{NIS}_{\text{obs}}$ to `< 1e-12`), **Null-Player** ($S_i = 0 \implies \phi_i = 0$), and **Three-Way Mechanical Linearity** ($\phi_i = \phi_i^{\text{linear}} + \phi_i^{\text{bottleneck}} + \phi_i^{\text{trap}}$).
8. **Bit-Identical Cross-Runtime Parity:** Reference Python (`revande_nis`) and zero-dependency browser JavaScript (`web/nis-engine.js`) evaluate canonical `spec/nis_v1_spec.json` using identical IEEE-754 float64 scale-normalized arithmetic and deterministic half-away-from-zero `canonical_round`, achieving `0.0` difference across all 100 golden parity vectors (NIS, epistemic bounds, pillar scores, compound traps, counterfactual fixes, and Shapley decompositions).

---

## 2. Pillar Taxonomy & Default Practitioner Prior Weights

| # | Pillar ID | Display Name | Default $w_i$ | Urban | Resort | Luxury | Reachable Max $S_i$ | Primary Commercial Impact |
| :-: | :--- | :--- | :-: | :-: | :-: | :-: | :-: | :--- |
| 1 | `pricing_competitiveness` | Pricing Competitiveness | `0.24` | `0.24` | `0.26` | `0.22` | `100.00` | Visibility, Conversion, Revenue |
| 2 | `booking_conversion` | Booking Conversion | `0.20` | `0.22` | `0.16` | `0.16` | `95.21` | Conversion, Visibility |
| 3 | `calendar_restrictions` | Calendar Restrictions | `0.16` | `0.20` | `0.16` | `0.12` | `100.00` | Visibility, Revenue |
| 4 | `listing_quality` | Listing Quality | `0.14` | `0.12` | `0.13` | `0.20` | `100.00` | Visibility, Conversion |
| 5 | `guest_satisfaction` | Guest Satisfaction | `0.14` | `0.12` | `0.13` | `0.18` | `97.97` | Visibility, Conversion, Trust |
| 6 | `revenue_performance` | Revenue Performance | `0.12` | `0.10` | `0.16` | `0.12` | `97.97` | Revenue Outcomes, Pace |

Default weights sum to `1.00` and are explicitly documented as **transparent practitioner priors**, overridable via market profiles (`default`, `urban_short_stay`, `resort_seasonal`, `luxury_villa`) or nonlinear portfolio-calibrated custom weights (`calibrate_pillar_weights`).

---

## 3. Sub-Factor Definitions (24 Observable Signals across 6 Pillars)

Each sub-factor maps an observable input value $x$ through a piecewise-linear penalty function $f(x) \in [0, 100]$ with strictly ascending knots $(x_0, y_0), \dots, (x_r, y_r)$ and exact healthy equilibrium $f(x_{\text{healthy}}) = 0$. Quick-Mode exposes the **6 primary anchor metrics** (marked `*`), one per pillar; Deep-Mode exposes all **24 metrics**.

### Pillar 1: Pricing Competitiveness (`pricing_competitiveness`, $w = 0.24$)
1. `*adr_vs_comp_pct` ($u = 0.35$, `quick_win`, bi-directional): `(adr - comp_adr) / comp_adr * 100`.
   - Overpriced (`> 0%`): `0% -> 0`, `+8% -> 12`, `+18% -> 42`, `+30% -> 76`, `+45%+ -> 100`.
   - Underpriced (`< 0%`): `-5% -> 0`, `-12% -> 14`, `-22% -> 38`, `-35% -> 72`, `-50%- -> 95`.
2. `cleaning_fee_share_pct` ($u = 0.25$, `quick_win`): `0–10% -> 0`, `18% -> 25`, `28% -> 60`, `40%+ -> 100`.
3. `early_sellout_underpricing_gap_days` ($u = 0.20$, `quick_win`): `<=0 -> 0`, `14d -> 20`, `30d -> 52`, `60d -> 95`, `90d+ -> 100`.
4. `dynamic_pricing_freshness_days` ($u = 0.20$, `operational`): `<=7d -> 0`, `30d -> 25`, `90d -> 65`, `180d+ -> 100`.

### Pillar 2: Booking Conversion (`booking_conversion`, $w = 0.20$)
1. `*conversion_rate_vs_market_ratio` ($u = 0.35$, `operational`): `>=1.0 -> 0`, `0.85 -> 20`, `0.65 -> 52`, `0.40 -> 84`, `<=0.20 -> 100`.
2. `response_time_hours` ($u = 0.25$, `quick_win`): `<=0.5h -> 0`, `2h -> 18`, `6h -> 48`, `12h -> 76`, `>=24h -> 100`.
3. `instant_book_friction` ($u = 0.20$, `quick_win`): `0 -> 0`, `1 -> 38`, `2 -> 75`.
4. `host_cancellation_rate_pct` ($u = 0.20$, `operational`): `0% -> 0`, `1% -> 28`, `3% -> 68`, `>=6% -> 100`.

### Pillar 3: Calendar Restrictions (`calendar_restrictions`, $w = 0.16$)
1. `*min_stay_excess_nights` ($u = 0.35$, `quick_win`): `<=0 -> 0`, `+1n -> 22`, `+2n -> 52`, `+4n -> 85`, `>=6n -> 100`.
2. `orphan_gap_nights_pct` ($u = 0.25$, `quick_win`): `0% -> 0`, `5% -> 22`, `12% -> 55`, `>=25% -> 100`.
3. `advance_notice_days` ($u = 0.20$, `quick_win`): `0 -> 0`, `1 -> 12`, `2 -> 32`, `3 -> 55`, `7 -> 95`, `>=14 -> 100`.
4. `booking_window_months` ($u = 0.20$, `quick_win`): `>=9m -> 0`, `6m -> 15`, `3m -> 45`, `1m -> 82`, `<=0.5m -> 100`.

### Pillar 4: Listing Quality (`listing_quality`, $w = 0.14$)
1. `*photo_quality_gap_score` ($u = 0.35$, `structural`): `0 -> 0`, `25 -> 22`, `50 -> 50`, `75 -> 78`, `100 -> 100`.
2. `missing_core_amenities_count` ($u = 0.25$, `structural`): `0 -> 0`, `1 -> 22`, `2 -> 48`, `3 -> 72`, `>=5 -> 100`.
3. `photo_count` ($u = 0.20$, `operational`): `>=25 -> 0`, `18 -> 15`, `12 -> 42`, `7 -> 75`, `<=4 -> 100`.
4. `listing_copy_completeness_pct` ($u = 0.20$, `quick_win`): `>=95% -> 0`, `80% -> 20`, `60% -> 52`, `<=35% -> 100`.

### Pillar 5: Guest Satisfaction (`guest_satisfaction`, $w = 0.14$)
1. `*overall_rating` ($u = 0.40$, `operational`): `>=4.92 -> 0`, `4.85 -> 12`, `4.75 -> 30`, `4.65 -> 55`, `4.50 -> 80`, `<=4.25 -> 100`.
2. `lowest_subrating` ($u = 0.25$, `operational`): `>=4.90 -> 0`, `4.75 -> 20`, `4.60 -> 48`, `4.40 -> 78`, `<=4.15 -> 100`.
3. `recent_low_review_count_90d` ($u = 0.20$, `operational`): `0 -> 0`, `1 -> 38`, `2 -> 72`, `>=3 -> 100`.
4. `total_review_count` ($u = 0.15$, `structural`): `>=30 -> 0`, `15 -> 12`, `8 -> 30`, `3 -> 58`, `0 -> 85`.

### Pillar 6: Revenue Performance (`revenue_performance`, $w = 0.12$)
1. `*revpar_index_pct` ($u = 0.40$, `operational`): `>=105% -> 0`, `95% -> 14`, `85% -> 36`, `70% -> 68`, `<=50% -> 100`.
2. `forward_30d_pace_gap_pct` ($u = 0.25$, `quick_win`): `<=0 -> 0`, `10pp -> 24`, `20pp -> 55`, `35pp -> 95`, `45pp+ -> 100`.
3. `forward_60d_pace_gap_pct` ($u = 0.20$, `operational`): `<=0 -> 0`, `10pp -> 20`, `20pp -> 48`, `35pp -> 90`, `50pp+ -> 100`.
4. `weekend_adr_capture_ratio` ($u = 0.15$, `quick_win`): `>=1.25 -> 0`, `1.15 -> 18`, `1.05 -> 45`, `<=0.95 -> 85`.

---

## 4. Non-Compensatory Composite Architecture & Compound Interaction Traps

### Step 1 — Within-Pillar Bottleneck Geometry ($\lambda_{\text{sub}} = 0.35, p_{\text{sub}} = 4$)
Inside each pillar $i$ with observed sub-factors $O_i \subseteq \{1,\dots,4\}$ and renormalized weights $\tilde{u}_{i,m} = u_{i,m} / \sum_{j \in O_i} u_{i,j}$:
$$S_i = (1 - \lambda_{\text{sub}})\sum_{m \in O_i} \tilde{u}_{i,m} s_{i,m} + \lambda_{\text{sub}}\left(\sum_{m \in O_i} \tilde{u}_{i,m} s_{i,m}^4\right)^{1/4}$$
To prevent floating-point overflow/underflow for arbitrary $p$, both reference implementations evaluate $M_p$ in scale-normalized form:
$$M_p(v, w) = v_{\max}\left(\sum_j w_j \left(\frac{v_j}{v_{\max}}\right)^p\right)^{1/p}, \quad v_{\max} = \max_{j : w_j > 0} v_j$$

### Step 2 — Across-Pillar Bottleneck Composite ($\lambda = 0.42, p = 4$)
Over observed pillars $O \subseteq \{1,\dots,6\}$ with renormalized weights $\tilde{w}_i = w_i / W_{\text{obs}}$ ($W_{\text{obs}} = \sum_{j \in O} w_j$):
$$L = \sum_{i \in O} \tilde{w}_i S_i, \qquad M_4 = \left(\sum_{i \in O} \tilde{w}_i S_i^4\right)^{1/4}, \qquad B = (1 - \lambda) L + \lambda M_4$$

### Step 3 — Headroom-Bounded Noisy-OR Compound Traps ($\tau = 35, D = 65$)
Four documented STR compounding mechanisms activate smoothly only when *both* coupled pillars exceed $\tau = 35$:
1. **Pricing-Conversion Friction Spiral:** `pricing_competitiveness` $\times$ `booking_conversion` ($\gamma_1 = 0.14$)
2. **Pricing-Revenue Yield Leakage:** `pricing_competitiveness` $\times$ `revenue_performance` ($\gamma_2 = 0.12$)
3. **Calendar-Revenue Orphan Leak:** `calendar_restrictions` $\times$ `revenue_performance` ($\gamma_3 = 0.12$)
4. **Trust-Quality Perception Deficit:** `guest_satisfaction` $\times$ `listing_quality` ($\gamma_4 = 0.12$)

For each trap $k$ linking observed pillars $(a_k, b_k)$:
$$I_k = \max\left(0, \frac{S_{a_k} - 35}{65}\right) \cdot \max\left(0, \frac{S_{b_k} - 35}{65}\right) \in [0, 1]$$
$$Q = \prod_{k=1}^{4} (1 - \gamma_k I_k) \in (0, 1], \qquad \Psi = 1 - Q \in [0, 1)$$
$$\text{NIS} = B + (100 - B)\Psi = 100 - (100 - B) Q$$

---

## 5. Formal Theorems & Machine-Checked Proofs

All eight theorems below are machine-verified in `scripts/verify_formal_proofs.py` and `tests/test_formal_proofs.py` using **Z3 SMT (`QF_NRA`)** and **SymPy**.

### Theorem 1 & 2 (Strict Boundedness & Exact Extremes)
Since $L \in [0, 100]$ and $M_4 \in [0, 100]$ by convexity and power-mean monotonicity, $B \in [0, 100]$. Because $\gamma_k \in (0, 1)$ and $I_k \in [0, 1]$, $Q \in (0, 1]$ and $\Psi \in [0, 1)$. Thus $\text{NIS} = (1-\Psi)B + 100\Psi \in [B, 100] \subseteq [0, 100]$, with $\text{NIS}(0,\dots,0)=0$ and $\text{NIS}(100,\dots,100)=100$. $\blacksquare$

### Theorem 3 (Strict Partial Monotonicity & Exact Analytical Sensitivity)
Away from the trap activation boundary $S_i = 35$, $\text{NIS}$ is $C^1$-smooth with exact partial derivatives (verified symbolically to `0` residual in SymPy):
$$\frac{\partial B}{\partial S_i} = (1 - \lambda)\tilde{w}_i + \lambda \tilde{w}_i \left(\frac{S_i}{M_4}\right)^3 \ge 0, \qquad \frac{\partial \Psi}{\partial S_i} = Q \sum_{k : i \in \{a_k, b_k\}} \frac{\gamma_k}{1 - \gamma_k I_k}\frac{\partial I_k}{\partial S_i} \ge 0$$
$$\frac{\partial \text{NIS}}{\partial S_i} = Q \frac{\partial B}{\partial S_i} + (100 - B)\frac{\partial \Psi}{\partial S_i} \ge 0 \quad \forall i$$
By chain rule, sub-factor sensitivity is $\frac{\partial \text{NIS}}{\partial x_{i,m}} = \frac{\partial \text{NIS}}{\partial S_i} \cdot \frac{\partial S_i}{\partial s_{i,m}} \cdot f'_{i,m}(x_{i,m})$. $\blacksquare$

### Theorem 4 (Non-Compensatory Single-Pillar Non-Masking)
For a single critical pillar $S_k \ge 95$ with weight $w_k$ and all other pillars at `0`, $L = w_k S_k$ and $M_4 = S_k w_k^{1/4}$, so $B(w_k, S_k) = S_k\big(0.58 w_k + 0.42 w_k^{1/4}\big)$:
- **Default profile lowest weight** ($w_6 = 0.12, S_6 = 95$): $L = 11.40$, $M_4 = 55.907$, $B = 0.58(11.40) + 0.42(55.907) = \mathbf{30.093} \ge 25.0$.
- **All-profiles global lowest weight** (`urban_short_stay`, $w_6 = 0.10, S_6 = 95$): $L = 9.50$, $M_4 = 53.422$, $B = 0.58(9.50) + 0.42(53.422) = \mathbf{27.947} \ge 25.0$.
- **Universal Z3 Proof:** For *any* custom simplex weight $w_k \ge 0.08$ and $S_k \ge 95$, $B \ge \mathbf{25.63} \ge 25.0$ (Z3 `UNSAT` for $B < 25$). $\blacksquare$

### Theorem 5 (Universal Missing-Data Envelope Theorem)
Let $W_{\text{obs}} = \sum_{i \in O} w_i \in (0, 1]$ and $W_{\text{miss}} = 1 - W_{\text{obs}}$. Setting missing sub-factors to `0` (`nis_min`) and `100` (`nis_max`) yields $0 \le S_i^{\min} \le S_i^{\text{obs}} \le S_i^{\max} \le 100$ inside every observed pillar $i \in O$, and $S_j^{\min}=0, S_j^{\max}=100$ for every unobserved pillar $j \notin O$. Across pillars:
1. $L_{\min} = W_{\text{obs}} L_{\text{obs}} \le L_{\text{obs}}$ and $L_{\max} = W_{\text{obs}} L_{\text{obs}} + W_{\text{miss}}\cdot 100 \ge (W_{\text{obs}} + W_{\text{miss}})L_{\text{obs}} = L_{\text{obs}}$.
2. $(M_4^{\min})^4 = W_{\text{obs}} (M_4^{\text{obs}})^4 \le (M_4^{\text{obs}})^4 \implies M_4^{\min} \le M_4^{\text{obs}}$.
3. Since $M_4^{\text{obs}} \le 100$, $(M_4^{\max})^4 = W_{\text{obs}}(M_4^{\text{obs}})^4 + W_{\text{miss}}\cdot 100^4 \ge (W_{\text{obs}} + W_{\text{miss}})(M_4^{\text{obs}})^4 = (M_4^{\text{obs}})^4 \implies M_4^{\text{obs}} \le M_4^{\max}$.
4. Combining $B_{\min} \le B_{\text{obs}} \le B_{\max}$ with $\Psi_{\min} \le \Psi_{\text{obs}} \le \Psi_{\max}$ and Theorem 3 yields $0 \le \text{nis}_{\min} \le \text{nis}_{\text{obs}} \le \text{nis}_{\max} \le 100$ universally (machine-verified via Z3 `UNSAT`). $\blacksquare$

### Theorem 6 (Exact Analytical Weight Gradient & Missing-Pillar Quotient Rule)
For calibration over listings with arbitrary observed pillar masks $O_n$ and total observed weight $W_n = \sum_{j \in O_n} w_j$:
$$g_{n,i} = \frac{\partial \text{NIS}_n}{\partial \tilde{w}_{n,i}} = Q_n\left[(1-\lambda)S_{n,i} + \frac{\lambda}{4} M_{4,n}^{-3} S_{n,i}^4\right], \qquad \frac{\partial \text{NIS}_n}{\partial w_i} = \mathbf{1}[i \in O_n]\frac{g_{n,i} - \sum_{j \in O_n}\tilde{w}_{n,j} g_{n,j}}{W_n}$$
Minimizing $\frac{1}{N}\sum_n \ell(\text{NIS}_n(w) - y_n) + \frac{\alpha}{2}\|w - w_{\text{prior}}\|_2^2$ via Spectral Projected Gradient (Barzilai-Borwein + Armijo backtracking) converges on the constrained simplex $\{w_i \ge w_{\min}, \sum w_i = 1\}$ with verifiable KKT residual $\|w - \Pi_\Delta(w - \nabla\mathcal{L}(w))\|_2 \to 0$ and zero missing-pillar imputation bias. $\blacksquare$

### Theorem 7 (Exact Cooperative Shapley Attribution & Three-Way Decomposition)
For observed pillars $O$ with fixed normalized weights $\tilde{w}$, define coalition value $v(C) = \text{NIS}(S^{(C)}; \tilde{w})$ where $S^{(C)}_i = S_i$ for $i \in C$ and $0$ otherwise. Because $v(\emptyset) = 0$ and $v(O) = \text{NIS}_{\text{obs}}$, exact Shapley values over the $2^{|O|} \le 64$ coalitions:
$$\phi_i = \sum_{C \subseteq O \setminus \{i\}} \frac{|C|!(|O|-|C|-1)!}{|O|!}\big[v(C \cup \{i\}) - v(C)\big]$$
satisfy **Efficiency** ($\sum_{i \in O} \phi_i = \text{NIS}_{\text{obs}}$), **Null-Player** ($S_i = 0 \implies \phi_i = 0$), and **Additive Mechanical Linearity**:
$$\phi_i = \underbrace{(1-\lambda)\tilde{w}_i S_i}_{\text{linear\_share}} + \underbrace{\big(\phi_i^{\text{base}} - (1-\lambda)\tilde{w}_i S_i\big)}_{\text{bottleneck\_share}} + \underbrace{\big(\phi_i - \phi_i^{\text{base}}\big)}_{\text{trap\_share}}$$
eliminating the non-additive attribution gap inherent to independent single-factor deltas. $\blacksquare$

### Theorem 8 (Epistemic Information Gain / Uncertainty Contraction)
Let $W_0 = \text{nis}_{\max} - \text{nis}_{\min}$ be the current epistemic uncertainty width. Observing any missing sub-factor $j$ at any realized severity $s \in [0, 100]$ replaces $[0, 100]$ with $[s, s]$ on sub-factor $j$, guaranteeing $\text{nis}_{\min}(j \leftarrow s) \ge \text{nis}_{\min}$ and $\text{nis}_{\max}(j \leftarrow s) \le \text{nis}_{\max}$ by Theorem 3, hence $0 \le W(j \leftarrow s) \le W_0$. Ranking missing sub-factors by expected interval collapse $W_0 - \frac{1}{3}[W(0) + W(50) + W(100)]$ and guaranteed minimax collapse $\min_{s \in \{0,50,100\}}(W_0 - W(s))$ provides an exact, distribution-free Value-of-Information measurement queue. $\blacksquare$

---

## 6. Counterfactual Remediation, Multi-Fix Synergy & Effort-Adjusted ROI

1. **O(1) Incremental Counterfactual Queue (`priority_fixes`):** Simulates setting each observed friction sub-factor $j$ to `healthy_target` (`severity = 0`) by mutating only pillar $i$'s accumulators, ranking fixes by `delta_nis` and exposing effort-normalized `roi_points_per_effort` (`quick_win = 1.0`, `operational = 2.5`, `structural = 5.0`).
2. **Sequential Multi-Fix Roadmaps (`remediation_plan_impact`, `remediation_plan_roi`):** Iteratively applies the highest-impact or highest-ROI remaining fix until reaching the Low Negative Impact threshold (`< 25.0`), reporting step-by-step marginal and cumulative NIS reduction.
3. **Exact Synergy Pair Detection (`synergy_pairs`):** Evaluates pairwise joint reductions among top actionable fixes to compute $\text{synergy}(A, B) = \Delta(A \cup B) - [\Delta(A) + \Delta(B)]$, explicitly surfacing super-additive bottleneck/compound-trap unlocks (`synergy > 0`) missed by single-factor queues.
