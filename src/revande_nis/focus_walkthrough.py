"""Stateful 1-Card-at-a-Time Focus Mode Walkthrough & Plain-English Host Reply Parser.

Turns any Revande NIS audit run (live Firecrawl scrape, partial host numbers,
preset, or Focus Mode quiz) into a calm, step-by-step Focus Mode conversation:
- Shows strictly ONE card at a time (`score` -> `sharpen` -> `biggest_drag` ->
  `first_fix` -> `biggest_risk` -> `dollar_impact` -> `summary`).
- Never reveals future steps ahead or dumps walls of JSON/math jargon.
- Deterministically translates everyday host replies ("$180 cleaning fee on a
  $220 night", "about 15% pricier than nearby places", "Instant Book is off",
  "reply in 30 minutes", "4.84 stars") into exact canonical NIS metrics with
  zero unit confusion and 0 extra Firecrawl credits via `scrape_ref`.

Pure Python stdlib (zero external dependencies, lazy-loaded for <=25 MiB cold RSS).

Independent Model Notice: Revande NIS is Revande's independent open-source
diagnostic check, not Airbnb's internal ranking algorithm.
"""

from __future__ import annotations

from collections import OrderedDict
import csv
import hashlib
import io
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Mapping, Sequence

from .analytics import explain_nis, stress_test_listing
from .batch import score_portfolio_csv, score_portfolio_records, summarize_portfolio
from .engine import evaluate_nis
from .focus_presenter import (
    AGENT_DISPLAY_RULE,
    EFFORT_PLAIN,
    PILLAR_PLAIN,
    PLAIN_DISCLAIMER,
    REGIME_PLAIN,
    SUBFACTOR_PLAIN,
    TRAP_PLAIN,
    _plain_pillar_name,
    _plain_score_line,
    _plain_shock_label,
    _plain_sub_action,
    _plain_sub_name,
    _plain_sub_question,
    _strip_untrusted_tags,
    audit_plain_english_focus,
)
from .frontier import compare_listings, estimate_revenue_at_risk, optimize_fix_plan
from .spec_loader import get_spec

SESSION_MAX_ENTRIES = 64
SESSION_TTL_SECONDS = 1800.0
_SESSION_LOCK = threading.Lock()
_FOCUS_SESSIONS: "OrderedDict[str, dict[str, Any]]" = OrderedDict()

STEP_ORDER: tuple[str, ...] = (
    "score",
    "sharpen",
    "biggest_drag",
    "first_fix",
    "biggest_risk",
    "dollar_impact",
    "summary",
)

FOLLOWUP_STEPS: tuple[str, ...] = (
    "compare_competitor",
    "what_if_fix",
    "portfolio_audit",
    "full_breakdown",
)

AUTOMATED_FOLLOWUPS: tuple[dict[str, str], ...] = (
    {
        "id": "compare_competitor",
        "choice": "1",
        "label": "Compare against a nearby competitor",
        "prompt": "Paste a nearby competitor Airbnb link",
        "tool": "nis_compare_listings",
    },
    {
        "id": "what_if_fix",
        "choice": "2",
        "label": "Test a custom what-if fix",
        "prompt": "e.g. 'What if I drop my cleaning fee to $95 and turn on Instant Book?'",
        "tool": "nis_simulate_fixes",
    },
    {
        "id": "portfolio_audit",
        "choice": "3",
        "label": "Audit a whole portfolio CSV",
        "prompt": "Share a portfolio CSV file or paste your other Airbnb links",
        "tool": "nis_score_portfolio",
    },
    {
        "id": "full_breakdown",
        "choice": "4",
        "label": "See the full breakdown",
        "prompt": "Reply 'show full breakdown'",
        "tool": "nis_focus_run",
    },
)

_AIRBNB_URL_RE = re.compile(
    r"https://(?:www\.)?airbnb\.[a-z.]{2,6}/(?:rooms/\d+|h/[a-zA-Z0-9_-]{2,80})(?:\?[^\s)>\]]+)?",
    re.IGNORECASE,
)
_CSV_PATH_RE = re.compile(r"(?:[~/][^\s'\",;]+?\.csv|\b[\w./-]+\.csv)\b", re.IGNORECASE)
_WHAT_IF_CUE_RE = re.compile(
    r"\b(?:what\s+if|suppose|if\s+i\s+(?:drop|lower|cut|reduce|raise|turn|enable|disable|set|add|remove|change|switch|open|fill|allow|match)|"
    r"test\s+(?:a\s+)?(?:custom\s+)?(?:what[-\s]?if|fix|change)|try\s+(?:dropping|lowering|turning|cutting))\b",
    re.IGNORECASE,
)
_COMPARE_CUE_RE = re.compile(
    r"\b(?:compare|competitor|nearby\s+comp|comp\s+link|side[-\s]?by[-\s]?side|versus|\bvs\.?\b)\b",
    re.IGNORECASE,
)
_PORTFOLIO_CUE_RE = re.compile(
    r"\b(?:portfolio|all\s+my\s+(?:listings|properties)|which\s+of\s+my\s+\d*\s*(?:listings|properties)|csv|multiple\s+listings)\b",
    re.IGNORECASE,
)
_FULL_BREAKDOWN_CUE_RE = re.compile(
    r"\b(?:show\s+full\s+breakdown|full\s+breakdown|technical\s+breakdown|full\s+details|all\s+6\s+areas|full\s+report|show\s+everything)\b",
    re.IGNORECASE,
)

_SKIP_RE = re.compile(
    r"^\s*(?:skip|pass|next|not sure|don'?t know|idk|no idea|none|n/?a|continue|go on)\s*\.?!?\s*$",
    re.IGNORECASE,
)


def clear_focus_sessions() -> None:
    """Clear in-process Focus Mode walkthrough sessions (for testing)."""
    with _SESSION_LOCK:
        _FOCUS_SESSIONS.clear()


def _prune_sessions(now: float) -> None:
    expired = [k for k, v in _FOCUS_SESSIONS.items() if (now - float(v.get("created_at", 0.0))) > SESSION_TTL_SECONDS]
    for k in expired:
        _FOCUS_SESSIONS.pop(k, None)
    while len(_FOCUS_SESSIONS) > SESSION_MAX_ENTRIES:
        _FOCUS_SESSIONS.popitem(last=False)


def _save_session(sess: dict[str, Any]) -> str:
    now = time.time()
    sid = str(sess.get("session_id") or "")
    if not sid:
        seed = f"{now}:{len(_FOCUS_SESSIONS)}:{sess.get('listing_label', '')}:{sorted((sess.get('inputs') or {}).items())}"
        sid = "focus_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
        sess["session_id"] = sid
    sess["updated_at"] = now
    sess.setdefault("created_at", now)
    with _SESSION_LOCK:
        _prune_sessions(now)
        _FOCUS_SESSIONS[sid] = sess
        _FOCUS_SESSIONS.move_to_end(sid)
    return sid


def get_focus_session(session_id: str) -> dict[str, Any] | None:
    now = time.time()
    with _SESSION_LOCK:
        _prune_sessions(now)
        sess = _FOCUS_SESSIONS.get(session_id)
        if sess is None:
            return None
        _FOCUS_SESSIONS.move_to_end(session_id)
        return dict(sess)


