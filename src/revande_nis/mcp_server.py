"""Pure-stdlib JSON-RPC 2.0 MCP Server for Revande Negative Impact Score (NIS).

Designed for AI agents (Claude Desktop, Claude Code, Cursor, Codex, Antigravity,
Windsurf, and custom MCP clients) to run deterministic 0-100 Airbnb listing
diagnostics, Focus Mode interviews, exact Shapley attribution, counterfactual
fix simulations, EVOI next-best-measurement guidance, portfolio triage, and
nonlinear simplex weight calibration.

Zero external runtime dependencies (pure Python stdlib, <=25 MiB cold RSS).

Independent Model Notice: The Revande Negative Impact Score (NIS) is Revande's
independent open-source diagnostic model, not Airbnb's internal ranking algorithm.
"""

from __future__ import annotations

import csv
from dataclasses import asdict
import io
import json
from pathlib import Path
import sys
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "revande-nis"
SERVER_VERSION = "1.1.0"

SERVER_INSTRUCTIONS = (
    "Revande NIS speaks to Airbnb hosts in Plain-English Focus Mode by default. "
    "Every tool response starts with a ready-to-share plain-English Focus Mode card "
    "(content[0] and focus_mode.plain_english) followed by structured JSON for chaining. "
    "Show ONLY the current Focus Mode step in everyday host language: never dump raw JSON, "
    "snake_case field names, statistical jargon (Shapley, EVOI, Noisy-OR, M4, Pareto, simplex, epistemic), "
    "or future steps ahead unless the host explicitly asks for the full technical breakdown. "
    "If Firecrawl is not activated yet, tell the host to run `revande-nis activate` (or `python3 scripts/revande_activate.py`) "
    "to open the branded Revande Activation Window and connect their Firecrawl API key safely (never paste raw keys into chat). "
    "At the final takeaway, proactively ask the host which automated follow-up they want next: "
    "(1) compare against a nearby competitor link, (2) test a custom what-if fix, (3) audit a whole portfolio CSV or list of Airbnb links, "
    "or (4) show the full breakdown — all handled automatically through `nis_focus_run`. "
    "Keep the short note that Revande NIS is Revande's independent open-source diagnostic check, "
    "not Airbnb's internal ranking algorithm."
)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent

