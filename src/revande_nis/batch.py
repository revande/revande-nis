"""Multi-listing portfolio batch scoring, systemic Shapley triage, and Markdown reporting."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Mapping, Sequence

from .engine import NISResult, evaluate_nis


def _parse_optional_float(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise TypeError(f"Boolean value is not a valid numeric portfolio field: {raw!r}")
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if text == "" or text.lower() in {"na", "n/a", "null", "none", "unknown"}:
        return None
    return float(text)


def score_portfolio_records(
    records: Sequence[Mapping[str, Any]],
    *,
    id_field: str = "listing_id",
    name_field: str = "listing_name",
    market_profile: str = "default",
    custom_weights: Mapping[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Score a batch of listing records and sort by highest Negative Impact Score first."""
    scored: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        listing_id = str(rec.get(id_field) or f"listing_{idx + 1}")
        listing_name = str(rec.get(name_field) or listing_id)
        parsed = {k: _parse_optional_float(v) for k, v in rec.items() if k not in {id_field, name_field}}
        res: NISResult = evaluate_nis(
            parsed,
            market_profile=market_profile,
            custom_weights=custom_weights,
            compute_fixes=True,
            compute_shapley=True,
        )
        top_fix = res.priority_fixes[0] if res.priority_fixes else None
        scored.append(
            {
                "listing_id": listing_id,
                "listing_name": listing_name,
                "nis": res.nis,
                "nis_min": res.nis_min,
                "nis_max": res.nis_max,
                "severity_band": res.severity_band,
                "severity_label": res.severity_label,
                "pricing_regime": res.pricing_regime,
                "confidence_tier": res.confidence_tier,
                "weighted_data_coverage_pct": res.weighted_data_coverage_pct,
                "active_traps": [t.label for t in res.active_traps],
                "top_fix": (
                    {
                        "subfactor_id": top_fix.subfactor_id,
                        "subfactor_name": top_fix.subfactor_name,
                        "delta_nis": top_fix.delta_nis,
                        "effort_tier": top_fix.effort_tier,
                        "roi_points_per_effort": top_fix.roi_points_per_effort,
                    }
                    if top_fix
                    else None
                ),
                "result": res.to_dict(),
            }
        )

    scored.sort(key=lambda item: (-(item["nis"] if item["nis"] is not None else -1.0), item["listing_id"]))
    return scored


def score_portfolio_csv(
    csv_path: str | Path,
    *,
    id_field: str = "listing_id",
    name_field: str = "listing_name",
    market_profile: str = "default",
    custom_weights: Mapping[str, float] | None = None,
) -> list[dict[str, Any]]:
    path = Path(csv_path)
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        records = list(reader)
    return score_portfolio_records(
        records,
        id_field=id_field,
        name_field=name_field,
        market_profile=market_profile,
        custom_weights=custom_weights,
    )