def parse_plain_english_reply(
    reply_text: str,
    *,
    target_subfactor_id: str | None = None,
) -> dict[str, Any]:
    """Deterministically parse a host's everyday English answer into canonical NIS metric(s).

    Returns:
      {
        "skipped": bool,
        "parsed_metrics": {canonical_subfactor_id: float, ...},
        "understood_summary": str,
        "economics": {"annual_revenue_usd": ..., "nightly_rate_usd": ..., "occupancy_pct": ...},
      }
    """
    raw = str(reply_text or "").strip()
    if not raw or _SKIP_RE.match(raw):
        return {
            "skipped": True,
            "parsed_metrics": {},
            "understood_summary": "Skipped for now — moving straight to the next step.",
            "economics": {},
        }

    low = raw.lower()
    metrics: dict[str, float] = {}
    notes: list[str] = []
    econ: dict[str, float] = {}
    cur_sym = r"(?:c\$|a\$|r\$|mx\$|us\$|\$|€|£)"

    # 1. Explicit economics mentions (annual/monthly revenue across $, €, £, C$, A$)
    m_ann = re.search(rf"{cur_sym}\s*([\d,]+(?:\.\d+)?)\s*(k)?\s*(?:/|\s*per\s*|\s*a\s*)?(?:year|yr|annually|annual)\b", low)
    if m_ann:
        val = float(m_ann.group(1).replace(",", "")) * (1000.0 if m_ann.group(2) else 1.0)
        if 1000.0 <= val <= 5_000_000.0:
            econ["annual_revenue_usd"] = round(val, 2)
            notes.append(f"annual revenue around ${round(val):,}")
    m_mo = re.search(rf"{cur_sym}\s*([\d,]+(?:\.\d+)?)\s*(k)?\s*(?:/|\s*per\s*|\s*a\s*)?(?:month|mo|monthly)\b", low)
    if m_mo and "annual_revenue_usd" not in econ:
        val = float(m_mo.group(1).replace(",", "")) * (1000.0 if m_mo.group(2) else 1.0)
        if 200.0 <= val <= 500_000.0:
            econ["annual_revenue_usd"] = round(val * 12.0, 2)
            notes.append(f"about ${round(val):,}/month (${round(val * 12):,}/year)")

    # 2. Cleaning fee + nightly rate combo across $, €, £ ("cleaning fee is €140 on €190/night" OR "$180 cleaning fee on $220/night")
    clean_fee = 0.0
    nightly = 0.0
    m_cf_val = re.search(
        rf"(?:cleaning(?:\s*fee)?\s*(?:is|of|:|=)?\s*{cur_sym}\s*([\d,]+(?:\.\d+)?)|{cur_sym}\s*([\d,]+(?:\.\d+)?)\s*cleaning(?:\s*fee)?)",
        low,
    )
    m_night_val = re.search(
        rf"(?:{cur_sym}\s*([\d,]+(?:\.\d+)?)\s*(?:/|\s*per\s*|\s*a\s*)?\s*night|(?:nightly(?:\s*rate)?|per\s*night)\s*(?:is|of|:|=)?\s*{cur_sym}\s*([\d,]+(?:\.\d+)?))",
        low,
    )
    if m_cf_val and m_night_val:
        clean_fee = float((m_cf_val.group(1) or m_cf_val.group(2)).replace(",", ""))
        nightly = float((m_night_val.group(1) or m_night_val.group(2)).replace(",", ""))

    if nightly > 0 and clean_fee >= 0:
        # Standard 2-night stay share: cleaning / (2 * nightly + cleaning)
        share = round((clean_fee / (2.0 * nightly + clean_fee)) * 100.0, 1)
        share = max(0.0, min(80.0, share))
        metrics["cleaning_fee_share_pct"] = share
        econ.setdefault("nightly_rate_usd", nightly)
        notes.append(f"{round(clean_fee)} cleaning fee on {round(nightly)}/night (~{share:.0f}% of a 2-night stay)")

    # 3. Star rating ("4.84 stars" / "rating is 4.72")
    m_star = re.search(r"\b([34]\.\d{1,2}|5\.0{1,2})\s*(?:stars?|rating|★)\b", low)
    if not m_star and target_subfactor_id in {"overall_rating", "lowest_subrating"}:
        m_star = re.search(r"\b([34]\.\d{1,2}|5(?:\.0{1,2})?)\b", low)
    if m_star:
        val = max(1.0, min(5.0, float(m_star.group(1))))
        key = target_subfactor_id if target_subfactor_id in {"overall_rating", "lowest_subrating"} else "overall_rating"
        metrics[key] = val
        notes.append(f"{val:.2f} stars")

    # 4. Review count ("28 reviews")
    m_rev = re.search(r"\b(\d{1,4})\s*(?:total\s*)?(?:public\s*)?reviews?\b", low)
    if m_rev and not re.search(r"(?<![.\d])(?:1|2|3|low|bad)[-\s]*(?:to[-\s]*3)?\s*star", low):
        cnt = float(min(1000, int(m_rev.group(1))))
        metrics["total_review_count"] = cnt
        notes.append(f"{int(cnt)} reviews")

    # 5. Instant Book on / off
    if "instant book" in low or target_subfactor_id == "instant_book_friction":
        if any(tok in low for tok in ("off", "disabled", "no instant", "request to book", "request-to-book", "manual approval", "approve manually", "no")):
            if "strict" in low or "slow" in low:
                metrics["instant_book_friction"] = 2.0
                notes.append("Instant Book off with strict manual screening")
            else:
                metrics["instant_book_friction"] = 1.0
                notes.append("Instant Book off (Request-to-Book)")
        elif any(tok in low for tok in ("on", "enabled", "yes", "instant", "right away")):
            metrics["instant_book_friction"] = 0.0
            notes.append("Instant Book turned on")

    # 6. Response time ("15 minutes", "2 hours", "within an hour")
    m_resp_min = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:min|mins|minute|minutes)\b", low)
    m_resp_hr = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:hr|hrs|hour|hours)\b", low)
    if m_resp_min and (target_subfactor_id == "response_time_hours" or any(w in low for w in ("reply", "respond", "response", "message"))):
        hrs = round(max(0.0, min(72.0, float(m_resp_min.group(1)) / 60.0)), 2)
        metrics["response_time_hours"] = hrs
        notes.append(f"reply time about {int(round(float(m_resp_min.group(1))))} minutes")
    elif m_resp_hr and (target_subfactor_id == "response_time_hours" or any(w in low for w in ("reply", "respond", "response", "message"))):
        hrs = round(max(0.0, min(72.0, float(m_resp_hr.group(1)))), 2)
        metrics["response_time_hours"] = hrs
        notes.append(f"reply time about {hrs:g} hours")
    elif target_subfactor_id == "response_time_hours" and "few hours" in low:
        metrics["response_time_hours"] = 3.0
        notes.append("reply time within a few hours (~3 hours)")
    elif target_subfactor_id == "response_time_hours" and ("within an hour" in low or "under an hour" in low):
        metrics["response_time_hours"] = 0.75
        notes.append("reply time under an hour")

    # 7. Target-specific numeric & qualitative interpretation (when answering a specific Focus question!)
    nums = [float(x.replace(",", "")) for x in re.findall(r"-?\d+(?:,\d{3})*(?:\.\d+)?", low)]
    first_num = nums[0] if nums else None

    if target_subfactor_id and target_subfactor_id not in metrics:
        tid = target_subfactor_id

        if tid == "adr_vs_comp_pct":
            if first_num is not None and "%" in raw:
                val = abs(first_num)
                if any(w in low for w in ("lower", "cheaper", "less", "below", "under")):
                    val = -val
                metrics[tid] = max(-80.0, min(150.0, val))
                notes.append(f"nightly price {val:+.0f}% vs. nearby homes")
            elif first_num is not None and any(w in low for w in ("higher", "more", "above", "expensive", "pricier")):
                metrics[tid] = max(-80.0, min(150.0, abs(first_num)))
                notes.append(f"nightly price about +{abs(first_num):.0f}% vs. nearby homes")
            elif first_num is not None and any(w in low for w in ("lower", "cheaper", "less", "below", "under")):
                metrics[tid] = max(-80.0, min(150.0, -abs(first_num)))
                notes.append(f"nightly price about -{abs(first_num):.0f}% vs. nearby homes")
            elif any(w in low for w in ("same", "similar", "market", "average", "right around", "competitive", "par")):
                metrics[tid] = 0.0
                notes.append("nightly price right in line with nearby homes (0%)")
            elif any(w in low for w in ("way higher", "much higher", "very expensive", "steep")):
                metrics[tid] = 25.0
                notes.append("nightly price noticeably higher than nearby homes (~+25%)")
            elif any(w in low for w in ("higher", "pricier", "bit more", "above")):
                metrics[tid] = 15.0
                notes.append("nightly price higher than nearby homes (~+15%)")
            elif any(w in low for w in ("cheaper", "lower", "underpriced", "below")):
                metrics[tid] = -15.0
                notes.append("nightly price lower than nearby homes (~-15%)")

        elif tid == "conversion_rate_vs_market_ratio":
            if any(w in low for w in ("half", "50%", "much lower", "very low")):
                metrics[tid] = 0.50
                notes.append("booking rate roughly half of similar nearby listings")
            elif any(w in low for w in ("bit lower", "slightly lower", "lag", "below", "lower")):
                metrics[tid] = 0.72
                notes.append("booking rate somewhat below nearby listings")
            elif any(w in low for w in ("same", "average", "par", "good", "strong", "healthy")):
                metrics[tid] = 1.0
                notes.append("booking rate right in line with nearby listings")
            elif any(w in low for w in ("higher", "better", "above")):
                metrics[tid] = 1.15
                notes.append("booking rate above nearby listings")
            elif first_num is not None:
                val = first_num / 100.0 if "%" in raw and first_num > 3.0 else first_num
                metrics[tid] = max(0.0, min(3.0, val))
                notes.append(f"booking rate ratio {metrics[tid]:.2f}x nearby market")

        elif tid in {"forward_30d_pace_gap_pct", "forward_60d_pace_gap_pct"}:
            if first_num is not None and any(w in low for w in ("behind", "lag", "down", "below", "gap", "short")):
                metrics[tid] = max(0.0, min(100.0, abs(first_num)))
                notes.append(f"bookings about {abs(first_num):.0f}% behind nearby pace")
            elif any(w in low for w in ("empty", "wide open", "hardly booked", "barely booked", "almost no")):
                metrics[tid] = 35.0
                notes.append("upcoming calendar mostly open (~35% behind pace)")
            elif any(w in low for w in ("behind", "slow", "lagging", "half")):
                metrics[tid] = 20.0
                notes.append("upcoming bookings behind nearby pace (~20%)")
            elif any(w in low for w in ("full", "booked", "ahead", "strong", "solid", "on pace", "same")):
                metrics[tid] = 0.0
                notes.append("upcoming bookings on or ahead of nearby pace")
            elif first_num is not None:
                # If user gave raw occupancy % like "30% booked", estimate conservative gap against ~55% baseline
                occ = max(0.0, min(100.0, first_num))
                gap = max(0.0, round(55.0 - occ, 1))
                metrics[tid] = gap
                econ.setdefault("occupancy_pct", occ)
                notes.append(f"about {occ:.0f}% booked (~{gap:.0f}% behind typical pace)")

        elif tid == "cleaning_fee_share_pct" and first_num is not None:
            metrics[tid] = max(0.0, min(80.0, abs(first_num)))
            notes.append(f"cleaning fee around {metrics[tid]:.0f}% of a stay")

        elif tid == "min_stay_excess_nights":
            if len(nums) >= 2:
                excess = max(0.0, min(30.0, nums[0] - nums[1]))
                metrics[tid] = excess
                notes.append(f"{nums[0]:g}-night minimum vs. {nums[1]:g}-night typical stay (+{excess:g} extra nights)")
            elif first_num is not None:
                excess = max(0.0, min(30.0, first_num - 2.0))
                metrics[tid] = excess
                notes.append(f"{first_num:g}-night minimum (~{excess:g} nights above a 2-night typical stay)")

        elif tid == "advance_notice_days":
            if any(w in low for w in ("same day", "same-day", "zero", "0")):
                metrics[tid] = 0.0
                notes.append("same-day booking allowed")
            elif first_num is not None:
                metrics[tid] = max(0.0, min(30.0, first_num))
                notes.append(f"{metrics[tid]:g}-day advance notice")

        elif tid == "booking_window_months" and first_num is not None:
            val = first_num * 12.0 if "year" in low else first_num
            metrics[tid] = max(0.0, min(24.0, val))
            notes.append(f"calendar open {metrics[tid]:g} months ahead")

        elif tid == "revpar_index_pct":
            if any(w in low for w in ("ahead", "above", "beating")):
                val = 100.0 + abs(first_num) if first_num is not None and first_num <= 60 else 110.0
                metrics[tid] = max(0.0, min(300.0, val))
                notes.append(f"earnings around {metrics[tid]:.0f}% of nearby homes")
            elif any(w in low for w in ("behind", "below", "less", "trailing", "lower")):
                val = 100.0 - abs(first_num) if first_num is not None and first_num <= 80 else 80.0
                metrics[tid] = max(0.0, min(300.0, val))
                notes.append(f"earnings around {metrics[tid]:.0f}% of nearby homes")
            elif any(w in low for w in ("same", "average", "par", "about right")):
                metrics[tid] = 100.0
                notes.append("earnings right around nearby average (100%)")
            elif first_num is not None:
                metrics[tid] = max(0.0, min(300.0, first_num))
                notes.append(f"earnings at {metrics[tid]:.0f}% of nearby average")

        elif tid == "recent_low_review_count_90d":
            if any(w in low for w in ("no", "none", "zero", "0")):
                metrics[tid] = 0.0
                notes.append("no recent 1-to-3 star reviews")
            elif first_num is not None:
                metrics[tid] = max(0.0, min(20.0, first_num))
                notes.append(f"{int(metrics[tid])} recent low review(s)")
            elif "yes" in low:
                metrics[tid] = 1.0
                notes.append("1 recent low review")

        elif tid == "host_cancellation_rate_pct":
            if any(w in low for w in ("no", "none", "never", "zero", "0")):
                metrics[tid] = 0.0
                notes.append("zero host cancellations")
            elif first_num is not None:
                metrics[tid] = max(0.0, min(30.0, first_num))
                notes.append(f"{metrics[tid]:g}% host cancellation rate")
            elif "yes" in low:
                metrics[tid] = 2.0
                notes.append("recent host cancellation (~2%)")

        elif tid == "orphan_gap_nights_pct":
            if any(w in low for w in ("no", "none", "auto", "fill")):
                metrics[tid] = 0.0
                notes.append("no stranded 1-2 night calendar gaps")
            elif first_num is not None:
                metrics[tid] = max(0.0, min(100.0, first_num))
                notes.append(f"about {metrics[tid]:.0f}% stranded gap nights")
            elif any(w in low for w in ("yes", "lots", "many", "frequent")):
                metrics[tid] = 15.0
                notes.append("regular unbookable 1-2 night gaps (~15%)")

        elif tid == "photo_count" and first_num is not None:
            metrics[tid] = max(0.0, min(100.0, first_num))
            notes.append(f"{int(metrics[tid])} listing photos")

        elif tid == "dynamic_pricing_freshness_days":
            if any(w in low for w in ("daily", "auto", "synced", "pricelabs", "today", "yesterday")):
                metrics[tid] = 1.0
                notes.append("prices updated automatically every day")
            elif "week" in low:
                val = (first_num or 1.0) * 7.0
                metrics[tid] = max(0.0, min(365.0, val))
                notes.append(f"prices updated about {int(metrics[tid])} days ago")
            elif "month" in low:
                val = (first_num or 1.0) * 30.0
                metrics[tid] = max(0.0, min(365.0, val))
                notes.append(f"prices last updated about {int(metrics[tid])} days ago")
            elif first_num is not None:
                metrics[tid] = max(0.0, min(365.0, first_num))
                notes.append(f"prices last updated {int(metrics[tid])} days ago")

        elif tid == "early_sellout_underpricing_gap_days":
            if any(w in low for w in ("no", "not", "never")):
                metrics[tid] = 0.0
                notes.append("peak dates do not sell out unusually early")
            elif "week" in low:
                val = (first_num or 3.0) * 7.0
                metrics[tid] = max(0.0, min(180.0, val))
                notes.append(f"peak dates selling out about {int(metrics[tid])} days early")
            elif first_num is not None:
                metrics[tid] = max(0.0, min(180.0, first_num))
                notes.append(f"peak dates selling out about {int(metrics[tid])} days early")
            elif "yes" in low:
                metrics[tid] = 28.0
                notes.append("peak dates selling out weeks early (~28 days)")

        elif tid == "weekend_adr_capture_ratio":
            if any(w in low for w in ("same", "flat", "no")):
                metrics[tid] = 1.0
                notes.append("weekends priced about the same as weekdays")
            elif first_num is not None and "%" in raw:
                metrics[tid] = max(0.5, min(3.0, 1.0 + abs(first_num) / 100.0))
                notes.append(f"weekends priced about {abs(first_num):.0f}% higher than weekdays")
            elif any(w in low for w in ("higher", "yes", "premium", "more")):
                metrics[tid] = 1.25
                notes.append("weekends priced noticeably higher than weekdays")

        elif tid == "missing_core_amenities_count":
            if any(w in low for w in ("no", "none", "all checked", "complete")):
                metrics[tid] = 0.0
                notes.append("all popular amenities checked")
            elif first_num is not None:
                metrics[tid] = max(0.0, min(15.0, first_num))
                notes.append(f"{int(metrics[tid])} popular search amenities missing")
            elif "yes" in low:
                metrics[tid] = 2.0
                notes.append("a couple of popular amenities unchecked")

        elif tid == "photo_quality_gap_score":
            if any(w in low for w in ("great", "pro", "strong", "standout", "amazing", "best")):
                metrics[tid] = 10.0
                notes.append("strong professional photos")
            elif any(w in low for w in ("okay", "decent", "average")):
                metrics[tid] = 40.0
                notes.append("decent photos that could stand out more")
            elif any(w in low for w in ("weak", "dark", "phone", "dated", "bad", "poor")):
                metrics[tid] = 75.0
                notes.append("photos need a clear visual upgrade")

        elif tid == "listing_copy_completeness_pct":
            if any(w in low for w in ("yes", "complete", "clear", "detailed", "full")):
                metrics[tid] = 95.0
                notes.append("title and description are complete and clear")
            elif any(w in low for w in ("no", "short", "thin", "missing", "incomplete")):
                metrics[tid] = 55.0
                notes.append("title or description needs clearer details")

    understood = (
        "Got it — I noted " + ", ".join(notes) + "."
        if notes
        else "I could not read a clear number from that reply, so I kept your existing numbers unchanged."
    )
    return {
        "skipped": False,
        "parsed_metrics": metrics,
        "understood_summary": understood,
        "economics": econ,
    }


