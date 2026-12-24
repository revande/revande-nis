# Revande NIS MCP Server (`revande-nis-mcp`)

Give any AI agent (Claude Desktop, Claude Code, Cursor, OpenAI Codex, Windsurf, Antigravity, or custom MCP clients) native deterministic tools to audit Airbnb listings and short-term rental portfolios with the **Revande Negative Impact Score (NIS) v1.1.0**.

- **Zero external dependencies:** Pure Python 3.10+ stdlib JSON-RPC 2.0 over stdio (`~20.5 MiB` cold RSS, `< 35 ms` startup).
- **Plain-English Focus Mode by Default:** Every tool call leads with a ready-to-share **Plain-English Focus Mode card** (`content[0]` and `focus_mode.plain_english`, ~Grade 6 readability, zero math/STR jargon, showing strictly 1 step right now without spoiling future steps) followed by full structured JSON (`content[-1]` / `structuredContent`) for agent chaining. Pass `detail_level: "full"` only when the host asks for the full breakdown.
- **16 Frontier Agent Tools + 2 MCP Resources + 2 MCP Prompts** including **`nis_focus_run`** (stateful 1-card-at-a-time walkthrough + everyday English reply parser), BYOK Firecrawl `/v2/scrape` Airbnb scraping (`FIRECRAWL_API_KEY`) with zero-credit `scrape_ref` caching, comparable-set benchmarking, optional host metrics intake, combinatorial Pareto fix-plan optimization, head-to-head Shapley listing comparison, parameterized revenue-at-risk & payback scenarios, one-shot plain-English action plans, Focus Mode interviews, exact attribution, multi-fix synergy simulation, shock stress testing, CSV/JSON portfolio triage, and simplex calibration.
- **Hosted web audit:** [https://revande.com/airbnb-listing-audit](https://revande.com/airbnb-listing-audit)

> **Independent Model Notice:** The Revande Negative Impact Score (NIS) is Revande's independent, open-source diagnostic model, not Airbnb's internal ranking algorithm.

---

## Install & Activate Full Software (Branded Revande Wizard)

```bash
pip install revande-nis
revande-nis activate      # Opens branded Obsidian & Gold Revande Logo Activation Window (or ANSI TUI on SSH)
revande-nis-mcp
```

Or directly from a local clone without installing extra packages:

```bash
python3 scripts/revande_activate.py          # Branded Revande Activation Window (saves Firecrawl key mode 0600)
python3 scripts/revande_activate.py --cli    # Antique-Gold ANSI terminal activator
PYTHONPATH=src python3 -m revande_nis.mcp_server
```

Once activated, `nis_focus_run` automatically guides hosts through their 1-card-at-a-time Focus Mode audit and proactively asks if they want to run any of the **4 automated follow-up power moves** directly inside the same conversation:
1. **Compare against a nearby competitor** — paste a competitor Airbnb link (`nis_focus_run` auto-scrapes via Firecrawl + runs `nis_compare_listings`).
2. **Test a custom what-if fix** — ask *"What if I drop my cleaning fee to $95 and turn on Instant Book?"* (auto-parsed + simulated via `nis_simulate_fixes`).
3. **Audit a whole portfolio** — share a CSV path, inline CSV rows, or paste multiple Airbnb links (auto-ranked via `nis_score_portfolio`).
4. **See the full breakdown** — reply *"Show full breakdown"* (`detail_level="full"`).

---

## Connect to Your AI Agent

### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "revande-nis": {
      "command": "revande-nis-mcp",
      "args": [],
      "env": {
        "FIRECRAWL_API_KEY": "fc-YOUR-OPTIONAL-FIRECRAWL-KEY"
      }
    }
  }
}
```

> **Optional Firecrawl BYOK:** `FIRECRAWL_API_KEY` is completely optional. Without it, your agent still runs manual metrics scoring and the 45-second Focus Mode quiz — and when you pass an Airbnb URL, `nis_audit_intake` / `nis_scrape_and_score_listing` prompts you to either configure `FIRECRAWL_API_KEY` (via MCP `env` or `revande-nis setup-firecrawl`, stored locally with mode `0600` — never pasted in chat) or supply optional listing metrics directly.

### Claude Code

```bash
claude mcp add revande-nis -- revande-nis-mcp
```

### Cursor (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "revande-nis": {
      "command": "revande-nis-mcp",
      "args": []
    }
  }
}
```

