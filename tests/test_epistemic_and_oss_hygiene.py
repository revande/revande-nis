"""Epistemic honesty, disclaimer, internal link integrity, and open-source hygiene tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "web"

PROHIBITED_CLAIMS = [
    r"airbnb'?s\s+secret\s+algorithm",
    r"official\s+airbnb\s+score",
    r"reverse[- ]engineered\s+airbnb'?s\s+internal",
    r"guaranteed\s+page[- ]?1\s+rank",
]

FORBIDDEN_OSS_PATHS = (
    "AWARENESS_CONTRACT.json",
    "plugin_bundle",
    "strategy",
    "prompts",
    "src/prompts",
    "docs/seo",
    "web/articles",
    "web/app.js",
    "web/styles.css",
    "scripts/audit_prose_flow.py",
    "scripts/build_site.py",
    "scripts/grpo_bench.py",
    "scripts/verify_live_browser.py",
)

FORBIDDEN_OSS_CONTENT_PATTERNS: list[tuple[str, str]] = [
    ("local_unix_home_path", r"/home/[a-zA-Z0-9._-]+/"),
    ("local_macos_home_path", r"/Users/[a-zA-Z0-9._-]+/"),
    ("local_windows_home_path", r"C:\\Users\\[a-zA-Z0-9._-]+\\"),
    ("internal_awareness_contract", r"aate\.awareness_contract|AWARENESS_CONTRACT"),
    ("internal_router_plugin", r"revande-nis-native|AGY_REVANDE_NIS_REFLEX"),
    ("internal_grpo_harness", r"superopt-grpo|grpo_bench"),
    ("internal_prose_flow", r"prose-flow|INV-FLOW-"),
    ("internal_psm_host_wiring", r"prompt-state-machine|PSM_SCRIPTS_DIR|psm\.wire_jsonrpc"),
    ("internal_acec_runner", r"\bACEC-compatible\b"),
    ("claude_artifact_metadata", r"claude:search|window\.claude"),
    ("unrelated_brand_cdn", r"rakidzich\.com"),
    ("internal_hraf_codename", r"\bHRAF\b"),
    ("saas_upsell_route", r"upgrade-to-maestro"),
    ("dead_seo_slug_field", r"\bseo_slug\b"),
    ("internal_proprietary_benchmark", r"Revande empirical|Revande low-occupancy|Revande benchmark"),
    ("private_or_personal_email", r"[a-zA-Z0-9._%+-]+@(?:gmail\.com|yahoo\.com|hotmail\.com|revande\.local|local)\b"),
    ("aws_access_key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("github_token", r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    ("openai_or_anthropic_key", r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,}\b"),
    ("stripe_key", r"\b(?:sk|pk|rk)_(?:live|test)_[0-9a-zA-Z]{16,}\b"),
    ("pem_private_key", r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"),
    ("jwt_token", r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\b"),
]

BINARY_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".woff", ".woff2", ".pdf"}
DISALLOWED_PNG_METADATA_CHUNKS = {b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME"}


SKIP_WALK_DIRS = {".git", "__pycache__", ".pytest_cache", ".hypothesis", "build", "dist", ".eggs", "node_modules"}


def _tracked_files() -> list[Path]:
    if (ROOT / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            return [ROOT / ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    out: list[Path] = []
    for p in ROOT.rglob("*"):
        if any(part in SKIP_WALK_DIRS or part.endswith(".egg-info") for part in p.relative_to(ROOT).parts):
            continue
        if p.is_file() or p.is_symlink():
            out.append(p)
    return sorted(out)


def test_web_index_disclaimer_claims_and_internal_links() -> None:
    html_path = WEB_DIR / "index.html"
    assert html_path.is_file(), "Missing web/index.html"
    text = html_path.read_text(encoding="utf-8")
    low = text.lower()
    assert "not airbnb's internal ranking algorithm" in low, "index.html missing disclaimer"
    for pat in PROHIBITED_CLAIMS:
        assert not re.search(pat, low), f"index.html matched prohibited claim pattern: {pat}"

    # Ensure open-source web app has no email gate or lead-gen endpoint
    assert "__NIS_LEAD_ENDPOINT__" not in text, "web/index.html should not contain lead-capture endpoint"
    assert "Enter Your Email to See Your Report" not in text, "web/index.html should not email-gate scorecards"

    # Check all local relative href targets exist on disk
    for href in re.findall(r'href="([^"]+)"', text):
        if href.startswith(("http://", "https://", "#", "mailto:")):
            continue
        target_rel = href.split("?", 1)[0].split("#", 1)[0]
        if not target_rel:
            continue
        resolved = (html_path.parent / target_rel).resolve()
        assert resolved.exists(), f"Broken local href '{href}' in {html_path}"


def test_readme_contains_disclaimer_and_six_factors() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    low = readme.lower()
    assert "not** airbnb's internal ranking algorithm" in low or "not airbnb's internal ranking algorithm" in low
    for factor in [
        "pricing competitiveness",
        "booking conversion",
        "calendar restrictions",
        "listing quality",
        "guest satisfaction",
        "revenue performance",
    ]:
        assert factor in low, f"README missing factor: {factor}"


def test_no_forbidden_internal_or_non_oss_paths_or_symlinks() -> None:
    for rel in FORBIDDEN_OSS_PATHS:
        assert not (ROOT / rel).exists() and not (ROOT / rel).is_symlink(), f"Forbidden non-OSS path present: {rel}"

    for path in _tracked_files():
        assert not path.is_symlink(), f"Git symlink breaks cross-platform OSS installs: {path.relative_to(ROOT)}"


def test_no_internal_paths_tooling_or_private_leaks_in_tracked_files() -> None:
    self_path = Path(__file__).resolve()
    violations: list[str] = []
    for path in _tracked_files():
        if path.resolve() == self_path or path.suffix.lower() in BINARY_EXTENSIONS or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(ROOT)
        for label, pat in FORBIDDEN_OSS_CONTENT_PATTERNS:
            m = re.search(pat, text)
            if m:
                violations.append(f"{rel}: [{label}] matched {m.group(0)!r}")
    assert not violations, "Open-source hygiene violations found:\n" + "\n".join(violations)


def test_tracked_png_assets_strip_metadata_chunks() -> None:
    for path in _tracked_files():
        if path.suffix.lower() != ".png" or not path.is_file():
            continue
        raw = path.read_bytes()
        assert raw[:8] == b"\x89PNG\r\n\x1a\n", f"Invalid PNG signature: {path}"
        pos = 8
        while pos + 8 <= len(raw):
            length = struct.unpack(">I", raw[pos : pos + 4])[0]
            ctype = raw[pos + 4 : pos + 8]
            assert ctype not in DISALLOWED_PNG_METADATA_CHUNKS, f"Metadata chunk {ctype!r} found in {path}"
            pos += 12 + length


def test_canonical_spec_wheel_web_and_golden_vectors_sha256_parity() -> None:
    spec_raw = (ROOT / "spec" / "nis_v1_spec.json").read_bytes()
    pkg_raw = (ROOT / "src" / "revande_nis" / "data" / "nis_v1_spec.json").read_bytes()
    assert spec_raw == pkg_raw, "Wheel package spec diverges from spec/nis_v1_spec.json; run scripts/sync_web_spec.py"

    sha = hashlib.sha256(spec_raw).hexdigest()
    web_spec = (ROOT / "web" / "nis-spec.js").read_text(encoding="utf-8")
    assert sha in web_spec, "web/nis-spec.js SHA-256 diverges from spec/nis_v1_spec.json"

    golden = json.loads((ROOT / "spec" / "golden_vectors.json").read_text(encoding="utf-8"))
    assert golden["spec_sha256"] == sha, "spec/golden_vectors.json SHA-256 diverges from spec/nis_v1_spec.json"


def test_web_index_inline_engine_runtime_and_no_seo_canonical() -> None:
    html_path = WEB_DIR / "index.html"
    text = html_path.read_text(encoding="utf-8")
    assert 'rel="canonical"' not in text, "Self-hostable OSS web/index.html should not hardcode hosted rel=canonical"
    assert "application/ld+json" not in text, "Self-hostable OSS web/index.html should not embed hosted-site SEO JSON-LD"
    for dead in ("LEAD_ENDPOINT", "gateHTML", "submitGate", "utmAttribution", "LOGO_CDN"):
        assert dead not in text, f"Dangling non-OSS identifier in web/index.html: {dead}"

    script = r"""