def _observed_signal_count(ev: Mapping[str, Any]) -> int:
    total = 0
    for p in ev.get("pillars") or []:
        for sf in p.get("subfactors") or []:
            if sf.get("observed"):
                total += 1
    return total


def parse_what_if_changes(
    reply_text: str,
    *,
    current_inputs: Mapping[str, Any] | None = None,
    nightly_rate_usd: float | None = None,
) -> dict[str, Any]:
    """Deterministically parse plain-English what-if changes into canonical NIS target overrides.

    Examples:
    - "What if I drop my cleaning fee to $95 and turn on Instant Book?"
    - "What if I lower my price by 12% and drop minimum stay to 2 nights?"
    - "Suppose I reply in 15 minutes and add 10 photos"
    """
    raw = str(reply_text or "").strip()
    low = raw.lower()
    cur = dict(current_inputs or {})
    overrides: dict[str, float] = {}
    notes: list[str] = []
    cur_sym = r"(?:c\$|a\$|r\$|mx\$|us\$|\$|€|£)"

    # 1. Nightly rate mentioned inside reply (for exact cleaning fee share conversion)
    eff_nightly = float(nightly_rate_usd) if nightly_rate_usd and float(nightly_rate_usd) > 0 else 200.0
    m_nr = re.search(
        rf"(?:{cur_sym}\s*([\d,]+(?:\.\d+)?)\s*(?:/|\s*per\s*|\s*a\s*)?\s*night|"
        rf"(?:nightly(?:\s*rate)?|per\s*night)\s*(?:is|of|at|to|:|=)?\s*{cur_sym}\s*([\d,]+(?:\.\d+)?))",
        low,
    )
    if m_nr:
        eff_nightly = max(25.0, float((m_nr.group(1) or m_nr.group(2)).replace(",", "")))

    # 2. Cleaning fee change ("drop my cleaning fee to $95", "set cleaning fee to 10%", "no cleaning fee")
    m_cf_pct = re.search(r"cleaning\s*(?:fee)?\s*(?:share\s*)?(?:to|at|=)?\s*(\d+(?:\.\d+)?)\s*%", low)
    m_cf_amt = re.search(
        rf"(?:cleaning\s*(?:fee)?\s*(?:down\s*)?(?:to|at|of|is|=)?\s*{cur_sym}\s*([\d,]+(?:\.\d+)?)|"
        rf"{cur_sym}\s*([\d,]+(?:\.\d+)?)\s*cleaning\s*fee)",
        low,
    )
    if re.search(r"\b(?:no|zero|remove|waive|\$0|€0|£0)\s+cleaning\s*fee\b", low):
        overrides["cleaning_fee_share_pct"] = 0.0
        notes.append("remove the cleaning fee")
    elif m_cf_pct:
        pct = max(0.0, min(80.0, float(m_cf_pct.group(1))))
        overrides["cleaning_fee_share_pct"] = round(pct, 1)
        notes.append(f"set cleaning fee share to {pct:.0f}%")
    elif m_cf_amt:
        fee_val = float((m_cf_amt.group(1) or m_cf_amt.group(2)).replace(",", ""))
        share = round(max(0.0, min(80.0, (fee_val / (2.0 * eff_nightly + fee_val)) * 100.0)), 1)
        overrides["cleaning_fee_share_pct"] = share
        notes.append(f"set cleaning fee to ${round(fee_val):,} (~{share:.0f}% of a 2-night stay)")

    # 3. Instant Book toggle
    if "instant book" in low:
        if any(tok in low for tok in ("turn on", "enable", "switch on", "activate", "use instant", "allow instant", "instant book on")):
            overrides["instant_book_friction"] = 0.0
            notes.append("turn on Instant Book")
        elif any(tok in low for tok in ("turn off", "disable", "switch off", "instant book off")):
            overrides["instant_book_friction"] = 1.0
            notes.append("turn off Instant Book")

    # 4. Nightly price / rate adjustment
    m_price_by = re.search(
        r"(?:drop|lower|cut|reduce)\s+(?:my\s+)?(?:nightly\s+)?(?:price|rate|pricing)s?\s+by\s+(\d+(?:\.\d+)?)\s*%",
        low,
    )
    m_price_raise = re.search(
        r"(?:raise|increase|bump)\s+(?:my\s+)?(?:nightly\s+)?(?:price|rate|pricing)s?\s+by\s+(\d+(?:\.\d+)?)\s*%",
        low,
    )
    if m_price_by:
        delta_pct = float(m_price_by.group(1))
        base_adr = float(cur.get("adr_vs_comp_pct", 0.0))
        new_adr = round(max(-80.0, min(150.0, base_adr - delta_pct)), 1)
        overrides["adr_vs_comp_pct"] = new_adr
        notes.append(f"lower nightly price by {delta_pct:g}% (to {new_adr:+.0f}% vs. nearby homes)")
    elif m_price_raise:
        delta_pct = float(m_price_raise.group(1))
        base_adr = float(cur.get("adr_vs_comp_pct", 0.0))
        new_adr = round(max(-80.0, min(150.0, base_adr + delta_pct)), 1)
        overrides["adr_vs_comp_pct"] = new_adr
        notes.append(f"raise nightly price by {delta_pct:g}% (to {new_adr:+.0f}% vs. nearby homes)")
    elif re.search(r"\b(?:match\s+nearby|market\s+price|fix\s+(?:my\s+)?pric(?:e|ing))\b", low):
        overrides["adr_vs_comp_pct"] = 0.0
        notes.append("match nearby nightly prices")

    # 5. Minimum stay change ("drop minimum stay to 2 nights", "2-night minimum")
    m_min_stay = re.search(
        r"(?:minimum\s*stay|min\s*stay)\s*(?:down\s*)?(?:to|at|of)?\s*(\d+)\s*(?:nights?)?|"
        r"(\d+)[-\s]*night\s*min(?:imum)?",
        low,
    )
    if m_min_stay:
        n_nights = float(m_min_stay.group(1) or m_min_stay.group(2))
        excess = max(0.0, min(30.0, n_nights - 2.0))
        overrides["min_stay_excess_nights"] = excess
        notes.append(f"set minimum stay to {int(n_nights)} nights")

    # 6. Response time change ("reply in 15 minutes", "respond within 1 hour")
    m_rt_min = re.search(r"(?:reply|respond|response(?:\s*time)?)\s*(?:in|within|to|under)?\s*(\d+(?:\.\d+)?)\s*(?:min|mins|minute|minutes)\b", low)
    m_rt_hr = re.search(r"(?:reply|respond|response(?:\s*time)?)\s*(?:in|within|to|under)?\s*(\d+(?:\.\d+)?)\s*(?:hr|hrs|hour|hours)\b", low)
    if m_rt_min:
        hrs = round(max(0.0, min(72.0, float(m_rt_min.group(1)) / 60.0)), 2)
        overrides["response_time_hours"] = hrs
        notes.append(f"reply within {int(round(float(m_rt_min.group(1))))} minutes")
    elif m_rt_hr:
        hrs = round(max(0.0, min(72.0, float(m_rt_hr.group(1)))), 2)
        overrides["response_time_hours"] = hrs
        notes.append(f"reply within {hrs:g} hours")

    # 7. Advance notice ("same-day booking", "1 day notice")
    if re.search(r"\b(?:same[-\s]?day\s+book(?:ing|ings)?|0[-\s]?day\s+notice)\b", low):
        overrides["advance_notice_days"] = 0.0
        notes.append("allow same-day bookings")
    else:
        m_adv = re.search(r"(?:advance\s*notice|notice)\s*(?:to|down\s*to|of)?\s*(\d+)\s*days?\b", low)
        if m_adv:
            days = max(0.0, min(30.0, float(m_adv.group(1))))
            overrides["advance_notice_days"] = days
            notes.append(f"set advance notice to {int(days)} day(s)")

    # 8. Booking window ("open calendar 9 months ahead")
    m_win = re.search(r"(?:open\s*(?:my\s*)?calendar|booking\s*window)\s*(?:to|for|out\s*to)?\s*(\d+)\s*months?\b", low)
    if m_win:
        mo = max(0.0, min(24.0, float(m_win.group(1))))
        overrides["booking_window_months"] = mo
        notes.append(f"open calendar {int(mo)} months ahead")

    # 9. Photos ("add 10 photos", "upgrade to 28 photos", "pro photos")
    m_add_ph = re.search(r"add\s+(\d+)\s+(?:more\s+)?photos?\b", low)
    m_set_ph = re.search(r"(?:to|have|upload)\s+(\d+)\s+photos?\b", low)
    if m_add_ph:
        base_ph = float(cur.get("photo_count", 15.0))
        new_ph = min(100.0, base_ph + float(m_add_ph.group(1)))
        overrides["photo_count"] = new_ph
        notes.append(f"increase photos to {int(new_ph)}")
    elif m_set_ph:
        new_ph = max(0.0, min(100.0, float(m_set_ph.group(1))))
        overrides["photo_count"] = new_ph
        notes.append(f"set photo count to {int(new_ph)}")
    if re.search(r"\b(?:pro(?:fessional)?\s+photos?|reshoot\s+photos?|upgrade\s+(?:my\s+)?photos?)\b", low):
        overrides["photo_quality_gap_score"] = 10.0
        notes.append("upgrade to professional photos")

    # 10. Amenities, gap nights, dynamic pricing, rating
    if re.search(r"\b(?:add|check|fill\s*in)\s+(?:all\s+)?(?:missing\s+)?amenities\b", low):
        overrides["missing_core_amenities_count"] = 0.0
        notes.append("add all missing search amenities")
    if re.search(r"\b(?:fill|fix|eliminate|clear)\s+(?:orphan\s+|calendar\s+)?gaps?\b", low):
        overrides["orphan_gap_nights_pct"] = 0.0
        notes.append("auto-fill 1-2 night calendar gaps")
    if re.search(r"\b(?:daily\s+(?:dynamic\s+)?pricing|auto\s+pricing|sync\s+prices?\s+daily)\b", low):
        overrides["dynamic_pricing_freshness_days"] = 1.0
        notes.append("update nightly prices daily")
    m_star = re.search(r"(?:rating|stars?)\s*(?:up\s*)?(?:to|at)\s*([45]\.\d{1,2})\b", low)
    if m_star:
        val = max(1.0, min(5.0, float(m_star.group(1))))
        overrides["overall_rating"] = val
        notes.append(f"lift star rating to {val:.2f}")

    return {
        "target_overrides": overrides,
        "notes": notes,
    }


