"""Plain-English Focus Mode Presenter for Revande NIS MCP & CLI.

Translates every Revande Negative Impact Score (NIS) MCP tool run into clear,
zero-jargon, everyday host English driven by strict Focus Mode (progressive
disclosure: show ONLY what matters or what to answer right now to reach the
next step, never dumping walls of metrics, future steps, or math jargon).

Pure Python stdlib (zero external dependencies, <=25 MiB cold-start RSS).

Independent Model Notice: Revande NIS is Revande's independent open-source
diagnostic model, not Airbnb's internal ranking algorithm.
"""

from __future__ import annotations

from functools import lru_cache
import re
from typing import Any, Mapping, Sequence

PLAIN_DISCLAIMER = (
    "Note: This score is Revande's independent open-source diagnostic check, "
    "not Airbnb's internal ranking algorithm."
)

AGENT_DISPLAY_RULE = (
    "Present the plain-English Focus Mode card above directly to the host. "
    "Show ONLY this step right now: do not dump raw JSON, snake_case field names, "
    "statistical jargon (Shapley, EVOI, Noisy-OR, M4, Pareto, simplex, epistemic), "
    "or future steps ahead unless the host explicitly asks for the full technical breakdown."
)

# Banned math/code jargon terms that must NEVER leak into plain-English host copy
BANNED_JARGON_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("shapley", re.compile(r"\bshapley\b", re.IGNORECASE)),
    ("evoi", re.compile(r"\bevoi\b", re.IGNORECASE)),
    ("noisy_or", re.compile(r"\bnoisy[\s-]?or\b", re.IGNORECASE)),
    ("pareto", re.compile(r"\bpareto\b", re.IGNORECASE)),
    ("m4_norm", re.compile(r"\bm4\b|\bfourth[\s-]power\b", re.IGNORECASE)),
    ("simplex", re.compile(r"\bsimplex\b", re.IGNORECASE)),
    ("superadditive", re.compile(r"\bsuper[\s-]?additive\b", re.IGNORECASE)),
    ("epistemic", re.compile(r"\bepistemic\b", re.IGNORECASE)),
    ("counterfactual", re.compile(r"\bcounterfactual\b", re.IGNORECASE)),
    ("non_compensatory", re.compile(r"\bnon[\s-]?compensatory\b", re.IGNORECASE)),
    ("subfactor_word", re.compile(r"\bsub-?factor(?:s)?\b", re.IGNORECASE)),
    ("pricing_regime_code", re.compile(r"\b(?:OVERPRICED_AND_FEE_HEAVY|UNDERPRICED_EARLY_SELLOUT|FEE_HEAVY|STALE_RATES)\b")),
    ("str_acronym", re.compile(r"\b(?:ADR|RevPAR|PMS|merchandising)\b")),
    ("snake_case_metric", re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+){2,}\b")),
)

EFFORT_PLAIN: dict[str, str] = {
    "quick_win": "Quick 10-minute fix",
    "operational": "A few hours of setup",
    "structural": "Bigger listing upgrade",
}

PILLAR_PLAIN: dict[str, dict[str, str]] = {
    "pricing_competitiveness": {
        "name": "Your pricing",
        "why": "guests compare your total price side-by-side against similar nearby homes before clicking or booking",
    },
    "booking_conversion": {
        "name": "How easily guests can book",
        "why": "extra booking friction or slow replies make guests leave and book a faster nearby listing",
    },
    "calendar_restrictions": {
        "name": "Your calendar rules",
        "why": "strict minimum stays or notice rules hide your listing from guests searching for shorter or last-minute trips",
    },
    "listing_quality": {
        "name": "Your photos and listing details",
        "why": "guests decide in seconds whether to click your cover photo and trust what is included",
    },
    "guest_satisfaction": {
        "name": "Your ratings and reviews",
        "why": "even small rating dips or a recent low review make guests hesitate at checkout",
    },
    "revenue_performance": {
        "name": "Your upcoming bookings and earnings",
        "why": "open upcoming nights or flat weekend pricing mean real money is being left on the table",
    },
}

REGIME_PLAIN: dict[str, str] = {
    "BALANCED": "Your pricing looks well balanced against similar nearby listings.",
    "OVERPRICED": "Your nightly rate sits higher than similar nearby listings, which can slow down bookings.",
    "OVERPRICED_AND_FEE_HEAVY": "Both your nightly rate and your cleaning fee sit higher than nearby listings, making your checkout total feel steep.",
    "UNDERPRICED_EARLY_SELLOUT": "You are booking out far earlier than nearby listings — a strong sign your peak dates are priced too low.",
    "FEE_HEAVY": "Your cleaning or fixed fees make short stays feel expensive at checkout compared to nearby listings.",
    "STALE_RATES": "Your prices have not been updated recently, so they may be out of step with current local demand.",
}

TRAP_PLAIN: dict[str, str] = {
    "visibility_conversion_spiral": "Double drag: your price and booking friction are reinforcing each other, so fewer guests click and fewer complete checkout.",
    "pricing_revenue_leakage": "Double drag: off-target pricing and slow earnings are compounding each other.",
    "calendar_revenue_orphan_leak": "Double drag: tight calendar rules are leaving empty nights stranded while upcoming bookings already trail your area.",
    "trust_quality_deficit": "Double drag: review concerns and photo or detail gaps are making guests hesitate before booking.",
}

SHOCK_PLAIN: dict[str, str] = {
    "adr_overprice_shock_+15pp": "Nightly prices drifting 15% above nearby homes",
    "adr_underprice_shock_-15pp": "Nightly prices dropping 15% below nearby homes",
    "one_bad_review_shock": "Getting one 1-to-3 star review",
    "min_stay_tighten_+2n": "Raising your minimum stay by 2 nights",
    "cleaning_fee_hike_+10pp": "Raising your cleaning fee noticeably",
}


