/**
 * Revande Negative Impact Score (NIS) v1.1.0 — Zero-Dependency JS Engine
 * Exact specification & numerical parity with Python reference implementation (revande_nis).
 *
 * Includes:
 * - Scale-normalized M_p bottleneck aggregation & headroom-bounded Noisy-OR compound traps
 * - O(1) incremental counterfactual single-factor fix simulator with effort ROI
 * - Exact cooperative game-theoretic Shapley pillar attribution (sum(phi) == NIS)
 * - Exact canonical rounding parity with Python
 *
 * Independence Notice: Revande NIS is Revande's independent open-source diagnostic
 * model, not Airbnb's internal ranking algorithm.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.RevandeNIS = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const EFFORT_COST = {
    quick_win: 1.0,
    operational: 2.5,
    structural: 5.0,
  };

  const FACT = [1, 1, 2, 6, 24, 120, 720, 5040, 40320, 362880, 3628800, 39916800, 479001600];

  function clamp0100(val) {
    if (val < 0.0) return 0.0;
    if (val > 100.0) return 100.0;
    return val;
  }

  function canonicalRound(val, digits) {
    const f = Math.pow(10, digits);
    if (val >= 0.0) {
      return Math.floor(val * f + 0.5) / f;
    }
    return -Math.floor(-val * f + 0.5) / f;
  }

  function evalPiecewise(value, breakpoints) {
    if (!breakpoints || !breakpoints.length) {
      throw new Error("breakpoints must be non-empty");
    }
    if (typeof value === "boolean") {
      throw new Error("Boolean value is not a valid numeric input");
    }
    const x = Number(value);
    if (!Number.isFinite(x)) {
      throw new Error("Non-finite input value: " + value);
    }
    if (x <= breakpoints[0][0]) return clamp0100(Number(breakpoints[0][1]));
    if (x >= breakpoints[breakpoints.length - 1][0]) {
      return clamp0100(Number(breakpoints[breakpoints.length - 1][1]));
    }
    for (let i = 0; i < breakpoints.length - 1; i++) {
      const x0 = Number(breakpoints[i][0]);
      const y0 = Number(breakpoints[i][1]);
      const x1 = Number(breakpoints[i + 1][0]);
      const y1 = Number(breakpoints[i + 1][1]);
      if (x0 <= x && x <= x1) {
        if (x1 === x0) return clamp0100(y1);
        const t = (x - x0) / (x1 - x0);
        return clamp0100(y0 + t * (y1 - y0));
      }
    }
    return clamp0100(Number(breakpoints[breakpoints.length - 1][1]));
  }

  function resolveWeights(spec, marketProfile, customWeights) {
    const pillarIds = spec.pillars.map((p) => p.id);
    if (customWeights) {
      const w = [];
      let total = 0;
      for (const pid of pillarIds) {
        const raw = customWeights[pid] !== undefined ? customWeights[pid] : 0;
        if (typeof raw === "boolean") throw new Error("Boolean custom weight not allowed for " + pid);
        const val = Number(raw);
        if (!Number.isFinite(val) || val < 0) {
          throw new Error("Invalid custom weight for " + pid);
        }
        w.push(val);
        total += val;
      }
      if (total <= 0) throw new Error("Sum of custom weights must be positive");
      return { profileName: "custom", weights: w.map((v) => v / total) };
    }
    const profile = spec.market_profiles[marketProfile];
    if (!profile) {
      throw new Error("Unknown market_profile: " + marketProfile);
    }
    const w = pillarIds.map((pid) => Number(profile.weights[pid]));
    let total = 0;
    for (const v of w) total += v;
    return { profileName: marketProfile, weights: w.map((v) => v / total) };
  }

  function aggregateCompositeFast(pillarScores, weights, spec, pillarIndex, observedMask, collectTraps) {
    const agg = spec.aggregation;
    const pNorm = Number(agg.bottleneck_p);
    const lam = Number(agg.bottleneck_lambda);
    const threshold = Number(agg.compound_threshold);
    const denom = 100.0 - threshold;
    const k = pillarScores.length;

    let wSum = 0.0;
    let maxS = 0.0;
    for (let i = 0; i < k; i++) {
      if (weights[i] > 0.0 && (!observedMask || observedMask[i])) {
        wSum += weights[i];
        if (pillarScores[i] > maxS) maxS = pillarScores[i];
      }
    }
    if (wSum <= 0.0) {
      return { nis: 0, linear: 0, bottleneck: 0, base: 0, uplift: 0, traps: [] };
    }

    const invW = 1.0 / wSum;
    const isP4 = pNorm === 4.0;
    let linear = 0.0;
    let zPow = 0.0;
    for (let i = 0; i < k; i++) {
      if (weights[i] > 0.0 && (!observedMask || observedMask[i])) {
        const nw = weights[i] * invW;
        const s = pillarScores[i];
        linear += nw * s;
        if (s > 0.0 && maxS > 0.0) {
          const r = s / maxS;
          if (isP4) {
            const r2 = r * r;
            zPow += nw * r2 * r2;
          } else {
            zPow += nw * Math.pow(r, pNorm);
          }
        }
      }
    }
    const bottleneck =
      maxS > 0.0 && zPow > 0.0
        ? maxS * (isP4 ? Math.sqrt(Math.sqrt(zPow)) : Math.pow(zPow, 1.0 / pNorm))
        : 0.0;
    const base = (1.0 - lam) * linear + lam * bottleneck;

    let prodSurvival = 1.0;
    const rawTraps = [];
    for (const trap of agg.compound_traps) {
      const ia = pillarIndex[trap.pillars[0]];
      const ib = pillarIndex[trap.pillars[1]];
      if (observedMask && !(observedMask[ia] && observedMask[ib])) continue;
      const sa = pillarScores[ia];
      const sb = pillarScores[ib];
      if (sa > threshold && sb > threshold) {
        const intensity = ((sa - threshold) / denom) * ((sb - threshold) / denom);
        const gamma = Number(trap.gamma);
        prodSurvival *= 1.0 - gamma * intensity;
        if (collectTraps) rawTraps.push({ trap, intensity });
      }
    }

    const psi = 1.0 - prodSurvival;
    const uplift = (100.0 - base) * psi;
    const nis = clamp0100(base + uplift);

    if (!collectTraps || !rawTraps.length) {
      return { nis, linear, bottleneck, base, uplift, traps: [] };
    }

    let weightSum = 0.0;
    for (const item of rawTraps) weightSum += Number(item.trap.gamma) * item.intensity;
    const traps = rawTraps.map(({ trap, intensity }) => {
      const gamma = Number(trap.gamma);
      const share = weightSum > 0.0 ? (gamma * intensity) / weightSum : 0.0;
      return {
        id: trap.id,
        label: trap.label,
        pillars: [trap.pillars[0], trap.pillars[1]],
        intensity: canonicalRound(intensity, 6),
        gamma: gamma,
        contribution_points: canonicalRound(uplift * share, 4),
        explanation: trap.explanation,
      };
    });

    return { nis, linear, bottleneck, base, uplift, traps };
  }

  function computeShapleyAttribution(pillarScores, normWeights, obsMask, spec, pillarIndex) {
    const activeIndices = [];
    for (let i = 0; i < obsMask.length; i++) {
      if (obsMask[i] && normWeights[i] > 0.0) activeIndices.push(i);
    }
    const m = activeIndices.length;
    if (m === 0) return [];

    const agg = spec.aggregation;
    const pNorm = Number(agg.bottleneck_p);
    const lam = Number(agg.bottleneck_lambda);
    const threshold = Number(agg.compound_threshold);
    const denom = 100.0 - threshold;

    const posMap = {};
    for (let j = 0; j < m; j++) posMap[activeIndices[j]] = j;

    const localTraps = [];
    for (const trap of agg.compound_traps) {
      const ia = pillarIndex[trap.pillars[0]];
      const ib = pillarIndex[trap.pillars[1]];
      if (Object.prototype.hasOwnProperty.call(posMap, ia) && Object.prototype.hasOwnProperty.call(posMap, ib)) {
        const sa = pillarScores[ia];
        const sb = pillarScores[ib];
        if (sa > threshold && sb > threshold) {
          const u = ((sa - threshold) / denom) * ((sb - threshold) / denom);
          localTraps.push({
            ba: 1 << posMap[ia],
            bb: 1 << posMap[ib],
            gu: Number(trap.gamma) * u,
          });
        }
      }
    }

    const wsLin = new Array(m);
    const wsPow = new Array(m);
    for (let j = 0; j < m; j++) {
      const oi = activeIndices[j];
      wsLin[j] = normWeights[oi] * pillarScores[oi];
      wsPow[j] = normWeights[oi] * Math.pow(pillarScores[oi], pNorm);
    }

    const numMasks = 1 << m;
    const vTotal = new Float64Array(numMasks);
    const vBase = new Float64Array(numMasks);
    const popcount = new Int32Array(numMasks);
    const linAcc = new Float64Array(numMasks);
    const powAcc = new Float64Array(numMasks);

    for (let mask = 1; mask < numMasks; mask++) {
      const lsb = mask & -mask;
      const bit = 31 - Math.clz32(lsb);
      const prev = mask ^ lsb;
      popcount[mask] = popcount[prev] + 1;
      linAcc[mask] = linAcc[prev] + wsLin[bit];
      powAcc[mask] = powAcc[prev] + wsPow[bit];

      const linV = linAcc[mask];
      const botV = powAcc[mask] > 0.0 ? Math.pow(powAcc[mask], 1.0 / pNorm) : 0.0;
      const baseV = (1.0 - lam) * linV + lam * botV;
      vBase[mask] = baseV;

      let qSurv = 1.0;
      for (let t = 0; t < localTraps.length; t++) {
        const lt = localTraps[t];
        if ((mask & lt.ba) && (mask & lt.bb)) {
          qSurv *= 1.0 - lt.gu;
        }
      }
      vTotal[mask] = baseV + (100.0 - baseV) * (1.0 - qSurv);
    }

    const fullNis = vTotal[numMasks - 1];
    const factM = FACT[m];
    const coalW = new Float64Array(m);
    for (let c = 0; c < m; c++) {
      coalW[c] = (FACT[c] * FACT[m - c - 1]) / factM;
    }

    const out = [];
    for (let j = 0; j < m; j++) {
      const oi = activeIndices[j];
      const bitMask = 1 << j;
      let phiTot = 0.0;
      let phiB = 0.0;
      for (let mask = 0; mask < numMasks; mask++) {
        if (mask & bitMask) continue;
        const wc = coalW[popcount[mask]];
        const withJ = mask | bitMask;
        phiTot += wc * (vTotal[withJ] - vTotal[mask]);
        phiB += wc * (vBase[withJ] - vBase[mask]);
      }
      const linShare = (1.0 - lam) * wsLin[j];
      const botShare = phiB - linShare;
      const trapShare = phiTot - phiB;
      const p = spec.pillars[oi];
      const sharePct = fullNis > 1e-12 ? (phiTot / fullNis) * 100.0 : 0.0;
      out.push({
        pillar_id: p.id,
        pillar_name: p.name,
        pillar_score: canonicalRound(pillarScores[oi], 6),
        weight: canonicalRound(normWeights[oi], 6),
        shapley_points: canonicalRound(phiTot, 6),
        share_of_nis_pct: canonicalRound(sharePct, 4),
        linear_share: canonicalRound(linShare, 6),
        bottleneck_share: canonicalRound(botShare, 6),
        trap_share: canonicalRound(trapShare, 6),
      });
    }
    out.sort((a, b) => {
      if (b.shapley_points !== a.shapley_points) return b.shapley_points - a.shapley_points;
      return a.pillar_id.localeCompare(b.pillar_id);
    });
    return out;
  }

  function classifyPricingRegime(cleanInputs) {
    const adr = Object.prototype.hasOwnProperty.call(cleanInputs, "adr_vs_comp_pct")
      ? cleanInputs.adr_vs_comp_pct
      : null;
    const early = Object.prototype.hasOwnProperty.call(cleanInputs, "early_sellout_underpricing_gap_days")
      ? cleanInputs.early_sellout_underpricing_gap_days
      : null;
    const fee = Object.prototype.hasOwnProperty.call(cleanInputs, "cleaning_fee_share_pct")
      ? cleanInputs.cleaning_fee_share_pct
      : null;
    const fresh = Object.prototype.hasOwnProperty.call(cleanInputs, "dynamic_pricing_freshness_days")
      ? cleanInputs.dynamic_pricing_freshness_days
      : null;

    if (adr !== null && adr >= 10.0) {
      if (fee !== null && fee >= 22.0) {
        return {
          regime: "OVERPRICED_AND_FEE_HEAVY",
          note: "Nightly rate sits materially above comparable listings while guest-facing fees further inflate checkout total.",
        };
      }
      return {
        regime: "OVERPRICED",
        note: "Nightly rate sits above comparable listings, risking click-to-book resistance and forward pace lag.",
      };
    }
    if ((adr !== null && adr <= -10.0) || (early !== null && early >= 21.0)) {
      return {
        regime: "UNDERPRICED_EARLY_SELLOUT",
        note: "Pricing signals point to underpricing or early sellout ahead of market booking lead time, leaving RevPAR on the table.",
      };
    }
    if (fee !== null && fee >= 22.0) {
      return {
        regime: "FEE_HEAVY",
        note: "Base nightly rates appear near comps, but cleaning/fixed fees form an unusually high share of stay total.",
      };
    }
    if (fresh !== null && fresh >= 45.0) {
      return {
        regime: "STALE_RATES",
        note: "Rates have not been actively recalibrated recently for local events, seasonality, or booking pace.",
      };
    }
    if (adr === null && early === null && fee === null && fresh === null) {
      return {
        regime: "UNOBSERVED",
        note: "No pricing inputs provided yet; pricing regime cannot be classified.",
      };
    }
    return {
      regime: "BALANCED",
      note: "Observed pricing signals sit within competitive range of comparable listings.",
    };
  }

  function contextualRecommendation(sub, rawValue) {
    if (sub.id === "adr_vs_comp_pct") {
      if (rawValue > 5.0) {
        return "Your ADR sits above comparable listings. Test trimming base or stalled midweek rates 5-10% toward comp median while monitoring 14-30 day booking pace.";
      }
      if (rawValue < -5.0) {
        return "Your ADR sits below comparable listings (underpricing signal). Step rates up 5-10% on fastest-filling weekends and far-out peak dates rather than discounting.";
      }
    }
    return String(sub.recommendation);
  }

  function bandForScore(spec, score) {
    if (score === null) {
      return {
        id: "unscored",
        label: "Insufficient Data",
        summary: "Enter at least one listing signal to compute an observed Negative Impact Score.",
      };
    }
    for (const band of spec.severity_bands) {
      if (Number(band.min) <= score && score < Number(band.max)) {
        return { id: band.id, label: band.label, summary: band.summary };
      }
    }
    const last = spec.severity_bands[spec.severity_bands.length - 1];
    return { id: last.id, label: last.label, summary: last.summary };
  }

  function confidenceTier(observedPillars, coveragePct) {
    if (observedPillars === 6 && coveragePct >= 75.0) return "High";
    if (observedPillars >= 4 && coveragePct >= 30.0) return "Moderate";
    return "Preliminary";
  }

  function pillarFromAccum(obsSum, obsPow, obsW, subP, subLam) {
    if (obsW <= 0.0) return 0.0;
    const lin = obsSum / obsW;
    let m = 0.0;
    if (obsPow > 0.0) {
      const ratio = obsPow / obsW;
      m = subP === 4.0 ? Math.sqrt(Math.sqrt(ratio)) : Math.pow(ratio, 1.0 / subP);
    }
    return clamp0100((1.0 - subLam) * lin + subLam * m);
  }

  function evaluateNIS(inputs, options) {
    const opts = options || {};
    const spec = opts.spec || (typeof self !== "undefined" ? self.REVANDE_NIS_SPEC : null);
    if (!spec) {
      throw new Error("NIS spec is required (pass options.spec or load nis-spec.js)");
    }
    const marketProfile = opts.marketProfile || "default";
    const customWeights = opts.customWeights || null;
    const strictBounds = Boolean(opts.strictBounds);
    const computeFixes = opts.computeFixes !== false;
    const computeShapley = opts.computeShapley !== false;

    const { profileName, weights } = resolveWeights(spec, marketProfile, customWeights);
    const pillarIndex = {};
    const subIndex = {};
    for (let i = 0; i < spec.pillars.length; i++) {
      const p = spec.pillars[i];
      pillarIndex[p.id] = i;
      for (const sub of p.subfactors) {
        subIndex[sub.id] = sub;
      }
    }

    const cleanInputs = {};
    const ignoredUnknownKeys = [];
    const rawObj = inputs || {};
    for (const key of Object.keys(rawObj)) {
      const rawVal = rawObj[key];
      if (!Object.prototype.hasOwnProperty.call(subIndex, key)) {
        ignoredUnknownKeys.push(key);
        continue;
      }
      if (rawVal === null || rawVal === undefined || rawVal === "") continue;
      if (typeof rawVal === "boolean") {
        throw new Error("Boolean value not allowed for " + key);
      }
      const val = Number(rawVal);
      if (!Number.isFinite(val)) {
        throw new Error("Non-finite value for " + key);
      }
      const meta = subIndex[key];
      if (strictBounds && (val < Number(meta.min_valid) || val > Number(meta.max_valid))) {
        throw new Error("Value out of bounds for " + key);
      }
      cleanInputs[key] = val;
    }
    ignoredUnknownKeys.sort();

    const agg = spec.aggregation;
    const subP = Number(agg.subfactor_bottleneck_p || 4.0);
    const subLam = Number(agg.subfactor_bottleneck_lambda || 0.35);
    const k = spec.pillars.length;

    const pillarResults = [];
    const obsScores = new Array(k).fill(0.0);
    const minScores = new Array(k).fill(0.0);
    const maxScores = new Array(k).fill(100.0);
    const obsMask = new Array(k).fill(false);
    const pSum = new Array(k).fill(0.0);
    const pPow = new Array(k).fill(0.0);
    const pW = new Array(k).fill(0.0);

    let weightedCoverage = 0.0;
    const unknownInputs = [];
    const actionableSubs = [];

    for (let i = 0; i < k; i++) {
      const pillar = spec.pillars[i];
      const pid = pillar.id;
      const subResults = [];
      let subObsWeight = 0.0;
      let subObsSum = 0.0;
      let subObsPow = 0.0;
      let obsCount = 0;

      for (const sub of pillar.subfactors) {
        const sid = sub.id;
        const sw = Number(sub.weight);
        if (Object.prototype.hasOwnProperty.call(cleanInputs, sid)) {
          const val = cleanInputs[sid];
          const sev = evalPiecewise(val, sub.breakpoints);
          subObsWeight += sw;
          subObsSum += sw * sev;
          if (sev > 0.0) subObsPow += sw * Math.pow(sev, subP);
          obsCount += 1;
          weightedCoverage += weights[i] * sw;
          const rec = contextualRecommendation(sub, val);
          if (sev > 1e-9) {
            actionableSubs.push({ pillarIdx: i, pillar, sub, val, sev, rec });
          }
          subResults.push({
            id: sid,
            pillar_id: pid,
            name: sub.name,
            value: val,
            observed: true,
            severity: sev,
            weight: sw,
            unit: sub.unit,
            direction: sub.direction,
            healthy_target: Number(sub.healthy_target),
            effort_tier: sub.effort_tier,
            recommendation: rec,
          });
        } else {
          unknownInputs.push(sid);
          subResults.push({
            id: sid,
            pillar_id: pid,
            name: sub.name,
            value: null,
            observed: false,
            severity: null,
            weight: sw,
            unit: sub.unit,
            direction: sub.direction,
            healthy_target: Number(sub.healthy_target),
            effort_tier: sub.effort_tier,
            recommendation: String(sub.recommendation),
          });
        }
      }

      pW[i] = subObsWeight;
      pSum[i] = subObsSum;
      pPow[i] = subObsPow;

      let pScoreOut = null;
      if (subObsWeight > 0.0) {
        const missingW = Math.max(0.0, 1.0 - subObsWeight);
        const pObs = pillarFromAccum(subObsSum, subObsPow, subObsWeight, subP, subLam);

        const minLin = subObsSum;
        const minM = subObsPow > 0.0 ? Math.pow(subObsPow, 1.0 / subP) : 0.0;
        const pMin = clamp0100((1.0 - subLam) * minLin + subLam * minM);

        const maxLin = subObsSum + missingW * 100.0;
        const maxPow = subObsPow + missingW * Math.pow(100.0, subP);
        const maxM = maxPow > 0.0 ? Math.pow(maxPow, 1.0 / subP) : 0.0;
        const pMax = clamp0100((1.0 - subLam) * maxLin + subLam * maxM);

        obsScores[i] = pObs;
        minScores[i] = pMin;
        maxScores[i] = pMax;
        obsMask[i] = true;
        pScoreOut = pObs;
      } else {
        obsScores[i] = 0.0;
        minScores[i] = 0.0;
        maxScores[i] = 100.0;
        obsMask[i] = false;
        pScoreOut = null;
      }

      pillarResults.push({
        id: pid,
        name: pillar.name,
        short_name: pillar.short_name,
        weight: weights[i],
        observed: obsMask[i],
        score: pScoreOut,
        score_min: minScores[i],
        score_max: maxScores[i],
        observed_subfactors: obsCount,
        total_subfactors: pillar.subfactors.length,
        coverage_pct: canonicalRound(subObsWeight * 100.0, 2),
        subfactors: subResults,
      });
    }

    const observedPillars = obsMask.filter(Boolean).length;
    const observedSubfactors = Object.keys(cleanInputs).length;
    const totalSubfactors = Object.keys(subIndex).length;

    const minAgg = aggregateCompositeFast(minScores, weights, spec, pillarIndex, null, false);
    const maxAgg = aggregateCompositeFast(maxScores, weights, spec, pillarIndex, null, false);

    let nisVal = null;
    let linearVal = null;
    let bottleneckVal = null;
    let baseVal = null;
    let upliftVal = null;
    let traps = [];
    let pillarShapley = [];

    if (observedPillars > 0) {
      const obsAgg = aggregateCompositeFast(obsScores, weights, spec, pillarIndex, obsMask, true);
      nisVal = obsAgg.nis;
      linearVal = obsAgg.linear;
      bottleneckVal = obsAgg.bottleneck;
      baseVal = obsAgg.base;
      upliftVal = obsAgg.uplift;
      traps = obsAgg.traps;
      if (computeShapley) {
        let wObsSum = 0.0;
        for (let i = 0; i < k; i++) if (obsMask[i]) wObsSum += weights[i];
        const normW = weights.map((w, i) => (obsMask[i] ? w / wObsSum : 0.0));
        pillarShapley = computeShapleyAttribution(obsScores, normW, obsMask, spec, pillarIndex);
      }
    }

    const band = bandForScore(spec, nisVal);
    const pricing = classifyPricingRegime(cleanInputs);
    const coveragePct = canonicalRound(weightedCoverage * 100.0, 2);
    const conf = confidenceTier(observedPillars, coveragePct);

    const fixes = [];
    if (computeFixes && nisVal !== null && actionableSubs.length > 0) {
      const cfScores = obsScores.slice();
      for (const item of actionableSubs) {
        const i = item.pillarIdx;
        const sw = Number(item.sub.weight);
        const newSum = Math.max(0.0, pSum[i] - sw * item.sev);
        const newPow = Math.max(0.0, pPow[i] - sw * Math.pow(item.sev, subP));
        const oldP = cfScores[i];
        cfScores[i] = pillarFromAccum(newSum, newPow, pW[i], subP, subLam);
        const cfAgg = aggregateCompositeFast(cfScores, weights, spec, pillarIndex, obsMask, false);
        cfScores[i] = oldP;

        const delta = Math.max(0.0, nisVal - cfAgg.nis);
        const cost = EFFORT_COST[item.sub.effort_tier] || 1.0;
        fixes.push({
          subfactor_id: item.sub.id,
          pillar_id: item.pillar.id,
          pillar_name: item.pillar.name,
          subfactor_name: item.sub.name,
          current_value: item.val,
          target_value: Number(item.sub.healthy_target),
          unit: item.sub.unit,
          current_severity: canonicalRound(item.sev, 4),
          delta_nis: canonicalRound(delta, 4),
          projected_nis: canonicalRound(cfAgg.nis, 4),
          effort_tier: item.sub.effort_tier,
          roi_points_per_effort: canonicalRound(delta / cost, 4),
          recommendation: item.rec,
        });
      }
      fixes.sort((a, b) => {
        if (b.delta_nis !== a.delta_nis) return b.delta_nis - a.delta_nis;
        if (b.current_severity !== a.current_severity) return b.current_severity - a.current_severity;
        return a.subfactor_id.localeCompare(b.subfactor_id);
      });
    }

    return {
      schema: "revande_nis_result.v1",
      spec_version: String(spec.version),
      disclaimer: String(spec.disclaimer),
      market_profile: profileName,
      nis: nisVal !== null ? canonicalRound(nisVal, 6) : null,
      nis_min: canonicalRound(minAgg.nis, 6),
      nis_max: canonicalRound(maxAgg.nis, 6),
      severity_band: band.id,
      severity_label: band.label,
      severity_summary: band.summary,
      linear_component: linearVal !== null ? canonicalRound(linearVal, 6) : null,
      bottleneck_component: bottleneckVal !== null ? canonicalRound(bottleneckVal, 6) : null,
      base_component: baseVal !== null ? canonicalRound(baseVal, 6) : null,
      compound_uplift: upliftVal !== null ? canonicalRound(upliftVal, 6) : null,
      pricing_regime: pricing.regime,
      pricing_regime_note: pricing.note,
      observed_pillars: observedPillars,
      total_pillars: k,
      observed_subfactors: observedSubfactors,
      total_subfactors: totalSubfactors,
      weighted_data_coverage_pct: coveragePct,
      confidence_tier: conf,
      pillars: pillarResults,
      active_traps: traps,
      priority_fixes: fixes,
      unknown_inputs: unknownInputs,
      ignored_unknown_keys: ignoredUnknownKeys,
      pillar_shapley: pillarShapley,
    };
  }

  return {
    version: "1.1.0",
    evalPiecewise: evalPiecewise,
    evaluateNIS: evaluateNIS,
  };
});