def detect_followup_intent(
    reply_text: str | None,
    *,
    pending_followup_mode: str | None = None,
    is_summary: bool = False,
) -> dict[str, Any] | None:
    """Detect whether a host reply asks for one of the 4 automated Focus Mode follow-ups."""
    raw = str(reply_text or "").strip()
    if not raw:
        return None
    low = raw.lower()
    urls = _AIRBNB_URL_RE.findall(raw)
    csv_paths = _CSV_PATH_RE.findall(raw)
    has_inline_csv = "\n" in raw and "," in raw.splitlines()[0] and len(raw.splitlines()) >= 2

    # Explicit menu shortcuts when on summary or after a follow-up card
    if is_summary or pending_followup_mode:
        if low in {"1", "option 1"}:
            return {"intent": "compare_competitor", "urls": urls}
        if low in {"2", "option 2"}:
            return {"intent": "what_if_fix"}
        if low in {"3", "option 3"}:
            return {"intent": "portfolio_audit", "csv_paths": csv_paths, "urls": urls}
        if low in {"4", "option 4"}:
            return {"intent": "full_breakdown"}

    # Full breakdown can be requested from any step
    if _FULL_BREAKDOWN_CUE_RE.search(raw):
        return {"intent": "full_breakdown"}

    # Portfolio audit (CSV path, inline CSV table, 2+ Airbnb URLs, or portfolio prompt)
    if csv_paths or has_inline_csv or len(urls) >= 2:
        return {
            "intent": "portfolio_audit",
            "csv_paths": csv_paths,
            "csv_text": raw if has_inline_csv else None,
            "urls": urls,
        }

    # Single Airbnb URL -> competitor comparison!
    if len(urls) == 1:
        return {"intent": "compare_competitor", "urls": urls}

    # What-if fix simulation
    if _WHAT_IF_CUE_RE.search(raw):
        return {"intent": "what_if_fix"}

    # Explicit compare / portfolio intent words
    if _COMPARE_CUE_RE.search(raw):
        return {"intent": "compare_competitor", "urls": urls}
    if _PORTFOLIO_CUE_RE.search(raw):
        return {"intent": "portfolio_audit", "csv_paths": csv_paths, "urls": urls}

    # Continuation of an active follow-up prompt (e.g., host replied to what-if prompt with "cleaning fee $95 and Instant Book on")
    if pending_followup_mode == "what_if_fix" and not _SKIP_RE.match(raw):
        return {"intent": "what_if_fix"}
    if pending_followup_mode == "compare_competitor" and not _SKIP_RE.match(raw):
        return {"intent": "compare_competitor", "urls": urls}
    if pending_followup_mode == "portfolio_audit" and not _SKIP_RE.match(raw):
        return {"intent": "portfolio_audit", "csv_paths": csv_paths, "urls": urls}

    return None