TOOLS: list[dict[str, Any]] = [
    {
        "name": "nis_focus_run",
        "description": (
            "Recommended Focus Mode walkthrough runner for Airbnb hosts. Runs or advances a calm, "
            "plain-English, 1-card-at-a-time diagnostic (`score` -> `sharpen` -> `biggest_drag` -> "
            "`first_fix` -> `biggest_risk` -> `dollar_impact` -> `summary`) without ever dumping "
            "future steps, raw JSON, or math jargon. Accepts a `listing_url` (using your server-side "
            "BYOK Firecrawl key), a cached `scrape_ref` (0 extra credits), `inputs`, `preset`, "
            "`quiz_answers`, OR an existing `session_id` plus the host's everyday plain-English `reply` "
            "(e.g. '$180 cleaning fee on $220/night', 'about 15% pricier', 'Instant Book is off', 'skip')."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Opaque Focus Mode session ID returned by the previous nis_focus_run step.",
                },
                "action": {
                    "type": "string",
                    "enum": [
                        "start",
                        "next",
                        "back",
                        "skip",
                        "stay",
                        "summary",
                        "compare_competitor",
                        "what_if_fix",
                        "portfolio_audit",
                        "full_breakdown",
                    ],
                    "default": "start",
                    "description": "Navigation or automated follow-up action for the Focus Mode card stepper.",
                },
                "step": {
                    "type": "string",
                    "enum": [
                        "score",
                        "sharpen",
                        "biggest_drag",
                        "first_fix",
                        "biggest_risk",
                        "dollar_impact",
                        "summary",
                        "compare_competitor",
                        "what_if_fix",
                        "portfolio_audit",
                        "full_breakdown",
                    ],
                    "description": "Optional explicit Focus Mode card or automated follow-up to open.",
                },
                "reply": {
                    "type": "string",
                    "description": (
                        "Host's everyday plain-English reply to the current Focus Mode question (or 'skip'), "
                        "OR an automated follow-up request: a competitor Airbnb link, a what-if question "
                        "('What if I drop my cleaning fee to $95 and turn on Instant Book?'), a portfolio CSV path/URLs, "
                        "or 'show full breakdown'."
                    ),
                },
                "listing_url": {
                    "type": "string",
                    "description": "Optional official HTTPS Airbnb listing URL to auto-scrape with server BYOK Firecrawl key.",
                },
                "comp_url": {
                    "type": "string",
                    "description": "Optional nearby competitor Airbnb URL to compare head-to-head automatically via Firecrawl.",
                },
                "comp_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 5,
                    "default": [],
                    "description": "Optional 1-5 comparable Airbnb listing URLs to benchmark price.",
                },
                "portfolio_csv_path": {
                    "type": "string",
                    "description": "Optional local CSV path for automated portfolio audit inside Focus Mode.",
                },
                "portfolio_csv_text": {
                    "type": "string",
                    "description": "Optional inline CSV text for automated portfolio audit inside Focus Mode.",
                },
                "portfolio_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 25,
                    "description": "Optional list of Airbnb URLs to auto-scrape via Firecrawl and rank worst-first.",
                },
                "scrape_ref": {
                    "type": "string",
                    "description": "Optional cached snapshot ref from nis_scrape_and_score_listing (0 extra Firecrawl credits).",
                },
                "listing_label": {
                    "type": "string",
                    "description": "Friendly listing name shown in Focus Mode cards.",
                },
                "inputs": {
                    "type": "object",
                    "description": "Optional exact numeric NIS sub-factor metrics.",
                },
                "preset": {
                    "type": "string",
                    "description": "Optional illustrative synthetic preset ID.",
                },
                "quiz_answers": {
                    "type": "object",
                    "description": "Optional Focus Mode quiz answers.",
                },
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
                "annual_revenue_usd": {"type": "number"},
                "nightly_rate_usd": {"type": "number"},
                "occupancy_pct": {"type": "number"},
                "fix_cost_usd": {"type": "number"},
                "max_effort_points": {"type": "number", "default": 4.0},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_audit_intake",
        "description": (
            "Start any Airbnb listing audit here. Checks whether a Bring-Your-Own Firecrawl API key "
            "(FIRECRAWL_API_KEY env var or mode-0600 ~/.config/revande-nis/firecrawl.key) is configured on the "
            "server (never returns the key) and returns the structured intake options so the AI agent can ask "
            "the user for: (1) their Firecrawl API key setup + Airbnb listing URL (plus optional comparable URLs) "
            "to auto-scrape public signals, AND/OR (2) optional host metrics or the 45-second Focus Mode quiz."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "listing_url": {
                    "type": "string",
                    "description": "Optional Airbnb listing URL if the user already shared one.",
                },
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_scrape_and_score_listing",
        "description": (
            "Scrape an official HTTPS Airbnb listing URL (plus optional 1-5 comparable Airbnb URLs for empirical "
            "ADR benchmarking) using the server-configured BYOK Firecrawl API key (FIRECRAWL_API_KEY, ~1 credit "
            "per URL; never passed in tool args), fence untrusted listing prose inside <untrusted_listing_content>, "
            "merge optional user-supplied metrics or Focus Mode quiz answers (user metrics always take precedence), "
            "and score with Revande NIS v1.1.0. If no Firecrawl key is configured yet, returns status='needs_input' "
            "guiding the agent to ask the user to set FIRECRAWL_API_KEY or supply optional metrics/Focus Mode answers."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "listing_url": {
                    "type": "string",
                    "description": "Official HTTPS Airbnb listing URL (https://www.airbnb.com/rooms/<id>).",
                },
                "comp_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 5,
                    "default": [],
                    "description": "Optional 1-5 comparable Airbnb listing URLs to benchmark ADR vs comp set.",
                },
                "metrics": {
                    "type": "object",
                    "description": (
                        "Optional exact numeric NIS sub-factor metrics supplied by the host or PMS "
                        "(e.g. adr_vs_comp_pct, conversion_rate_vs_market_ratio, forward_30d_pace_gap_pct, "
                        "revpar_index_pct). Always take precedence over scraped estimates."
                    ),
                },
                "quiz_answers": {
                    "type": "object",
                    "description": "Optional plain-English Focus Mode quiz answers for private pillars.",
                },
                "raw_markdown": {
                    "type": "string",
                    "description": "Optional pre-scraped listing Markdown if the calling agent already scraped the page.",
                },
                "raw_html": {
                    "type": "string",
                    "description": "Optional pre-scraped listing HTML for JSON-LD and embedded signal extraction.",
                },
                "scrape_ref": {
                    "type": "string",
                    "description": (
                        "Optional opaque snapshot reference returned by a prior nis_scrape_and_score_listing call. "
                        "Pass scrape_ref together with optional `metrics` or `quiz_answers` to re-score in <1 ms "
                        "with 0 additional Firecrawl credits spent."
                    ),
                },
                "force_refresh": {
                    "type": "boolean",
                    "default": False,
                    "description": "Bypass the 30-minute in-process URL snapshot cache and force a fresh Firecrawl scrape.",
                },
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_get_spec",
        "description": (
            "Return the canonical Revande Negative Impact Score (NIS) v1.1.0 schema: "
            "6 pillars & weights, 24 sub-factors (IDs, units, healthy targets, valid min/max bounds, effort tiers), "
            "4 market profiles, 4 compound traps, 4 illustrative synthetic presets, SHA-256 digest, and the "
            "independent-model notice. Call this first when mapping PMS/Airbnb metrics into NIS inputs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_breakpoints": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include full piecewise-linear severity breakpoints for every sub-factor.",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_score_listing",
        "description": (
            "Score an Airbnb listing on the 0-100 Revande Negative Impact Score (higher = greater estimated "
            "negative impact on visibility, conversion, and revenue). Accepts any partial or full subset of "
            "the 24 sub-factors (never guesses missing values; outputs exact analytical [nis_min, nis_max] bounds), "
            "signed pricing_regime, exact Shapley pillar attribution, active compound traps, and ranked Fix-First queue."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "inputs": {
                    "type": "object",
                    "description": (
                        "Map of subfactor_id -> numeric value (or null). Unknown keys are ignored and reported. "
                        "Call nis_get_spec to inspect all 24 subfactor IDs and units."
                    ),
                },
                "preset": {
                    "type": "string",
                    "description": (
                        "Optional illustrative synthetic preset ID instead of raw inputs "
                        "(e.g. 'fully_booked_underpriced', 'overpriced_conversion_stall')."
                    ),
                },
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
                "custom_weights": {
                    "type": "object",
                    "description": "Optional custom pillar weights mapping pillar_id -> positive float (auto-normalized).",
                },
                "strict_bounds": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, reject out-of-range metric values instead of clamping to domain bounds.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_score_quick_quiz",
        "description": (
            "Run Revande's plain-English 6-to-12 Focus Mode diagnostic for hosts who do not have raw PMS numbers. "
            "Call with answers={} to get Step 1, or pass answers incrementally (values 0..3 or 'skip' for "
            "pricing/conversion/calendar/listing/trust/revenue and optional *_followup keys) to receive strictly "
            "the next Focus Mode question plus live partial or final NIS evaluation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "answers": {
                    "type": "object",
                    "description": (
                        "Focus Mode answers keyed by pricing, pricing_followup, conversion, conversion_followup, "
                        "calendar, calendar_followup, listing, listing_followup, trust, trust_followup, "
                        "revenue, revenue_followup (integers 0..3 or 'skip')."
                    ),
                    "default": {},
                },
                "exact_overrides": {
                    "type": "object",
                    "description": "Optional exact numeric sub-factor values that override quiz estimates.",
                },
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_explain_listing",
        "description": (
            "Run deep root-cause analysis on a listing: exact Shapley attribution (linear + M4 bottleneck + trap shares), "
            "analytical partial-derivative sensitivities, optimal sequential effort-ROI remediation roadmap to reach target_nis, "
            "super-additive multi-fix synergy pairs, and EVOI Next-Best-Measurement Queue showing which missing metric "
            "to ask for or fetch next to shrink uncertainty [nis_min, nis_max] fastest."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "inputs": {"type": "object", "description": "Subfactor metrics map."},
                "preset": {"type": "string", "description": "Optional illustrative preset ID."},
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
                "target_nis": {
                    "type": "number",
                    "default": 25.0,
                    "description": "Target NIS threshold for the sequential remediation roadmap (default 25.0 = Low).",
                },
                "max_roadmap_steps": {
                    "type": "integer",
                    "default": 8,
                    "minimum": 1,
                    "maximum": 24,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_simulate_fixes",
        "description": (
            "Simulate applying a bundle of fixes (either remediating subfactor IDs to healthy targets or supplying "
            "explicit target_overrides) and compute exact baseline_nis, projected_nis, joint_delta_nis, individual deltas, "
            "synergy_bonus (compound trap deactivation), and deactivated traps."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "inputs": {"type": "object", "description": "Current listing subfactor metrics."},
                "preset": {"type": "string", "description": "Optional illustrative preset ID."},
                "fixes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of subfactor_ids to move to their canonical healthy target.",
                    "default": [],
                },
                "target_overrides": {
                    "type": "object",
                    "description": "Optional map of subfactor_id -> explicit target numeric value for partial what-if tests.",
                    "default": {},
                },
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_stress_test_listing",
        "description": (
            "Run 5 standardized STR operational shock scenarios (ADR overpricing/underpricing drift, bad review shock, "
            "tightened minimum stay, etc.) to measure listing fragility and compound-trap tipping risk."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "inputs": {"type": "object", "description": "Current listing subfactor metrics."},
                "preset": {"type": "string", "description": "Optional illustrative preset ID."},
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_score_portfolio",
        "description": (
            "Score and triage a multi-listing STR portfolio from inline JSON records, raw CSV text, or a local CSV path. "
            "Ranks listings worst-first by NIS, aggregates fleet-wide systemic Shapley drag, pricing regimes, "
            "top fleet fixes, most missing signals, and optionally renders a Markdown triage report."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "records": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Array of listing objects (listing_id, listing_name, plus subfactor metrics).",
                },
                "csv_text": {
                    "type": "string",
                    "description": "Raw CSV string with header row (listing_id, listing_name, subfactor columns).",
                },
                "csv_path": {
                    "type": "string",
                    "description": "Optional local filesystem path to a portfolio CSV file.",
                },
                "listing_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 25,
                    "description": "Optional array of up to 25 official HTTPS Airbnb listing URLs to auto-scrape via BYOK Firecrawl and rank worst-first.",
                },
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
                "include_markdown": {"type": "boolean", "default": True},
                "top_n": {
                    "type": "integer",
                    "default": 25,
                    "minimum": 1,
                    "maximum": 500,
                    "description": "Max ranked listing summaries to return in the JSON array.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_calibrate_weights",
        "description": (
            "Fit custom NIS pillar weights on the constrained probability simplex directly against the full nonlinear "
            "M4 + Noisy-OR objective from historical listing outcomes (requires >= 3 records). Includes out-of-sample "
            "cross-validation overfitting gate, paired bootstrap 95% CIs, and Jacobian identifiability diagnostics."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "records": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Historical listing records containing subfactor metrics plus target_field (0-100).",
                },
                "target_field": {"type": "string", "default": "observed_negative_impact"},
                "regularization_l2": {
                    "description": "Non-negative float L2 shrinkage toward default prior, or 'auto' for CV selection.",
                    "default": "auto",
                },
                "loss": {"type": "string", "enum": ["mse", "huber"], "default": "mse"},
                "huber_delta": {"type": "number", "default": 10.0},
                "bootstrap_samples": {"type": "integer", "default": 40, "minimum": 0, "maximum": 400},
                "require_cv_improvement": {"type": "boolean", "default": True},
            },
            "required": ["records"],
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_optimize_fix_plan",
        "description": (
            "Exact combinatorial effort-budgeted fix optimizer and non-dominated Pareto frontier solver. "
            "Unlike greedy 1-at-a-time ranking, searches subsets of degraded editable subfactors under "
            "`max_effort_points`, `max_fixes`, `allowed_effort_tiers`, and `locked_subfactors` to find the "
            "provably optimal fix bundle that breaks super-additive Noisy-OR compound traps. Supports `inputs`, "
            "`preset`, `quiz_answers`, or zero-credit `scrape_ref`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "inputs": {"type": "object", "description": "Subfactor metrics map."},
                "preset": {"type": "string", "description": "Optional illustrative preset ID."},
                "quiz_answers": {"type": "object", "description": "Optional Focus Mode quiz answers."},
                "scrape_ref": {"type": "string", "description": "Optional cached scrape_ref handle (0 extra Firecrawl credits)."},
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
                "max_effort_points": {
                    "type": "integer",
                    "default": 4,
                    "minimum": 1,
                    "maximum": 20,
                    "description": "Total operator effort budget (quick_win=1, operational=2, structural=4).",
                },
                "max_fixes": {"type": "integer", "default": 4, "minimum": 1, "maximum": 6},
                "allowed_effort_tiers": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["quick_win", "operational", "structural"]},
                    "description": "Optional whitelist of effort tiers (e.g. ['quick_win'] for same-day fixes).",
                },
                "locked_subfactors": {
                    "type": "array",
                    "items": {"type": "string"},
                    "default": [],
                    "description": "Subfactors that cannot be edited immediately (e.g. ['overall_rating', 'total_review_count']).",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_compare_listings",
        "description": (
            "Exact head-to-head Shapley attribution diff between Listing A (baseline / your listing) and "
            "Listing B (competitor / after-remediation). Computes exact `delta_nis`, per-pillar Shapley deltas "
            "summing identically to `delta_nis`, activated/deactivated compound traps, pricing regime shift, "
            "and top subfactor drivers. Accepts `inputs_a`/`inputs_b`, `preset_a`/`preset_b`, or `scrape_ref_a`/`scrape_ref_b`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "inputs_a": {"type": "object", "description": "Metrics map for Listing A (baseline)."},
                "inputs_b": {"type": "object", "description": "Metrics map for Listing B (comparison)."},
                "preset_a": {"type": "string", "description": "Optional preset ID for Listing A."},
                "preset_b": {"type": "string", "description": "Optional preset ID for Listing B."},
                "scrape_ref_a": {"type": "string", "description": "Optional cached scrape_ref for Listing A (0 extra credits)."},
                "scrape_ref_b": {"type": "string", "description": "Optional cached scrape_ref for Listing B (0 extra credits)."},
                "listing_url_a": {"type": "string", "description": "Optional official HTTPS Airbnb URL for Listing A (auto-scraped via BYOK Firecrawl)."},
                "listing_url_b": {"type": "string", "description": "Optional official HTTPS Airbnb URL for Listing B (competitor auto-scraped via BYOK Firecrawl)."},
                "label_a": {"type": "string", "default": "Listing A (Baseline)"},
                "label_b": {"type": "string", "default": "Listing B (Comparison)"},
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_estimate_revenue_at_risk",
        "description": (
            "Transparent, parameterized operator scenario model translating NIS and an explicit or auto-optimized "
            "fix bundle into monthly/annual revenue exposure and payback envelopes [conservative, base, upside]. "
            "Requires owner-supplied `annual_revenue_usd` (or `nightly_rate_usd` + `occupancy_pct`). Explicitly "
            "discloses elasticity assumptions and never fabricates guaranteed Airbnb revenue forecasts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "inputs": {"type": "object", "description": "Listing subfactor metrics."},
                "preset": {"type": "string", "description": "Optional illustrative preset ID."},
                "quiz_answers": {"type": "object", "description": "Optional Focus Mode quiz answers."},
                "scrape_ref": {"type": "string", "description": "Optional cached scrape_ref (0 extra credits)."},
                "annual_revenue_usd": {"type": "number", "description": "Owner-supplied trailing 12-month gross revenue in USD."},
                "nightly_rate_usd": {"type": "number", "description": "Owner-supplied average nightly rate (paired with occupancy_pct)."},
                "occupancy_pct": {"type": "number", "description": "Owner-supplied occupancy (0-100 or 0-1, paired with nightly_rate_usd)."},
                "available_nights_per_year": {"type": "integer", "default": 365, "minimum": 1, "maximum": 366},
                "fix_subfactors": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional specific subfactors to price; if omitted, auto-solves the Pareto optimal bundle.",
                },
                "max_effort_points": {"type": "integer", "default": 4, "minimum": 1, "maximum": 20},
                "fix_cost_usd": {"type": "number", "description": "Optional one-time remediation cost in USD to compute payback_months."},
                "elasticity_per_10_nis": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 3,
                    "maxItems": 3,
                    "default": [0.015, 0.03, 0.05],
                    "description": "Explicit [conservative, base, upside] revenue lift fractions per 10 NIS points recovered.",
                },
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_diagnose_listing_playbook",
        "description": (
            "One-shot frontier diagnostic super-tool fusing NIS scoring, exact Shapley pillar attribution, "
            "globally optimal effort-budgeted fix optimization (Pareto frontier), top-3 EVOI missing metrics, "
            "downside operational shock fragility, optional revenue-at-risk scenario envelope, and a ready-to-render "
            "executive Markdown playbook in a single deterministic call. Accepts `inputs`, `preset`, `quiz_answers`, or `scrape_ref`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "inputs": {"type": "object", "description": "Listing subfactor metrics."},
                "preset": {"type": "string", "description": "Optional illustrative preset ID."},
                "quiz_answers": {"type": "object", "description": "Optional Focus Mode quiz answers."},
                "scrape_ref": {"type": "string", "description": "Optional cached scrape_ref (0 extra credits)."},
                "listing_label": {"type": "string", "default": "Airbnb Listing"},
                "market_profile": {
                    "type": "string",
                    "enum": ["default", "urban_short_stay", "vacation_seasonal", "luxury_villa"],
                    "default": "default",
                },
                "max_effort_points": {"type": "integer", "default": 4, "minimum": 1, "maximum": 20},
                "annual_revenue_usd": {"type": "number", "description": "Optional owner-supplied annual revenue to include scenario envelope."},
                "nightly_rate_usd": {"type": "number", "description": "Optional owner-supplied nightly rate."},
                "occupancy_pct": {"type": "number", "description": "Optional owner-supplied occupancy (0-100 or 0-1)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "nis_verify_spec",
        "description": (
            "Verify canonical Revande NIS v1.1.0 spec integrity (all 15 structural & monotonicity invariants), "
            "return spec SHA-256 digest, server version, icon, and frozen PSM status."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

for _tool in TOOLS:
    _schema = _tool.get("inputSchema")
    if isinstance(_schema, dict):
        _props = _schema.setdefault("properties", {})
        _props.setdefault(
            "detail_level",
            {
                "type": "string",
                "enum": ["focus", "full"],
                "default": "focus",
                "description": (
                    "Output presentation depth. Default 'focus' returns a crisp, zero-jargon "
                    "plain-English Focus Mode card showing ONLY the current step (never future steps). "
                    "Use 'full' only when the host explicitly asks for the full breakdown."
                ),
            },
        )

MCP_PROMPTS: list[dict[str, Any]] = [
    {
        "name": "audit_airbnb_listing",
        "description": (
            "Guide an Airbnb host through a 45-second Focus Mode NIS audit (1 question at a time) "
            "or score exact PMS metrics, then produce a Fix-First remediation plan."
        ),
        "arguments": [
            {
                "name": "market_profile",
                "description": "Market profile: default, urban_short_stay, vacation_seasonal, or luxury_villa.",
                "required": False,
            }
        ],
    },
    {
        "name": "triage_str_portfolio",
        "description": (
            "Score a multi-listing Airbnb portfolio, rank worst-impact listings first, "
            "and surface fleet-wide Shapley drag and quickest ROI fixes."
        ),
        "arguments": [
            {
                "name": "market_profile",
                "description": "Market profile for portfolio scoring.",
                "required": False,
            }
        ],
    },
]


def _resolve_inputs(
    args: dict[str, Any],
    *,
    inputs_field: str = "inputs",
    preset_field: str = "preset",
    scrape_ref_field: str = "scrape_ref",
    quiz_field: str = "quiz_answers",
) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    profile = str(args.get("market_profile") or "default")

    quiz = args.get(quiz_field)
    if isinstance(quiz, dict) and quiz:
        from .quick_quiz import evaluate_quick_quiz

        qz = evaluate_quick_quiz(quiz, market_profile=profile)
        merged.update(qz.get("mapped_inputs") or {})

    sref = str(args.get(scrape_ref_field) or "").strip()
    if sref:
        from .firecrawl_scraper import get_scrape_snapshot

        snap = get_scrape_snapshot(sref)
        if snap is None:
            raise ValueError(f"Unknown or expired {scrape_ref_field} '{sref}'.")
        extracted = snap.get("extracted") or {}
        merged.update(extracted.get("extracted_metrics") or {})
        bench = snap.get("comp_benchmark") or {}
        merged.update(bench.get("derived_metrics") or {})

    preset = args.get(preset_field)
    if preset:
        from .spec_loader import get_spec

        spec = get_spec()
        matches = [p for p in spec["illustrative_presets"] if p["id"] == str(preset)]
        if not matches:
            known = ", ".join(p["id"] for p in spec["illustrative_presets"])
            raise ValueError(f"Unknown preset '{preset}'. Available presets: {known}")
        merged.update(matches[0]["inputs"])

    raw_inputs = args.get(inputs_field)
    if raw_inputs is not None:
        if not isinstance(raw_inputs, dict):
            raise ValueError(f"'{inputs_field}' must be an object mapping subfactor_id to numeric value or null.")
        merged.update(raw_inputs)
    return merged


def _handle_tool_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "nis_focus_run":
        from .focus_walkthrough import run_focus_step

        session_id = str(args.get("session_id") or "").strip() or None
        scrape_ref = str(args.get("scrape_ref") or "").strip() or None
        listing_label = str(args.get("listing_label") or "").strip() or None
        profile = str(args.get("market_profile") or "default")
        resolved_inputs: dict[str, Any] = {}

        # Optional live Firecrawl scrape on initial Focus Mode start when listing_url is passed
        raw_url = str(args.get("listing_url") or "").strip()
        if raw_url and not scrape_ref and not session_id:
            scrape_res = _handle_tool_call(
                "nis_scrape_and_score_listing",
                {
                    "listing_url": raw_url,
                    "comp_urls": args.get("comp_urls") or [],
                    "metrics": args.get("inputs") or {},
                    "quiz_answers": args.get("quiz_answers") or {},
                    "market_profile": profile,
                },
            )
            if scrape_res.get("status") != "scored":
                return scrape_res
            scrape_ref = scrape_res.get("scrape_ref")
            ls = scrape_res.get("listing_summary") or {}
            if not listing_label and ls.get("title_untrusted"):
                listing_label = str(ls["title_untrusted"])
            # Load scraped + merged inputs from provenance
            for k, v in (scrape_res.get("extraction_provenance") or {}).items():
                if isinstance(v, dict) and v.get("value") is not None:
                    resolved_inputs[k] = float(v["value"])
        else:
            if any(args.get(k) for k in ("inputs", "preset", "scrape_ref", "quiz_answers")):
                resolved_inputs = _resolve_inputs(args)

        def _scrape_for_focus(url_str: str) -> dict[str, Any]:
            return _handle_tool_call(
                "nis_scrape_and_score_listing",
                {
                    "listing_url": url_str,
                    "market_profile": profile,
                },
            )

        return run_focus_step(
            session_id=session_id,
            action=str(args.get("action") or ("next" if session_id and not args.get("reply") and not args.get("step") and not args.get("comp_url") and not args.get("portfolio_csv_path") and not args.get("portfolio_csv_text") and not args.get("portfolio_urls") else "start")),
            step=str(args.get("step") or "").strip() or None,
            reply=args.get("reply"),
            listing_label=listing_label,
            inputs=resolved_inputs or None,
            scrape_ref=scrape_ref,
            comp_url=str(args.get("comp_url") or "").strip() or None,
            portfolio_csv_path=str(args.get("portfolio_csv_path") or "").strip() or None,
            portfolio_csv_text=args.get("portfolio_csv_text"),
            portfolio_urls=args.get("portfolio_urls"),
            detail_level=str(args.get("detail_level") or "focus"),
            scrape_url_fn=_scrape_for_focus,
            market_profile=profile,
            annual_revenue_usd=args.get("annual_revenue_usd"),
            nightly_rate_usd=args.get("nightly_rate_usd"),
            occupancy_pct=args.get("occupancy_pct"),
            fix_cost_usd=args.get("fix_cost_usd"),
            max_effort_points=float(args.get("max_effort_points", 4.0)),
        )

    if name == "nis_audit_intake":
        from .firecrawl_scraper import (
            PRIVATE_HOST_ONLY_METRICS,
            PUBLIC_SCRAPABLE_METRICS,
            TRUST_DELIMITER_TAG,
            get_firecrawl_key_status,
            validate_airbnb_url,
        )
        from .spec_loader import get_spec

        spec = get_spec()
        fc_status = get_firecrawl_key_status()
        raw_url = str(args.get("listing_url") or "").strip()
        url_check: dict[str, Any] | None = None
        if raw_url:
            try:
                url_check = {"valid": True, "canonical_url": validate_airbnb_url(raw_url)}
            except ValueError as exc:
                url_check = {"valid": False, "error": str(exc)}

        perm_warning = None
        if fc_status.get("permissions_strict_0600") is False:
            perm_warning = (
                "Local Firecrawl key file has overly permissive permissions; run "
                "`chmod 600 ~/.config/revande-nis/firecrawl.key` or re-run `revande-nis setup-firecrawl`."
            )

        if fc_status["configured"]:
            suggested_prompt = (
                "Share your Airbnb listing URL (plus up to 5 comparable Airbnb URLs if you want an ADR benchmark) "
                "and I will scrape the public signals automatically with your configured Firecrawl key. "
                "Optionally, you can also share any private host metrics you have (conversion rate vs market, "
                "next-30d booking pace, RevPAR index) — or skip scraping and take the 45-second Focus Mode quiz."
            )
        else:
            suggested_prompt = (
                "How would you like to audit your Airbnb listing?\n"
                "1. Auto-scrape with your Firecrawl API key: configure FIRECRAWL_API_KEY in your MCP client config "
                "(or run `revande-nis setup-firecrawl` in your terminal — please do not paste your raw API key into chat), "
                "then share your Airbnb listing URL (+ optional 1-5 comparable Airbnb URLs).\n"
                "2. Optional metrics (no API key needed): share any listing numbers you already know (rating, reviews, "
                "min stay, cleaning fee, ADR vs comps, conversion rate, next-30d pace, RevPAR).\n"
                "3. 45-second Focus Mode quiz (no API key or raw numbers needed): reply 'start quiz' and I'll ask "
                "one plain-English question at a time."
            )

        return {
            "ok": True,
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "market_profile": str(args.get("market_profile") or "default"),
            "suggested_user_prompt": suggested_prompt,
            "firecrawl": {
                "configured": fc_status["configured"],
                "source": fc_status["source"],
                "prefix_valid": fc_status["prefix_valid"],
                "permissions_strict_0600": fc_status.get("permissions_strict_0600"),
                "permissions_warning": perm_warning,
                "estimated_credits_per_listing": 1,
                "max_comp_urls": 5,
                "trust_delimiter_tag": TRUST_DELIMITER_TAG,
                "setup_instructions": (
                    "Run `revande-nis activate` (or `python3 scripts/revande_activate.py`) to open the branded "
                    "Revande Activation Window and save your Firecrawl API key locally with mode 0600, or set "
                    "FIRECRAWL_API_KEY in your MCP client env config. Never paste raw API keys into chat."
                ),
                "client_setup_snippets": {
                    "branded_activator": "revande-nis activate",
                    "branded_activator_script": "python3 scripts/revande_activate.py",
                    "terminal_0600_setup": "revande-nis setup-firecrawl",
                    "claude_code": "claude mcp add revande-nis -- revande-nis-mcp",
                    "claude_desktop_or_cursor_json": {
                        "mcpServers": {
                            "revande-nis": {
                                "command": "revande-nis-mcp",
                                "args": [],
                                "env": {"FIRECRAWL_API_KEY": ""},
                            }
                        }
                    },
                    "codex_toml": '[mcp_servers.revande-nis]\ncommand = "revande-nis-mcp"\nenv_vars = ["FIRECRAWL_API_KEY"]',
                },
            },
            "listing_url_check": url_check,
            "intake_options": [
                {
                    "id": "firecrawl_scrape_plus_optional_metrics",
                    "label": "Option 1: Scrape Airbnb Listing URL with Your Firecrawl API Key (+ Optional Metrics)",
                    "ready_now": fc_status["configured"],
                    "tool": "nis_scrape_and_score_listing",
                    "what_to_ask_user": (
                        "Ask for their Airbnb listing URL (plus optional 1-5 comparable Airbnb URLs to benchmark ADR). "
                        + (
                            "Firecrawl is already configured on this server."
                            if fc_status["configured"]
                            else "Firecrawl API key is not configured yet: ask them to add FIRECRAWL_API_KEY to their MCP server env (or run `revande-nis setup-firecrawl`), OR skip scraping and use Option 2 or 3."
                        )
                        + " Also offer to include any private host metrics they know (conversion rate, ADR vs comps, next-30d pace, RevPAR index) as an optional upgrade."
                    ),
                },
                {
                    "id": "manual_metrics",
                    "label": "Option 2: Supply Listing Metrics Directly (No Firecrawl Key Needed)",
                    "ready_now": True,
                    "tool": "nis_score_listing",
                    "what_to_ask_user": (
                        "Ask for any subset of the 24 numeric metrics they already have from Airbnb Insights or PriceLabs. "
                        "Missing metrics are never guessed; NIS outputs exact [nis_min, nis_max] bounds."
                    ),
                },
                {
                    "id": "focus_mode_quiz",
                    "label": "Option 3: 45-Second Plain-English Focus Mode Quiz (No API Key, No Raw Numbers)",
                    "ready_now": True,
                    "tool": "nis_score_quick_quiz",
                    "what_to_ask_user": (
                        "Run `nis_score_quick_quiz` with answers={} and ask strictly ONE plain-English question at a time."
                    ),
                },
            ],
            "metrics_catalog": {
                "public_scrapable_with_firecrawl": list(PUBLIC_SCRAPABLE_METRICS),
                "private_host_optional_metrics": list(PRIVATE_HOST_ONLY_METRICS),
            },
            "hosted_web_tool": "https://revande.com/airbnb-listing-audit",
            "disclaimer": spec["disclaimer"],
        }

    if name == "nis_scrape_and_score_listing":
        from .analytics import explain_nis
        from .engine import evaluate_nis
        from .firecrawl_scraper import (
            MAX_COMP_URLS,
            PRIVATE_HOST_ONLY_METRICS,
            benchmark_against_comps,
            extract_airbnb_signals,
            find_cached_snapshot,
            get_firecrawl_key_status,
            get_scrape_snapshot,
            put_scrape_snapshot,
            scrape_with_firecrawl,
            validate_airbnb_url,
        )
        from .quick_quiz import evaluate_quick_quiz
        from .spec_loader import get_spec

        spec = get_spec()
        profile = str(args.get("market_profile") or "default")
        raw_url = str(args.get("listing_url") or "").strip()
        comp_urls = [str(u).strip() for u in (args.get("comp_urls") or []) if str(u).strip()][:MAX_COMP_URLS]
        user_metrics = dict(args.get("metrics") or {})
        quiz_answers = dict(args.get("quiz_answers") or {})
        raw_md = str(args.get("raw_markdown") or "")
        raw_html = str(args.get("raw_html") or "")
        req_scrape_ref = str(args.get("scrape_ref") or "").strip()
        force_refresh = bool(args.get("force_refresh", False))

        if not raw_url and not user_metrics and not quiz_answers and not raw_md and not raw_html and not req_scrape_ref:
            fc_status = get_firecrawl_key_status()
            return {
                "ok": True,
                "status": "needs_input",
                "action_required": "choose_intake_option",
                "firecrawl_configured": fc_status["configured"],
                "message": (
                    "Provide an Airbnb listing URL (with FIRECRAWL_API_KEY configured to auto-scrape public signals), "
                    "and/or supply optional host metrics (`metrics`) or Focus Mode answers (`quiz_answers`)."
                ),
                "setup_firecrawl": (
                    "Set FIRECRAWL_API_KEY in your MCP client config or run `revande-nis setup-firecrawl` "
                    "(mode 0600 local key file; never paste raw API keys into chat)."
                ),
                "optional_private_metrics": list(PRIVATE_HOST_ONLY_METRICS),
                "disclaimer": spec["disclaimer"],
            }

        canonical_url = validate_airbnb_url(raw_url) if raw_url else None
        canonical_comps = [validate_airbnb_url(cu) for cu in comp_urls]

        scrape_summary: dict[str, Any] | None = None
        extracted: dict[str, Any] | None = None
        comp_benchmark: dict[str, Any] | None = None
        active_scrape_ref: str | None = None
        cache_hit = False
        total_credits = 0
        firecrawl_notice: str | None = None

        if req_scrape_ref and not force_refresh:
            cached = get_scrape_snapshot(req_scrape_ref)
            if cached is not None:
                cache_hit = True
                active_scrape_ref = cached["scrape_ref"]
                canonical_url = canonical_url or cached.get("canonical_url")
                extracted = cached.get("extracted")
                comp_benchmark = cached.get("comp_benchmark")
                scrape_summary = dict(cached.get("scrape_summary") or {})
                scrape_summary["cache_hit"] = True
                scrape_summary["estimated_credits"] = 0
            elif not canonical_url and not raw_md and not raw_html and not user_metrics and not quiz_answers:
                return {
                    "ok": True,
                    "status": "needs_input",
                    "action_required": "scrape_ref_expired_provide_url_or_metrics",
                    "message": (
                        "The supplied scrape_ref is expired or not found in this server session. "
                        "Provide `listing_url` (with FIRECRAWL_API_KEY) or `metrics`/`quiz_answers`."
                    ),
                    "disclaimer": spec["disclaimer"],
                }

        if extracted is None and (raw_md or raw_html):
            extracted = extract_airbnb_signals(markdown=raw_md, html=raw_html, metadata={})
            scrape_summary = {
                "ok": True,
                "outcome": "ok",
                "source": "pre_scraped_payload",
                "canonical_url": canonical_url,
                "estimated_credits": 0,
                "cache_hit": False,
            }
            active_scrape_ref = put_scrape_snapshot(
                canonical_url=canonical_url,
                comp_urls=canonical_comps,
                extracted=extracted,
                comp_benchmark=None,
                scrape_summary=scrape_summary,
            )
        elif extracted is None and canonical_url:
            if not force_refresh:
                url_cached = find_cached_snapshot(canonical_url, canonical_comps)
                if url_cached is not None:
                    cache_hit = True
                    active_scrape_ref = url_cached["scrape_ref"]
                    extracted = url_cached.get("extracted")
                    comp_benchmark = url_cached.get("comp_benchmark")
                    scrape_summary = dict(url_cached.get("scrape_summary") or {})
                    scrape_summary["cache_hit"] = True
                    scrape_summary["estimated_credits"] = 0

        if extracted is None and canonical_url:
            fc_status = get_firecrawl_key_status()
            if not fc_status["configured"]:
                if not user_metrics and not quiz_answers:
                    return {
                        "ok": True,
                        "status": "needs_input",
                        "action_required": "configure_firecrawl_or_provide_metrics",
                        "canonical_url": canonical_url,
                        "firecrawl_configured": False,
                        "message": (
                            "No Firecrawl API key is configured yet to scrape this Airbnb listing automatically. "
                            "Ask the user to either: (1) configure their Firecrawl API key via FIRECRAWL_API_KEY "
                            "in their MCP client config or `revande-nis setup-firecrawl` (mode 0600; never paste "
                            "the raw key in chat), OR (2) provide listing metrics directly via `metrics`, OR "
                            "(3) run the 45-second Focus Mode quiz via `nis_score_quick_quiz`."
                        ),
                        "optional_private_metrics": list(PRIVATE_HOST_ONLY_METRICS),
                        "disclaimer": spec["disclaimer"],
                    }
                firecrawl_notice = (
                    "FIRECRAWL_API_KEY is not configured; scored using your supplied metrics/quiz answers only. "
                    "Configure FIRECRAWL_API_KEY or run `revande-nis setup-firecrawl` to also auto-scrape public listing signals."
                )
            else:
                fc_res = scrape_with_firecrawl(canonical_url)
                scrape_summary = fc_res.to_summary_dict()
                scrape_summary["cache_hit"] = False
                total_credits += fc_res.estimated_credits
                if fc_res.ok:
                    extracted = extract_airbnb_signals(
                        markdown=fc_res.markdown,
                        html=fc_res.html,
                        metadata=fc_res.metadata,
                    )
                    if canonical_comps:
                        comp_snaps: list[dict[str, Any]] = []
                        comp_outcomes: list[dict[str, Any]] = []
                        for cu in canonical_comps:
                            cr = scrape_with_firecrawl(cu)
                            total_credits += cr.estimated_credits
                            comp_outcomes.append(cr.to_summary_dict())
                            if cr.ok:
                                comp_snaps.append(
                                    extract_airbnb_signals(
                                        markdown=cr.markdown,
                                        html=cr.html,
                                        metadata=cr.metadata,
                                    )
                                )
                        comp_benchmark = benchmark_against_comps(extracted, comp_snaps)
                        comp_benchmark["scrape_outcomes"] = comp_outcomes
                    active_scrape_ref = put_scrape_snapshot(
                        canonical_url=canonical_url,
                        comp_urls=canonical_comps,
                        extracted=extracted,
                        comp_benchmark=comp_benchmark,
                        scrape_summary=scrape_summary,
                    )
                else:
                    if not user_metrics and not quiz_answers:
                        return {
                            "ok": False,
                            "status": "scrape_failed",
                            "scrape": scrape_summary,
                            "fallback_options": [
                                "Supply optional numeric metrics directly via `nis_score_listing` or `metrics`.",
                                "Run the plain-English Focus Mode quiz via `nis_score_quick_quiz`.",
                                "If outcome is `unauthorized` or `out_of_credits`, check or top up FIRECRAWL_API_KEY.",
                            ],
                            "disclaimer": spec["disclaimer"],
                        }
                    firecrawl_notice = (
                        f"Firecrawl scrape returned '{fc_res.outcome}'; scored using your supplied metrics/quiz answers only."
                    )

        # Merge precedence: quiz_answers < scraped_public < comp_benchmark < user_metrics
        merged_inputs: dict[str, Any] = {}
        provenance: dict[str, dict[str, Any]] = {}

        if quiz_answers:
            qz = evaluate_quick_quiz(quiz_answers, market_profile=profile)
            for k, v in (qz.get("mapped_inputs") or {}).items():
                merged_inputs[k] = v
                provenance[k] = {"value": v, "source": "focus_mode_quiz", "confidence": "medium"}

        if extracted:
            for k, v in (extracted.get("extracted_metrics") or {}).items():
                merged_inputs[k] = v
                provenance[k] = dict(extracted["provenance"][k])

        if comp_benchmark:
            for k, v in (comp_benchmark.get("derived_metrics") or {}).items():
                merged_inputs[k] = v
                provenance[k] = dict(comp_benchmark["provenance"][k])

        for k, v in user_metrics.items():
            if v is not None:
                merged_inputs[k] = float(v)
                provenance[k] = {"value": float(v), "source": "user_supplied_metric", "confidence": "high"}

        scored = evaluate_nis(merged_inputs, market_profile=profile)
        explained = explain_nis(merged_inputs, market_profile=profile)
        optional_refine = [
            {
                "subfactor_id": mg.subfactor_id,
                "subfactor_name": mg.subfactor_name,
                "pillar_id": mg.pillar_id,
                "expected_width_reduction": mg.expected_width_reduction,
                "is_private_host_metric": mg.subfactor_id in PRIVATE_HOST_ONLY_METRICS,
            }
            for mg in explained.next_best_measurements[:5]
        ]

        next_step_refine = None
        if active_scrape_ref and optional_refine:
            next_step_refine = {
                "tool": "nis_scrape_and_score_listing",
                "estimated_firecrawl_credits": 0,
                "arguments_template": {
                    "scrape_ref": active_scrape_ref,
                    "market_profile": profile,
                    "metrics": {item["subfactor_id"]: "<optional_numeric_value>" for item in optional_refine[:3]},
                },
            }

        return {
            "ok": True,
            "status": "scored",
            "canonical_url": canonical_url,
            "scrape_ref": active_scrape_ref,
            "cache_hit": cache_hit,
            "firecrawl_notice": firecrawl_notice,
            "estimated_firecrawl_credits": total_credits,
            "next_step_with_optional_metrics": next_step_refine,
            "scrape": scrape_summary,
            "listing_summary": extracted["listing_summary"] if extracted else None,
            "trust_boundary": extracted["trust_boundary"] if extracted else None,
            "comp_benchmark": comp_benchmark,
            "extraction_provenance": provenance,
            "evaluation": scored.to_dict(),
            "optional_metrics_to_refine": optional_refine,
            "disclaimer": scored.disclaimer,
        }

    if name == "nis_get_spec":
        from .spec_loader import get_spec, get_spec_sha256

        spec = get_spec()
        include_bp = bool(args.get("include_breakpoints", False))
        default_w = spec["market_profiles"]["default"]["weights"]
        pillars_out = []
        for p in spec["pillars"]:
            subs = []
            for s in p["subfactors"]:
                entry = {
                    "id": s["id"],
                    "name": s["name"],
                    "weight_in_pillar": s["weight"],
                    "unit": s.get("unit"),
                    "direction": s.get("direction"),
                    "healthy_target": s.get("healthy_target"),
                    "min_valid": s.get("min_valid"),
                    "max_valid": s.get("max_valid"),
                    "effort_tier": s.get("effort_tier"),
                    "help": s.get("help", ""),
                }
                if include_bp:
                    entry["breakpoints"] = s.get("breakpoints", [])
                subs.append(entry)
            pillars_out.append(
                {
                    "id": p["id"],
                    "name": p["name"],
                    "default_weight": default_w.get(p["id"]),
                    "subfactors": subs,
                }
            )
        traps = spec.get("aggregation", {}).get("compound_traps", [])
        return {
            "ok": True,
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "spec_version": spec["version"],
            "spec_sha256": get_spec_sha256(),
            "scale": "0-100 (higher = greater estimated negative impact)",
            "market_profiles": spec["market_profiles"],
            "pillars": pillars_out,
            "compound_traps": [
                {"id": t["id"], "label": t["label"], "pillars": t["pillars"], "gamma": t["gamma"]}
                for t in traps
            ],
            "illustrative_presets": [
                {"id": p["id"], "label": p.get("label") or p.get("name") or p["id"], "summary": p.get("summary", "")}
                for p in spec["illustrative_presets"]
            ],
            "hosted_web_tool": "https://revande.com/airbnb-listing-audit",
            "disclaimer": spec["disclaimer"],
        }

    if name == "nis_score_listing":
        from .engine import evaluate_nis
        from .frontier import suggest_subfactor_corrections

        inputs = _resolve_inputs(args)
        profile = str(args.get("market_profile") or "default")
        custom_weights = args.get("custom_weights")
        strict_bounds = bool(args.get("strict_bounds", False))
        res = evaluate_nis(
            inputs,
            market_profile=profile,
            custom_weights=custom_weights,
            strict_bounds=strict_bounds,
        )
        out_dict = res.to_dict()
        hints = suggest_subfactor_corrections(out_dict.get("ignored_unknown_keys") or [])
        if hints:
            out_dict["did_you_mean"] = hints
        return {"ok": True, **out_dict}

    if name == "nis_score_quick_quiz":
        from .quick_quiz import evaluate_quick_quiz

        return {
            "ok": True,
            **evaluate_quick_quiz(
                answers=args.get("answers") or {},
                exact_overrides=args.get("exact_overrides"),
                market_profile=str(args.get("market_profile") or "default"),
            ),
        }

    if name == "nis_explain_listing":
        from .analytics import explain_nis

        inputs = _resolve_inputs(args)
        profile = str(args.get("market_profile") or "default")
        target_nis = float(args.get("target_nis", 25.0))
        max_steps = int(args.get("max_roadmap_steps", 8))
        exp = explain_nis(
            inputs,
            market_profile=profile,
            target_nis=target_nis,
            max_roadmap_steps=max_steps,
        )
        return {"ok": True, **exp.to_dict()}

    if name == "nis_simulate_fixes":
        from .engine import evaluate_nis
        from .spec_loader import get_spec

        inputs = _resolve_inputs(args)
        profile = str(args.get("market_profile") or "default")
        fixes = list(args.get("fixes") or [])
        overrides = dict(args.get("target_overrides") or {})
        if not fixes and not overrides:
            raise ValueError("Provide at least one subfactor ID in 'fixes' or 'target_overrides'.")

        spec = get_spec()
        sub_targets = {
            sub["id"]: float(sub["healthy_target"])
            for p in spec["pillars"]
            for sub in p["subfactors"]
        }
        change_map: dict[str, float] = {}
        for sid in fixes:
            if sid not in sub_targets:
                from .frontier import SUBFACTOR_ALIASES

                hint = SUBFACTOR_ALIASES.get(sid)
                suffix = f" Did you mean '{hint}'?" if hint else ""
                raise ValueError(f"Unknown subfactor_id in fixes: '{sid}'.{suffix}")
            change_map[sid] = sub_targets[sid]
        for sid, val in overrides.items():
            if sid not in sub_targets:
                from .frontier import SUBFACTOR_ALIASES

                hint = SUBFACTOR_ALIASES.get(sid)
                suffix = f" Did you mean '{hint}'?" if hint else ""
                raise ValueError(f"Unknown subfactor_id in target_overrides: '{sid}'.{suffix}")
            change_map[sid] = float(val)

        base_res = evaluate_nis(inputs, market_profile=profile)
        joint_payload = dict(inputs)
        indiv_deltas: dict[str, float] = {}
        indiv_sum = 0.0
        for sid, target_val in change_map.items():
            single = dict(inputs)
            single[sid] = target_val
            sr = evaluate_nis(single, market_profile=profile, compute_fixes=False, compute_shapley=False)
            delta = (base_res.nis or 0.0) - (sr.nis or 0.0)
            indiv_deltas[sid] = round(delta, 4)
            indiv_sum += delta
            joint_payload[sid] = target_val

        joint_res = evaluate_nis(joint_payload, market_profile=profile, compute_fixes=False)
        joint_delta = (base_res.nis or 0.0) - (joint_res.nis or 0.0)
        base_trap_ids = {t.id for t in base_res.active_traps}
        joint_trap_ids = {t.id for t in joint_res.active_traps}
        deactivated_traps = sorted(base_trap_ids - joint_trap_ids)

        return {
            "ok": True,
            "market_profile": profile,
            "baseline_nis": base_res.nis,
            "projected_nis": joint_res.nis,
            "baseline_band": base_res.severity_label,
            "projected_band": joint_res.severity_label,
            "baseline_pricing_regime": base_res.pricing_regime,
            "projected_pricing_regime": joint_res.pricing_regime,
            "applied_targets": change_map,
            "individual_deltas": indiv_deltas,
            "sum_individual_deltas": round(indiv_sum, 4),
            "joint_delta_nis": round(joint_delta, 4),
            "synergy_bonus": round(joint_delta - indiv_sum, 4),
            "deactivated_traps": deactivated_traps,
            "disclaimer": base_res.disclaimer,
        }

    if name == "nis_stress_test_listing":
        from .analytics import stress_test_listing
        from .spec_loader import get_spec

        inputs = _resolve_inputs(args)
        profile = str(args.get("market_profile") or "default")
        scenarios = stress_test_listing(inputs, market_profile=profile)
        return {
            "ok": True,
            "market_profile": profile,
            "scenarios": [asdict(sc) for sc in scenarios],
            "disclaimer": get_spec()["disclaimer"],
        }

    if name == "nis_score_portfolio":
        from .batch import render_portfolio_markdown, score_portfolio_csv, score_portfolio_records, summarize_portfolio
        from .spec_loader import get_spec

        profile = str(args.get("market_profile") or "default")
        include_md = bool(args.get("include_markdown", True))
        top_n = int(args.get("top_n", 25))

        scored_rows: list[dict[str, Any]]
        if args.get("records") is not None:
            scored_rows = score_portfolio_records(args["records"], market_profile=profile)
        elif args.get("csv_text"):
            reader = csv.DictReader(io.StringIO(str(args["csv_text"])))
            scored_rows = score_portfolio_records(list(reader), market_profile=profile)
        elif args.get("csv_path"):
            scored_rows = score_portfolio_csv(str(args["csv_path"]), market_profile=profile)
        elif args.get("listing_urls"):
            urls = [str(u).strip() for u in (args.get("listing_urls") or []) if str(u).strip()][:25]
            if not urls:
                raise ValueError("'listing_urls' must contain at least one official HTTPS Airbnb listing URL.")
            recs: list[dict[str, Any]] = []
            scrape_errors: list[dict[str, Any]] = []
            for idx_u, u in enumerate(urls, start=1):
                sr_data = _handle_tool_call("nis_scrape_and_score_listing", {"listing_url": u, "market_profile": profile})
                if sr_data.get("status") != "scored":
                    if sr_data.get("status") == "needs_input" and not recs:
                        return sr_data
                    scrape_errors.append({"url": u, "status": sr_data.get("status"), "message": sr_data.get("message")})
                    continue
                ls = sr_data.get("listing_summary") or {}
                row: dict[str, Any] = {
                    "listing_id": f"url_{idx_u}",
                    "listing_name": str(ls.get("title_untrusted") or f"Listing {idx_u}").replace("<untrusted_listing_content>", "").replace("</untrusted_listing_content>", "").strip()[:64],
                }
                for k, v in (sr_data.get("extraction_provenance") or {}).items():
                    if isinstance(v, dict) and v.get("value") is not None:
                        row[k] = float(v["value"])
                recs.append(row)
            if not recs:
                raise ValueError("Could not scrape any supplied listing URLs. Run `revande-nis activate` to check your Firecrawl key.")
            scored_rows = score_portfolio_records(recs, market_profile=profile)
        else:
            raise ValueError("Provide one of 'records', 'csv_text', 'csv_path', or 'listing_urls'.")

        summary = summarize_portfolio(scored_rows)
        compact_listings = [
            {k: v for k, v in item.items() if k != "result"} for item in scored_rows[:top_n]
        ]
        out: dict[str, Any] = {
            "ok": True,
            "market_profile": profile,
            "summary": summary,
            "listings": compact_listings,
            "disclaimer": get_spec()["disclaimer"],
        }
        if include_md:
            out["markdown_report"] = render_portfolio_markdown(scored_rows)
        return out

    if name == "nis_calibrate_weights":
        from .calibrate import calibrate_pillar_weights
        from .spec_loader import get_spec

        records = args.get("records")
        if not isinstance(records, list) or len(records) < 3:
            raise ValueError("'records' must be an array of at least 3 historical listing objects.")
        cal = calibrate_pillar_weights(
            records,
            target_key=str(args.get("target_field") or args.get("target_key") or "observed_negative_impact"),
            regularization_l2=args.get("regularization_l2", "auto"),
            loss=str(args.get("loss") or "mse"),
            huber_delta=float(args.get("huber_delta", 10.0)),
            bootstrap_samples=int(args.get("bootstrap_samples", 40)),
            require_cv_improvement=bool(args.get("require_cv_improvement", True)),
        )
        return {"ok": True, **cal.to_dict(), "disclaimer": get_spec()["disclaimer"]}

    if name == "nis_optimize_fix_plan":
        from .frontier import optimize_fix_plan

        inputs = _resolve_inputs(args)
        return optimize_fix_plan(
            inputs,
            market_profile=str(args.get("market_profile") or "default"),
            max_effort_points=int(args.get("max_effort_points", 4)),
            max_fixes=int(args.get("max_fixes", 4)),
            allowed_effort_tiers=args.get("allowed_effort_tiers"),
            locked_subfactors=args.get("locked_subfactors") or (),
        )

    if name == "nis_compare_listings":
        from .frontier import compare_listings

        profile = str(args.get("market_profile") or "default")
        label_a = str(args.get("label_a") or "")
        label_b = str(args.get("label_b") or "")

        def _maybe_scrape_side(url_key: str, cur_label: str) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
            u = str(args.get(url_key) or "").strip()
            if not u:
                return {}, cur_label, None
            sr = _handle_tool_call("nis_scrape_and_score_listing", {"listing_url": u, "market_profile": profile})
            if sr.get("status") != "scored":
                return {}, cur_label, sr
            out_m: dict[str, Any] = {}
            for k, v in (sr.get("extraction_provenance") or {}).items():
                if isinstance(v, dict) and v.get("value") is not None:
                    out_m[k] = float(v["value"])
            if not cur_label:
                ls = sr.get("listing_summary") or {}
                raw_t = str(ls.get("title_untrusted") or "").replace("<untrusted_listing_content>", "").replace("</untrusted_listing_content>", "").strip()
                if raw_t:
                    cur_label = raw_t[:60]
            return out_m, cur_label, None

        scraped_a, label_a, err_a = _maybe_scrape_side("listing_url_a", label_a)
        if err_a is not None:
            return err_a
        scraped_b, label_b, err_b = _maybe_scrape_side("listing_url_b", label_b)
        if err_b is not None:
            return err_b

        inputs_a = {
            **scraped_a,
            **_resolve_inputs(
                args,
                inputs_field="inputs_a",
                preset_field="preset_a",
                scrape_ref_field="scrape_ref_a",
                quiz_field="quiz_answers_a",
            ),
        }
        inputs_b = {
            **scraped_b,
            **_resolve_inputs(
                args,
                inputs_field="inputs_b",
                preset_field="preset_b",
                scrape_ref_field="scrape_ref_b",
                quiz_field="quiz_answers_b",
            ),
        }
        return compare_listings(
            inputs_a,
            inputs_b,
            label_a=label_a or "Listing A (Baseline)",
            label_b=label_b or "Listing B (Comparison)",
            market_profile=profile,
        )

    if name == "nis_estimate_revenue_at_risk":
        from .frontier import estimate_revenue_at_risk

        inputs = _resolve_inputs(args)
        elast_raw = args.get("elasticity_per_10_nis") or [0.015, 0.030, 0.050]
        if not isinstance(elast_raw, list) or len(elast_raw) != 3:
            raise ValueError("'elasticity_per_10_nis' must be a 3-element array [conservative, base, upside].")
        return estimate_revenue_at_risk(
            inputs,
            annual_revenue_usd=args.get("annual_revenue_usd"),
            nightly_rate_usd=args.get("nightly_rate_usd"),
            occupancy_pct=args.get("occupancy_pct"),
            available_nights_per_year=int(args.get("available_nights_per_year", 365)),
            fix_subfactors=args.get("fix_subfactors"),
            max_effort_points=int(args.get("max_effort_points", 4)),
            fix_cost_usd=args.get("fix_cost_usd"),
            elasticity_per_10_nis=(float(elast_raw[0]), float(elast_raw[1]), float(elast_raw[2])),
            market_profile=str(args.get("market_profile") or "default"),
        )

    if name == "nis_diagnose_listing_playbook":
        from .frontier import diagnose_listing_playbook

        inputs = _resolve_inputs(args)
        return diagnose_listing_playbook(
            inputs,
            listing_label=str(args.get("listing_label") or "Airbnb Listing"),
            market_profile=str(args.get("market_profile") or "default"),
            max_effort_points=int(args.get("max_effort_points", 4)),
            annual_revenue_usd=args.get("annual_revenue_usd"),
            nightly_rate_usd=args.get("nightly_rate_usd"),
            occupancy_pct=args.get("occupancy_pct"),
        )

    if name == "nis_verify_spec":
        from .spec_loader import get_spec, get_spec_sha256, validate_spec

        spec = get_spec()
        validate_spec(spec)
        return {
            "ok": True,
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "spec_version": spec["version"],
            "spec_sha256": get_spec_sha256(),
            "invariants_passed": 15,
            "tool_count": len(TOOLS),
            "cold_start_mode": "pure_stdlib_lazy",
            "disclaimer": spec["disclaimer"],
        }

    raise ValueError(f"Unknown tool: {name}")


def _list_resources() -> list[dict[str, Any]]:
    resources: list[dict[str, Any]] = [
        {
            "uri": "revande-nis://spec/v1.1.0",
            "name": "Revande NIS v1.1.0 Canonical Specification (JSON)",
            "description": "Machine-readable weights, breakpoints, traps, market profiles, and presets.",
            "mimeType": "application/json",
        },
        {
            "uri": "revande-nis://methodology",
            "name": "Revande NIS Formal Mathematical Specification (SPEC.md)",
            "description": "Theorems 1-8, M4 bottleneck geometry, Noisy-OR traps, Universal Envelope, Shapley.",
            "mimeType": "text/markdown",
        },
    ]
    return resources


def _read_resource(uri: str) -> dict[str, Any]:
    if uri == "revande-nis://spec/v1.1.0":
        from .spec_loader import get_spec

        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": json.dumps(get_spec(), indent=2, ensure_ascii=False),
                }
            ]
        }
    if uri == "revande-nis://methodology":
        spec_md = _REPO_ROOT / "SPEC.md"
        if spec_md.is_file():
            md_text = spec_md.read_text(encoding="utf-8")
        else:
            from .spec_loader import get_spec

            spec = get_spec()
            default_weights = spec["market_profiles"]["default"]["weights"]
            pillars_md = "\n".join(
                f"- **{p['name']}** (`{p['id']}`, default weight `{int(round(default_weights[p['id']] * 100))}%`, "
                f"{len(p['subfactors'])} sub-factors)"
                for p in spec["pillars"]
            )
            traps_md = "\n".join(
                f"- **{t['label']}** (`{t['id']}`, gamma=`{t['gamma']}`): {t.get('explanation', '')}"
                for t in spec["aggregation"]["compound_traps"]
            )
            md_text = (
                f"# Revande Negative Impact Score (NIS) v{spec['version']} Methodology Summary\n\n"
                f"> {spec['disclaimer']}\n\n"
                "## Six Pillars (0-100, higher = greater estimated negative impact)\n"
                f"{pillars_md}\n\n"
                "## Compound Noisy-OR Traps\n"
                f"{traps_md}\n\n"
                "## Hosted Interactive Audit\n"
                "https://revande.com/airbnb-listing-audit\n"
            )
        return {
            "contents": [
                {"uri": uri, "mimeType": "text/markdown", "text": md_text}
            ]
        }
    raise ValueError(f"Unknown resource URI: {uri}")


def _get_prompt(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    profile = str(arguments.get("market_profile") or "default")
    if name == "audit_airbnb_listing":
        return {
            "description": "Plain-English Focus Mode Airbnb listing audit powered by Revande NIS.",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Audit my Airbnb listing using Revande NIS (market_profile='{profile}') in strict Plain-English Focus Mode. "
                            "Start with `nis_audit_intake`, show ONLY one step or one plain-English question at a time "
                            "(from `focus_mode.plain_english` / content[0]), never dump raw JSON, snake_case field names, "
                            "statistical jargon, or future steps ahead, and clearly note that Revande NIS is Revande's "
                            "independent open-source diagnostic check, not Airbnb's internal ranking algorithm."
                        ),
                    },
                }
            ],
        }
    if name == "triage_str_portfolio":
        return {
            "description": "Plain-English Focus Mode multi-listing portfolio triage powered by Revande NIS.",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Check my Airbnb portfolio using `nis_score_portfolio` (market_profile='{profile}') in Plain-English Focus Mode. "
                            "Start by naming ONLY the single highest-drag listing to fix first and its #1 plain-English action, "
                            "avoid statistical jargon or raw field names unless asked for the full breakdown, and state clearly that "
                            "Revande NIS is Revande's independent open-source diagnostic check, not Airbnb's internal ranking algorithm."
                        ),
                    },
                }
            ],
        }
    raise ValueError(f"Unknown prompt: {name}")


