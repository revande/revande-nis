"""Revande Negative Impact Score (NIS) — Open-Source Diagnostic Algorithm.

Independent diagnostic model estimating factors potentially hurting an Airbnb
listing's visibility, conversion, and revenue on a 0-100 scale (higher = greater
estimated negative impact). Not Airbnb's internal ranking algorithm.
"""

__version__ = "1.1.0"

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "FixSimulation": (".engine", "FixSimulation"),
    "NISResult": (".engine", "NISResult"),
    "PillarResult": (".engine", "PillarResult"),
    "SubfactorResult": (".engine", "SubfactorResult"),
    "TrapActivation": (".engine", "TrapActivation"),
    "canonical_round": (".engine", "canonical_round"),
    "eval_piecewise": (".engine", "eval_piecewise"),
    "evaluate_nis": (".engine", "evaluate_nis"),
    "CompiledSpec": (".spec_loader", "CompiledSpec"),
    "compile_spec": (".spec_loader", "compile_spec"),
    "get_compiled_spec": (".spec_loader", "get_compiled_spec"),
    "get_spec": (".spec_loader", "get_spec"),
    "get_spec_sha256": (".spec_loader", "get_spec_sha256"),
    "load_spec": (".spec_loader", "load_spec"),
    "validate_spec": (".spec_loader", "validate_spec"),
    "EFFORT_COST": (".analytics", "EFFORT_COST"),
    "MeasurementGain": (".analytics", "MeasurementGain"),
    "NISExplanation": (".analytics", "NISExplanation"),
    "RemediationStep": (".analytics", "RemediationStep"),
    "ShapleyPillarAttribution": (".analytics", "ShapleyPillarAttribution"),
    "StressScenario": (".analytics", "StressScenario"),
    "SubfactorSensitivity": (".analytics", "SubfactorSensitivity"),
    "SynergyPair": (".analytics", "SynergyPair"),
    "composite_value_and_gradients": (".analytics", "composite_value_and_gradients"),
    "compute_shapley_attribution": (".analytics", "compute_shapley_attribution"),
    "eval_piecewise_and_slope": (".analytics", "eval_piecewise_and_slope"),
    "explain_nis": (".analytics", "explain_nis"),
    "scale_norm_power_mean": (".analytics", "scale_norm_power_mean"),
    "score_numeric_batch": (".analytics", "score_numeric_batch"),
    "stress_test_listing": (".analytics", "stress_test_listing"),
    "render_portfolio_markdown": (".batch", "render_portfolio_markdown"),
    "score_portfolio_csv": (".batch", "score_portfolio_csv"),
    "score_portfolio_records": (".batch", "score_portfolio_records"),
    "summarize_portfolio": (".batch", "summarize_portfolio"),
    "CalibrationResult": (".calibrate", "CalibrationResult"),
    "calibrate_pillar_weights": (".calibrate", "calibrate_pillar_weights"),
    "PRIVATE_HOST_ONLY_METRICS": (".firecrawl_scraper", "PRIVATE_HOST_ONLY_METRICS"),
    "PUBLIC_SCRAPABLE_METRICS": (".firecrawl_scraper", "PUBLIC_SCRAPABLE_METRICS"),
    "TRUST_DELIMITER_TAG": (".firecrawl_scraper", "TRUST_DELIMITER_TAG"),
    "benchmark_against_comps": (".firecrawl_scraper", "benchmark_against_comps"),
    "classify_firecrawl_outcome": (".firecrawl_scraper", "classify_firecrawl_outcome"),
    "clear_scrape_cache": (".firecrawl_scraper", "clear_scrape_cache"),
    "extract_airbnb_signals": (".firecrawl_scraper", "extract_airbnb_signals"),
    "find_cached_snapshot": (".firecrawl_scraper", "find_cached_snapshot"),
    "get_firecrawl_key_status": (".firecrawl_scraper", "get_firecrawl_key_status"),
    "get_scrape_snapshot": (".firecrawl_scraper", "get_scrape_snapshot"),
    "put_scrape_snapshot": (".firecrawl_scraper", "put_scrape_snapshot"),
    "save_firecrawl_api_key_file": (".firecrawl_scraper", "save_firecrawl_api_key_file"),
    "scrape_with_firecrawl": (".firecrawl_scraper", "scrape_with_firecrawl"),
    "scrub_secrets": (".firecrawl_scraper", "scrub_secrets"),
    "validate_airbnb_url": (".firecrawl_scraper", "validate_airbnb_url"),
    "attach_focus_mode": (".focus_presenter", "attach_focus_mode"),
    "audit_plain_english_focus": (".focus_presenter", "audit_plain_english_focus"),
    "clear_focus_sessions": (".focus_walkthrough", "clear_focus_sessions"),
    "parse_plain_english_reply": (".focus_walkthrough", "parse_plain_english_reply"),
    "run_focus_step": (".focus_walkthrough", "run_focus_step"),
    "SUBFACTOR_ALIASES": (".frontier", "SUBFACTOR_ALIASES"),
    "compare_listings": (".frontier", "compare_listings"),
    "diagnose_listing_playbook": (".frontier", "diagnose_listing_playbook"),
    "estimate_revenue_at_risk": (".frontier", "estimate_revenue_at_risk"),
    "optimize_fix_plan": (".frontier", "optimize_fix_plan"),
    "suggest_subfactor_corrections": (".frontier", "suggest_subfactor_corrections"),
    "FOCUS_QUESTIONS": (".quick_quiz", "FOCUS_QUESTIONS"),
    "evaluate_quick_quiz": (".quick_quiz", "evaluate_quick_quiz"),
}


def __getattr__(name: str):
    if name in _LAZY_EXPORTS:
        import importlib

        mod_rel, attr = _LAZY_EXPORTS[name]
        mod = importlib.import_module(mod_rel, __name__)
        val = getattr(mod, attr)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = ["__version__", *_LAZY_EXPORTS.keys()]
