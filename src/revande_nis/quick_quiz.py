"""Plain-English 6-to-12 Adaptive Focus Mode Intake for AI Agents & Conversational Audits.

Mirrors the Revande Airbnb Listing Audit Focus Mode question bank so AI agents can
interview hosts one question at a time without requiring raw PMS exports, while
feeding deterministic numeric mappings into the canonical Revande NIS v1.1.0 engine.

Notice: The Revande Negative Impact Score (NIS) is Revande's independent open-source
diagnostic model, not Airbnb's internal ranking algorithm.
"""

from __future__ import annotations

from typing import Any, Mapping

from .engine import evaluate_nis
from .spec_loader import get_spec

PILLAR_ORDER: tuple[str, ...] = (
    "pricing",
    "conversion",
    "calendar",
    "listing",
    "trust",
    "revenue",
)

FOCUS_QUESTIONS: dict[str, dict[str, Any]] = {
    "pricing": {
        "pillar_id": "pricing_competitiveness",
        "step": "Pricing & Sync",
        "question": "How are your nightly rates managed and how do they compare to similar homes nearby?",
        "hint": "Look at your total checkout price (nightly rate + cleaning fee) against 3 comparable listings.",
        "options": [
            {
                "index": 0,
                "label": "Synced & competitive",
                "detail": "Prices update regularly and total checkout sits close to similar nearby homes.",
                "maps": {
                    "adr_vs_comp_pct": 0.0,
                    "cleaning_fee_share_pct": 12.0,
                    "dynamic_pricing_freshness_days": 1.0,
                    "early_sellout_underpricing_gap_days": 0.0,
                },
            },
            {
                "index": 1,
                "label": "Booking out fast / peak dates sell early",
                "detail": "Weekends and holidays fill weeks ahead of nearby listings (likely underpriced).",
                "maps": {
                    "adr_vs_comp_pct": -18.0,
                    "early_sellout_underpricing_gap_days": 32.0,
                    "dynamic_pricing_freshness_days": 7.0,
                },
            },
            {
                "index": 2,
                "label": "Manual, stale, or unsynced rates",
                "detail": "Rates rarely move, automatic pricing sync is off, or Airbnb Smart Pricing overrides them.",
                "maps": {
                    "dynamic_pricing_freshness_days": 60.0,
                    "adr_vs_comp_pct": 12.0,
                },
            },
            {
                "index": 3,
                "label": "Higher than nearby homes or heavy checkout fees",
                "detail": "Nightly rate or cleaning fee pushes a 2-night checkout well above similar listings.",
                "maps": {
                    "adr_vs_comp_pct": 22.0,
                    "cleaning_fee_share_pct": 24.0,
                    "dynamic_pricing_freshness_days": 14.0,
                },
            },
        ],
        "followup_question": "What best describes the pricing issue right now?",
        "followup_hint": "Pick the primary cause so the Fix-First queue targets the exact pricing lever.",
        "followup_options": [
            {
                "index": 0,
                "label": "High minimum price floor clamping rates",
                "detail": "Dynamic pricing hits your minimum floor on many upcoming nights.",
                "maps": {"adr_vs_comp_pct": 20.0, "dynamic_pricing_freshness_days": 21.0},
            },
            {
                "index": 1,
                "label": "Cleaning / fixed fees spike short stays",
                "detail": "Fixed cleaning fee makes 2-night stays look expensive at checkout.",
                "maps": {"cleaning_fee_share_pct": 28.0},
            },
            {
                "index": 2,
                "label": "Peak weekends sell out far too early",
                "detail": "High occupancy 45-120 days out leaves peak-demand margin on the table.",
                "maps": {"adr_vs_comp_pct": -24.0, "early_sellout_underpricing_gap_days": 42.0},
            },
            {
                "index": 3,
                "label": "Both nightly rate and cleaning fee sit above nearby homes",
                "detail": "Headline rate and cleaning fee both push checkout price too high.",
                "maps": {"adr_vs_comp_pct": 28.0, "cleaning_fee_share_pct": 28.0},
            },
        ],
    },
    "conversion": {
        "pillar_id": "booking_conversion",
        "step": "Views to Bookings",
        "question": "When guests view your listing, how easily do they book?",
        "hint": "Check Airbnb Insights -> Conversion (views-to-bookings) and whether Instant Book is on.",
        "options": [
            {
                "index": 0,
                "label": "Strong conversion, Instant Book on",
                "detail": "Listing-to-book is healthy (~3%+) with quick replies and clean checkout.",
                "maps": {
                    "conversion_rate_vs_market_ratio": 1.05,
                    "instant_book_friction": 0.0,
                    "response_time_hours": 0.25,
                    "host_cancellation_rate_pct": 0.0,
                },
            },
            {
                "index": 1,
                "label": "Views arrive, but bookings lag",
                "detail": "Guests click in and leave without booking (roughly 1.5%-2.5% conversion).",
                "maps": {
                    "conversion_rate_vs_market_ratio": 0.65,
                    "response_time_hours": 0.75,
                },
            },
            {
                "index": 2,
                "label": "Request-to-Book / manual approval required",
                "detail": "Instant Book is off or strict pre-booking friction slows guests down.",
                "maps": {
                    "instant_book_friction": 1.0,
                    "conversion_rate_vs_market_ratio": 0.58,
                    "response_time_hours": 2.0,
                },
            },
            {
                "index": 3,
                "label": "Severe drop-off at listing / checkout",
                "detail": "Conversion sits below ~1.2% or inquiries routinely ghost after seeing total price.",
                "maps": {
                    "conversion_rate_vs_market_ratio": 0.35,
                    "instant_book_friction": 2.0,
                    "response_time_hours": 6.0,
                },
            },
        ],
        "followup_question": "Where does friction hit hardest in your booking path?",
        "followup_hint": "Separating search click-through from checkout friction sharpens your top fix.",
        "followup_options": [
            {
                "index": 0,
                "label": "Instant Book is off (Request-to-Book)",
                "detail": "Guests must wait for manual approval before locking dates.",
                "maps": {"instant_book_friction": 1.5},
            },
            {
                "index": 1,
                "label": "Strict approval or occasional host cancellations",
                "detail": "Strict pre-booking hoops or past cancellations deter hesitant guests.",
                "maps": {"instant_book_friction": 2.0, "host_cancellation_rate_pct": 2.0},
            },
            {
                "index": 2,
                "label": "Slow message response times (>1 hour)",
                "detail": "Guests book a faster-responding competitor while waiting.",
                "maps": {"response_time_hours": 3.0},
            },
            {
                "index": 3,
                "label": "Low booking rate even with fast replies",
                "detail": "Offer clarity, price-to-value, or house rules stop guests at checkout.",
                "maps": {"conversion_rate_vs_market_ratio": 0.40},
            },
        ],
    },
    "calendar": {
        "pillar_id": "calendar_restrictions",
        "step": "Calendar & Stay Rules",
        "question": "How restrictive are your minimum stays, advance notice, and open gaps?",
        "hint": "Check if 2-night weekend searches or short midweek gaps are silently filtered out.",
        "options": [
            {
                "index": 0,
                "label": "Flexible stay rules, gaps stay bookable",
                "detail": "1-2 night stays open near-term, orphan gaps fill automatically, short notice allowed.",
                "maps": {
                    "min_stay_excess_nights": 0.0,
                    "orphan_gap_nights_pct": 2.0,
                    "advance_notice_days": 0.0,
                    "booking_window_months": 12.0,
                },
            },
            {
                "index": 1,
                "label": "3-night minimum or occasional unbookable gaps",
                "detail": "1-2 night gaps between bookings sit stranded or minimum stay blocks short trips.",
                "maps": {
                    "min_stay_excess_nights": 1.0,
                    "orphan_gap_nights_pct": 14.0,
                    "advance_notice_days": 1.0,
                },
            },
            {
                "index": 2,
                "label": "4+ night minimum or strict prep/notice rules",
                "detail": "Multi-night minimums, prep-time blocks, or >2-day notice hide you from many searches.",
                "maps": {
                    "min_stay_excess_nights": 2.5,
                    "orphan_gap_nights_pct": 22.0,
                    "advance_notice_days": 3.0,
                },
            },
            {
                "index": 3,
                "label": "Heavy restrictions & frequent stranded/blocked nights",
                "detail": "Long minimums, check-in/out day locks, or owner blocks remove prime weekends.",
                "maps": {
                    "min_stay_excess_nights": 4.0,
                    "orphan_gap_nights_pct": 30.0,
                    "advance_notice_days": 5.0,
                    "booking_window_months": 2.0,
                },
            },
        ],
        "followup_question": "Which calendar rule strands the most nights?",
        "followup_hint": "Orphan gaps and minimum stays are quick fixes when isolated.",
        "followup_options": [
            {
                "index": 0,
                "label": "Unbookable 1-2 night orphan gaps between bookings",
                "detail": "Gap length is shorter than your active minimum stay rule.",
                "maps": {"orphan_gap_nights_pct": 24.0},
            },
            {
                "index": 1,
                "label": "Minimum stay stays high even inside 14 days",
                "detail": "No last-minute cascade drops 3-4n minimums down to 1-2n.",
                "maps": {"min_stay_excess_nights": 2.0},
            },
            {
                "index": 2,
                "label": "Advance notice / preparation-time buffer blocks short-lead trips",
                "detail": "Same-day or next-day guests cannot see the listing.",
                "maps": {"advance_notice_days": 3.0},
            },
            {
                "index": 3,
                "label": "Peak dates blocked or closed booking window",
                "detail": "Owner holds or a short booking window hide your best-paying weekends.",
                "maps": {"booking_window_months": 2.0},
            },
        ],
    },
    "listing": {
        "pillar_id": "listing_quality",
        "step": "Photos & Listing Details",
        "question": "How strong are your cover photo, photo tour, title, and searchable amenities?",
        "hint": "Compare your thumbnail side-by-side against page-1 listings in your market.",
        "options": [
            {
                "index": 0,
                "label": "Standout pro photos, clear title, full amenities",
                "detail": "Bright hero shot, 25+ ordered photos, accurate bed/filter tags.",
                "maps": {
                    "photo_quality_gap_score": 8.0,
                    "missing_core_amenities_count": 0.0,
                    "photo_count": 28.0,
                    "listing_copy_completeness_pct": 95.0,
                },
            },
            {
                "index": 1,
                "label": "Decent photos, but cover or title blends in",
                "detail": "Gallery is okay, yet hero thumbnail or amenity filters could be sharper.",
                "maps": {
                    "photo_quality_gap_score": 38.0,
                    "missing_core_amenities_count": 1.0,
                    "photo_count": 18.0,
                    "listing_copy_completeness_pct": 78.0,
                },
            },
            {
                "index": 2,
                "label": "Dated/dark photos or missing high-demand filters",
                "detail": "Cover lacks wow factor, <15 photos, or key filters (workspace/AC/parking) unchecked.",
                "maps": {
                    "photo_quality_gap_score": 65.0,
                    "missing_core_amenities_count": 3.0,
                    "photo_count": 11.0,
                    "listing_copy_completeness_pct": 62.0,
                },
            },
            {
                "index": 3,
                "label": "Weak gallery, thin copy, major filter gaps",
                "detail": "Phone snapshots, sparse rooms, or generic title costing clicks every day.",
                "maps": {
                    "photo_quality_gap_score": 88.0,
                    "missing_core_amenities_count": 5.0,
                    "photo_count": 6.0,
                    "listing_copy_completeness_pct": 42.0,
                },
            },
        ],
        "followup_question": "What is the biggest photo or listing-detail gap guests see first?",
        "followup_hint": "Focus on what stops a guest from clicking your card in search.",
        "followup_options": [
            {
                "index": 0,
                "label": "Cover photo & top-5 photo sequence",
                "detail": "Thumbnail does not immediately communicate the best space or view.",
                "maps": {"photo_quality_gap_score": 76.0},
            },
            {
                "index": 1,
                "label": "Missing high-intent Airbnb search filters",
                "detail": "Amenities you have (or cheap adds) are missing from search checkboxes.",
                "maps": {"missing_core_amenities_count": 3.0},
            },
            {
                "index": 2,
                "label": "Too few photos (<15) or unorganized room tour",
                "detail": "Guests cannot verify sleeping setup, kitchen, or bathrooms.",
                "maps": {"photo_count": 9.0},
            },
            {
                "index": 3,
                "label": "Generic title or incomplete description",
                "detail": "Title repeats obvious facts instead of benefit + differentiator.",
                "maps": {"listing_copy_completeness_pct": 52.0},
            },
        ],
    },
    "trust": {
        "pillar_id": "guest_satisfaction",
        "step": "Ratings & Reviews",
        "question": "Where do your overall star rating, sub-ratings, and recent reviews stand?",
        "hint": "Check overall score, lowest category sub-rating (Cleanliness/Accuracy/Value), and last 90 days.",
        "options": [
            {
                "index": 0,
                "label": "4.90+ overall, clean sub-ratings, zero recent <=3* reviews",
                "detail": "Strong Guest Favorite / Superhost trust profile with established review count.",
                "maps": {
                    "overall_rating": 4.94,
                    "lowest_subrating": 4.90,
                    "recent_low_review_count_90d": 0.0,
                    "total_review_count": 45.0,
                },
            },
            {
                "index": 1,
                "label": "4.75-4.89 overall or one lagging sub-rating",
                "detail": "Good overall score, though Value or Cleanliness sits noticeably lower.",
                "maps": {
                    "overall_rating": 4.81,
                    "lowest_subrating": 4.62,
                    "recent_low_review_count_90d": 0.0,
                    "total_review_count": 20.0,
                },
            },
            {
                "index": 2,
                "label": "4.60-4.74 overall or a recent <=3-star review",
                "detail": "Recent negative review sits near the top of the review feed.",
                "maps": {
                    "overall_rating": 4.67,
                    "lowest_subrating": 4.48,
                    "recent_low_review_count_90d": 1.0,
                    "total_review_count": 14.0,
                },
            },
            {
                "index": 3,
                "label": "Below 4.60, multiple recent <=3* reviews, or <5 total reviews",
                "detail": "Trust deficit actively suppresses both search visibility and checkout confidence.",
                "maps": {
                    "overall_rating": 4.45,
                    "lowest_subrating": 4.25,
                    "recent_low_review_count_90d": 2.0,
                    "total_review_count": 4.0,
                },
            },
        ],
        "followup_question": "Which trust signal is hurting guests' confidence most?",
        "followup_hint": "Separating recency from sub-ratings or low review count guides remediation.",
        "followup_options": [
            {
                "index": 0,
                "label": "Recent <=3-star review visible near the top",
                "detail": "Guests read the top 3-5 reviews before paying.",
                "maps": {"recent_low_review_count_90d": 2.0},
            },
            {
                "index": 1,
                "label": "One weak sub-rating (Cleanliness, Value, or Accuracy)",
                "detail": "Specific operational defect drags down perceived value.",
                "maps": {"lowest_subrating": 4.38},
            },
            {
                "index": 2,
                "label": "Very few public reviews (<8 total)",
                "detail": "New or low-velocity listing lacks social proof.",
                "maps": {"total_review_count": 3.0},
            },
            {
                "index": 3,
                "label": "Overall rating below 4.70",
                "detail": "Broad satisfaction drag below Superhost/Guest Favorite thresholds.",
                "maps": {"overall_rating": 4.55},
            },
        ],
    },
    "revenue": {
        "pillar_id": "revenue_performance",
        "step": "Upcoming Bookings & Earnings",
        "question": "How are your next 30 to 60 days of bookings and weekend prices holding up?",
        "hint": "Compare booked nights in the next 30 days and weekend vs. weekday prices against nearby homes.",
        "options": [
            {
                "index": 0,
                "label": "On or ahead of market pace with strong weekend premiums",
                "detail": "Healthy forward occupancy and weekends earn 1.2x+ weekday rates.",
                "maps": {
                    "revpar_index_pct": 106.0,
                    "forward_30d_pace_gap_pct": 0.0,
                    "forward_60d_pace_gap_pct": 0.0,
                    "weekend_adr_capture_ratio": 1.26,
                },
            },
            {
                "index": 1,
                "label": "Slightly behind pace (10-15pp) or flat weekend pricing",
                "detail": "Some open near-term nights or weekends priced too close to weekdays.",
                "maps": {
                    "revpar_index_pct": 88.0,
                    "forward_30d_pace_gap_pct": 14.0,
                    "forward_60d_pace_gap_pct": 12.0,
                    "weekend_adr_capture_ratio": 1.08,
                },
            },
            {
                "index": 2,
                "label": "Significantly behind next-30d pace (20-30% lag)",
                "detail": "Upcoming calendar has major empty stretches and weaker monthly earnings.",
                "maps": {
                    "revpar_index_pct": 74.0,
                    "forward_30d_pace_gap_pct": 25.0,
                    "forward_60d_pace_gap_pct": 22.0,
                    "weekend_adr_capture_ratio": 1.03,
                },
            },
            {
                "index": 3,
                "label": "Very open next 30 days (<20% booked) or lagging earnings",
                "detail": "Calendar is largely empty in the next 30 to 60 days even though nearby homes are booking.",
                "maps": {
                    "revpar_index_pct": 58.0,
                    "forward_30d_pace_gap_pct": 38.0,
                    "forward_60d_pace_gap_pct": 35.0,
                    "weekend_adr_capture_ratio": 0.96,
                },
            },
        ],
        "followup_question": "Where is the revenue leak sharpest right now?",
        "followup_hint": "Separating near-term occupancy stalls from weekend/far-out yield leakage.",
        "followup_options": [
            {
                "index": 0,
                "label": "Next 14-30 days are wide open",
                "detail": "Urgent near-term occupancy deficit needing immediate pace recovery.",
                "maps": {"forward_30d_pace_gap_pct": 34.0},
            },
            {
                "index": 1,
                "label": "Next 30-60 days lagging market bookings",
                "detail": "Mid-horizon booking velocity is falling behind local comps.",
                "maps": {"forward_60d_pace_gap_pct": 32.0},
            },
            {
                "index": 2,
                "label": "Weekends priced nearly flat to weekdays",
                "detail": "Missing higher Friday and Saturday nightly rates.",
                "maps": {"weekend_adr_capture_ratio": 0.98},
            },
            {
                "index": 3,
                "label": "Overall monthly earnings trail similar nearby homes by >25%",
                "detail": "Combined nightly rate and occupancy fall well short of nearby homes.",
                "maps": {"revpar_index_pct": 65.0},
            },
        ],
    },
}