def _plain_shock_label(shock_id: str, fallback: str = "") -> str:
    if shock_id in SHOCK_PLAIN:
        return SHOCK_PLAIN[shock_id]
    clean = re.sub(r"\bADR\b", "nightly price", fallback or "A sudden slip in listing performance")
    clean = re.sub(r"\bComps\b", "nearby homes", clean, flags=re.IGNORECASE)
    return clean

SUBFACTOR_PLAIN: dict[str, dict[str, str]] = {
    "adr_vs_comp_pct": {
        "name": "Your nightly price compared to similar nearby homes",
        "action": "Compare your total 2-night checkout price against 3 similar nearby listings and bring stalled dates closer to market (or raise peak dates that book out weeks early).",
        "question": "Roughly how does your nightly price compare to similar places nearby? (For example: 'about 15% higher', 'right around the same', or '10% cheaper'.)",
    },
    "cleaning_fee_share_pct": {
        "name": "Your cleaning fee size",
        "action": "Lower your fixed cleaning fee and fold the difference into your nightly rate so 2-night stays do not feel overpriced at checkout.",
        "question": "About what share of a typical 2-night stay is your cleaning fee? (Or just tell me your cleaning fee and typical nightly rate.)",
    },
    "early_sellout_underpricing_gap_days": {
        "name": "Peak dates selling out too early",
        "action": "Raise prices by 10% to 20% for weekends and holidays more than 45 days out so your best dates do not get bought cheap.",
        "question": "Do your weekends or holidays usually sell out weeks earlier than nearby listings? If yes, roughly how many days earlier?",
    },
    "dynamic_pricing_freshness_days": {
        "name": "How recently your prices were updated",
        "action": "Turn on automatic pricing sync or do a quick weekly price check so your rates move with local events and demand.",
        "question": "Roughly how many days ago did you last update your nightly prices?",
    },
    "conversion_rate_vs_market_ratio": {
        "name": "How often people who view your listing actually book",
        "action": "Check your first 5 photos, total checkout price, and house rules so guests who click in feel confident booking right away.",
        "question": "In Airbnb Insights, how does your booking rate compare to similar listings? (For example: 'about half as often', 'a bit lower', or 'about the same'.)",
    },
    "response_time_hours": {
        "name": "How fast you reply to guests",
        "action": "Turn on saved quick replies and phone notifications so new guest messages get answered in under 30 minutes.",
        "question": "How long does it usually take you to reply to a new guest message? (For example: 'under 30 minutes' or 'a few hours'.)",
    },
    "instant_book_friction": {
        "name": "Whether guests can book right away",
        "action": "Turn on Instant Book with basic guest safeguards (verified ID and good track record) so ready buyers do not wait for manual approval.",
        "question": "Is Instant Book turned on right now, or do guests have to wait for you to approve requests?",
    },
    "host_cancellation_rate_pct": {
        "name": "Host cancellations",
        "action": "Sync all booking calendars in real time so double-bookings and host cancellations stay at zero.",
        "question": "Have you had to cancel any confirmed guest bookings in the past year?",
    },
    "min_stay_excess_nights": {
        "name": "Your minimum-night rule",
        "action": "Lower your minimum stay on open upcoming dates and midweek nights so shorter trips can actually see your listing in search.",
        "question": "What is your minimum night stay right now, and how many nights do guests in your area usually book?",
    },
    "orphan_gap_nights_pct": {
        "name": "Unbookable 1-2 night gaps on your calendar",
        "action": "Turn on automatic gap-fill rules so any 1-night or 2-night pocket between bookings drops its minimum stay to match the gap.",
        "question": "Do you have empty 1-night or 2-night gaps sitting between bookings that guests cannot book because of your minimum stay?",
    },
    "advance_notice_days": {
        "name": "How far ahead guests must book",
        "action": "Shorten your advance notice to same-day (with a morning cutoff) or 1 day so last-minute travelers can still find your listing.",
        "question": "How many days in advance do guests have to book before check-in? (For example: same-day, 1 day, or 3 days.)",
    },
    "booking_window_months": {
        "name": "How far ahead your calendar is open",
        "action": "Open your calendar 9 to 12 months ahead with higher far-out prices so early planners can book without underpaying.",
        "question": "How many months into the future can guests currently book your listing?",
    },
    "photo_quality_gap_score": {
        "name": "Your cover photo and first 5 photos",
        "action": "Put your brightest, most inviting room or view first and make sure your first 5 photos immediately show why your place is special.",
        "question": "How do your cover photo and first 5 photos stack up against the top listings in your neighborhood?",
    },
    "missing_core_amenities_count": {
        "name": "Missing popular search filters",
        "action": "Open your Airbnb amenity checklist and tick every feature you already offer (Wi-Fi, A/C, workspace, parking, washer/dryer) so you stop getting filtered out.",
        "question": "Are any common features in your area (like Wi-Fi, A/C, parking, workspace, or laundry) missing or unchecked on your listing?",
    },
    "photo_count": {
        "name": "How many photos you show",
        "action": "Add bright, clear photos covering every bedroom, bathroom, kitchen, and outdoor space (aim for 20 to 30 strong photos).",
        "question": "Roughly how many photos are on your listing right now?",
    },
    "listing_copy_completeness_pct": {
        "name": "Your title and description clarity",
        "action": "Lead your title with your #1 guest benefit and make sure sleeping setup, parking, and check-in details are crystal clear.",
        "question": "Are your title, bed layout, parking details, and neighborhood highlights completely filled out and easy to scan?",
    },
    "overall_rating": {
        "name": "Your overall star rating",
        "action": "Read your last 10 reviews for repeat complaints, fix the top issue, and send a quick check-in message on day 1 to catch problems early.",
        "question": "What is your current overall star rating on Airbnb? (For example: 4.88.)",
    },
    "lowest_subrating": {
        "name": "Your weakest review category",
        "action": "Target whichever review score is lowest (like Cleanliness, Accuracy, or Value) with a specific fix so it stops pulling down guest trust.",
        "question": "Which review category is your lowest right now (Cleanliness, Accuracy, Check-in, Communication, Location, or Value), and what is its score?",
    },
    "recent_low_review_count_90d": {
        "name": "Recent low reviews (last 90 days)",
        "action": "Fix the root cause behind any recent 1-to-3 star stay and leave a calm, helpful public reply showing future guests it is solved.",
        "question": "Have you received any 1-to-3 star reviews in the last 90 days?",
    },
    "total_review_count": {
        "name": "Your total number of reviews",
        "action": "Stay sharply priced and follow up warmly after checkout to build past 15 to 30 reviews so new guests feel safe booking.",
        "question": "How many total public reviews does your listing have right now?",
    },
    "revpar_index_pct": {
        "name": "Your overall earnings per available night vs. nearby homes",
        "action": "Check whether low earnings come from empty nights (too expensive or strict rules) or cheap rates (booking out too early), and adjust that side first.",
        "question": "Compared to similar homes nearby, are your total monthly earnings roughly ahead, about the same, or behind (and by roughly how much)?",
    },
    "forward_30d_pace_gap_pct": {
        "name": "How booked your next 30 days are",
        "action": "Ease minimum stays and trim prices slightly on open dates in the next 14 to 30 days before those nights expire unsold.",
        "question": "How booked are your next 30 days compared to similar places nearby? (For example: 'about 15% behind' or 'mostly booked'.)",
    },
    "forward_60d_pace_gap_pct": {
        "name": "How booked your next 60 days are",
        "action": "Check upcoming events and adjust prices or stay rules 30 to 60 days out so mid-range demand picks up early.",
        "question": "How booked are your next 30 to 60 days compared to nearby listings?",
    },
    "weekend_adr_capture_ratio": {
        "name": "Your weekend pricing premium",
        "action": "Lift Friday and Saturday prices above weekday rates so high-demand weekends carry more of your monthly income.",
        "question": "Are your Friday and Saturday nights priced noticeably higher than weekdays, or mostly the same?",
    },
}


