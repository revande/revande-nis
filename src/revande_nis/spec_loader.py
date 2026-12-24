"""Canonical specification loader, strict schema/invariant validator, and compiled fast representation."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class CompiledSubfactor:
    id: str
    pillar_id: str
    pillar_idx: int
    sub_idx: int
    name: str
    quick_mode: bool
    weight: float
    unit: str
    direction: str
    healthy_target: float
    min_valid: float
    max_valid: float
    effort_tier: str
    breakpoints: tuple[tuple[float, float], ...]
    recommendation: str


@dataclass(frozen=True, slots=True)
class CompiledPillar:
    id: str
    idx: int
    name: str
    short_name: str
    impact_channels: tuple[str, ...]
    subfactors: tuple[CompiledSubfactor, ...]


@dataclass(frozen=True, slots=True)
class CompiledTrap:
    id: str
    label: str
    pillars: tuple[str, str]
    idx_a: int
    idx_b: int
    gamma: float
    explanation: str


@dataclass(frozen=True, slots=True)
class CompiledSpec:
    schema: str
    version: str
    disclaimer: str
    spec_sha256: str
    sub_p: float
    sub_lam: float
    p_norm: float
    lam: float
    compound_threshold: float
    compound_denom: float
    pillars: tuple[CompiledPillar, ...]
    pillar_index: dict[str, int]
    subfactors: tuple[CompiledSubfactor, ...]
    subfactor_index: dict[str, CompiledSubfactor]
    traps: tuple[CompiledTrap, ...]
    severity_bands: tuple[tuple[str, str, str, float, float], ...]
    market_profiles: dict[str, tuple[float, ...]]


def _default_spec_path() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / "spec" / "nis_v1_spec.json",
        here.parent / "data" / "nis_v1_spec.json",
        here.parent / "nis_v1_spec.json",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(f"Could not locate canonical nis_v1_spec.json in {candidates}")


def _eval_piecewise_raw(value: float, breakpoints: list[list[float]] | tuple[tuple[float, float], ...]) -> float:
    x = float(value)
    if x <= breakpoints[0][0]:
        return max(0.0, min(100.0, float(breakpoints[0][1])))
    if x >= breakpoints[-1][0]:
        return max(0.0, min(100.0, float(breakpoints[-1][1])))
    for i in range(len(breakpoints) - 1):
        x0, y0 = float(breakpoints[i][0]), float(breakpoints[i][1])
        x1, y1 = float(breakpoints[i + 1][0]), float(breakpoints[i + 1][1])
        if x0 <= x <= x1:
            if x1 == x0:
                return max(0.0, min(100.0, y1))
            t = (x - x0) / (x1 - x0)
            return max(0.0, min(100.0, y0 + t * (y1 - y0)))
    return max(0.0, min(100.0, float(breakpoints[-1][1])))


def validate_spec(spec: dict[str, Any]) -> list[str]:
    """Validate structural and mathematical invariants of an NIS spec.

    Returns a list of error messages (empty list == valid).
    """
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["Spec must be a JSON object"]

    if spec.get("schema") != "revande_nis_spec.v1":
        errors.append(f"Unsupported spec schema: {spec.get('schema')}")

    disclaimer = str(spec.get("disclaimer", "")).lower()
    if "independent" not in disclaimer or "not airbnb" not in disclaimer:
        errors.append("Spec disclaimer must explicitly state NIS is an independent model and not Airbnb's algorithm")

    agg = spec.get("aggregation")
    if not isinstance(agg, dict):
        errors.append("Missing aggregation block")
        return errors

    for key in ("subfactor_bottleneck_p", "bottleneck_p"):
        pv = float(agg.get(key, 0.0))
        if not math.isfinite(pv) or pv < 1.0:
            errors.append(f"aggregation.{key} must be finite and >= 1.0, got {pv}")
    for key in ("subfactor_bottleneck_lambda", "bottleneck_lambda"):
        lv = float(agg.get(key, -1.0))
        if not math.isfinite(lv) or not (0.0 <= lv <= 1.0):
            errors.append(f"aggregation.{key} must be in [0, 1], got {lv}")
    thresh = float(agg.get("compound_threshold", -1.0))
    if not math.isfinite(thresh) or not (0.0 <= thresh < 100.0):
        errors.append(f"aggregation.compound_threshold must be in [0, 100), got {thresh}")

    pillars = spec.get("pillars", [])
    if not isinstance(pillars, list) or len(pillars) == 0:
        errors.append("Spec must define at least one pillar")
        return errors

    pillar_ids: list[str] = []
    seen_subs: set[str] = set()
    valid_dirs = {"higher_is_worse", "lower_is_worse", "bidirectional"}
    valid_tiers = {"quick_win", "operational", "structural"}

    for p in pillars:
        pid = str(p.get("id", ""))
        if not pid or pid in pillar_ids:
            errors.append(f"Invalid or duplicate pillar id: {pid!r}")
        pillar_ids.append(pid)

        subs = p.get("subfactors", [])
        if not subs:
            errors.append(f"Pillar '{pid}' has no subfactors")
            continue

        sw_sum = 0.0
        for sub in subs:
            sid = str(sub.get("id", ""))
            if not sid or sid in seen_subs:
                errors.append(f"Invalid or duplicate subfactor id: {sid!r}")
            seen_subs.add(sid)

            sw = float(sub.get("weight", -1.0))
            if not math.isfinite(sw) or sw <= 0.0:
                errors.append(f"Subfactor '{sid}' weight must be > 0, got {sw}")
            sw_sum += sw

            direction = str(sub.get("direction", ""))
            if direction not in valid_dirs:
                errors.append(f"Subfactor '{sid}' invalid direction: {direction!r}")

            tier = str(sub.get("effort_tier", ""))
            if tier not in valid_tiers:
                errors.append(f"Subfactor '{sid}' invalid effort_tier: {tier!r}")

            lo = float(sub.get("min_valid", float("nan")))
            hi = float(sub.get("max_valid", float("nan")))
            ht = float(sub.get("healthy_target", float("nan")))
            if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
                errors.append(f"Subfactor '{sid}' invalid valid bounds [{lo}, {hi}]")
            if not (lo <= ht <= hi):
                errors.append(f"Subfactor '{sid}' healthy_target {ht} outside [{lo}, {hi}]")

            bps = sub.get("breakpoints", [])
            if len(bps) < 2:
                errors.append(f"Subfactor '{sid}' must have >= 2 breakpoints")
                continue

            xs = [float(b[0]) for b in bps]
            ys = [float(b[1]) for b in bps]
            if any(not math.isfinite(v) for v in xs + ys):
                errors.append(f"Subfactor '{sid}' has non-finite breakpoint values")
                continue
            if any(xs[i] >= xs[i + 1] for i in range(len(xs) - 1)):
                errors.append(f"Subfactor '{sid}' breakpoints x must be strictly ascending")
            if any(not (0.0 <= y <= 100.0) for y in ys):
                errors.append(f"Subfactor '{sid}' breakpoints y must lie in [0, 100]")

            # Direction consistency with breakpoints
            if direction == "higher_is_worse":
                if any(ys[i] > ys[i + 1] + 1e-12 for i in range(len(ys) - 1)):
                    errors.append(f"Subfactor '{sid}' higher_is_worse breakpoints are not non-decreasing")
            elif direction == "lower_is_worse":
                if any(ys[i] < ys[i + 1] - 1e-12 for i in range(len(ys) - 1)):
                    errors.append(f"Subfactor '{sid}' lower_is_worse breakpoints are not non-increasing")
            elif direction == "bidirectional":
                # Must be non-increasing up to minimum (0), then non-decreasing after
                zero_indices = [i for i, y in enumerate(ys) if y <= 1e-12]
                if not zero_indices:
                    errors.append(f"Bidirectional subfactor '{sid}' must reach 0.0 severity at equilibrium")
                else:
                    first_z, last_z = zero_indices[0], zero_indices[-1]
                    if any(ys[i] < ys[i + 1] - 1e-12 for i in range(first_z)):
                        errors.append(f"Bidirectional subfactor '{sid}' left branch is not non-increasing")
                    if any(ys[i] > ys[i + 1] + 1e-12 for i in range(last_z, len(ys) - 1)):
                        errors.append(f"Bidirectional subfactor '{sid}' right branch is not non-decreasing")

            # healthy_target must evaluate to 0.0 severity
            if _eval_piecewise_raw(ht, bps) > 1e-9:
                errors.append(f"Subfactor '{sid}' healthy_target {ht} does not yield 0.0 severity")

        if not math.isclose(sw_sum, 1.0, abs_tol=1e-6):
            errors.append(f"Pillar '{pid}' subfactor weights sum to {sw_sum}, expected 1.0")

    pillar_set = set(pillar_ids)
    for trap in agg.get("compound_traps", []):
        tid = str(trap.get("id", ""))
        tp = trap.get("pillars", [])
        if len(tp) != 2 or tp[0] not in pillar_set or tp[1] not in pillar_set or tp[0] == tp[1]:
            errors.append(f"Compound trap '{tid}' references invalid pillar pair: {tp}")
        gamma = float(trap.get("gamma", -1.0))
        if not math.isfinite(gamma) or not (0.0 < gamma <= 1.0):
            errors.append(f"Compound trap '{tid}' gamma must be in (0, 1], got {gamma}")

    profiles = spec.get("market_profiles", {})
    if "default" not in profiles:
        errors.append("market_profiles must include 'default'")
    for pname, prof in profiles.items():
        wmap = prof.get("weights", {})
        if set(wmap.keys()) != pillar_set:
            errors.append(f"Market profile '{pname}' weights keys mismatch pillar IDs")
            continue
        vals = [float(wmap[pid]) for pid in pillar_ids]
        if any(not math.isfinite(v) or v < 0.0 for v in vals):
            errors.append(f"Market profile '{pname}' has invalid negative/non-finite weight")
        elif not math.isclose(sum(vals), 1.0, abs_tol=1e-6):
            errors.append(f"Market profile '{pname}' weights sum to {sum(vals)}, expected 1.0")

    bands = spec.get("severity_bands", [])
    if not bands:
        errors.append("severity_bands must be non-empty")

    return errors


def compile_spec(spec: dict[str, Any], *, spec_sha256: str | None = None, validate: bool = True) -> CompiledSpec:
    """Compile a canonical spec dict into immutable flat tuples for O(1) fast evaluation."""
    if validate:
        errs = validate_spec(spec)
        if errs:
            raise ValueError("Invalid NIS spec: " + "; ".join(errs))

    agg = spec["aggregation"]
    sub_p = float(agg.get("subfactor_bottleneck_p", 4.0))
    sub_lam = float(agg.get("subfactor_bottleneck_lambda", 0.35))
    p_norm = float(agg["bottleneck_p"])
    lam = float(agg["bottleneck_lambda"])
    threshold = float(agg["compound_threshold"])
    denom = 100.0 - threshold

    compiled_pillars: list[CompiledPillar] = []
    pillar_index: dict[str, int] = {}
    all_subs: list[CompiledSubfactor] = []
    sub_index: dict[str, CompiledSubfactor] = {}

    for p_idx, p in enumerate(spec["pillars"]):
        pid = str(p["id"])
        pillar_index[pid] = p_idx
        p_subs: list[CompiledSubfactor] = []
        for s_idx, s in enumerate(p["subfactors"]):
            bps = tuple((float(b[0]), float(b[1])) for b in s["breakpoints"])
            cs = CompiledSubfactor(
                id=str(s["id"]),
                pillar_id=pid,
                pillar_idx=p_idx,
                sub_idx=s_idx,
                name=str(s["name"]),
                quick_mode=bool(s.get("quick_mode", False)),
                weight=float(s["weight"]),
                unit=str(s["unit"]),
                direction=str(s["direction"]),
                healthy_target=float(s["healthy_target"]),
                min_valid=float(s["min_valid"]),
                max_valid=float(s["max_valid"]),
                effort_tier=str(s["effort_tier"]),
                breakpoints=bps,
                recommendation=str(s["recommendation"]),
            )
            p_subs.append(cs)
            all_subs.append(cs)
            sub_index[cs.id] = cs
        compiled_pillars.append(
            CompiledPillar(
                id=pid,
                idx=p_idx,
                name=str(p["name"]),
                short_name=str(p["short_name"]),
                impact_channels=tuple(str(c) for c in p.get("impact_channels", ())),
                subfactors=tuple(p_subs),
            )
        )

    compiled_traps = tuple(
        CompiledTrap(
            id=str(t["id"]),
            label=str(t["label"]),
            pillars=(str(t["pillars"][0]), str(t["pillars"][1])),
            idx_a=pillar_index[str(t["pillars"][0])],
            idx_b=pillar_index[str(t["pillars"][1])],
            gamma=float(t["gamma"]),
            explanation=str(t["explanation"]),
        )
        for t in agg["compound_traps"]
    )

    bands = tuple(
        (str(b["id"]), str(b["label"]), str(b["summary"]), float(b["min"]), float(b["max"]))
        for b in spec["severity_bands"]
    )

    profiles: dict[str, tuple[float, ...]] = {}
    for pname, prof in spec["market_profiles"].items():
        raw_w = [float(prof["weights"][cp.id]) for cp in compiled_pillars]
        tot = sum(raw_w)
        profiles[pname] = tuple(v / tot for v in raw_w)

    if spec_sha256 is None:
        canonical_bytes = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode("utf-8")
        spec_sha256 = hashlib.sha256(canonical_bytes).hexdigest()

    return CompiledSpec(
        schema=str(spec["schema"]),
        version=str(spec["version"]),
        disclaimer=str(spec["disclaimer"]),
        spec_sha256=spec_sha256,
        sub_p=sub_p,
        sub_lam=sub_lam,
        p_norm=p_norm,
        lam=lam,
        compound_threshold=threshold,
        compound_denom=denom,
        pillars=tuple(compiled_pillars),
        pillar_index=pillar_index,
        subfactors=tuple(all_subs),
        subfactor_index=sub_index,
        traps=compiled_traps,
        severity_bands=bands,
        market_profiles=profiles,
    )


@lru_cache(maxsize=4)
def load_spec(path: str | Path | None = None) -> dict[str, Any]:
    spec_path = Path(path) if path is not None else _default_spec_path()
    raw = spec_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    errs = validate_spec(data)
    if errs:
        raise ValueError("Invalid NIS spec: " + "; ".join(errs))
    return data


def get_spec() -> dict[str, Any]:
    return load_spec(None)


def get_spec_sha256(path: str | Path | None = None) -> str:
    spec_path = Path(path) if path is not None else _default_spec_path()
    return hashlib.sha256(spec_path.read_bytes()).hexdigest()


@lru_cache(maxsize=4)
def get_compiled_spec(path: str | Path | None = None) -> CompiledSpec:
    spec_path = Path(path) if path is not None else _default_spec_path()
    raw_bytes = spec_path.read_bytes()
    data = json.loads(raw_bytes.decode("utf-8"))
    sha = hashlib.sha256(raw_bytes).hexdigest()
    return compile_spec(data, spec_sha256=sha, validate=True)