### OpenAI Codex (`~/.codex/config.toml`)

```toml
[mcp_servers.revande-nis]
command = "revande-nis-mcp"
args = []

[mcp_servers.revande-nis.env]
FIRECRAWL_API_KEY = "fc-YOUR-OPTIONAL-FIRECRAWL-KEY"
```

### Windsurf / Antigravity (`mcp_config.json`)

```json
{
  "mcpServers": {
    "revande-nis": {
      "command": "revande-nis-mcp",
      "args": [],
      "env": {
        "FIRECRAWL_API_KEY": "fc-YOUR-OPTIONAL-FIRECRAWL-KEY"
      }
    }
  }
}
```

### Zero-Credit Follow-Up Refinement (`scrape_ref`)

When `nis_scrape_and_score_listing` scrapes an Airbnb listing (+ up to 5 optional `comp_urls`), it caches the sanitized extracted signals in memory for 30 minutes and returns an opaque `scrape_ref` plus a `next_step_with_optional_metrics` template. When the host later replies with optional private metrics (e.g., `conversion_rate_vs_market_ratio`, `forward_30d_pace_gap_pct`, `revpar_index_pct`), passing `scrape_ref` + `metrics` re-scores in `<1 ms` with **`0` additional Firecrawl credits spent** (`cache_hit: true`). Set `force_refresh: true` only when you want a fresh live scrape.

### Local Repo (No Global Install Required)

```json
{
  "mcpServers": {
    "revande-nis": {
      "command": "python3",
      "args": ["-m", "revande_nis.mcp_server"],
      "env": {
        "PYTHONPATH": "/path/to/revande-nis/src"
      }
    }
  }
}
```

---

## Available MCP Tools (16 Frontier Tools — Plain-English Focus Mode Default)