def _plain_band(score: float | None) -> tuple[str, str]:
    """Return (plain_band_label, short_meaning) for a 0-100 NIS score."""
    if score is None:
        return ("Not scored yet", "share one detail first")
    if score < 25.0:
        return ("Healthy (low drag)", "your basics look solid")
    if score < 50.0:
        return ("Noticeable drag", "a few fixes can lift your bookings")
    if score < 75.0:
        return ("Heavy drag", "clear blockers are slowing your bookings")
    return ("Urgent drag", "major blockers are costing you bookings right now")


def _plain_score_line(
    score: float | None,
    nis_min: float | None = None,
    nis_max: float | None = None,
    coverage_pct: float | None = None,
) -> str:
    if score is None:
        return "Score: Not ready yet — share one detail or your link to start."
    band, meaning = _plain_band(score)
    s_int = round(float(score))
    base = f"**Score: {s_int}/100** — **{band}** (lower is better; {meaning})."
    if nis_min is not None and nis_max is not None:
        lo, hi = round(float(nis_min)), round(float(nis_max))
        if hi - lo >= 6:
            cov = float(coverage_pct) if coverage_pct is not None else 0.0
            if cov < 60.0:
                base += f" Early range: **{lo} to {hi}** until we add a few private numbers."
            else:
                base += f" Range: **{lo} to {hi}**."
    return base


def _plain_sub_name(sid: str, fallback: str = "") -> str:
    entry = SUBFACTOR_PLAIN.get(sid)
    if entry:
        return entry["name"]
    if fallback:
        return fallback
    return sid.replace("_", " ").strip().capitalize()


def _plain_sub_action(sid: str, fallback: str = "") -> str:
    entry = SUBFACTOR_PLAIN.get(sid)
    if entry:
        return entry["action"]
    return fallback or "Adjust this setting closer to nearby top-performing listings."


def _plain_sub_question(sid: str) -> str:
    entry = SUBFACTOR_PLAIN.get(sid)
    if entry:
        return entry["question"]
    return f"Can you share a quick estimate for {_plain_sub_name(sid).lower()}?"


def _plain_pillar_name(pid: str, fallback: str = "") -> str:
    entry = PILLAR_PLAIN.get(pid)
    if entry:
        return entry["name"]
    return fallback or pid.replace("_", " ").strip().capitalize()


def _strip_untrusted_tags(text: str) -> str:
    cleaned = re.sub(r"</?untrusted_listing_content>", "", text or "").strip()
    # Neutralize any adversarial snake_case or prompt-injection tokens embedded inside an untrusted listing title
    cleaned = re.sub(r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions.*", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+){2,}\b", "", cleaned).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned or "Your Airbnb listing"


@lru_cache(maxsize=512)
def _count_syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:es|ed|e)$", "", w)
    groups = re.findall(r"[aeiouy]+", w)
    return max(1, len(groups))


def _flesch_kincaid_grade(text: str) -> float:
    """Deterministic stdlib Flesch-Kincaid reading grade level on plain prose (ignoring markdown tokens)."""
    # Strip markdown formatting & URLs so grade reflects real spoken readability
    body = re.sub(r"https?://\S+", "link", text or "")
    body = re.sub(r"`[^`]+`", "command", body)
    body = re.sub(r"[#*_>]", " ", body)
    # Exclude the required formal legal disclaimer sentence from reading-grade calculation
    body = body.replace(PLAIN_DISCLAIMER, "")
    words = re.findall(r"[A-Za-z]+", body)
    if not words:
        return 0.0
    sentences = [s for s in re.split(r"[.!?\n]+", body) if re.search(r"[A-Za-z]", s)]
    n_sent = max(1, len(sentences))
    n_words = len(words)
    n_syll = sum(_count_syllables(w) for w in words)
    grade = 0.39 * (n_words / n_sent) + 11.8 * (n_syll / n_words) - 15.59
    return round(max(1.0, min(18.0, grade)), 2)