def _build_session_steps(sess: Mapping[str, Any], coverage_pct: float) -> list[str]:
    steps = ["score"]
    if coverage_pct < 75.0:
        steps.append("sharpen")
    steps.extend(["biggest_drag", "first_fix", "biggest_risk", "dollar_impact", "summary"])
    return steps


def run_focus_step(
    *,
    session_id: str | None = None,
    action: str = "start",
    step: str | None = None,
    reply: str | None = None,
    listing_label: str | None = None,
    inputs: Mapping[str, Any] | None = None,
    scrape_ref: str | None = None,
    comp_url: str | None = None,
    portfolio_csv_path: str | None = None,
    portfolio_csv_text: str | None = None,
    portfolio_urls: Sequence[str] | None = None,
    detail_level: str = "focus",
    scrape_url_fn: Callable[[str], dict[str, Any]] | None = None,
    market_profile: str = "default",
    annual_revenue_usd: float | None = None,
    nightly_rate_usd: float | None = None,
    occupancy_pct: float | None = None,
    fix_cost_usd: float | None = None,
    max_effort_points: float = 4.0,
) -> dict[str, Any]:
    """Advance or render ONE plain-English Focus Mode walkthrough card (never spoiling steps ahead)."""
    spec = get_spec()
    sess: dict[str, Any]
    if session_id:
        existing = get_focus_session(session_id)
        if existing is None:
            raise ValueError(f"Focus session '{session_id}' expired or not found. Start a fresh Focus Mode run.")
        sess = existing
    else:
        sess = {
            "listing_label": listing_label or "Your Airbnb listing",
            "market_profile": market_profile,
            "inputs": {},
            "scrape_ref": scrape_ref,
            "current_step": "score",
            "pending_question_id": None,
            "pending_followup_mode": None,
            "sharpen_done": False,
            "dollar_skipped": False,
            "annual_revenue_usd": annual_revenue_usd,
            "nightly_rate_usd": nightly_rate_usd,
            "occupancy_pct": occupancy_pct,
            "fix_cost_usd": fix_cost_usd,
            "max_effort_points": float(max_effort_points),
        }

    # Merge any newly provided parameters cleanly
    if listing_label:
        sess["listing_label"] = _strip_untrusted_tags(listing_label)
    if scrape_ref:
        sess["scrape_ref"] = scrape_ref
    if market_profile and not session_id:
        sess["market_profile"] = market_profile
    if inputs:
        merged = dict(sess.get("inputs") or {})
        for k, v in inputs.items():
            if v is not None:
                merged[k] = float(v)
        sess["inputs"] = merged
    if annual_revenue_usd is not None:
        sess["annual_revenue_usd"] = float(annual_revenue_usd)
    if nightly_rate_usd is not None:
        sess["nightly_rate_usd"] = float(nightly_rate_usd)
    if occupancy_pct is not None:
        sess["occupancy_pct"] = float(occupancy_pct)
    if fix_cost_usd is not None:
        sess["fix_cost_usd"] = float(fix_cost_usd)

    reply_feedback: str | None = None
    act = str(action or "start").strip().lower()
    prev_step = str(sess.get("current_step") or "score")
    pending_fm = sess.get("pending_followup_mode")
    req_detail = str(detail_level or "focus").strip().lower()

    # Check whether this turn triggers one of the 4 automated Focus Mode follow-ups!
    followup_req: dict[str, Any] | None = None
    if act in FOLLOWUP_STEPS:
        followup_req = {"intent": act}
    elif step in FOLLOWUP_STEPS:
        followup_req = {"intent": step}
    elif comp_url:
        followup_req = {"intent": "compare_competitor", "urls": [str(comp_url).strip()]}
    elif portfolio_csv_path or portfolio_csv_text or portfolio_urls:
        followup_req = {
            "intent": "portfolio_audit",
            "csv_paths": [str(portfolio_csv_path).strip()] if portfolio_csv_path else [],
            "csv_text": str(portfolio_csv_text) if portfolio_csv_text else None,
            "urls": list(portfolio_urls or []),
        }
    elif req_detail == "full" and session_id and not reply and act in {"start", "stay", "full_breakdown"}:
        followup_req = {"intent": "full_breakdown"}
    elif reply is not None and str(reply).strip():
        followup_req = detect_followup_intent(
            reply,
            pending_followup_mode=pending_fm,
            is_summary=(prev_step == "summary" or prev_step in FOLLOWUP_STEPS),
        )

    # Interpret plain-English host reply as a metric answer ONLY when NOT a follow-up power move
    if followup_req is None and reply is not None and str(reply).strip():
        parsed = parse_plain_english_reply(
            reply,
            target_subfactor_id=sess.get("pending_question_id"),
        )
        reply_feedback = parsed["understood_summary"]
        if parsed["parsed_metrics"]:
            merged = dict(sess.get("inputs") or {})
            merged.update(parsed["parsed_metrics"])
            sess["inputs"] = merged
            if prev_step == "sharpen":
                sess["sharpen_done"] = True
        for ek, ev_val in parsed["economics"].items():
            sess[ek] = ev_val
        if parsed["skipped"]:
            if prev_step == "sharpen":
                sess["sharpen_done"] = True
            elif prev_step == "dollar_impact":
                sess["dollar_skipped"] = True
        if act == "start":
            # Answering a question naturally advances cleanly if skipped or on dollar_impact with revenue
            if prev_step == "sharpen" and (parsed["skipped"] or parsed["parsed_metrics"]):
                act = "next"
            elif prev_step == "dollar_impact" and parsed["skipped"]:
                act = "next"
            elif prev_step == "dollar_impact" and parsed["economics"]:
                act = "stay"
            elif prev_step == "score" and parsed["skipped"]:
                act = "next"

    # Evaluate canonical NIS engine lazily (cache evaluation across unchanged steps; only run explain_nis on 'sharpen')
    cur_inputs = dict(sess.get("inputs") or {})
    profile = str(sess.get("market_profile") or "default")
    inp_sig = (profile, tuple(sorted(cur_inputs.items())))
    if sess.get("_cached_sig") == inp_sig and isinstance(sess.get("_cached_ev"), dict):
        ev = sess["_cached_ev"]
    else:
        scored = evaluate_nis(cur_inputs, market_profile=profile, compute_fixes=True, compute_shapley=False)
        ev = scored.to_dict()
        sess["_cached_sig"] = inp_sig
        sess["_cached_ev"] = ev
    cov_pct = float(ev.get("weighted_data_coverage_pct") or 0.0)

    # Freeze step list on initial start so "Step X of N" stays calm and consistent throughout the session
    active_steps = list(sess.get("step_plan") or [])
    if not active_steps:
        active_steps = _build_session_steps(sess, cov_pct)
        sess["step_plan"] = active_steps

    label = str(sess.get("listing_label") or "Your Airbnb listing")

    # Handle any of the 4 automated follow-up power moves directly inside Focus Mode!
    if followup_req is not None:
        intent = str(followup_req["intent"])
        sess["current_step"] = intent
        sess["pending_question_id"] = None
        sess["pending_followup_mode"] = None
        extra_payload: dict[str, Any] = {"automated_action": intent}
        extra_lines: list[str] = []
        one_q: str | None = None
        next_hint: str | None = None
        do_first: str | None = None
        headline = ""
        what_matters = ""
        step_title = "Focus Mode · Next Step"
        mode_out = "focus"

        if intent == "compare_competitor":
            urls = [str(u).strip() for u in (followup_req.get("urls") or []) if str(u).strip()]
            target_url = str(comp_url).strip() if comp_url else (urls[0] if urls else "")
            step_title = "Focus Mode · Competitor Comparison"
            if not target_url:
                sess["pending_followup_mode"] = "compare_competitor"
                headline = "Ready to compare your listing side by side against a nearby competitor."
                what_matters = "I will scan their public Airbnb page and show you which listing is stronger and why."
                one_q = "Paste the competitor Airbnb link (like https://www.airbnb.com/rooms/123456)."
            elif scrape_url_fn is None:
                sess["pending_followup_mode"] = "compare_competitor"
                headline = "Run `revande-nis activate` to connect your Firecrawl key for automatic competitor scans."
                what_matters = "Once activated, paste any nearby Airbnb link and I will compare it automatically."
                one_q = "Want to test a custom what-if fix instead right now? Just ask (for example: 'What if I drop my cleaning fee to $95?')."
            else:
                comp_res = scrape_url_fn(target_url)
                if comp_res.get("status") != "scored":
                    headline = "I need your Firecrawl key activated before I can scan that competitor link."
                    what_matters = (
                        "Run `revande-nis activate` in your terminal to open the Revande Activation Window and connect Firecrawl safely "
                        "(never paste an API key into chat)."
                    )
                    one_q = "Once activated, paste the competitor link again — or reply **2** to test a what-if fix right now."
                    extra_payload["competitor_scrape"] = comp_res
                else:
                    comp_inputs = {
                        k: float(v["value"])
                        for k, v in (comp_res.get("extraction_provenance") or {}).items()
                        if isinstance(v, dict) and v.get("value") is not None
                    }
                    comp_ls = comp_res.get("listing_summary") or {}
                    comp_label = _strip_untrusted_tags(str(comp_ls.get("title_untrusted") or "Nearby competitor"))
                    if len(comp_label) > 60:
                        comp_label = comp_label[:57].rstrip() + "..."
                    cmp_out = compare_listings(
                        cur_inputs,
                        comp_inputs,
                        label_a=label,
                        label_b=comp_label,
                        market_profile=profile,
                    )
                    extra_payload["comparison"] = cmp_out
                    extra_payload["competitor_scrape_ref"] = comp_res.get("scrape_ref")
                    la = cmp_out.get("summary_a") or cmp_out.get("listing_a") or {}
                    lb = cmp_out.get("summary_b") or cmp_out.get("listing_b") or {}
                    sa, sb = la.get("nis"), lb.get("nis")
                    if sa is not None and sb is not None:
                        sa_i, sb_i = round(float(sa)), round(float(sb))
                        winner = label if float(sa) < float(sb) else comp_label
                        gap = abs(sa_i - sb_i)
                        if gap == 0:
                            headline = f"**{label}** and **{comp_label}** are tied at **{sa_i} out of 100** (lower is better)."
                        else:
                            headline = f"**{winner}** is ahead by **{gap} points** ({label}: **{sa_i}/100** vs. {comp_label}: **{sb_i}/100**)."
                        diffs = cmp_out.get("pillar_shapley_diffs") or cmp_out.get("pillar_attribution_diff") or []
                        top_d = (
                            max(
                                diffs,
                                key=lambda d: abs(float(d.get("delta_shapley_b_minus_a", d.get("delta_shapley", 0.0)) or 0.0)),
                            )
                            if diffs
                            else None
                        )
                        if top_d:
                            pname = _plain_pillar_name(str(top_d.get("pillar_id") or "")).lower()
                            what_matters = f"The biggest gap between the two listings is **{pname}**."
                        else:
                            what_matters = "Both listings score very closely across the areas checked."
                    else:
                        headline = f"Scanned **{comp_label}**, but I need a few more details to compare cleanly."
                        what_matters = "Add one more metric for your listing or try another nearby link."
                    next_hint = "Paste another competitor link, ask a what-if question, share a portfolio CSV, or reply **show full breakdown**."

        elif intent == "what_if_fix":
            step_title = "Focus Mode · Custom What-If Test"
            parsed_wi = parse_what_if_changes(
                str(reply or ""),
                current_inputs=cur_inputs,
                nightly_rate_usd=sess.get("nightly_rate_usd"),
            )
            overrides = parsed_wi["target_overrides"]
            if not overrides:
                sess["pending_followup_mode"] = "what_if_fix"
                headline = "Tell me any listing change you want to test before making it."
                what_matters = "I will show your exact before-and-after score and whether fixing items together adds a bonus."
                one_q = "What change should I test? (For example: 'What if I drop my cleaning fee to $95 and turn on Instant Book?')"
            else:
                base_res = evaluate_nis(cur_inputs, market_profile=profile, compute_fixes=False, compute_shapley=False)
                sim_inputs = dict(cur_inputs)
                indiv_deltas: dict[str, float] = {}
                indiv_sum = 0.0
                for sid_k, tval in overrides.items():
                    one_in = dict(cur_inputs)
                    one_in[sid_k] = tval
                    sr = evaluate_nis(one_in, market_profile=profile, compute_fixes=False, compute_shapley=False)
                    d_val = (base_res.nis or 0.0) - (sr.nis or 0.0)
                    indiv_deltas[sid_k] = round(d_val, 4)
                    indiv_sum += d_val
                    sim_inputs[sid_k] = tval
                joint_res = evaluate_nis(sim_inputs, market_profile=profile, compute_fixes=False, compute_shapley=False)
                joint_delta = (base_res.nis or 0.0) - (joint_res.nis or 0.0)
                synergy = round(joint_delta - indiv_sum, 4)
                extra_payload["simulation"] = {
                    "baseline_nis": base_res.nis,
                    "projected_nis": joint_res.nis,
                    "joint_delta_nis": round(joint_delta, 4),
                    "synergy_bonus": synergy,
                    "applied_targets": overrides,
                    "individual_deltas": indiv_deltas,
                }
                base_i = round(float(base_res.nis or 0.0))
                proj_i = round(float(joint_res.nis or 0.0))
                drop_i = round(float(joint_delta))
                change_txt = " and ".join(parsed_wi["notes"][:3])
                if drop_i > 0:
                    headline = f"If you {change_txt}, your drag score drops from **{base_i}** to **{proj_i} out of 100** (**-{drop_i} pts**)."
                elif drop_i < 0:
                    headline = f"If you {change_txt}, your drag score would rise from **{base_i}** to **{proj_i} out of 100** (**+{abs(drop_i)} pts**)."
                else:
                    headline = f"If you {change_txt}, your score stays near **{proj_i} out of 100**."
                what_matters = (
                    f"Doing these changes together adds an extra **{round(synergy)}-point bonus**."
                    if synergy >= 0.5
                    else "This shows the exact before-and-after effect on your listing score."
                )
                first_sid = next(iter(overrides.keys()))
                do_first = _plain_sub_action(first_sid)
                next_hint = "Test another what-if change, paste a competitor link, share a portfolio CSV, or reply **show full breakdown**."

        elif intent == "portfolio_audit":
            step_title = "Focus Mode · Portfolio Priority Check"
            csv_paths = [str(p).strip() for p in (followup_req.get("csv_paths") or []) if str(p).strip()]
            inline_csv = followup_req.get("csv_text")
            p_urls = [str(u).strip() for u in (followup_req.get("urls") or []) if str(u).strip()]
            scored_list: list[dict[str, Any]] | None = None
            err_note: str | None = None

            if csv_paths:
                cpath = Path(csv_paths[0]).expanduser()
                if cpath.is_file():
                    scored_list = score_portfolio_csv(str(cpath), market_profile=profile)
                else:
                    err_note = f"I could not find a CSV file at `{csv_paths[0]}`."
            elif inline_csv:
                reader = csv.DictReader(io.StringIO(str(inline_csv)))
                rows = list(reader)
                if rows:
                    scored_list = score_portfolio_records(rows, market_profile=profile)
            elif p_urls and scrape_url_fn is not None:
                recs: list[dict[str, Any]] = []
                for idx_u, u in enumerate(p_urls[:25], start=1):
                    sr_data = scrape_url_fn(u)
                    if sr_data.get("status") == "scored":
                        row: dict[str, Any] = {
                            "listing_id": f"url_{idx_u}",
                            "listing_name": _strip_untrusted_tags(
                                str((sr_data.get("listing_summary") or {}).get("title_untrusted") or f"Listing {idx_u}")
                            )[:60],
                        }
                        for k, v in (sr_data.get("extraction_provenance") or {}).items():
                            if isinstance(v, dict) and v.get("value") is not None:
                                row[k] = float(v["value"])
                        recs.append(row)
                if recs:
                    scored_list = score_portfolio_records(recs, market_profile=profile)
                else:
                    err_note = "Run `revande-nis activate` to connect your Firecrawl key so I can scan multiple Airbnb links automatically."

            if not scored_list:
                sess["pending_followup_mode"] = "portfolio_audit"
                headline = err_note or "Ready to check your whole portfolio and show which property to fix first."
                what_matters = "I will rank every listing from highest drag to healthiest so you focus on the biggest win first."
                one_q = "Share your portfolio CSV file path, paste CSV rows, or paste 2+ Airbnb listing links."
            else:
                summ = summarize_portfolio(scored_list)
                extra_payload["portfolio"] = {
                    "summary": summ,
                    "listings": [{k: v for k, v in item.items() if k != "result"} for item in scored_list[:25]],
                }
                worst = scored_list[0]
                w_name = str(worst.get("listing_name") or worst.get("listing_id") or "Top priority listing")
                w_nis = round(float(worst.get("nis") or 0.0))
                total_n = int(summ.get("listing_count") or summ.get("total_listings") or len(scored_list))
                mean_nis = summ.get("mean_nis")
                avg_txt = f" (average **{round(float(mean_nis))}/100**)" if mean_nis is not None else ""
                headline = f"Checked **{total_n} properties**{avg_txt}. Fix **{w_name}** first (**{w_nis} out of 100** — highest drag)."
                what_matters = "Fixing your highest-drag listing first unlocks the fastest booking lift across your portfolio."
                top_fx = str(worst.get("top_fix") or "")
                do_first = _plain_sub_action(top_fx) if top_fx in SUBFACTOR_PLAIN else f"Review {w_name} first and fix its #1 blocker."
                next_hint = "Paste a competitor link, test a what-if fix, or reply **show full breakdown**."

        else:  # full_breakdown
            mode_out = "full"
            step_title = f"Focus Mode · Full Breakdown for {label}"
            score_line = _plain_score_line(ev.get("nis"), ev.get("nis_min"), ev.get("nis_max"), cov_pct)
            headline = f"**{label}** — {score_line}"
            obs_n = _observed_signal_count(ev)
            what_matters = f"Full 6-area breakdown across **{obs_n} of 24** checked signals (0-to-100 scale; lower is better)."
            extra_lines.append("**All 6 areas:**")
            for p in sorted(ev.get("pillars") or [], key=lambda x: -(float(x["score"]) if x.get("score") is not None else -1.0)):
                pname = _plain_pillar_name(str(p["id"]))
                if p.get("observed") and p.get("score") is not None:
                    extra_lines.append(f"- **{pname}:** {round(float(p['score']))} / 100")
                else:
                    extra_lines.append(f"- **{pname}:** not checked yet")
            fixes = ev.get("priority_fixes") or []
            if fixes:
                extra_lines.append("**Top fixes to prioritize:**")
                for fx in fixes[:3]:
                    sid_f = str(fx.get("subfactor_id") or "")
                    d_f = round(float(fx.get("delta_nis") or 0.0))
                    extra_lines.append(f"- {_plain_sub_name(sid_f)} (-{d_f} pts): {_plain_sub_action(sid_f)}")
            extra_payload["full_breakdown"] = True
            extra_payload["evaluation"] = ev
            next_hint = "Reply **1** to compare a competitor, **2** to test a what-if fix, or **3** to audit a portfolio."

        lines = [f"### {step_title}", "", headline, "", f"**Why this matters:** {what_matters}"]
        if extra_lines:
            lines.extend(["", *extra_lines])
        if do_first:
            lines.extend(["", f"**Do this first:** {do_first}"])
        if one_q:
            lines.extend(["", f"**One quick question:** {one_q}"])
        elif next_hint:
            lines.extend(["", f"**Next:** {next_hint}"])
        lines.extend(["", f"*{PLAIN_DISCLAIMER}*"])

        plain_text = "\n".join(lines).strip()
        qc = audit_plain_english_focus(plain_text)
        sid = _save_session(sess)
        return {
            "ok": True,
            "session_id": sid,
            "scrape_ref": sess.get("scrape_ref"),
            "current_step": intent,
            "step_number": len(active_steps),
            "total_steps": len(active_steps),
            "is_final_step": True,
            "steps_hidden_ahead": False,
            "reply_understood": reply_feedback,
            "pending_question_subfactor": None,
            "pending_followup_mode": sess.get("pending_followup_mode"),
            "automated_followups": list(AUTOMATED_FOLLOWUPS),
            "nis": ev.get("nis"),
            "nis_min": ev.get("nis_min"),
            "nis_max": ev.get("nis_max"),
            "weighted_data_coverage_pct": cov_pct,
            "plain_english": plain_text,
            "focus_mode": {
                "mode": mode_out,
                "step_label": step_title,
                "headline": headline,
                "what_matters_most": what_matters,
                "do_this_first": do_first,
                "one_question_right_now": one_q,
                "next_step_prompt": next_hint,
                "steps_hidden_ahead": False,
                "automated_followups": list(AUTOMATED_FOLLOWUPS),
                "plain_english": plain_text,
                "agent_display_rule": AGENT_DISPLAY_RULE,
                "plain_english_disclaimer": PLAIN_DISCLAIMER,
                "quality_check": qc,
            },
            **extra_payload,
            "disclaimer": spec["disclaimer"],
        }

    # Determine target card index
    if step and step in STEP_ORDER:
        target_step = step
    elif act == "start" and not session_id:
        target_step = "score"
    elif act == "stay":
        target_step = prev_step if prev_step in STEP_ORDER else "score"
    elif act == "summary":
        target_step = "summary"
    elif act == "back":
        idx = active_steps.index(prev_step) if prev_step in active_steps else 0
        target_step = active_steps[max(0, idx - 1)]
    elif act in {"next", "skip"}:
        if prev_step in active_steps:
            idx = active_steps.index(prev_step)
            target_step = active_steps[min(len(active_steps) - 1, idx + 1)]
        else:
            p_ord = STEP_ORDER.index(prev_step) if prev_step in STEP_ORDER else 0
            later = [s for s in active_steps if STEP_ORDER.index(s) > p_ord]
            target_step = later[0] if later else "summary"
    else:
        target_step = prev_step if prev_step in active_steps else active_steps[0]

    sess["current_step"] = target_step
    sess["pending_question_id"] = None
    sess["pending_followup_mode"] = None

    # Compute exact step index for clean Focus Mode progress header (never naming future steps!)
    if target_step in active_steps:
        step_idx = active_steps.index(target_step) + 1
        step_total = len(active_steps)
    else:
        step_idx = 1
        step_total = len(active_steps)

    lines = []
    one_q = None
    next_hint = None
    headline = ""
    what_matters = ""
    do_first = None
    extra_summary_lines: list[str] = []

    if target_step == "score":
        score_line = _plain_score_line(ev.get("nis"), ev.get("nis_min"), ev.get("nis_max"), cov_pct)
        headline = f"**{label}** — {score_line}"
        if ev.get("nis") is None:
            what_matters = "Share your Airbnb link or one quick detail so we can check your listing."
            one_q = _plain_sub_question("adr_vs_comp_pct")
            sess["pending_question_id"] = "adr_vs_comp_pct"
        else:
            obs_n = _observed_signal_count(ev)
            what_matters = f"Checked **{obs_n} of 24** signals on a 0-to-100 scale. Lower is better."
            next_hint = "Reply **next** for the next card."
        step_title = f"Focus Mode · Step {step_idx} of {step_total}: Your Score"

    elif target_step == "sharpen":
        explained = explain_nis(cur_inputs, market_profile=profile)
        top_missing = explained.next_best_measurements[0] if explained.next_best_measurements else None
        if top_missing:
            mid = top_missing.subfactor_id
            sess["pending_question_id"] = mid
            headline = "One quick answer will make your score much sharper (no extra scan credits needed)."
            what_matters = (
                f"Right now your score could shift by up to **{round(float(top_missing.expected_width_reduction))} points** "
                f"depending on **{_plain_sub_name(mid).lower()}**."
            )
            one_q = _plain_sub_question(mid)
            next_hint = "Answer in plain English (or reply **skip** to continue without it)."
        else:
            headline = "We already have strong coverage on your listing."
            what_matters = "No extra questions needed right now."
            next_hint = "Reply **next** to see what is holding bookings back most."
        step_title = f"Focus Mode · Step {step_idx} of {step_total}: One Quick Question"

    elif target_step == "biggest_drag":
        pillars = [p for p in (ev.get("pillars") or []) if p.get("observed") and p.get("score") is not None]
        worst_p = max(pillars, key=lambda p: float(p["score"])) if pillars else None
        traps = ev.get("active_traps") or []
        regime = str(ev.get("pricing_regime") or "")
        if traps:
            tid = str(traps[0].get("id") or "")
            headline = "Two parts of your listing are dragging each other down right now."
            what_matters = TRAP_PLAIN.get(tid, "Two listing areas are compounding each other and slowing bookings.")
        elif worst_p:
            pid = str(worst_p["id"])
            pinfo = PILLAR_PLAIN.get(pid, {"name": pid.replace("_", " ").title(), "why": "it directly affects bookings"})
            headline = f"Your #1 drag right now is **{pinfo['name'].lower()}** (**{round(float(worst_p['score']))} out of 100**)."
            why_txt = pinfo["why"][:1].upper() + pinfo["why"][1:]
            what_matters = f"{why_txt}."
            if pid == "pricing_competitiveness" and regime in REGIME_PLAIN and regime != "BALANCED":
                what_matters += " " + REGIME_PLAIN[regime]
        else:
            headline = "No single red flag stood out yet."
            what_matters = "Your checked areas look calm right now."
        next_hint = "Reply **next** to see the single best fix to do first."
        step_title = f"Focus Mode · Step {step_idx} of {step_total}: Your #1 Bottleneck"

    elif target_step == "first_fix":
        opt = optimize_fix_plan(
            cur_inputs,
            market_profile=profile,
            max_effort_points=float(sess.get("max_effort_points") or 4.0),
        )
        bundle = opt.get("optimal_bundle")
        if isinstance(bundle, dict) and bundle.get("subfactors"):
            sids = list(bundle["subfactors"])
            base_i = round(float(bundle["baseline_nis"]))
            proj_i = round(float(bundle["projected_nis"]))
            drop_i = round(float(bundle["exact_delta_nis"]))
            names = " + ".join(_plain_sub_name(s).lower() for s in sids[:2])
            headline = f"Fixing **{names}** could drop your score from **{base_i}** to **{proj_i}/100** (**-{drop_i} pts**)."
            what_matters = (
                "Fixing these together gives an extra boost."
                if float(bundle.get("synergy_bonus") or 0.0) >= 0.5
                else "Biggest booking relief for the least work."
            )
            do_first = _plain_sub_action(sids[0])
        else:
            headline = "No urgent fixes needed from what we checked."
            what_matters = "Your checked basics look solid."
        next_hint = "Reply **next** for your #1 watch-out."
        step_title = f"Focus Mode · Step {step_idx} of {step_total}: Your First Fix"

    elif target_step == "biggest_risk":
        shocks = stress_test_listing(cur_inputs, market_profile=profile)
        worst_s = max(shocks, key=lambda s: s.delta_nis) if shocks else None
        if worst_s:
            s_lbl = _plain_shock_label(worst_s.id, worst_s.label)
            stressed_val = float(worst_s.stressed_nis) if worst_s.stressed_nis is not None else 0.0
            headline = f"Watch out: **{s_lbl}** would add **+{round(worst_s.delta_nis)} pts** (to **{round(stressed_val)}/100**)."
            what_matters = "Guard against this slip first."
        else:
            headline = "No major risk shock detected yet."
            what_matters = "Add more listing details for a fuller risk check."
        next_hint = "Reply **next** to continue."
        step_title = f"Focus Mode · Step {step_idx} of {step_total}: Your #1 Watch-Out"

    elif target_step == "dollar_impact":
        ann = sess.get("annual_revenue_usd")
        nr = sess.get("nightly_rate_usd")
        occ = sess.get("occupancy_pct")
        if ann is not None or (nr is not None and occ is not None):
            rev = estimate_revenue_at_risk(
                cur_inputs,
                annual_revenue_usd=ann,
                nightly_rate_usd=nr,
                occupancy_pct=occ,
                fix_cost_usd=sess.get("fix_cost_usd"),
                max_effort_points=int(sess.get("max_effort_points") or 4),
                market_profile=profile,
            )
            rec = {str(x["scenario"]): x for x in rev.get("fix_bundle_recovery_envelope", [])}
            base_mo = round(float((rec.get("base") or {}).get("monthly_usd") or 0.0))
            cons_yr = round(float((rec.get("conservative") or {}).get("annual_usd") or 0.0))
            up_yr = round(float((rec.get("upside") or {}).get("annual_usd") or 0.0))
            headline = f"Fixing your top issues could be worth ~**${base_mo:,}/month** (**${cons_yr:,} to ${up_yr:,}/year** in what-if scenarios)."
            what_matters = "What-if estimates from your own revenue — not a guaranteed Airbnb forecast."
            next_hint = "Reply **next** for your final takeaway."
        else:
            headline = "Want to see roughly what fixing this could be worth in dollars?"
            what_matters = "We only estimate dollars using your own revenue numbers — never made-up market averages."
            one_q = "Roughly how much does this listing earn per month or per year? (For example: '$5,000/month' or '$60,000/year', or reply **skip**.)"
        step_title = f"Focus Mode · Step {step_idx} of {step_total}: What Fixing It Could Be Worth"

    else:  # summary
        score_line = _plain_score_line(ev.get("nis"), ev.get("nis_min"), ev.get("nis_max"), cov_pct)
        headline = f"All done for **{label}** — {score_line}"
        fixes = ev.get("priority_fixes") or ev.get("fix_queue") or []
        if fixes:
            sid0 = str(fixes[0].get("subfactor_id") or "")
            eff = EFFORT_PLAIN.get(str(fixes[0].get("effort_tier") or "operational"), "Actionable fix")
            do_first = f"{_plain_sub_action(sid0)} ({eff}.)"
            what_matters = f"Fix **{_plain_sub_name(sid0).lower()}** first."
        else:
            what_matters = "Your checked areas look healthy — watch upcoming 30-day bookings weekly."
        extra_summary_lines = [
            "**Want to go one step further? Pick one (or just reply):**",
            "- **1. Compare a nearby competitor** — paste a competitor Airbnb link",
            "- **2. Test a custom what-if fix** — e.g. 'drop cleaning fee to $95 and turn on Instant Book'",
            "- **3. Audit a whole portfolio** — share a CSV file or paste your other Airbnb links",
            "- **4. See the full breakdown** — reply 'show full breakdown'",
        ]
        step_title = f"Focus Mode · Final Takeaway ({step_idx} of {step_total})"

    lines = [f"### {step_title}", ""]
    if reply_feedback:
        lines.extend([f"*{reply_feedback}*", ""])
    lines.extend([headline, "", f"**Why this matters:** {what_matters}"])
    if do_first:
        lines.extend(["", f"**Do this first:** {do_first}"])
    if extra_summary_lines:
        lines.extend(["", *extra_summary_lines])
    if one_q:
        lines.extend(["", f"**One quick question:** {one_q}"])
    elif next_hint:
        lines.extend(["", f"**Next:** {next_hint}"])
    lines.extend(["", f"*{PLAIN_DISCLAIMER}*"])

    plain_text = "\n".join(lines).strip()
    qc = audit_plain_english_focus(plain_text)
    sid = _save_session(sess)

    return {
        "ok": True,
        "session_id": sid,
        "scrape_ref": sess.get("scrape_ref"),
        "current_step": target_step,
        "step_number": step_idx,
        "total_steps": step_total,
        "is_final_step": target_step == "summary",
        "steps_hidden_ahead": target_step != "summary",
        "reply_understood": reply_feedback,
        "pending_question_subfactor": sess.get("pending_question_id"),
        "automated_followups": list(AUTOMATED_FOLLOWUPS) if target_step == "summary" else [],
        "nis": ev.get("nis"),
        "nis_min": ev.get("nis_min"),
        "nis_max": ev.get("nis_max"),
        "weighted_data_coverage_pct": cov_pct,
        "plain_english": plain_text,
        "focus_mode": {
            "mode": "focus",
            "step_label": step_title,
            "headline": headline,
            "what_matters_most": what_matters,
            "do_this_first": do_first,
            "one_question_right_now": one_q,
            "next_step_prompt": next_hint,
            "steps_hidden_ahead": target_step != "summary",
            "automated_followups": list(AUTOMATED_FOLLOWUPS) if target_step == "summary" else [],
            "plain_english": plain_text,
            "agent_display_rule": AGENT_DISPLAY_RULE,
            "plain_english_disclaimer": PLAIN_DISCLAIMER,
            "quality_check": qc,
        },
        "disclaimer": spec["disclaimer"],
    }