| Tool | Purpose | When an AI Agent Should Call It |
| :--- | :--- | :--- |
| `nis_focus_run` | **Recommended Plain-English Focus Mode walkthrough runner** (`score -> sharpen -> biggest_drag -> first_fix -> biggest_risk -> dollar_impact -> summary`), showing strictly 1 card at a time and parsing everyday host replies (`"$180 cleaning fee on $220/night"`, `"Instant Book is off"`, `"$6,500/month"`, `"skip"`) | Default runner for any host-facing audit (accepts `listing_url`, `scrape_ref`, `inputs`, `preset`, `quiz_answers`, or `session_id` + `reply`) |
| `nis_audit_intake` | Checks whether `FIRECRAWL_API_KEY` is configured (boolean only, never returns key) and returns plain-English Focus Mode starting options | First call when starting an Airbnb listing audit |
| `nis_scrape_and_score_listing` | Scrapes an official HTTPS Airbnb URL (+ up to 5 optional `comp_urls`) via server-side `FIRECRAWL_API_KEY` (Firecrawl `/v2/scrape`), wraps untrusted text in `<untrusted_listing_content>`, caches sanitized signals (`scrape_ref` -> `0` extra credits on follow-up), merges optional `metrics`/`quiz_answers`, and asks ONE plain-English follow-up question | When the host shares an Airbnb listing URL and/or optional metrics |
| `nis_get_spec` | Canonical 6-pillar / 24-subfactor schema, units, valid bounds, market profiles, presets | When mapping PMS/Airbnb metrics into NIS inputs |
| `nis_score_listing` | Core 0–100 NIS score, `[nis_min, nis_max]` bounds, `pricing_regime`, Shapley shares, traps, Fix-First queue, `did_you_mean` alias hints | Scoring exact or partial listing metrics (also accepts `scrape_ref` or `quiz_answers`) |
| `nis_score_quick_quiz` | Plain-English 6-to-12 Focus Mode interview (returns strictly 1 `next_question` at a time + live score) | When a host speaks in plain English without raw PMS numbers |
| `nis_explain_listing` | Shapley decomposition (`linear + M4 + trap`), partial derivatives, sequential ROI roadmap, synergies, EVOI queue | Root-cause deep dives and deciding which missing metric to ask for next |
| `nis_simulate_fixes` | Multi-fix counterfactual simulator (`baseline_nis`, `projected_nis`, `synergy_bonus`, deactivated traps) | Testing a specific proposed bundle of changes |
| `nis_stress_test_listing` | 5 operational shock scenarios (ADR drift, bad review, tighter min-stay, etc.) | Testing downside fragility and trap-tipping risk |
| `nis_optimize_fix_plan` | **Exact combinatorial effort-budgeted optimizer & Pareto frontier** (`max_effort_points`, `allowed_effort_tiers`, `locked_subfactors`) | Finding the provably best fix bundle that breaks super-additive compound traps under an effort budget |
| `nis_compare_listings` | **Exact head-to-head Shapley attribution diff** (`A` vs `B` or Before vs After, `sum(delta_shapley) == delta_nis`; accepts `scrape_ref_a`/`scrape_ref_b`) | Comparing a host's listing against a top competitor or measuring before/after remediation impact |
| `nis_estimate_revenue_at_risk` | **Parameterized operator revenue-at-risk & fix payback scenario envelope** `[conservative, base, upside]` with explicit elasticity assumptions | Translating NIS drag and fix bundles into transparent monthly/annual dollar scenarios |
| `nis_diagnose_listing_playbook` | **One-shot frontier diagnostic super-tool** fusing score, Shapley, Pareto optimal fixes, EVOI, worst shock, optional revenue-at-risk, and executive Markdown playbook | Autonomous single-turn full diagnostic + action plan (accepts `inputs`, `preset`, `quiz_answers`, or `scrape_ref`) |
| `nis_score_portfolio` | Fleet triage from inline JSON `records`, raw `csv_text`, or `csv_path` + Markdown report | Property managers auditing 2–500 listings at once |
| `nis_calibrate_weights` | Nonlinear SPG simplex calibrator with cross-validation overfitting gate + bootstrap 95% CIs | Fitting custom market weights from historical listing outcomes (`>= 3` rows) |
| `nis_verify_spec` | Runs all 15 structural & monotonicity spec invariants and returns SHA-256 digest | Auditing reproducibility and spec integrity |

## MCP Resources & Prompts

- **Resources (`resources/list`):**
  - `revande-nis://spec/v1.1.0` (canonical JSON spec)
  - `revande-nis://methodology` (`SPEC.md` formal specification & Theorems 1–8)
- **Prompts (`prompts/list`):**
  - `audit_airbnb_listing` — Guided Focus Mode 1-question-at-a-time listing audit
  - `triage_str_portfolio` — Fleet-wide Shapley triage and fix prioritization

## Example Agent Prompts

- *"Audit my Airbnb listing `https://www.airbnb.com/rooms/12345678` using Revande NIS — scrape public signals with Firecrawl, tell me which optional private metrics matter most, and let me add them without re-scraping."*
- *"Use Revande NIS to interview me in Focus Mode (one question at a time) and tell me what's hurting my Airbnb bookings."*
- *"Score my listing: ADR is 18% above comps, cleaning fee is 26% of a 2-night stay, 3-night min stay, 4.78 rating, next-30d pace is 22pp behind market. Which single missing metric would narrow my NIS uncertainty the most?"*
- *"Simulate dropping my cleaning fee share to 12% and lowering min stay to 2 nights — does that deactivate any compound trap?"*
- *"Triage this portfolio CSV with `nis_score_portfolio` and give me the top 3 fleet-wide quick wins."*
