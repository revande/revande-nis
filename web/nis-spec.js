/* Auto-generated from spec/nis_v1_spec.json — DO NOT EDIT BY HAND. */
/* spec_sha256: dbddec8c9fc6fc6679fc332b676d37d3adf670f206af1821b44433312dc73c80 */
window.REVANDE_NIS_SPEC_SHA256 = "dbddec8c9fc6fc6679fc332b676d37d3adf670f206af1821b44433312dc73c80";
window.REVANDE_NIS_SPEC = {
  "schema": "revande_nis_spec.v1",
  "version": "1.0.0",
  "name": "Revande Negative Impact Score (NIS)",
  "license": "MIT",
  "disclaimer": "The Revande Negative Impact Score (NIS) is Revande's independent open-source diagnostic model, not Airbnb's internal ranking algorithm. Default weights are transparent practitioner priors designed for operational diagnosis and are configurable or calibratable to your own portfolio data.",
  "scale": {
    "min": 0.0,
    "max": 100.0,
    "direction": "higher_means_greater_negative_impact"
  },
  "severity_bands": [
    {
      "id": "low",
      "label": "Low Negative Impact",
      "min": 0.0,
      "max": 25.0,
      "summary": "Core commercial fundamentals are healthy; focus on incremental pacing and seasonal tuning."
    },
    {
      "id": "moderate",
      "label": "Moderate Negative Impact",
      "min": 25.0,
      "max": 50.0,
      "summary": "Measurable drag on visibility, conversion, or RevPAR; targeted quick wins can recover lost demand."
    },
    {
      "id": "elevated",
      "label": "Elevated Negative Impact",
      "min": 50.0,
      "max": 75.0,
      "summary": "Material friction across one or more commercial pillars is actively suppressing revenue performance."
    },
    {
      "id": "critical",
      "label": "Critical Negative Impact",
      "min": 75.0,
      "max": 100.01,
      "summary": "Severe structural or compounding blockers are likely costing substantial visibility, bookings, or net revenue."
    }
  ],
  "aggregation": {
    "subfactor_bottleneck_p": 4.0,
    "subfactor_bottleneck_lambda": 0.35,
    "bottleneck_p": 4.0,
    "bottleneck_lambda": 0.42,
    "compound_threshold": 35.0,
    "compound_traps": [
      {
        "id": "visibility_conversion_spiral",
        "label": "Pricing-Conversion Friction Spiral",
        "pillars": [
          "pricing_competitiveness",
          "booking_conversion"
        ],
        "gamma": 0.14,
        "explanation": "Uncompetitive pricing combined with weak booking conversion compounds demand drag: fewer guests click through and fewer clicks convert."
      },
      {
        "id": "pricing_revenue_leakage",
        "label": "Pricing-Revenue Yield Leakage",
        "pillars": [
          "pricing_competitiveness",
          "revenue_performance"
        ],
        "gamma": 0.12,
        "explanation": "Pricing miscalibration (either underpricing early sellouts or overpricing stalled nights) combined with below-market RevPAR compounds total revenue loss."
      },
      {
        "id": "calendar_revenue_orphan_leak",
        "label": "Calendar-Revenue Orphan Leak",
        "pillars": [
          "calendar_restrictions",
          "revenue_performance"
        ],
        "gamma": 0.12,
        "explanation": "Restrictive calendar rules paired with lagging RevPAR or forward pace trap sellable nights behind unbookable gaps and hidden search eligibility."
      },
      {
        "id": "trust_quality_deficit",
        "label": "Trust-Quality Perception Deficit",
        "pillars": [
          "guest_satisfaction",
          "listing_quality"
        ],
        "gamma": 0.12,
        "explanation": "Weak review ratings combined with listing presentation or amenity gaps reinforce buyer hesitation before inquiry or checkout."
      }
    ]
  },
  "market_profiles": {
    "default": {
      "label": "Balanced Short-Term Rental (Default Prior)",
      "description": "Balanced practitioner priors across pricing, conversion, calendar flexibility, listing presentation, guest trust, and revenue pace.",
      "weights": {
        "pricing_competitiveness": 0.24,
        "booking_conversion": 0.2,
        "calendar_restrictions": 0.16,
        "listing_quality": 0.14,
        "guest_satisfaction": 0.14,
        "revenue_performance": 0.12
      }
    },
    "urban_short_stay": {
      "label": "Urban / High-Turnover Short Stay",
      "description": "Higher sensitivity to calendar flexibility, instant conversion speed, and fee friction on 1-3 night stays.",
      "weights": {
        "pricing_competitiveness": 0.24,
        "booking_conversion": 0.22,
        "calendar_restrictions": 0.2,
        "listing_quality": 0.12,
        "guest_satisfaction": 0.12,
        "revenue_performance": 0.1
      }
    },
    "resort_seasonal": {
      "label": "Seasonal Vacation / Resort Market",
      "description": "Higher emphasis on pricing competitiveness, forward pace / RevPAR capture, and open booking windows for peak seasons.",
      "weights": {
        "pricing_competitiveness": 0.26,
        "booking_conversion": 0.16,
        "calendar_restrictions": 0.16,
        "listing_quality": 0.13,
        "guest_satisfaction": 0.13,
        "revenue_performance": 0.16
      }
    },
    "luxury_villa": {
      "label": "Luxury / High-ADR Whole Home",
      "description": "Higher weight on visual listing quality, guest satisfaction trust signals, and competitive ADR positioning.",
      "weights": {
        "pricing_competitiveness": 0.22,
        "booking_conversion": 0.16,
        "calendar_restrictions": 0.12,
        "listing_quality": 0.2,
        "guest_satisfaction": 0.18,
        "revenue_performance": 0.12
      }
    }
  },
  "pillars": [
    {
      "id": "pricing_competitiveness",
      "name": "Pricing Competitiveness",
      "short_name": "Pricing",
      "impact_channels": [
        "visibility",
        "conversion",
        "revenue"
      ],
      "description": "Measures whether nightly rates, guest-facing fees, and dynamic pricing cadence create either overpricing drag or early-sellout underpricing leakage relative to comparable listings.",
      "subfactors": [
        {
          "id": "adr_vs_comp_pct",
          "name": "ADR Difference vs Comparable Set (%)",
          "quick_mode": true,
          "weight": 0.35,
          "unit": "%",
          "direction": "bidirectional",
          "healthy_target": 0.0,
          "min_valid": -80.0,
          "max_valid": 150.0,
          "effort_tier": "quick_win",
          "help": "Percentage difference between your average nightly rate and comparable listings: (Your ADR - Comp Median ADR) / Comp Median ADR * 100. Both large positive values (overpriced) and large negative values (underpriced) create negative revenue impact.",
          "breakpoints": [
            [
              -50.0,
              95.0
            ],
            [
              -35.0,
              72.0
            ],
            [
              -22.0,
              38.0
            ],
            [
              -12.0,
              14.0
            ],
            [
              -5.0,
              0.0
            ],
            [
              0.0,
              0.0
            ],
            [
              8.0,
              12.0
            ],
            [
              18.0,
              42.0
            ],
            [
              30.0,
              76.0
            ],
            [
              45.0,
              100.0
            ]
          ],
          "recommendation": "Re-anchor base and weekend rates against true same-bedroom, same-tier comps; cut overpriced stalled dates or step up rates 5-10% on dates filling far ahead of market."
        },
        {
          "id": "cleaning_fee_share_pct",
          "name": "Cleaning & Non-Refundable Fee Share (%)",
          "quick_mode": false,
          "weight": 0.25,
          "unit": "%",
          "direction": "higher_is_worse",
          "healthy_target": 10.0,
          "min_valid": 0.0,
          "max_valid": 80.0,
          "effort_tier": "quick_win",
          "help": "Cleaning plus fixed guest-facing fees divided by typical stay subtotal (%). High fee ratios inflate total checkout price on short stays.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              10.0,
              0.0
            ],
            [
              18.0,
              25.0
            ],
            [
              28.0,
              60.0
            ],
            [
              40.0,
              100.0
            ]
          ],
          "recommendation": "Shift excess fixed cleaning fee into the nightly rate or calibrate short-stay pricing so total checkout price stays competitive with nearby comps."
        },
        {
          "id": "early_sellout_underpricing_gap_days",
          "name": "Early Sellout Lead-Time Gap (Days)",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "days",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 180.0,
          "effort_tier": "quick_win",
          "help": "How many days earlier than the market median booking window your upcoming peak/weekend dates sell out. Selling far ahead of market signals underpricing.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              14.0,
              20.0
            ],
            [
              30.0,
              52.0
            ],
            [
              60.0,
              95.0
            ],
            [
              90.0,
              100.0
            ]
          ],
          "recommendation": "Add far-out premiums for dates 45-120 days ahead and lift event/weekend ceilings so high-demand dates do not sell out at ordinary rates."
        },
        {
          "id": "dynamic_pricing_freshness_days",
          "name": "Days Since Last Rate Calibration",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "days",
          "direction": "higher_is_worse",
          "healthy_target": 7.0,
          "min_valid": 0.0,
          "max_valid": 365.0,
          "effort_tier": "operational",
          "help": "Days since nightly rates were actively adjusted for local demand, events, or pacing.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              7.0,
              0.0
            ],
            [
              30.0,
              25.0
            ],
            [
              90.0,
              65.0
            ],
            [
              180.0,
              100.0
            ]
          ],
          "recommendation": "Establish a weekly pacing review or active dynamic pricing sync with verified minimum, base, and event overrides."
        }
      ]
    },
    {
      "id": "booking_conversion",
      "name": "Booking Conversion",
      "short_name": "Conversion",
      "impact_channels": [
        "conversion",
        "visibility"
      ],
      "description": "Measures friction between listing views/inquiries and confirmed reservations, including conversion efficiency, response speed, booking mode friction, and host cancellations.",
      "subfactors": [
        {
          "id": "conversion_rate_vs_market_ratio",
          "name": "Listing Conversion Rate / Market Benchmark",
          "quick_mode": true,
          "weight": 0.35,
          "unit": "ratio",
          "direction": "lower_is_worse",
          "healthy_target": 1.0,
          "min_valid": 0.0,
          "max_valid": 3.0,
          "effort_tier": "operational",
          "help": "Your view-to-booking (or inquiry-to-booking) conversion rate divided by similar-listing benchmark (1.0 = on par with market, 0.5 = half of market conversion).",
          "breakpoints": [
            [
              0.2,
              100.0
            ],
            [
              0.4,
              84.0
            ],
            [
              0.65,
              52.0
            ],
            [
              0.85,
              20.0
            ],
            [
              1.0,
              0.0
            ]
          ],
          "recommendation": "Audit total-price sticker shock, first-five photo alignment, house rules clarity, and cancellation policy competitiveness against top-converting comps."
        },
        {
          "id": "response_time_hours",
          "name": "Median Host Response Time (Hours)",
          "quick_mode": false,
          "weight": 0.25,
          "unit": "hours",
          "direction": "higher_is_worse",
          "healthy_target": 0.5,
          "min_valid": 0.0,
          "max_valid": 72.0,
          "effort_tier": "quick_win",
          "help": "Typical hours taken to reply to pre-booking guest inquiries.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              0.5,
              0.0
            ],
            [
              2.0,
              18.0
            ],
            [
              6.0,
              48.0
            ],
            [
              12.0,
              76.0
            ],
            [
              24.0,
              100.0
            ]
          ],
          "recommendation": "Enable saved quick-replies, mobile push routing, or team inbox coverage to keep pre-booking responses under 30-60 minutes."
        },
        {
          "id": "instant_book_friction",
          "name": "Booking Approval Friction Tier (0-2)",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "tier",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 2.0,
          "effort_tier": "quick_win",
          "help": "0 = Instant Book enabled; 1 = Request-to-Book with fast approval; 2 = Strict Request-to-Book with slow manual screening.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              1.0,
              38.0
            ],
            [
              2.0,
              75.0
            ]
          ],
          "recommendation": "Test enabling Instant Book with pre-booking guest requirements (verified ID, positive track record) to remove checkout delay."
        },
        {
          "id": "host_cancellation_rate_pct",
          "name": "Host-Initiated Cancellation Rate (%)",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "%",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 30.0,
          "effort_tier": "operational",
          "help": "Percentage of confirmed reservations canceled by the host over the trailing 12 months.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              1.0,
              28.0
            ],
            [
              3.0,
              68.0
            ],
            [
              6.0,
              100.0
            ]
          ],
          "recommendation": "Eliminate double-bookings with real-time iCal/PMS channel sync and strict owner-block workflows so host cancellations stay at 0%."
        }
      ]
    },
    {
      "id": "calendar_restrictions",
      "name": "Calendar Restrictions",
      "short_name": "Calendar",
      "impact_channels": [
        "visibility",
        "revenue"
      ],
      "description": "Measures availability rules that silently filter a listing out of guest search results or leave unbookable orphan nights stranded on the calendar.",
      "subfactors": [
        {
          "id": "min_stay_excess_nights",
          "name": "Minimum Stay Above Market Typical Stay (Nights)",
          "quick_mode": true,
          "weight": 0.35,
          "unit": "nights",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 30.0,
          "effort_tier": "quick_win",
          "help": "How many nights higher your minimum stay requirement is compared to the typical booked stay length in your market (0 if aligned or more flexible).",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              1.0,
              22.0
            ],
            [
              2.0,
              52.0
            ],
            [
              4.0,
              85.0
            ],
            [
              6.0,
              100.0
            ]
          ],
          "recommendation": "Align default minimum stay with market demand and configure dynamic step-down rules for last-minute and midweek windows."
        },
        {
          "id": "orphan_gap_nights_pct",
          "name": "Unbookable Orphan Gap Nights (% of Open 60d)",
          "quick_mode": false,
          "weight": 0.25,
          "unit": "%",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 100.0,
          "effort_tier": "quick_win",
          "help": "Percentage of available nights over the next 60 days trapped in gaps shorter than your minimum-stay rule.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              5.0,
              22.0
            ],
            [
              12.0,
              55.0
            ],
            [
              25.0,
              100.0
            ]
          ],
          "recommendation": "Enable orphan-gap minimum-stay overrides (automatically dropping min-stay to match gap length) so stranded 1-2 night pockets become bookable."
        },
        {
          "id": "advance_notice_days",
          "name": "Advance Notice Cutoff (Days)",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "days",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 30.0,
          "effort_tier": "quick_win",
          "help": "Minimum days required between booking and check-in (0 = same-day allowed with cutoff hour).",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              1.0,
              12.0
            ],
            [
              2.0,
              32.0
            ],
            [
              3.0,
              55.0
            ],
            [
              7.0,
              95.0
            ],
            [
              14.0,
              100.0
            ]
          ],
          "recommendation": "Shorten advance notice to same-day (with a morning/noon cutoff) or 1 day by coordinating cleaner readiness buffers."
        },
        {
          "id": "booking_window_months",
          "name": "Open Forward Booking Window (Months)",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "months",
          "direction": "lower_is_worse",
          "healthy_target": 9.0,
          "min_valid": 0.0,
          "max_valid": 24.0,
          "effort_tier": "quick_win",
          "help": "How many months ahead guests can currently search and book your calendar.",
          "breakpoints": [
            [
              0.5,
              100.0
            ],
            [
              1.0,
              82.0
            ],
            [
              3.0,
              45.0
            ],
            [
              6.0,
              15.0
            ],
            [
              9.0,
              0.0
            ]
          ],
          "recommendation": "Open your calendar 9-12 months ahead paired with far-out pricing premiums so early planners see your listing without buying cheap."
        }
      ]
    },
    {
      "id": "listing_quality",
      "name": "Listing Quality",
      "short_name": "Quality",
      "impact_channels": [
        "visibility",
        "conversion"
      ],
      "description": "Measures visual click-through magnetism, photo depth, comp-set amenity coverage, and clarity of listing title and details.",
      "subfactors": [
        {
          "id": "photo_quality_gap_score",
          "name": "Cover & Top-5 Photo Quality Gap (0-100)",
          "quick_mode": true,
          "weight": 0.35,
          "unit": "pts",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 100.0,
          "effort_tier": "structural",
          "help": "Self-audit or specialist score of how far your cover image and first 5 photos trail top-performing comps (0 = crisp pro hero & full story, 100 = dark/cluttered/misframed).",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              25.0,
              22.0
            ],
            [
              50.0,
              50.0
            ],
            [
              75.0,
              78.0
            ],
            [
              100.0,
              100.0
            ]
          ],
          "recommendation": "Lead with your highest-desire hero image in natural daylight, straighten verticals, and structure the first 5 photos to answer layout and standout amenity questions immediately."
        },
        {
          "id": "missing_core_amenities_count",
          "name": "Missing Market-Core Amenities (Count)",
          "quick_mode": false,
          "weight": 0.25,
          "unit": "count",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 15.0,
          "effort_tier": "structural",
          "help": "Number of high-frequency search-filter amenities (e.g., fast Wi-Fi, AC, dedicated workspace, parking, washer/dryer, pool/hot tub where market-standard) missing or unchecked.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              1.0,
              22.0
            ],
            [
              2.0,
              48.0
            ],
            [
              3.0,
              72.0
            ],
            [
              5.0,
              100.0
            ]
          ],
          "recommendation": "First verify every amenity you already have is checked in Airbnb's structured amenity list, then prioritize high-ROI missing filters present in top-quartile comps."
        },
        {
          "id": "photo_count",
          "name": "Total Listing Photos (Count)",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "photos",
          "direction": "lower_is_worse",
          "healthy_target": 25.0,
          "min_valid": 0.0,
          "max_valid": 100.0,
          "effort_tier": "operational",
          "help": "Total active photos covering every bedroom, bathroom, kitchen, exterior, parking, and standout feature.",
          "breakpoints": [
            [
              4.0,
              100.0
            ],
            [
              7.0,
              75.0
            ],
            [
              12.0,
              42.0
            ],
            [
              18.0,
              15.0
            ],
            [
              25.0,
              0.0
            ]
          ],
          "recommendation": "Capture complete, well-lit room-by-room coverage (typically 20-35 non-redundant images) with descriptive captions."
        },
        {
          "id": "listing_copy_completeness_pct",
          "name": "Title & Description Completeness (%)",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "%",
          "direction": "lower_is_worse",
          "healthy_target": 95.0,
          "min_valid": 0.0,
          "max_valid": 100.0,
          "effort_tier": "quick_win",
          "help": "Completeness and scannability of title, sleeping arrangements, check-in details, parking, and neighborhood proximity.",
          "breakpoints": [
            [
              35.0,
              100.0
            ],
            [
              60.0,
              52.0
            ],
            [
              80.0,
              20.0
            ],
            [
              95.0,
              0.0
            ]
          ],
          "recommendation": "Rewrite title around concrete guest benefit + standout feature and complete structured space, sleeping, and neighborhood fields to eliminate pre-booking uncertainty."
        }
      ]
    },
    {
      "id": "guest_satisfaction",
      "name": "Guest Satisfaction",
      "short_name": "Satisfaction",
      "impact_channels": [
        "visibility",
        "conversion"
      ],
      "description": "Measures guest trust and expectation alignment through overall rating cliffs, weakest sub-rating category, recent low-star velocity, and review depth.",
      "subfactors": [
        {
          "id": "overall_rating",
          "name": "Overall Star Rating (1.0-5.0)",
          "quick_mode": true,
          "weight": 0.4,
          "unit": "stars",
          "direction": "lower_is_worse",
          "healthy_target": 4.92,
          "min_valid": 1.0,
          "max_valid": 5.0,
          "effort_tier": "operational",
          "help": "Overall public star rating. Small drops below 4.80 and 4.70 disproportionately affect guest trust and booking hesitation.",
          "breakpoints": [
            [
              4.25,
              100.0
            ],
            [
              4.5,
              80.0
            ],
            [
              4.65,
              55.0
            ],
            [
              4.75,
              30.0
            ],
            [
              4.85,
              12.0
            ],
            [
              4.92,
              0.0
            ]
          ],
          "recommendation": "Audit the last 10 guest reviews for recurring operational defects, institute post-check-in day-1 check-in messages, and close expectation gaps in listing copy."
        },
        {
          "id": "lowest_subrating",
          "name": "Lowest Category Sub-Rating (1.0-5.0)",
          "quick_mode": false,
          "weight": 0.25,
          "unit": "stars",
          "direction": "lower_is_worse",
          "healthy_target": 4.9,
          "min_valid": 1.0,
          "max_valid": 5.0,
          "effort_tier": "operational",
          "help": "The lowest score among Cleanliness, Accuracy, Check-in, Communication, Location, and Value.",
          "breakpoints": [
            [
              4.15,
              100.0
            ],
            [
              4.4,
              78.0
            ],
            [
              4.6,
              48.0
            ],
            [
              4.75,
              20.0
            ],
            [
              4.9,
              0.0
            ]
          ],
          "recommendation": "Fix the single lagging sub-category directly (e.g., turnover photo checklist for Cleanliness, accurate stairs/noise disclosures for Accuracy, smart-lock backup for Check-in)."
        },
        {
          "id": "recent_low_review_count_90d",
          "name": "Low Reviews (<=3 Stars) in Last 90 Days",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "reviews",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": 0.0,
          "max_valid": 20.0,
          "effort_tier": "operational",
          "help": "Number of 1-3 star reviews received within the past 90 days (recency hurts conversion even when lifetime rating looks high).",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              1.0,
              38.0
            ],
            [
              2.0,
              72.0
            ],
            [
              3.0,
              100.0
            ]
          ],
          "recommendation": "Resolve the root operational issue immediately and post calm, factual public responses confirming the fix for prospective guests."
        },
        {
          "id": "total_review_count",
          "name": "Total Public Reviews (Count)",
          "quick_mode": false,
          "weight": 0.15,
          "unit": "reviews",
          "direction": "lower_is_worse",
          "healthy_target": 30.0,
          "min_valid": 0.0,
          "max_valid": 1000.0,
          "effort_tier": "structural",
          "help": "Total review count providing social proof (cold-start listings with <10 reviews face higher booking skepticism).",
          "breakpoints": [
            [
              0.0,
              85.0
            ],
            [
              3.0,
              58.0
            ],
            [
              8.0,
              30.0
            ],
            [
              15.0,
              12.0
            ],
            [
              30.0,
              0.0
            ]
          ],
          "recommendation": "Use launch-phase competitive pricing and proactive checkout follow-ups (without violating review policies) to build social proof past 15-30 reviews."
        }
      ]
    },
    {
      "id": "revenue_performance",
      "name": "Revenue Performance",
      "short_name": "Revenue",
      "impact_channels": [
        "revenue"
      ],
      "description": "Measures commercial outcome health via RevPAR index against market comps, forward 30/60-day booking pace lag, and weekend premium capture.",
      "subfactors": [
        {
          "id": "revpar_index_pct",
          "name": "RevPAR Index vs Comparable Market (%)",
          "quick_mode": true,
          "weight": 0.4,
          "unit": "%",
          "direction": "lower_is_worse",
          "healthy_target": 105.0,
          "min_valid": 0.0,
          "max_valid": 300.0,
          "effort_tier": "operational",
          "help": "Your trailing 90-day RevPAR divided by comparable market RevPAR, expressed as a percentage (100% = matching market RevPAR; combines ADR and occupancy).",
          "breakpoints": [
            [
              50.0,
              100.0
            ],
            [
              70.0,
              68.0
            ],
            [
              85.0,
              36.0
            ],
            [
              95.0,
              14.0
            ],
            [
              105.0,
              0.0
            ]
          ],
          "recommendation": "Decompose RevPAR gap into ADR vs occupancy: if occupancy leads market while ADR trails, raise peak/far-out rates; if occupancy lags, inspect visibility, price, and min-stay rules."
        },
        {
          "id": "forward_30d_pace_gap_pct",
          "name": "Next-30-Day Occupancy Lag vs Market (pp)",
          "quick_mode": false,
          "weight": 0.25,
          "unit": "pp",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": -50.0,
          "max_valid": 100.0,
          "effort_tier": "quick_win",
          "help": "Market 30-day occupancy minus your 30-day occupancy in percentage points (enter 0 or negative if you are pacing at or ahead of market).",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              10.0,
              24.0
            ],
            [
              20.0,
              55.0
            ],
            [
              35.0,
              95.0
            ],
            [
              45.0,
              100.0
            ]
          ],
          "recommendation": "Deploy targeted last-minute discounts and shorten minimum-stay requirements on unsold dates inside the next 14-30 days."
        },
        {
          "id": "forward_60d_pace_gap_pct",
          "name": "Next-60-Day Occupancy Lag vs Market (pp)",
          "quick_mode": false,
          "weight": 0.2,
          "unit": "pp",
          "direction": "higher_is_worse",
          "healthy_target": 0.0,
          "min_valid": -50.0,
          "max_valid": 100.0,
          "effort_tier": "operational",
          "help": "Market 60-day occupancy minus your 60-day occupancy in percentage points.",
          "breakpoints": [
            [
              0.0,
              0.0
            ],
            [
              10.0,
              20.0
            ],
            [
              20.0,
              48.0
            ],
            [
              35.0,
              90.0
            ],
            [
              50.0,
              100.0
            ]
          ],
          "recommendation": "Review mid-horizon demand events, comp-set pricing, and 31-60 day min-stay rules before unsold nights compress into last-minute discounting."
        },
        {
          "id": "weekend_adr_capture_ratio",
          "name": "Weekend / Weekday ADR Ratio",
          "quick_mode": false,
          "weight": 0.15,
          "unit": "ratio",
          "direction": "lower_is_worse",
          "healthy_target": 1.25,
          "min_valid": 0.5,
          "max_valid": 3.0,
          "effort_tier": "quick_win",
          "help": "Average Friday/Saturday rate divided by weekday rate. Flat weekend pricing (ratio near 1.0) leaves peak demand revenue uncaptured in leisure-driven markets.",
          "breakpoints": [
            [
              0.95,
              85.0
            ],
            [
              1.05,
              45.0
            ],
            [
              1.15,
              18.0
            ],
            [
              1.25,
              0.0
            ]
          ],
          "recommendation": "Separate Friday/Saturday pricing curves from Monday-Thursday rates to capture weekend leisure willingness-to-pay."
        }
      ]
    }
  ],
  "illustrative_presets": [
    {
      "id": "fully_booked_underpriced",
      "label": "Illustrative Example: Fully Booked & Underpriced",
      "disclaimer": "Illustrative synthetic listing archetype (not a real client account).",
      "description": "High occupancy and strong reviews masking heavy underpricing, early sellouts 45 days ahead of market, flat weekend rates, and below-market RevPAR.",
      "inputs": {
        "adr_vs_comp_pct": -28.0,
        "cleaning_fee_share_pct": 10.0,
        "early_sellout_underpricing_gap_days": 45.0,
        "dynamic_pricing_freshness_days": 110.0,
        "conversion_rate_vs_market_ratio": 1.15,
        "response_time_hours": 0.5,
        "instant_book_friction": 0.0,
        "host_cancellation_rate_pct": 0.0,
        "min_stay_excess_nights": 0.0,
        "orphan_gap_nights_pct": 3.0,
        "advance_notice_days": 0.0,
        "booking_window_months": 12.0,
        "photo_quality_gap_score": 15.0,
        "missing_core_amenities_count": 0.0,
        "photo_count": 26.0,
        "listing_copy_completeness_pct": 92.0,
        "overall_rating": 4.94,
        "lowest_subrating": 4.9,
        "recent_low_review_count_90d": 0.0,
        "total_review_count": 54.0,
        "revpar_index_pct": 78.0,
        "forward_30d_pace_gap_pct": 0.0,
        "forward_60d_pace_gap_pct": 0.0,
        "weekend_adr_capture_ratio": 1.02
      }
    },
    {
      "id": "overpriced_conversion_stall",
      "label": "Illustrative Example: Overpriced Luxury Stall",
      "disclaimer": "Illustrative synthetic listing archetype (not a real client account).",
      "description": "Nice home priced 32% above comps with steep cleaning fees, Request-to-Book friction, slow replies, and severe forward pace lag triggering the Pricing-Conversion Spiral.",
      "inputs": {
        "adr_vs_comp_pct": 32.0,
        "cleaning_fee_share_pct": 30.0,
        "early_sellout_underpricing_gap_days": 0.0,
        "dynamic_pricing_freshness_days": 95.0,
        "conversion_rate_vs_market_ratio": 0.42,
        "response_time_hours": 8.0,
        "instant_book_friction": 2.0,
        "host_cancellation_rate_pct": 1.0,
        "min_stay_excess_nights": 2.0,
        "orphan_gap_nights_pct": 14.0,
        "advance_notice_days": 3.0,
        "booking_window_months": 3.0,
        "photo_quality_gap_score": 25.0,
        "missing_core_amenities_count": 1.0,
        "photo_count": 22.0,
        "listing_copy_completeness_pct": 85.0,
        "overall_rating": 4.82,
        "lowest_subrating": 4.55,
        "recent_low_review_count_90d": 1.0,
        "total_review_count": 19.0,
        "revpar_index_pct": 64.0,
        "forward_30d_pace_gap_pct": 26.0,
        "forward_60d_pace_gap_pct": 22.0,
        "weekend_adr_capture_ratio": 1.18
      }
    },
    {
      "id": "restricted_calendar_orphan_leak",
      "label": "Illustrative Example: Calendar Restriction & Orphan Leak",
      "disclaimer": "Illustrative synthetic listing archetype (not a real client account).",
      "description": "Well-priced listing sabotaged by a rigid 5-night minimum stay in a 2-night market, 22% orphan gap nights, 4-day advance notice, and narrow 2-month window.",
      "inputs": {
        "adr_vs_comp_pct": 4.0,
        "cleaning_fee_share_pct": 14.0,
        "early_sellout_underpricing_gap_days": 0.0,
        "dynamic_pricing_freshness_days": 20.0,
        "conversion_rate_vs_market_ratio": 0.78,
        "response_time_hours": 1.5,
        "instant_book_friction": 1.0,
        "host_cancellation_rate_pct": 0.0,
        "min_stay_excess_nights": 3.5,
        "orphan_gap_nights_pct": 22.0,
        "advance_notice_days": 4.0,
        "booking_window_months": 2.0,
        "photo_quality_gap_score": 20.0,
        "missing_core_amenities_count": 1.0,
        "photo_count": 24.0,
        "listing_copy_completeness_pct": 88.0,
        "overall_rating": 4.89,
        "lowest_subrating": 4.82,
        "recent_low_review_count_90d": 0.0,
        "total_review_count": 38.0,
        "revpar_index_pct": 72.0,
        "forward_30d_pace_gap_pct": 24.0,
        "forward_60d_pace_gap_pct": 18.0,
        "weekend_adr_capture_ratio": 1.15
      }
    },
    {
      "id": "healthy_market_performer",
      "label": "Illustrative Example: Healthy Market Performer",
      "disclaimer": "Illustrative synthetic listing archetype (not a real client account).",
      "description": "Balanced dynamic pricing, Instant Book, flexible gap-filling calendar, crisp photography, strong ratings, and above-market RevPAR.",
      "inputs": {
        "adr_vs_comp_pct": 3.0,
        "cleaning_fee_share_pct": 11.0,
        "early_sellout_underpricing_gap_days": 0.0,
        "dynamic_pricing_freshness_days": 4.0,
        "conversion_rate_vs_market_ratio": 1.12,
        "response_time_hours": 0.3,
        "instant_book_friction": 0.0,
        "host_cancellation_rate_pct": 0.0,
        "min_stay_excess_nights": 0.0,
        "orphan_gap_nights_pct": 1.5,
        "advance_notice_days": 0.0,
        "booking_window_months": 12.0,
        "photo_quality_gap_score": 8.0,
        "missing_core_amenities_count": 0.0,
        "photo_count": 30.0,
        "listing_copy_completeness_pct": 98.0,
        "overall_rating": 4.95,
        "lowest_subrating": 4.91,
        "recent_low_review_count_90d": 0.0,
        "total_review_count": 68.0,
        "revpar_index_pct": 112.0,
        "forward_30d_pace_gap_pct": 0.0,
        "forward_60d_pace_gap_pct": 0.0,
        "weekend_adr_capture_ratio": 1.3
      }
    }
  ]
};
