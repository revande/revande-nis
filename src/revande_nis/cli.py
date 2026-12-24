"""Command-line interface for Revande Negative Impact Score (NIS)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any

from .analytics import explain_nis
from .batch import render_portfolio_markdown, score_portfolio_csv, summarize_portfolio
from .calibrate import calibrate_pillar_weights
from .engine import evaluate_nis
from .firecrawl_scraper import (
    benchmark_against_comps,
    extract_airbnb_signals,
    get_firecrawl_key_status,
    scrape_with_firecrawl,
)
from .spec_loader import get_spec, get_spec_sha256, validate_spec


def _load_listing_payload(args: argparse.Namespace) -> dict[str, Any]:
    if args.input_json:
        raw = Path(args.input_json).read_text(encoding="utf-8")
        return json.loads(raw)
    if args.preset:
        spec = get_spec()
        matches = [p for p in spec["illustrative_presets"] if p["id"] == args.preset]
        if not matches:
            raise SystemExit(f"Unknown preset: {args.preset}")
        return dict(matches[0]["inputs"])
    return json.loads(sys.stdin.read())


def _cmd_score(args: argparse.Namespace) -> int:
    payload = _load_listing_payload(args)
    res = evaluate_nis(payload, market_profile=args.profile, strict_bounds=args.strict)
    if args.format == "json":
        print(json.dumps(res.to_dict(), indent=2))
    else:
        print(f"Revande NIS v{res.spec_version} ({res.market_profile})")
        print(f"Score: {res.nis:.2f}/100 [{res.severity_label}]" if res.nis is not None else "Score: N/A")
        print(
            f"Epistemic Range: [{res.nis_min:.2f}, {res.nis_max:.2f}] | "
            f"Coverage: {res.weighted_data_coverage_pct:.1f}% ({res.confidence_tier})"
        )
        print(f"Pricing Regime: {res.pricing_regime}")
        print("Pillars:")
        for p in res.pillars:
            p_str = f"{p.score:.2f}" if p.score is not None else "UNOBSERVED"
            print(f"  - {p.name:<24} {p_str:>10} (w={p.weight:.2f}, cov={p.coverage_pct:.0f}%)")
        if res.pillar_shapley:
            print("Exact Shapley Attribution (sum == NIS):")
            for sh in res.pillar_shapley:
                print(
                    f"  - {sh.pillar_name:<24} {sh.shapley_points:6.2f} pts ({sh.share_of_nis_pct:5.1f}%) "
                    f"[lin={sh.linear_share:.2f}, M4={sh.bottleneck_share:.2f}, trap={sh.trap_share:.2f}]"
                )
        if res.active_traps:
            print("Compound Traps:")
            for t in res.active_traps:
                print(f"  - {t.label}: +{t.contribution_points:.2f} pts")
        if res.priority_fixes:
            print("Top Fixes:")
            for fx in res.priority_fixes[:5]:
                print(
                    f"  - {fx.subfactor_name}: -{fx.delta_nis:.2f} NIS "
                    f"({fx.effort_tier}, ROI={fx.roi_points_per_effort:.2f})"
                )
        if res.ignored_unknown_keys:
            print(f"Ignored Unknown Keys: {', '.join(res.ignored_unknown_keys)}")
        print(f"\nNotice: {res.disclaimer}")
    return 0


def _cmd_explain(args: argparse.Namespace) -> int:
    payload = _load_listing_payload(args)
    exp = explain_nis(
        payload,
        market_profile=args.profile,
        target_nis=args.target_nis,
        max_roadmap_steps=args.max_steps,
    )
    if args.format == "json":
        print(json.dumps(exp.to_dict(), indent=2))
        return 0

    print(f"Revande NIS Deep Explanation ({args.profile})")
    print(
        f"Score: {exp.nis:.2f}/100 | Range: [{exp.nis_min:.2f}, {exp.nis_max:.2f}] (width={exp.uncertainty_width:.2f})"
        if exp.nis is not None
        else f"Score: N/A | Range: [{exp.nis_min:.2f}, {exp.nis_max:.2f}] (width={exp.uncertainty_width:.2f})"
    )
    if exp.shapley_attributions:
        print(f"Exact Shapley Attribution (efficiency err={exp.shapley_efficiency_error:.2e}):")
        for sh in exp.shapley_attributions:
            print(
                f"  - {sh.pillar_name:<24} {sh.shapley_points:6.2f} pts ({sh.share_of_nis_pct:5.1f}%) "
                f"[lin={sh.linear_share:.2f}, M4={sh.bottleneck_share:.2f}, trap={sh.trap_share:.2f}]"
            )
    if exp.remediation_plan_roi:
        print(f"Optimal ROI Sequential Roadmap (target <= {args.target_nis:.1f}):")
        for st in exp.remediation_plan_roi[:5]:
            print(
                f"  {st.step}. {st.subfactor_name} [{st.effort_tier}]: "
                f"-{st.marginal_delta_nis:.2f} -> {st.projected_nis:.2f} ({st.projected_band})"
            )
    if exp.synergy_pairs:
        print("Detected Fix Synergies:")
        for sp in exp.synergy_pairs[:4]:
            print(
                f"  - {sp.subfactor_a} + {sp.subfactor_b}: joint -{sp.joint_delta:.2f} vs sum "
                f"-{sp.delta_a + sp.delta_b:.2f} ({sp.synergy_bonus:+.2f} {sp.kind})"
            )
    if exp.next_best_measurements:
        print("Next-Best Missing Measurements (EVOI Interval Shrinkage):")
        for mg in exp.next_best_measurements[:4]:
            print(
                f"  - {mg.subfactor_id}: expected -{mg.expected_width_reduction:.2f} width "
                f"(minimax -{mg.minimax_width_reduction:.2f}, max -{mg.max_width_reduction:.2f})"
            )
    return 0


def _cmd_simulate(args: argparse.Namespace) -> int:
    payload = _load_listing_payload(args)
    spec = get_spec()
    sub_targets = {
        sub["id"]: float(sub["healthy_target"])
        for p in spec["pillars"]
        for sub in p["subfactors"]
    }
    base_res = evaluate_nis(payload, market_profile=args.profile)
    joint_payload = dict(payload)
    indiv_sum = 0.0
    indiv_deltas: dict[str, float] = {}
    for sid in args.fix:
        if sid not in sub_targets:
            print(f"Unknown subfactor_id: {sid}", file=sys.stderr)
            return 2
        single = dict(payload)
        single[sid] = sub_targets[sid]
        sr = evaluate_nis(single, market_profile=args.profile, compute_fixes=False, compute_shapley=False)
        d = max(0.0, (base_res.nis or 0.0) - (sr.nis or 0.0))
        indiv_deltas[sid] = round(d, 4)
        indiv_sum += d
        joint_payload[sid] = sub_targets[sid]

    joint_res = evaluate_nis(joint_payload, market_profile=args.profile, compute_fixes=False)
    joint_delta = max(0.0, (base_res.nis or 0.0) - (joint_res.nis or 0.0))
    out = {
        "market_profile": args.profile,
        "baseline_nis": base_res.nis,
        "baseline_band": base_res.severity_band,
        "fixes_applied": list(args.fix),
        "projected_nis": joint_res.nis,
        "projected_band": joint_res.severity_band,
        "individual_deltas": indiv_deltas,
        "sum_of_individual_deltas": round(indiv_sum, 4),
        "joint_delta_nis": round(joint_delta, 4),
        "synergy_bonus": round(joint_delta - indiv_sum, 4),
    }
    print(json.dumps(out, indent=2))
    return 0


def _resolve_safe_output_path(raw_path: str) -> Path:
    """Resolve an output file path with strict root containment (cwd or /tmp only)."""
    target = Path(raw_path).expanduser().resolve()
    allowed_roots = (Path.cwd().resolve(), Path("/tmp").resolve())
    if not any(target.is_relative_to(root) for root in allowed_roots):
        raise ValueError(
            f"Refusing to write outside working directory or /tmp: '{raw_path}'."
        )
    if target.exists() and target.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink output path: '{raw_path}'.")
    return target


def _cmd_batch(args: argparse.Namespace) -> int:
    scored = score_portfolio_csv(args.csv_path, market_profile=args.profile)
    if args.format == "markdown":
        out_text = render_portfolio_markdown(scored)
    elif args.format == "summary":
        out_text = json.dumps(summarize_portfolio(scored), indent=2)
    else:
        out_text = json.dumps(scored, indent=2)
    if args.out:
        safe_out = _resolve_safe_output_path(str(args.out))
        cwd_root = Path.cwd().resolve()
        tmp_root = Path("/tmp").resolve()
        if not (safe_out.is_relative_to(cwd_root) or safe_out.is_relative_to(tmp_root)):
            raise ValueError(f"Output path escaped allowed roots: '{args.out}'")
        safe_out.write_text(out_text, encoding="utf-8")
    else:
        print(out_text)
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    data = json.loads(Path(args.records_json).read_text(encoding="utf-8"))
    l2_arg: float | str = "auto" if str(args.l2).lower() == "auto" else float(args.l2)
    cal = calibrate_pillar_weights(
        data,
        target_key=args.target_key,
        regularization_l2=l2_arg,
        loss=args.loss,
        cv_folds=args.cv_folds,
        require_cv_improvement=not args.no_cv_gate,
        bootstrap_samples=args.bootstrap,
    )
    print(json.dumps(cal.to_dict(), indent=2))
    return 0


def _cmd_presets(_args: argparse.Namespace) -> int:
    spec = get_spec()
    out: list[dict[str, Any]] = []
    for preset in spec["illustrative_presets"]:
        res = evaluate_nis(preset["inputs"])
        out.append(
            {
                "id": preset["id"],
                "label": preset["label"],
                "disclaimer": preset["disclaimer"],
                "nis": res.nis,
                "severity_band": res.severity_band,
                "pricing_regime": res.pricing_regime,
                "active_traps": [t.id for t in res.active_traps],
            }
        )
    print(json.dumps(out, indent=2))
    return 0


def _cmd_verify_spec(_args: argparse.Namespace) -> int:
    spec = get_spec()
    errs = validate_spec(spec)
    sha = get_spec_sha256()
    status = "OK" if not errs else "INVALID"
    print(
        json.dumps(
            {
                "status": status,
                "schema": spec["schema"],
                "version": spec["version"],
                "pillars": len(spec["pillars"]),
                "subfactors": sum(len(p["subfactors"]) for p in spec["pillars"]),
                "spec_sha256": sha,
                "validation_errors": errs,
            },
            indent=2,
        )
    )
    return 0 if not errs else 1


def _cmd_bench(args: argparse.Namespace) -> int:
    spec = get_spec()
    presets = [p["inputs"] for p in spec["illustrative_presets"]]
    n = max(100, int(args.n))

    t0 = time.perf_counter()
    for i in range(n):
        evaluate_nis(presets[i % 4], compute_fixes=True, compute_shapley=True)
    dt_full = time.perf_counter() - t0

    t0 = time.perf_counter()
    for i in range(n):
        evaluate_nis(presets[i % 4], compute_fixes=True, compute_shapley=False)
    dt_fixes = time.perf_counter() - t0

    t0 = time.perf_counter()
    for i in range(n):
        evaluate_nis(presets[i % 4], compute_fixes=False, compute_shapley=False)
    dt_raw = time.perf_counter() - t0

    print(
        json.dumps(
            {
                "n_evaluations": n,
                "full_fixes_and_shapley_per_sec": round(n / dt_full, 1),
                "fixes_only_per_sec": round(n / dt_fixes, 1),
                "score_only_per_sec": round(n / dt_raw, 1),
            },
            indent=2,
        )
    )
    return 0


def _cmd_setup_firecrawl(_args: argparse.Namespace) -> int:
    from .activator import run_cli_activator

    return run_cli_activator(verify_live=False)


def _cmd_activate(args: argparse.Namespace) -> int:
    from .activator import main as activate_main

    argv: list[str] = []
    if args.web:
        argv.append("--web")
    elif args.cli:
        argv.append("--cli")
    elif args.status:
        argv.append("--status")
    elif args.deactivate:
        argv.append("--deactivate")
    if args.port:
        argv.extend(["--port", str(args.port)])
    if args.no_browser:
        argv.append("--no-browser")
    if args.no_verify:
        argv.append("--no-verify")
    return activate_main(argv)


def _cmd_firecrawl_status(_args: argparse.Namespace) -> int:
    st = get_firecrawl_key_status()
    print(json.dumps(st, indent=2))
    return 0


def _cmd_focus(args: argparse.Namespace) -> int:
    from .focus_walkthrough import run_focus_step

    inputs: dict[str, Any] = {}
    label = args.label or "Your Airbnb listing"
    if args.preset:
        spec = get_spec()
        matches = [p for p in spec["illustrative_presets"] if p["id"] == args.preset]
        if not matches:
            print(f"Unknown preset '{args.preset}'.", file=sys.stderr)
            return 2
        inputs.update(matches[0]["inputs"])
        if not args.label:
            label = str(matches[0].get("label") or args.preset)
    if args.input_json:
        raw = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            inputs.update(raw)

    res = run_focus_step(
        step=args.step,
        listing_label=label,
        inputs=inputs or None,
        market_profile=args.profile,
        annual_revenue_usd=args.annual_revenue,
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(res["plain_english"])
    return 0


def _cmd_scrape(args: argparse.Namespace) -> int:
    extra_metrics: dict[str, Any] = {}
    if getattr(args, "metrics_json", None):
        extra_metrics = json.loads(Path(args.metrics_json).read_text(encoding="utf-8"))
        if not isinstance(extra_metrics, dict):
            raise ValueError("--metrics-json must contain a JSON object of subfactor metrics.")

    status = get_firecrawl_key_status()
    if not status["configured"]:
        if extra_metrics:
            scored = evaluate_nis(extra_metrics, market_profile=args.profile)
            print(
                json.dumps(
                    {
                        "firecrawl_configured": False,
                        "notice": "FIRECRAWL_API_KEY not configured; scored using supplied --metrics-json only.",
                        "evaluation": scored.to_dict(),
                    },
                    indent=2,
                )
            )
            return 0
        print(
            "No Firecrawl API key configured. Set FIRECRAWL_API_KEY in your environment "
            "or run `revande-nis setup-firecrawl`, or pass --metrics-json / `revande-nis score`.",
            file=sys.stderr,
        )
        return 2
    res = scrape_with_firecrawl(args.url)
    if not res.ok:
        print(json.dumps(res.to_summary_dict(), indent=2), file=sys.stderr)
        return 1
    extracted = extract_airbnb_signals(markdown=res.markdown, html=res.html, metadata=res.metadata)
    inputs = dict(extracted["extracted_metrics"])
    comp_report = None
    if args.comp:
        comp_snaps = []
        for curl in args.comp[:5]:
            cr = scrape_with_firecrawl(curl)
            if cr.ok:
                comp_snaps.append(extract_airbnb_signals(markdown=cr.markdown, html=cr.html, metadata=cr.metadata))
        if comp_snaps:
            comp_report = benchmark_against_comps(extracted, comp_snaps)
            inputs.update(comp_report["derived_metrics"])
    inputs.update({k: float(v) for k, v in extra_metrics.items() if v is not None})
    scored = evaluate_nis(inputs, market_profile=args.profile)
    print(
        json.dumps(
            {
                "scrape": res.to_summary_dict(),
                "extraction": extracted,
                "comp_benchmark": comp_report,
                "evaluation": scored.to_dict(),
            },
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="revande-nis",
        description="Revande Negative Impact Score (NIS) — Independent Open-Source Airbnb Diagnostic Engine",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_score = sub.add_parser("score", help="Score one listing from JSON or illustrative preset")
    p_score.add_argument("--input-json", help="Path to listing JSON input file")
    p_score.add_argument("--preset", help="Illustrative preset ID")
    p_score.add_argument("--profile", default="default", help="Market weight profile")
    p_score.add_argument("--strict", action="store_true", help="Enforce valid input ranges strictly")
    p_score.add_argument("--format", choices=["text", "json"], default="text")
    p_score.set_defaults(func=_cmd_score)

    p_exp = sub.add_parser("explain", help="Deep analytical explanation: Shapley, gradients, roadmap, synergies, EVOI")
    p_exp.add_argument("--input-json", help="Path to listing JSON input file")
    p_exp.add_argument("--preset", help="Illustrative preset ID")
    p_exp.add_argument("--profile", default="default", help="Market weight profile")
    p_exp.add_argument("--target-nis", type=float, default=25.0, help="Target NIS threshold for roadmap")
    p_exp.add_argument("--max-steps", type=int, default=8, help="Max remediation steps")
    p_exp.add_argument("--format", choices=["text", "json"], default="text")
    p_exp.set_defaults(func=_cmd_explain)

    p_sim = sub.add_parser("simulate", help="Simulate fixing a custom bundle of subfactors and measure synergy")
    p_sim.add_argument("--input-json", help="Path to listing JSON input file")
    p_sim.add_argument("--preset", help="Illustrative preset ID")
    p_sim.add_argument("--profile", default="default", help="Market weight profile")
    p_sim.add_argument("--fix", action="append", required=True, help="Subfactor ID to fix to healthy target (repeatable)")
    p_sim.set_defaults(func=_cmd_simulate)

    p_batch = sub.add_parser("batch", help="Batch-score a CSV portfolio of listings")
    p_batch.add_argument("csv_path", help="Path to portfolio CSV")
    p_batch.add_argument("--profile", default="default")
    p_batch.add_argument("--format", choices=["json", "markdown", "summary"], default="markdown")
    p_batch.add_argument("--out", help="Optional output file path")
    p_batch.set_defaults(func=_cmd_batch)

    p_cal = sub.add_parser("calibrate", help="Calibrate custom simplex pillar weights on full nonlinear NIS")
    p_cal.add_argument("records_json", help="Path to JSON list of historical listing records")
    p_cal.add_argument("--target-key", default="observed_negative_impact")
    p_cal.add_argument("--l2", default="0.05", help="Non-negative L2 shrinkage or 'auto'")
    p_cal.add_argument("--loss", choices=["mse", "huber"], default="mse")
    p_cal.add_argument("--cv-folds", type=int, default=None)
    p_cal.add_argument("--no-cv-gate", action="store_true")
    p_cal.add_argument("--bootstrap", type=int, default=40)
    p_cal.set_defaults(func=_cmd_calibrate)

    p_presets = sub.add_parser("presets", help="List illustrative synthetic presets and their NIS scores")
    p_presets.set_defaults(func=_cmd_presets)

    p_ver = sub.add_parser("verify-spec", help="Verify canonical spec schema, 15 invariants, and SHA-256")
    p_ver.set_defaults(func=_cmd_verify_spec)

    p_bench = sub.add_parser("bench", help="Run local throughput benchmark")
    p_bench.add_argument("--n", type=int, default=2000)
    p_bench.set_defaults(func=_cmd_bench)

    p_mcp = sub.add_parser("mcp", help="Run the pure-stdlib JSON-RPC 2.0 MCP server over stdio for AI agents")
    p_mcp.set_defaults(func=lambda _a: __import__("revande_nis.mcp_server", fromlist=["main"]).main())

    p_act = sub.add_parser("activate", help="Launch branded Revande Firecrawl Activation Wizard (logo web portal or Gold ANSI TUI)")
    act_mode = p_act.add_mutually_exclusive_group()
    act_mode.add_argument("--web", action="store_true", help="Open branded Revande Obsidian & Gold local web portal")
    act_mode.add_argument("--cli", action="store_true", help="Run interactive Antique-Gold ANSI terminal wizard")
    act_mode.add_argument("--status", action="store_true", help="Show activation status without printing any secret")
    act_mode.add_argument("--deactivate", action="store_true", help="Remove saved local Firecrawl key file")
    p_act.add_argument("--port", type=int, default=0, help="Loopback port for --web mode (default: auto)")
    p_act.add_argument("--no-browser", action="store_true", help="Do not auto-open browser in --web mode")
    p_act.add_argument("--no-verify", action="store_true", help="Skip 0-credit live Firecrawl check in --cli mode")
    p_act.set_defaults(func=_cmd_activate)

    p_fc = sub.add_parser("setup-firecrawl", help="Securely store a local BYOK Firecrawl API key (mode 0600)")
    p_fc.set_defaults(func=_cmd_setup_firecrawl)

    p_fc_st = sub.add_parser("firecrawl-status", help="Inspect Firecrawl key configuration without printing any secret")
    p_fc_st.set_defaults(func=_cmd_firecrawl_status)

    p_scrape = sub.add_parser("scrape", help="Scrape an Airbnb listing URL via BYOK Firecrawl and score with NIS")
    p_scrape.add_argument("url", help="Official HTTPS Airbnb listing URL (https://www.airbnb.com/rooms/...)")
    p_scrape.add_argument("--comp", action="append", default=[], help="Optional comparable Airbnb URL (up to 5)")
    p_scrape.add_argument("--metrics-json", help="Optional JSON file of private host metrics to merge/override")
    p_scrape.add_argument("--profile", default="default", help="Market weight profile")
    p_scrape.set_defaults(func=_cmd_scrape)

    p_focus = sub.add_parser("focus", help="Render a single plain-English Focus Mode diagnostic card")
    p_focus.add_argument("--preset", help="Optional illustrative synthetic preset ID")
    p_focus.add_argument("--input-json", help="Optional JSON file of listing metrics")
    p_focus.add_argument("--label", help="Friendly listing name")
    p_focus.add_argument(
        "--step",
        choices=["score", "sharpen", "biggest_drag", "first_fix", "biggest_risk", "dollar_impact", "summary"],
        default="score",
        help="Focus Mode card to render",
    )
    p_focus.add_argument("--annual-revenue", type=float, default=None, help="Optional annual revenue USD for dollar_impact card")
    p_focus.add_argument("--profile", default="default", help="Market weight profile")
    p_focus.add_argument("--json", action="store_true", help="Output structured JSON alongside plain English")
    p_focus.set_defaults(func=_cmd_focus)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