const fs = require("fs");
const vm = require("vm");
const html = fs.readFileSync(process.argv[1], "utf8");
const cases = JSON.parse(process.argv[2]);
const engineCode = html.match(/<script id="nis-engine">([\s\S]*?)<\/script>/)[1];
const contentCode = html.match(/<script id="nis-content">([\s\S]*?)<\/script>/)[1];
const uiCode = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)][0][1];
new Function(uiCode);
const ctx = vm.createContext({ Math, Object, Array, Number, String, JSON });
vm.runInContext(engineCode + "\n" + contentCode + "\nthis._ex = { SIGNALS, scoreNIS, fixList, readings, pricingSignal };", ctx);
const { SIGNALS, scoreNIS, fixList, readings } = ctx._ex;
const sample = { pricing: 3, "pricing+": 1, conversion: 1, "conversion+": 2, calendar: 2, "calendar+": 1, listing: 1, "listing+": 1, trust: 1, "trust+": 1, revenue: 2, "revenue+": 2 };
const res = scoreNIS(readings(sample, {}));
const fixes = fixList(sample, {});
if (!(res.nis > 40 && res.nis < 90)) process.exit(2);
if (!(res.min <= res.nis && res.nis <= res.max)) process.exit(3);
if (fixes.length < 3) process.exit(4);
const byFactor = Object.fromEntries(SIGNALS.map(s => [s.factorId, s]));
const out = {};
for (const [fid, val] of cases) {
  const sig = byFactor[fid];
  const inVal = sig.id === "listing_to_book" ? val * 2.9 : val;
  out[fid] = scoreNIS(readings({}, { [sig.id]: inVal })).nis;
}
console.log(JSON.stringify(out));
"""
    from revande_nis import evaluate_nis, get_spec

    spec = get_spec()
    cases = [
        (sub["id"], round((float(sub["min_valid"]) + float(sub["max_valid"])) / 2.0, 3))
        for p in spec["pillars"]
        for sub in p["subfactors"]
    ]
    proc = subprocess.run(
        ["node", "-e", script, str(html_path), json.dumps(cases)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"web/index.html runtime check failed (rc={proc.returncode}): {proc.stderr}"
    js_scores = json.loads(proc.stdout)
    for fid, val in cases:
        py_nis = evaluate_nis({fid: val}, market_profile="default").nis
        assert py_nis is not None
        assert abs(py_nis - js_scores[fid]) < 1e-6, f"web/index.html drift on {fid}: py={py_nis} js={js_scores[fid]}"


def test_readme_documented_paths_exist() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for rel in (
        "SPEC.md",
        "MCP.md",
        "SECURITY.md",
        "LICENSE",
        "spec/nis_v1_spec.json",
        "spec/golden_vectors.json",
        "src/revande_nis/data/nis_v1_spec.json",
        "web/index.html",
        "web/nis-engine.js",
        "web/nis-spec.js",
        "examples/sample_portfolio.csv",
        "scripts/sync_web_spec.py",
        "scripts/verify_formal_proofs.py",
        "scripts/run_tests.py",
        "scripts/revande_activate.py",
    ):
        assert (ROOT / rel).is_file(), f"README documented file missing: {rel}"
        assert rel.split("/")[-1] in readme or rel in readme, f"Expected {rel} referenced in README.md"


def test_clean_room_cli_and_activator_without_repo_root() -> None:
    import shutil
    import sys
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        site = Path(td) / "site"
        home = Path(td) / "home"
        home.mkdir()
        shutil.copytree(ROOT / "src" / "revande_nis", site / "revande_nis")
        env = {
            "PYTHONPATH": str(site),
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "PATH": "/usr/local/bin:/usr/bin:/bin",
        }
        for args in (
            [sys.executable, "-B", "-m", "revande_nis.cli", "verify-spec"],
            [sys.executable, "-B", "-m", "revande_nis.cli", "score", "--preset", "fully_booked_underpriced", "--format", "json"],
            [sys.executable, "-B", "-m", "revande_nis.cli", "focus", "--preset", "fully_booked_underpriced"],
            [sys.executable, "-B", "-m", "revande_nis.activator", "--status"],
        ):
            proc = subprocess.run(args, cwd=str(home), env=env, capture_output=True, text=True, timeout=15)
            assert proc.returncode == 0, f"Clean-room {args} failed: {proc.stderr}"
            assert "seo_slug" not in proc.stdout
            assert "/home/" not in proc.stdout or str(home) in proc.stdout


def test_public_exports_and_html_accessibility_security() -> None:
    from collections import Counter
    from html.parser import HTMLParser
    import revande_nis

    assert set(revande_nis.__all__) == {"__version__", *revande_nis._LAZY_EXPORTS.keys()}
    for sym in revande_nis.__all__:
        assert getattr(revande_nis, sym) is not None

    class _Lint(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.ids: list[str] = []
            self.bad_blank: list[str] = []
            self.anchors: list[str] = []
            self.inline_js: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            ad = dict(attrs)
            if ad.get("id"):
                self.ids.append(ad["id"])
            if ad.get("target") == "_blank" and "noopener" not in (ad.get("rel") or "").lower():
                self.bad_blank.append(ad.get("href") or tag)
            href = ad.get("href") or ""
            if href.startswith("#") and len(href) > 1:
                self.anchors.append(href[1:])
            if href.lower().startswith("javascript:"):
                self.inline_js.append(f"{tag}[href]")
            for k in ad:
                if k.lower().startswith("on"):
                    self.inline_js.append(f"{tag}[{k}]")

    for rel in ("web/index.html", "src/revande_nis/data/activator_portal.html"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        lint = _Lint()
        lint.feed(text)
        all_ids = set(lint.ids) | set(re.findall(r'\bid=["\']([A-Za-z0-9_-]+)["\']', text))
        assert [k for k, v in Counter(lint.ids).items() if v > 1] == [], f"Duplicate IDs in {rel}"
        assert lint.bad_blank == [], f"target=_blank without noopener in {rel}: {lint.bad_blank}"
        assert [a for a in lint.anchors if a not in all_ids] == [], f"Broken #anchors in {rel}"
        assert lint.inline_js == [], f"Inline JS handlers in {rel}: {lint.inline_js}"