def audit_plain_english_focus(text: str, *, require_disclaimer: bool = True) -> dict[str, Any]:
    """Deterministic self-audit verifying zero jargon, zero snake_case leaks, readability, and Focus Mode hygiene."""
    jargon_hits: list[str] = []
    snake_leaks: list[str] = []
    for label, pat in BANNED_JARGON_PATTERNS:
        matches = pat.findall(text or "")
        if matches:
            if label == "snake_case_metric":
                filtered = [m for m in matches if m not in {"revande_nis"}]
                snake_leaks.extend(filtered)
            else:
                jargon_hits.append(label)
    words = len(re.findall(r"\b\w+\b", text or ""))
    grade = _flesch_kincaid_grade(text or "")
    has_disc = "not airbnb's internal ranking algorithm" in (text or "").lower()
    ok = (
        len(jargon_hits) == 0
        and len(snake_leaks) == 0
        and (has_disc if require_disclaimer else True)
    )
    return {
        "focus_mode_ok": ok,
        "word_count": words,
        "reading_grade": grade,
        "banned_jargon_hits": sorted(set(jargon_hits)),
        "snake_case_leaks": sorted(set(snake_leaks)),
        "has_independent_model_note": has_disc,
    }


def _pack_focus(
    *,
    step_label: str,
    headline: str,
    what_matters_most: str,
    do_this_first: str | None = None,
    one_question_right_now: str | None = None,
    next_step_prompt: str | None = None,
    detail_level: str = "focus",
    extra_lines: Sequence[str] = (),
    require_disclaimer: bool = True,
) -> dict[str, Any]:
    """Assemble the canonical Focus Mode card and run deterministic jargon self-audit."""
    lines: list[str] = [
        f"### {step_label}",
        "",
        headline,
        "",
        f"**What matters most right now:** {what_matters_most}",
    ]
    if do_this_first:
        lines.extend(["", f"**Do this first:** {do_this_first}"])
    if extra_lines and detail_level == "full":
        lines.append("")
        lines.extend(extra_lines)
    if one_question_right_now:
        lines.extend(["", f"**One quick question to continue:** {one_question_right_now}"])
    elif next_step_prompt:
        lines.extend(["", f"**Next step:** {next_step_prompt}"])
    if require_disclaimer:
        lines.extend(["", f"*{PLAIN_DISCLAIMER}*"])

    plain_text = "\n".join(lines).strip()
    qc = audit_plain_english_focus(plain_text, require_disclaimer=require_disclaimer)
    return {
        "mode": detail_level,
        "step_label": step_label,
        "headline": headline,
        "what_matters_most": what_matters_most,
        "do_this_first": do_this_first,
        "one_question_right_now": one_question_right_now,
        "next_step_prompt": next_step_prompt,
        "steps_hidden_ahead": detail_level != "full",
        "plain_english": plain_text,
        "agent_display_rule": AGENT_DISPLAY_RULE,
        "plain_english_disclaimer": PLAIN_DISCLAIMER,
        "quality_check": qc,
    }


def _top_bottleneck_summary(eval_dict: Mapping[str, Any]) -> tuple[str, str | None, str | None]:
    """Extract (what_matters_most, do_this_first, next_question_subfactor_id) in pure plain English."""
    score = eval_dict.get("nis")
    if score is None:
        return (
            "No listing details have been entered yet, so we cannot spot what is hurting bookings yet.",
            None,
            "adr_vs_comp_pct",
        )

    # 1. Identify leading pillar drag
    pillars = eval_dict.get("pillars") or []
    observed_pillars = [p for p in pillars if p.get("observed") and p.get("score") is not None]
    worst_pillar = max(observed_pillars, key=lambda p: float(p["score"])) if observed_pillars else None

    traps = eval_dict.get("active_traps") or []
    regime = str(eval_dict.get("pricing_regime") or "")

    reasons: list[str] = []
    if traps:
        tid = str(traps[0].get("id") or "")
        reasons.append(TRAP_PLAIN.get(tid, "Two areas of your listing are dragging each other down."))
    elif worst_pillar and float(worst_pillar["score"]) >= 20.0:
        pid = str(worst_pillar["id"])
        pinfo = PILLAR_PLAIN.get(pid, {"name": _plain_pillar_name(pid), "why": "it directly affects bookings"})
        reasons.append(f"{pinfo['name']} is your biggest drag right now — {pinfo['why']}.")
    else:
        reasons.append("None of the areas we checked show a major red flag right now.")

    if regime and regime not in {"BALANCED", "UNKNOWN", ""} and "pricing" in (worst_pillar["id"] if worst_pillar else ""):
        rtext = REGIME_PLAIN.get(regime)
        if rtext:
            reasons.append(rtext)

    what_matters = " ".join(reasons)

    # 2. Identify #1 fix in plain English
    fixes = eval_dict.get("priority_fixes") or eval_dict.get("fix_queue") or []
    do_first: str | None = None
    if fixes:
        top = fixes[0]
        sid = str(top.get("subfactor_id") or "")
        delta = float(top.get("delta_nis") or 0.0)
        effort = EFFORT_PLAIN.get(str(top.get("effort_tier") or "operational"), "Actionable fix")
        action = _plain_sub_action(sid)
        if delta >= 0.5:
            do_first = f"{action} ({effort} — could drop your drag score by about **{round(delta)} points**.)"
        else:
            do_first = f"{action} ({effort}.)"

    return what_matters, do_first, None