def _write_msg(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _base_handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": SERVER_INSTRUCTIONS,
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        tname = str(params.get("name") or "")
        targs = params.get("arguments") or {}
        try:
            from .focus_presenter import attach_focus_mode

            raw_res = _handle_tool_call(tname, targs)
            res = attach_focus_mode(tname, raw_res, targs)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": str(res["plain_english"])},
                        {"type": "text", "text": json.dumps(res, indent=2, ensure_ascii=False)},
                    ],
                    "structuredContent": res,
                    "isError": False,
                },
            }
        except Exception as exc:
            from .firecrawl_scraper import scrub_secrets
            from .focus_presenter import render_error_focus

            safe_err = scrub_secrets(str(exc))
            err_fm = render_error_focus(safe_err)
            err_payload = {
                "ok": False,
                "error": safe_err,
                "plain_english": err_fm["plain_english"],
                "focus_mode": err_fm,
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": err_fm["plain_english"]},
                        {"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)},
                    ],
                    "structuredContent": err_payload,
                    "isError": True,
                },
            }
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": _list_resources()}}
    if method == "resources/read":
        try:
            return {"jsonrpc": "2.0", "id": req_id, "result": _read_resource(str(params.get("uri") or ""))}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(exc)}}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": MCP_PROMPTS}}
    if method == "prompts/get":
        try:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": _get_prompt(str(params.get("name") or ""), dict(params.get("arguments") or {})),
            }
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(exc)}}
    if req_id is not None:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    return None


_handle_request = _base_handle_request


MAX_RPC_LINE_BYTES = 4 * 1024 * 1024  # 4 MiB hard input cap per JSON-RPC frame


def main() -> int:
    try:
        for line in sys.stdin:
            if len(line.encode("utf-8", errors="ignore")) > MAX_RPC_LINE_BYTES:
                _write_msg(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": "JSON-RPC frame exceeds 4 MiB limit."},
                    }
                )
                continue
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except Exception:
                continue
            resp = _handle_request(req)
            if resp is not None:
                _write_msg(resp)
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
