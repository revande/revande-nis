# Revande Negative Impact Score (NIS)

An open-source diagnostic algorithm, formal mathematical specification, and free browser tool that identifies and scores factors potentially hurting an Airbnb listing's visibility, conversion, and revenue.

> **Independent Model Notice:** The Revande Negative Impact Score (NIS) is **Revande's independent, open-source diagnostic model**, **not** Airbnb's internal ranking algorithm. It is not affiliated with or endorsed by Airbnb and does not claim to reveal proprietary platform weights.

## Overview

- **Hosted Free Web Audit:** [https://revande.com/airbnb-listing-audit](https://revande.com/airbnb-listing-audit)
- **AI Agent MCP Server (`revande-nis-mcp`):** Pure-stdlib JSON-RPC 2.0 MCP server with **16 frontier tools** and **Plain-English Focus Mode output by default** (`nis_focus_run` 1-card-at-a-time walkthrough + everyday English reply parser, BYOK Firecrawl `/v2/scrape` Airbnb scraping + zero-credit `scrape_ref` cache + comp benchmarking + optional metrics intake, combinatorial Pareto fix optimizer, head-to-head Shapley listing comparison, parameterized revenue-at-risk scenarios, one-shot plain-English action plans, Focus Mode quiz, stress tests, portfolio triage, and simplex calibration), 2 resources, and 2 agent prompts — see [MCP.md](MCP.md).
- **Scale:** `0` to `100` (higher score = greater estimated negative impact).
- **Six Core Negative Impact Pillars:**
  1. **Pricing Competitiveness** (`24%` default prior — bi-directional: detects both overpricing resistance and early-sellout underpricing leakage)
  2. **Booking Conversion** (`20%` default prior)
  3. **Calendar Restrictions** (`16%` default prior)
  4. **Listing Quality** (`14%` default prior)
  5. **Guest Satisfaction** (`14%` default prior)
  6. **Revenue Performance** (`12%` default prior)
- **Mathematical & Algorithmic Architecture (v1.1.0):**
  - **Non-Compensatory Bottleneck Geometry:** Blends weighted linear means with a scale-normalized fourth-power bottleneck norm ($M_4$) inside each pillar ($\lambda_{\text{sub}} = 0.35$) and across pillars ($\lambda = 0.42$), formally proved via Z3 SMT to prevent single-pillar masking across all market profiles.
  - **Headroom-Bounded Compound Traps:** Four Noisy-OR interaction traps (`Pricing-Conversion Friction Spiral`, `Pricing-Revenue Yield Leakage`, `Calendar-Revenue Orphan Leak`, `Trust-Quality Perception Deficit`) preserve exact `[0, 100]` bounds and strict analytical monotonicity everywhere.
  - **Epistemic Missing-Data Honesty & EVOI Measurement Queue:** Missing inputs are never silently guessed; every evaluation outputs exact analytical bounds `[nis_min, nis_max]` (proved via Z3 Universal Envelope Theorem), `weighted_data_coverage_pct`, `confidence_tier`, and an **EVOI Next-Best-Measurement Queue** ranking which missing signals collapse uncertainty fastest.
  - **Exact Cooperative Shapley Attribution & Multi-Fix Synergy:** Exact $O(2^K K)$ Shapley decomposition guarantees $\sum \phi_i = \text{NIS}$ to machine precision (`< 1e-12`), splitting every pillar's drag into `linear_share + bottleneck_share + trap_share`, paired with effort-ROI sequential remediation roadmaps and super-additive synergy pair detection.
  - **Nonlinear Simplex Portfolio Calibrator:** Spectral Projected Gradient (Barzilai-Borwein + Armijo backtracking) optimizes the full nonlinear $M_4$ + Noisy-OR objective with exact missing-pillar quotient-rule gradients, optional Huber robust loss, auto-L2 cross-validation gate (prevents small-$N$ overfitting), bootstrap 95% confidence intervals, and Jacobian condition-number identifiability diagnostics.
  - **Machine-Checked Formal Verification & 100-Vector Cross-Runtime Parity:** One canonical SHA-256-verified JSON spec (`spec/nis_v1_spec.json`, bundled in wheel package data) drives both Python (`src/revande_nis`) and zero-dependency browser JavaScript (`web/nis-engine.js`) with verified `0.0` parity across 100 golden vectors and machine-checked Z3 SMT + SymPy + Hypothesis proofs.

## Repository Structure

```text
revande-nis/
├── SPEC.md                     # Formal mathematical specification v1.1.0 & Theorems 1-8
├── spec/
│   ├── nis_v1_spec.json        # Canonical machine-readable algorithm spec
│   └── golden_vectors.json     # 100 cross-runtime parity + Shapley test vectors
├── src/revande_nis/            # Self-contained MIT Python package & CLI (PEP 561 typed)
│   ├── spec_loader.py          # 15-invariant spec validator & CompiledSpec flat indexer
│   ├── engine.py               # Fast O(1)-incremental NIS engine & hardware-sqrt M4 kernel
│   ├── analytics.py            # Exact calculus, Shapley attribution, roadmaps, synergy, EVOI
│   ├── calibrate.py            # Nonlinear SPG simplex calibrator + CV gate + bootstrap CIs
│   ├── batch.py                # Multi-listing CSV triage & systemic Shapley portfolio summary
│   ├── cli.py                  # revande-nis CLI (score, explain, simulate, batch, calibrate, scrape, activate, focus, mcp, bench)
│   ├── firecrawl_scraper.py    # Pure-stdlib BYOK Firecrawl v1 adapter, 24/24-canonical Airbnb extractor & 30m TTL scrape_ref cache
│   ├── frontier.py             # Combinatorial Pareto fix optimizer, head-to-head Shapley diff, revenue-at-risk & playbooks
│   ├── quick_quiz.py           # Plain-English 6-to-12 Focus Mode conversational intake
│   ├── focus_presenter.py      # Plain-English Focus Mode card renderer + zero-jargon/readability self-auditor
│   ├── focus_walkthrough.py    # Stateful 1-card-at-a-time Focus Mode walkthrough (`nis_focus_run`) + plain-English reply parser
│   ├── mcp_server.py           # Pure-stdlib JSON-RPC 2.0 MCP server (16 frontier tools, Plain-English Focus Mode default, <=25 MiB RSS)
│   └── data/nis_v1_spec.json   # Byte-identical wheel-bundled canonical spec
├── MCP.md                      # AI agent MCP setup (Claude Desktop, Claude Code, Cursor, Codex)
├── web/                        # Zero-backend free interactive diagnostic tool
│   ├── index.html              # Self-contained interactive NIS diagnostic app
│   ├── nis-engine.js           # Zero-dependency JS engine (exact Python parity)
│   └── nis-spec.js             # Compiled canonical spec bundle
├── examples/                   # Illustrative synthetic portfolio CSV
├── scripts/                    # Spec sync, golden vectors, activator launcher, Z3/SymPy prover
└── tests/                      # Formal Z3/SymPy/Hypothesis proofs, 100-vector JS parity, math, OSS hygiene checks
```

## Quickstart (Python & CLI)

```bash
# Score an illustrative synthetic preset (includes exact Shapley attribution & fixes)
PYTHONPATH=src python3 -m revande_nis.cli score --preset fully_booked_underpriced

# Deep analytical explanation (Shapley, gradients, sequential ROI roadmap, synergies, EVOI)
PYTHONPATH=src python3 -m revande_nis.cli explain --preset overpriced_conversion_stall

# Simulate a multi-fix bundle and measure joint synergy bonus
PYTHONPATH=src python3 -m revande_nis.cli simulate --preset overpriced_conversion_stall \
  --fix adr_vs_comp_pct --fix conversion_rate_vs_market_ratio

# Score a multi-listing CSV portfolio with systemic Shapley drag breakdown
PYTHONPATH=src python3 -m revande_nis.cli batch examples/sample_portfolio.csv --format markdown

# Verify canonical spec integrity (15 structural & monotonicity invariants)
PYTHONPATH=src python3 -m revande_nis.cli verify-spec

# Branded Revande Activation Wizard (Revande Logo Web Portal or Gold ANSI TUI; saves Firecrawl key mode 0600)
python3 scripts/revande_activate.py          # or: revande-nis activate
python3 scripts/revande_activate.py --cli    # terminal-only Gold ANSI activator
python3 scripts/revande_activate.py --status # check status (never prints secrets)
PYTHONPATH=src python3 -m revande_nis.cli scrape https://www.airbnb.com/rooms/12345678 \
  --comp https://www.airbnb.com/rooms/23456789 --metrics-json my_optional_metrics.json

# Run local throughput benchmark
PYTHONPATH=src python3 -m revande_nis.cli bench --n 2000
```

```python
from revande_nis import evaluate_nis, explain_nis

result = evaluate_nis(
    {
        "adr_vs_comp_pct": -28.0,
        "early_sellout_underpricing_gap_days": 45.0,
        "revpar_index_pct": 78.0,
        "overall_rating": 4.94,
    },
    market_profile="default",
)
print(result.nis, result.nis_min, result.nis_max, result.pricing_regime)
print([(s.pillar_id, s.shapley_points) for s in result.pillar_shapley])

explanation = explain_nis({"adr_vs_comp_pct": 22.0, "overall_rating": 4.71})
print("Next best missing metric to measure:", explanation.next_best_measurements[0])
```

## Verification & Formal Proofs

```bash
python3 scripts/sync_web_spec.py
python3 scripts/verify_formal_proofs.py
python3 scripts/run_tests.py -v tests
```

## Security & Privacy

- The browser diagnostic (`web/index.html`) runs 100% client-side with no account, email gate, or telemetry.
- Optional Firecrawl BYOK keys are stored locally at `~/.config/revande-nis/firecrawl.key` (`0600` inside `0700` directory), never accepted in MCP tool arguments, and pinned strictly to `https://api.firecrawl.dev/v2/scrape` with Airbnb HTTPS allowlisting and `<untrusted_listing_content>` fencing.
- See [SECURITY.md](SECURITY.md) for the full security model and vulnerability reporting instructions.

## License

MIT License — see [LICENSE](LICENSE).