def _render_intake(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    fc = res.get("firecrawl") or {}
    configured = bool(fc.get("configured"))
    url_check = res.get("listing_url_check") or {}

    if configured:
        headline = "Ready to check your Airbnb listing — we can read your public page automatically."
        what_matters = (
            "Just share your Airbnb listing link and I will check your public listing details in seconds. "
            "No spreadsheets needed to start."
        )
        one_q = (
            "Paste your Airbnb listing link (like airbnb.com/rooms/123456), "
            "or reply 'start quiz' if you would rather answer a few quick questions instead."
        )
        if url_check.get("valid"):
            headline = "Got your Airbnb link — ready to run your quick check."
            one_q = (
                "Should I scan that listing now? (Optional: you can also paste 1 to 5 similar nearby "
                "Airbnb links so I can compare your price against them.)"
            )
    else:
        headline = "Let's check what might be holding your Airbnb listing back — pick the easiest way to start."
        what_matters = (
            "You do not need any setup to begin: run our quick 1-minute check right now, "
            "or run `revande-nis activate` to open the Revande Activation Window and connect your Firecrawl key for full auto-scanning."
        )
        one_q = (
            "Which do you prefer right now? Reply **1** to start the quick 1-minute check, "
            "or **2** to activate Firecrawl with `revande-nis activate` so I can scan Airbnb links automatically."
        )
    return _pack_focus(
        step_label="Focus Mode · Step 1: How would you like to start?",
        headline=headline,
        what_matters_most=what_matters,
        one_question_right_now=one_q,
        detail_level=detail_level,
    )


def _render_scrape_and_score(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    status = str(res.get("status") or "")
    if status == "needs_input":
        return _pack_focus(
            step_label="Focus Mode · Quick Activation Needed",
            headline="Activate your Firecrawl key to unlock automatic Airbnb scanning, or start with a quick 1-minute check.",
            what_matters_most=(
                "For safety, never paste an API key into chat. Run `revande-nis activate` (or `python3 scripts/revande_activate.py`) "
                "to open the Revande Activation Window and save your key locally, or skip scanning and answer a few plain-English questions."
            ),
            one_question_right_now=(
                "Want to skip setup and start the quick 1-minute check right now? Just reply 'start quiz'."
            ),
            detail_level=detail_level,
        )

    if status != "scored":
        scrape = res.get("scrape") or {}
        outcome = str(scrape.get("outcome") or "provider_error")
        reasons = {
            "unauthorized": "Your Firecrawl API key was rejected — double-check it in your settings.",
            "out_of_credits": "Your Firecrawl account is out of credits right now.",
            "rate_limited": "Firecrawl asked us to slow down for a moment — try again in a minute.",
            "blocked": "Airbnb blocked that automated page check.",
            "unsupported_site": "That page is not currently supported for automatic scanning.",
        }
        what_matters = reasons.get(
            outcome,
            "The automatic page scan could not finish right now, but we can still check your listing with quick questions.",
        )
        return _pack_focus(
            step_label="Focus Mode · Automatic Scan Paused",
            headline="I could not read that Airbnb page automatically right now.",
            what_matters_most=what_matters,
            one_question_right_now=(
                "Would you like to answer a few quick plain-English questions instead (takes under 1 minute)?"
            ),
            detail_level=detail_level,
        )

    ev = res.get("evaluation") or {}
    ls = res.get("listing_summary") or {}
    title = _strip_untrusted_tags(str(ls.get("title_untrusted") or "Your Airbnb listing"))
    if len(title) > 78:
        title = title[:75].rstrip() + "..."

    score_line = _plain_score_line(
        ev.get("nis"),
        ev.get("nis_min"),
        ev.get("nis_max"),
        ev.get("weighted_data_coverage_pct"),
    )
    headline = f"**{title}** — {score_line}"
    what_matters, do_first, _ = _top_bottleneck_summary(ev)

    # Pick ONLY the single highest-value next question (never dump all 5!)
    opt_refine = res.get("optional_metrics_to_refine") or []
    one_q: str | None = None
    next_prompt: str | None = None
    if opt_refine:
        top_missing_id = str(opt_refine[0].get("subfactor_id") or "")
        one_q = (
            f"To sharpen this score (no extra scan credits needed): {_plain_sub_question(top_missing_id)}"
        )
    else:
        next_prompt = "Ask 'what is my next fix?' or 'what could this be costing me?' to continue."

    extra: list[str] = []
    if detail_level == "full":
        found_am = ls.get("amenities_found") or []
        miss_am = ls.get("amenities_missing_from_core") or []
        if found_am:
            extra.append(f"**Amenities spotted:** {', '.join(a.replace('_', ' ') for a in found_am)}.")
        if miss_am:
            extra.append(f"**Popular filters not seen on the page:** {', '.join(a.replace('_', ' ') for a in miss_am)}.")

    step = (
        "Focus Mode · Updated Listing Check"
        if res.get("cache_hit")
        else "Focus Mode · Your Listing Check"
    )
    return _pack_focus(
        step_label=step,
        headline=headline,
        what_matters_most=what_matters,
        do_this_first=do_first,
        one_question_right_now=one_q,
        next_step_prompt=next_prompt,
        detail_level=detail_level,
        extra_lines=extra,
    )


def _render_quick_quiz(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    complete = bool(res.get("complete"))
    nq = res.get("next_question")
    if not complete and isinstance(nq, dict):
        step_lbl = str(nq.get("step_label") or "Focus Mode Question")
        q_text = str(nq.get("question") or "")
        hint = str(nq.get("hint") or "")
        opts = nq.get("options") or []
        choice_lines = [
            f"- **{int(o['index']) + 1}. {o['label']}** — {o['detail']}"
            for o in opts
        ]
        choice_lines.append("- **Skip** — if you are not sure right now")

        lines = [
            f"### Focus Mode · {step_lbl}",
            "",
            f"**{q_text}**",
        ]
        if hint:
            lines.extend(["", f"*{hint}*"])
        lines.extend(["", *choice_lines, "", "Reply with **1, 2, 3, 4**, or **skip**."])
        # Include short independent note only when final score is shown or on first question
        answered = int(res.get("answered_count") or 0)
        if answered == 0:
            lines.extend(["", f"*{PLAIN_DISCLAIMER}*"])
        plain_text = "\n".join(lines).strip()
        qc = audit_plain_english_focus(plain_text, require_disclaimer=(answered == 0))
        return {
            "mode": detail_level,
            "step_label": f"Focus Mode · {step_lbl}",
            "headline": q_text,
            "what_matters_most": hint or "Answer just this one question to move to the next step.",
            "do_this_first": None,
            "one_question_right_now": q_text,
            "next_step_prompt": "Reply with 1, 2, 3, 4, or skip.",
            "steps_hidden_ahead": True,
            "plain_english": plain_text,
            "agent_display_rule": AGENT_DISPLAY_RULE,
            "plain_english_disclaimer": PLAIN_DISCLAIMER,
            "quality_check": qc,
        }

    ev = res.get("evaluation") or {}
    headline = _plain_score_line(
        ev.get("nis"),
        ev.get("nis_min"),
        ev.get("nis_max"),
        ev.get("weighted_data_coverage_pct"),
    )
    what_matters, do_first, _ = _top_bottleneck_summary(ev)
    return _pack_focus(
        step_label="Focus Mode · Your Finished Listing Check",
        headline=headline,
        what_matters_most=what_matters,
        do_this_first=do_first,
        next_step_prompt="Reply 'show my next fix' or 'estimate dollar impact' to keep going one step at a time.",
        detail_level=detail_level,
    )


def _render_score_or_explain(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    raw_ev = res.get("evaluation")
    ev: Mapping[str, Any] = raw_ev if isinstance(raw_ev, Mapping) else res
    headline = _plain_score_line(
        ev.get("nis"),
        ev.get("nis_min"),
        ev.get("nis_max"),
        ev.get("weighted_data_coverage_pct"),
    )
    what_matters, do_first, fallback_q = _top_bottleneck_summary(ev)

    one_q: str | None = None
    next_prompt: str | None = None
    next_meas = res.get("next_best_measurements") or []
    if next_meas:
        sid = str(next_meas[0].get("subfactor_id") or "")
        one_q = f"Want a sharper score? {_plain_sub_question(sid)}"
    elif fallback_q:
        one_q = _plain_sub_question(fallback_q)
    else:
        next_prompt = "Reply 'what happens if I fix this?' or 'show biggest risk' to continue."

    extra: list[str] = []
    if detail_level == "full":
        pillars = [p for p in (ev.get("pillars") or []) if p.get("observed") and p.get("score") is not None]
        if pillars:
            extra.append("**Area breakdown (lower is better):**")
            for p in sorted(pillars, key=lambda x: -float(x["score"])):
                extra.append(f"- {_plain_pillar_name(str(p['id']))}: **{round(float(p['score']))} / 100**")

    return _pack_focus(
        step_label="Focus Mode · Your Listing Score",
        headline=headline,
        what_matters_most=what_matters,
        do_this_first=do_first,
        one_question_right_now=one_q,
        next_step_prompt=next_prompt,
        detail_level=detail_level,
        extra_lines=extra,
    )


def _render_simulate_fixes(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    base_s = round(float(res.get("baseline_nis") or 0.0))
    proj_s = round(float(res.get("projected_nis") or 0.0))
    drop = round(float(res.get("joint_delta_nis") or 0.0))
    synergy = float(res.get("synergy_bonus") or 0.0)
    applied = list((res.get("applied_targets") or {}).keys())
    fix_names = ", ".join(_plain_sub_name(sid).lower() for sid in applied[:3])

    headline = (
        f"Making these changes could lower your drag score from **{base_s}** down to **{proj_s} out of 100** "
        f"(an improvement of **{drop} points**)."
    )
    what_matters = f"Focus change tested: {fix_names or 'your selected listing fixes'}."
    if synergy >= 0.5:
        what_matters += (
            f" Doing them together gives you an extra **{round(synergy)}-point bonus** because they stop reinforcing each other."
        )
    do_first = _plain_sub_action(applied[0]) if applied else None
    return _pack_focus(
        step_label="Focus Mode · Before vs. After Your Fix",
        headline=headline,
        what_matters_most=what_matters,
        do_this_first=do_first,
        next_step_prompt="Want to test a different fix or see what this improvement could be worth in dollars?",
        detail_level=detail_level,
    )


def _render_optimize_fix_plan(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    bundle = res.get("optimal_bundle")
    if not isinstance(bundle, dict):
        return _pack_focus(
            step_label="Focus Mode · Best First Fix",
            headline="No urgent fixes found within your current effort budget.",
            what_matters_most="Either your checked areas are already healthy, or we need a few more listing details first.",
            one_question_right_now="Want to share one quick number (like how your price compares to nearby homes) to double-check?",
            detail_level=detail_level,
        )

    base_s = round(float(bundle.get("baseline_nis") or 0.0))
    proj_s = round(float(bundle.get("projected_nis") or 0.0))
    drop = round(float(bundle.get("exact_delta_nis") or 0.0))
    sids = list(bundle.get("subfactors") or [])
    first_names = " + ".join(_plain_sub_name(s).lower() for s in sids[:2])
    synergy = float(bundle.get("synergy_bonus") or 0.0)

    headline = (
        f"Your highest-impact move right now drops your drag score from **{base_s}** to **{proj_s} out of 100** "
        f"(**-{drop} points**)."
    )
    what_matters = f"Best move for the least work: focus on **{first_names}**."
    if synergy >= 0.5:
        what_matters += " Fixing these together unlocks an extra boost compared to doing them separately."
    do_first = _plain_sub_action(sids[0]) if sids else None
    return _pack_focus(
        step_label="Focus Mode · Your Best First Move",
        headline=headline,
        what_matters_most=what_matters,
        do_this_first=do_first,
        next_step_prompt="Ready to see what happens if something goes wrong next month, or estimate the dollar upside?",
        detail_level=detail_level,
    )


def _render_stress_test(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    scenarios = res.get("scenarios") or []
    if not scenarios:
        return _pack_focus(
            step_label="Focus Mode · Biggest Watch-Out",
            headline="No downside stress scenarios could be run yet.",
            what_matters_most="Add at least one listing detail first so we can spot what would hurt most.",
            detail_level=detail_level,
        )
    worst = max(scenarios, key=lambda scen: float(scen.get("delta_nis") or 0.0))
    delta = round(float(worst.get("delta_nis") or 0.0))
    stressed = round(float(worst.get("stressed_nis") or 0.0))
    label = _plain_shock_label(str(worst.get("id") or ""), str(worst.get("label") or ""))
    headline = f"Your biggest watch-out: **{label}** would push your drag score up by **+{delta} points** (to **{stressed} out of 100**)."
    what_matters = "Protecting against this single risk matters more than worrying about minor tweaks right now."
    return _pack_focus(
        step_label="Focus Mode · Your #1 Risk to Guard Against",
        headline=headline,
        what_matters_most=what_matters,
        next_step_prompt="Want to see the best quick fix to build a safety cushion right now?",
        detail_level=detail_level,
    )


def _render_compare(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    la = res.get("summary_a") or res.get("listing_a") or {}
    lb = res.get("summary_b") or res.get("listing_b") or {}
    name_a = str(res.get("label_a") or la.get("label") or "Listing A")
    name_b = str(res.get("label_b") or lb.get("label") or "Listing B")
    sa = la.get("nis")
    sb = lb.get("nis")
    if sa is None or sb is None:
        return _pack_focus(
            step_label="Focus Mode · Side-by-Side Comparison",
            headline="I need at least one detail for both listings before I can compare them.",
            what_matters_most="Share a link or a few numbers for the missing listing to continue.",
            detail_level=detail_level,
        )
    sa_i, sb_i = round(float(sa)), round(float(sb))
    winner = name_a if float(sa) < float(sb) else name_b
    gap = abs(sa_i - sb_i)
    if gap == 0:
        headline = f"**{name_a}** and **{name_b}** are tied at **{sa_i} out of 100** (lower is better)."
    else:
        headline = f"**{winner}** is in better shape by **{gap} points** ({name_a}: **{sa_i}/100** vs. {name_b}: **{sb_i}/100**; lower is better)."

    diffs = res.get("pillar_shapley_diffs") or res.get("pillar_attribution_diff") or []
    top_diff = (
        max(
            diffs,
            key=lambda d: abs(float(d.get("delta_shapley_b_minus_a", d.get("delta_shapley", 0.0)) or 0.0)),
        )
        if diffs
        else None
    )
    if top_diff:
        pname = _plain_pillar_name(str(top_diff.get("pillar_id") or ""))
        what_matters = f"The biggest difference between the two is **{pname.lower()}**."
    else:
        what_matters = "Both listings score very similarly across the areas we checked."
    return _pack_focus(
        step_label="Focus Mode · Which Listing Is Stronger?",
        headline=headline,
        what_matters_most=what_matters,
        next_step_prompt="Want to focus on the #1 fix for the weaker listing right now?",
        detail_level=detail_level,
    )


def _render_revenue_at_risk(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    rec = res.get("fix_bundle_recovery_envelope") or []
    by_name = {str(x.get("scenario")): x for x in rec if isinstance(x, dict)}
    cons = by_name.get("conservative") or {}
    base = by_name.get("base") or {}
    up = by_name.get("upside") or {}

    base_mo = round(float(base.get("monthly_usd") or 0.0))
    cons_yr = round(float(cons.get("annual_usd") or 0.0))
    up_yr = round(float(up.get("annual_usd") or 0.0))
    payback = base.get("payback_months")

    headline = (
        f"Fixing your top issues could realistically be worth around **${base_mo:,}/month** "
        f"(roughly **${cons_yr:,} to ${up_yr:,}/year** in scenario estimates)."
    )
    what_matters = (
        "These numbers are transparent 'what-if' estimates based on your own revenue figures — not a guaranteed Airbnb forecast."
    )
    if payback is not None:
        what_matters += f" At the middle estimate, your fix cost would pay back in about **{payback} months**."

    bundle = (res.get("nis_context") or {}).get("fix_bundle") or {}
    sids = list(bundle.get("subfactors") or [])
    do_first = _plain_sub_action(sids[0]) if sids else None
    return _pack_focus(
        step_label="Focus Mode · What Fixing This Could Be Worth",
        headline=headline,
        what_matters_most=what_matters,
        do_this_first=do_first,
        next_step_prompt="Want to walk through that #1 fix step by step?",
        detail_level=detail_level,
    )


def _render_playbook(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    ev = res.get("evaluation") or {}
    label = str(res.get("listing_label") or "Your Airbnb listing")
    score_line = _plain_score_line(
        ev.get("nis"),
        ev.get("nis_min"),
        ev.get("nis_max"),
        ev.get("weighted_data_coverage_pct"),
    )
    headline = f"**{label}** — {score_line}"
    what_matters, do_first, _ = _top_bottleneck_summary(ev)

    opt = (res.get("optimal_fix_plan") or {}).get("optimal_bundle")
    if isinstance(opt, dict) and opt.get("subfactors"):
        sid0 = str(opt["subfactors"][0])
        drop = round(float(opt.get("exact_delta_nis") or 0.0))
        do_first = f"{_plain_sub_action(sid0)} (Could lower your drag score by about **{drop} points**.)"

    evoi = res.get("next_measurements_evoi") or []
    one_q: str | None = None
    next_prompt: str | None = None
    if evoi:
        sid = str(evoi[0].get("subfactor_id") or "")
        one_q = f"One number that will sharpen this check the most: {_plain_sub_question(sid)}"
    else:
        next_prompt = "Reply 'show my biggest risk' or 'show full breakdown' whenever you are ready."

    extra: list[str] = []
    if detail_level == "full":
        ws = res.get("worst_shock_scenario")
        if isinstance(ws, dict):
            s_lbl = _plain_shock_label(str(ws.get("id") or ""), str(ws.get("label") or ""))
            extra.append(
                f"**Biggest watch-out:** {s_lbl} (+{round(float(ws.get('delta_nis') or 0.0))} drag points)."
            )
    return _pack_focus(
        step_label="Focus Mode · Your Listing Action Plan",
        headline=headline,
        what_matters_most=what_matters,
        do_this_first=do_first,
        one_question_right_now=one_q,
        next_step_prompt=next_prompt,
        detail_level=detail_level,
        extra_lines=extra,
    )


def _render_portfolio(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    summary = res.get("summary") or {}
    listings = res.get("listings") or []
    total = int(summary.get("listing_count") or summary.get("total_listings") or len(listings))
    avg = summary.get("mean_nis")
    if not listings:
        return _pack_focus(
            step_label="Focus Mode · Portfolio Check",
            headline="No listings were scored in this portfolio run.",
            what_matters_most="Add at least one listing row with a few numbers to start.",
            detail_level=detail_level,
        )
    worst = listings[0]
    w_name = str(worst.get("listing_name") or worst.get("listing_id") or "Your top priority listing")
    w_nis = round(float(worst.get("nis") or 0.0))
    avg_txt = f" (portfolio average: **{round(float(avg))}/100**)" if avg is not None else ""
    headline = f"Checked **{total} listings**{avg_txt}. Start with **{w_name}** (**{w_nis} out of 100** — highest drag)."
    what_matters = "Fixing your single highest-drag property first gives the fastest payoff before touching healthier listings."
    top_fix = str(worst.get("top_fix") or "")
    do_first = _plain_sub_action(top_fix) if top_fix in SUBFACTOR_PLAIN else f"Audit {w_name} first and fix its top blocker."
    return _pack_focus(
        step_label="Focus Mode · Which Property to Fix First",
        headline=headline,
        what_matters_most=what_matters,
        do_this_first=do_first,
        next_step_prompt=f"Reply 'open {w_name}' to walk through its fixes one step at a time.",
        detail_level=detail_level,
    )


def _render_calibrate(res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    improved = bool(res.get("improved"))
    n_rec = int(res.get("record_count") or 0)
    headline = (
        f"Custom scoring weights tuned across **{n_rec} of your listings**."
        if improved
        else f"Checked **{n_rec} listings** — the standard Revande weights already fit your portfolio best."
    )
    what_matters = (
        "Your custom weights are ready to use on future listing checks."
        if improved
        else "Keeping the standard weights avoids overfitting to a small sample."
    )
    return _pack_focus(
        step_label="Focus Mode · Custom Portfolio Weights",
        headline=headline,
        what_matters_most=what_matters,
        next_step_prompt="Want to re-score your top priority listing with these weights?",
        detail_level=detail_level,
    )


def _render_spec_or_verify(tool_name: str, res: Mapping[str, Any], detail_level: str) -> dict[str, Any]:
    if tool_name == "nis_verify_spec":
        passed = int(res.get("invariants_passed") or 0)
        headline = f"Everything checks out — all **{passed} open-source accuracy checks passed**."
        what_matters = "Your Revande listing scorer is intact and giving consistent 0-to-100 results."
    else:
        headline = "Revande checks 6 core areas of your Airbnb listing on a 0-to-100 drag scale (lower is better)."
        what_matters = (
            "The 6 areas are: pricing, how easily guests book, calendar rules, photos and details, "
            "ratings and reviews, and upcoming bookings."
        )
    return _pack_focus(
        step_label="Focus Mode · How the Check Works",
        headline=headline,
        what_matters_most=what_matters,
        next_step_prompt="Share your Airbnb listing link or reply 'start quiz' to check your listing.",
        detail_level=detail_level,
    )


def render_error_focus(error_message: str) -> dict[str, Any]:
    """Render a plain-English Focus Mode recovery card when a tool call raises an error."""
    clean = str(error_message or "Something went wrong with that request.").strip()
    # Strip raw python exception prefixes or snake_case names if present
    clean = re.sub(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+){2,}\b", "that setting", clean)
    return _pack_focus(
        step_label="Focus Mode · Quick Adjustment Needed",
        headline="I could not finish that step with the details provided.",
        what_matters_most=clean,
        one_question_right_now="Can you double-check that detail or share it in plain English so we can keep going?",
        detail_level="focus",
    )


def attach_focus_mode(
    tool_name: str,
    result: dict[str, Any],
    arguments: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Attach canonical `plain_english` and `focus_mode` fields to any MCP tool result dict."""
    if isinstance(result.get("focus_mode"), dict) and isinstance(result.get("plain_english"), str):
        return dict(result)
    args = arguments or {}
    detail_level = str(args.get("detail_level") or "focus").strip().lower()
    if detail_level not in {"focus", "full"}:
        detail_level = "focus"

    if tool_name == "nis_audit_intake":
        fm = _render_intake(result, detail_level)
    elif tool_name == "nis_scrape_and_score_listing":
        fm = _render_scrape_and_score(result, detail_level)
    elif tool_name == "nis_score_quick_quiz":
        fm = _render_quick_quiz(result, detail_level)
    elif tool_name in {"nis_score_listing", "nis_explain_listing"}:
        fm = _render_score_or_explain(result, detail_level)
    elif tool_name == "nis_simulate_fixes":
        fm = _render_simulate_fixes(result, detail_level)
    elif tool_name == "nis_optimize_fix_plan":
        fm = _render_optimize_fix_plan(result, detail_level)
    elif tool_name == "nis_stress_test_listing":
        fm = _render_stress_test(result, detail_level)
    elif tool_name == "nis_compare_listings":
        fm = _render_compare(result, detail_level)
    elif tool_name == "nis_estimate_revenue_at_risk":
        fm = _render_revenue_at_risk(result, detail_level)
    elif tool_name == "nis_diagnose_listing_playbook":
        fm = _render_playbook(result, detail_level)
    elif tool_name == "nis_score_portfolio":
        fm = _render_portfolio(result, detail_level)
    elif tool_name == "nis_calibrate_weights":
        fm = _render_calibrate(result, detail_level)
    else:
        fm = _render_spec_or_verify(tool_name, result, detail_level)

    enriched = dict(result)
    enriched["plain_english"] = fm["plain_english"]
    enriched["focus_mode"] = fm
    return enriched