def summarize_portfolio(scored: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate portfolio-wide NIS distribution, systemic Shapley drag, regimes, and fleet fixes."""
    total = len(scored)
    nis_vals = sorted(float(r["nis"]) for r in scored if r.get("nis") is not None)
    scored_count = len(nis_vals)

    if scored_count == 0:
        return {
            "listing_count": total,
            "scored_count": 0,
            "mean_nis": None,
            "median_nis": None,
            "p90_nis": None,
            "max_nis": None,
            "band_counts": {},
            "pricing_regime_counts": {},
            "systemic_pillar_shapley": [],
            "fleet_top_fixes": [],
            "most_missing_inputs": [],
        }

    mean_nis = sum(nis_vals) / scored_count
    mid = scored_count // 2
    median_nis = nis_vals[mid] if scored_count % 2 == 1 else 0.5 * (nis_vals[mid - 1] + nis_vals[mid])
    p90_idx = min(scored_count - 1, int(0.9 * (scored_count - 1) + 0.5))
    p90_nis = nis_vals[p90_idx]

    band_counts: dict[str, int] = {}
    regime_counts: dict[str, int] = {}
    pillar_shap_sum: dict[str, float] = {}
    pillar_names: dict[str, str] = {}
    fix_agg: dict[str, dict[str, Any]] = {}
    missing_counts: dict[str, int] = {}
    total_shap = 0.0

    for row in scored:
        band = str(row.get("severity_band", "unscored"))
        band_counts[band] = band_counts.get(band, 0) + 1
        reg = str(row.get("pricing_regime", "UNOBSERVED"))
        regime_counts[reg] = regime_counts.get(reg, 0) + 1

        res = row.get("result") or {}
        for sh in res.get("pillar_shapley") or []:
            pid = str(sh["pillar_id"])
            pts = float(sh["shapley_points"])
            pillar_shap_sum[pid] = pillar_shap_sum.get(pid, 0.0) + pts
            pillar_names[pid] = str(sh["pillar_name"])
            total_shap += pts

        for fx in res.get("priority_fixes") or []:
            sid = str(fx["subfactor_id"])
            entry = fix_agg.get(sid)
            if entry is None:
                entry = {
                    "subfactor_id": sid,
                    "subfactor_name": str(fx["subfactor_name"]),
                    "pillar_id": str(fx["pillar_id"]),
                    "effort_tier": str(fx["effort_tier"]),
                    "affected_listings": 0,
                    "cumulative_delta_nis": 0.0,
                }
                fix_agg[sid] = entry
            entry["affected_listings"] += 1
            entry["cumulative_delta_nis"] += float(fx["delta_nis"])

        for uk in res.get("unknown_inputs") or []:
            k = str(uk)
            missing_counts[k] = missing_counts.get(k, 0) + 1

    systemic_pillars = [
        {
            "pillar_id": pid,
            "pillar_name": pillar_names[pid],
            "total_shapley_points": round(pts, 4),
            "mean_shapley_points": round(pts / scored_count, 4),
            "share_of_portfolio_drag_pct": round((pts / total_shap * 100.0) if total_shap > 1e-12 else 0.0, 2),
        }
        for pid, pts in sorted(pillar_shap_sum.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    fleet_fixes = sorted(
        (
            {
                **entry,
                "cumulative_delta_nis": round(entry["cumulative_delta_nis"], 4),
                "mean_delta_per_affected": round(
                    entry["cumulative_delta_nis"] / entry["affected_listings"], 4
                ),
            }
            for entry in fix_agg.values()
        ),
        key=lambda item: (-item["cumulative_delta_nis"], item["subfactor_id"]),
    )

    most_missing = [
        {"subfactor_id": sid, "missing_count": cnt, "missing_pct": round(cnt / total * 100.0, 2)}
        for sid, cnt in sorted(missing_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
    ]

    return {
        "listing_count": total,
        "scored_count": scored_count,
        "mean_nis": round(mean_nis, 4),
        "median_nis": round(median_nis, 4),
        "p90_nis": round(p90_nis, 4),
        "max_nis": round(nis_vals[-1], 4),
        "band_counts": band_counts,
        "pricing_regime_counts": regime_counts,
        "systemic_pillar_shapley": systemic_pillars,
        "fleet_top_fixes": fleet_fixes[:8],
        "most_missing_inputs": most_missing,
    }


def render_portfolio_markdown(scored: Sequence[Mapping[str, Any]]) -> str:
    summary = summarize_portfolio(scored)
    lines = [
        "# Revande Negative Impact Score (NIS) Portfolio Triage Report",
        "",
        "> Independent diagnostic model by Revande (0-100 scale; higher = greater estimated negative impact). Not Airbnb's internal ranking algorithm.",
        "",
    ]
    if summary["scored_count"] > 0:
        lines.extend(
            [
                f"**Portfolio Snapshot ({summary['scored_count']}/{summary['listing_count']} scored):** "
                f"Mean NIS **{summary['mean_nis']:.1f}** | Median **{summary['median_nis']:.1f}** | "
                f"P90 **{summary['p90_nis']:.1f}** | Max **{summary['max_nis']:.1f}**",
                "",
            ]
        )

    lines.extend(
        [
            "## Listing Priority Triage",
            "",
            "| Rank | Listing | NIS | Range [Min-Max] | Band | Pricing Regime | Top Fix (Delta NIS) |",
            "| :---: | :--- | :---: | :---: | :--- | :--- | :--- |",
        ]
    )
    for idx, row in enumerate(scored, start=1):
        nis_str = f"{row['nis']:.1f}" if row["nis"] is not None else "N/A"
        rng = f"{row['nis_min']:.1f}-{row['nis_max']:.1f}"
        tf = row.get("top_fix")
        fix_str = f"{tf['subfactor_name']} (-{tf['delta_nis']:.1f})" if tf else "None"
        lines.append(
            f"| {idx} | {row['listing_name']} | **{nis_str}** | {rng} | {row['severity_label']} | `{row['pricing_regime']}` | {fix_str} |"
        )

    if summary["systemic_pillar_shapley"]:
        lines.extend(
            [
                "",
                "## Systemic Drag by Pillar (Exact Portfolio Shapley Attribution)",
                "",
                "| Pillar | Share of Portfolio Drag | Mean Shapley Pts / Listing |",
                "| :--- | :---: | :---: |",
            ]
        )
        for sp_row in summary["systemic_pillar_shapley"]:
            lines.append(
                f"| {sp_row['pillar_name']} | **{sp_row['share_of_portfolio_drag_pct']:.1f}%** | {sp_row['mean_shapley_points']:.2f} |"
            )

    if summary["fleet_top_fixes"]:
        lines.extend(
            [
                "",
                "## Highest-Leverage Fleet-Wide Fixes",
                "",
                "| Sub-Factor | Effort | Affected Listings | Cumulative Delta NIS |",
                "| :--- | :---: | :---: | :---: |",
            ]
        )
        for fx in summary["fleet_top_fixes"][:5]:
            lines.append(
                f"| {fx['subfactor_name']} | `{fx['effort_tier']}` | {fx['affected_listings']} | **-{fx['cumulative_delta_nis']:.1f}** |"
            )

    return "\n".join(lines) + "\n"