def _next_focus_step(answers: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the single next Focus Mode question (never revealing steps ahead)."""
    for idx, key in enumerate(PILLAR_ORDER, start=1):
        q = FOCUS_QUESTIONS[key]
        if key not in answers:
            return {
                "step_key": key,
                "step_label": f"Step {idx} of 6 - {q['step']}",
                "is_followup": False,
                "question": q["question"],
                "hint": q["hint"],
                "options": [
                    {"index": o["index"], "label": o["label"], "detail": o["detail"]}
                    for o in q["options"]
                ],
                "allow_skip": True,
            }
        val = answers[key]
        fu_key = f"{key}_followup"
        if isinstance(val, int) and val > 0 and fu_key not in answers:
            return {
                "step_key": fu_key,
                "step_label": f"Step {idx}B of 6 - {q['step']} (Precision follow-up)",
                "is_followup": True,
                "question": q["followup_question"],
                "hint": q["followup_hint"],
                "options": [
                    {"index": o["index"], "label": o["label"], "detail": o["detail"]}
                    for o in q["followup_options"]
                ],
                "allow_skip": True,
            }
    return None


def evaluate_quick_quiz(
    answers: Mapping[str, Any] | None = None,
    *,
    exact_overrides: Mapping[str, float | int | None] | None = None,
    market_profile: str = "default",
) -> dict[str, Any]:
    """Evaluate partial or complete Focus Mode quiz answers via the canonical NIS engine.

    When answers are incomplete, returns `next_question` (strictly 1 step at a time)
    alongside current partial NIS bounds so an AI agent can run Focus Mode natively.
    """
    ans = dict(answers or {})
    mapped_inputs: dict[str, float] = {}
    answered_keys: list[str] = []

    for key in PILLAR_ORDER:
        q = FOCUS_QUESTIONS[key]
        raw = ans.get(key)
        if raw is not None and raw != "skip":
            if not isinstance(raw, int) or isinstance(raw, bool) or raw < 0 or raw > 3:
                raise ValueError(f"Answer for '{key}' must be an integer 0..3 or 'skip', got {raw!r}")
            answered_keys.append(key)
            for fid, fval in q["options"][raw]["maps"].items():
                mapped_inputs[fid] = float(fval)

            fu_key = f"{key}_followup"
            fu_raw = ans.get(fu_key)
            if raw > 0 and fu_raw is not None and fu_raw != "skip":
                if not isinstance(fu_raw, int) or isinstance(fu_raw, bool) or fu_raw < 0 or fu_raw > 3:
                    raise ValueError(
                        f"Answer for '{fu_key}' must be an integer 0..3 or 'skip', got {fu_raw!r}"
                    )
                answered_keys.append(fu_key)
                for fid, fval in q["followup_options"][fu_raw]["maps"].items():
                    mapped_inputs[fid] = float(fval)

    if exact_overrides:
        for k, v in exact_overrides.items():
            if v is not None:
                mapped_inputs[k] = float(v)

    next_q = _next_focus_step(ans)
    complete = next_q is None
    spec = get_spec()

    if not mapped_inputs:
        return {
            "complete": complete,
            "answered_count": len(answered_keys),
            "next_question": next_q,
            "mapped_inputs": {},
            "evaluation": None,
            "disclaimer": spec["disclaimer"],
        }

    res = evaluate_nis(mapped_inputs, market_profile=market_profile)
    return {
        "complete": complete,
        "answered_count": len(answered_keys),
        "next_question": next_q,
        "mapped_inputs": mapped_inputs,
        "evaluation": res.to_dict(),
        "disclaimer": res.disclaimer,
    }
