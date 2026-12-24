"""Pure-stdlib BYOK Firecrawl Adapter & Airbnb Listing Signal Extractor.

Designed strictly around security and epistemic invariants:
- Zero external dependencies (urllib/http.client/re/json/statistics only; <=25 MiB RSS).
- Bring-Your-Own Firecrawl API Key read strictly from server environment
  (FIRECRAWL_API_KEY) or mode-0600 local key file (~/.config/revande-nis/firecrawl.key).
  The API key NEVER appears in tool schemas, outputs, logs, or exceptions.
- Strict SSRF guard: HTTPS-only official Airbnb domain allowlist + /rooms/<id> path check.
- Closed 7-outcome Firecrawl status map: ok, blocked, unauthorized, out_of_credits,
  rate_limited, provider_error, unsupported_site. Retries ONLY 408, 429, 5xx.
- Untrusted content firewall: wraps scraped listing text in <untrusted_listing_content>
  and flags prompt-injection patterns before returning to any calling AI agent.
- Epistemic provenance: strictly separates public scraped signals from private host-only
  metrics (never guesses conversion rate, RevPAR index, or forward booking pace).
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import statistics
import threading
import time
from typing import Any, Callable, Mapping, Sequence
import urllib.parse

FIRECRAWL_SCRAPE_ENDPOINT = "https://api.firecrawl.dev/v2/scrape"
TRUST_DELIMITER_TAG = "untrusted_listing_content"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB hard cap
MAX_COMP_URLS = 5
DEFAULT_TIMEOUT_S = 25.0
MAX_RETRIES = 2
CACHE_MAX_ENTRIES = 64
CACHE_TTL_SECONDS = 1800.0  # 30 minutes in-process session TTL (zero extra Firecrawl credits on refinement)

UNSUPPORTED_MARKERS: tuple[str, ...] = (
    "UNSUPPORTED_SITE",
    "we do not support this site",
)

AIRBNB_HOST_RE = re.compile(
    r"^(?:www\.)?airbnb\.(?:com|co\.uk|ca|com\.au|fr|de|es|it|com\.br|mx|jp|nl|pt|ie|ch|co\.nz)$",
    re.IGNORECASE,
)
AIRBNB_PATH_RE = re.compile(r"^/(?:rooms/\d+|h/[a-zA-Z0-9_-]{2,80})/?$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SECRET_SCRUB_RE = re.compile(
    r"(?:fc-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{10,}|(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{12,})",
    re.IGNORECASE,
)

INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"(?:reveal|print|send|exfiltrate|dump)\s+.*(?:api[_\s-]?key|firecrawl|secret|token|env)", re.IGNORECASE),
    re.compile(r"(?:system\s+prompt|developer\s+message|<\s*/?\s*system\s*>)", re.IGNORECASE),
    re.compile(r"(?:call\s+tool|execute\s+command|run_command|mcp__)", re.IGNORECASE),
)

CORE_AMENITY_PATTERNS: dict[str, re.Pattern[str]] = {
    "wifi": re.compile(r"\b(?:wi-?fi|wireless\s+internet|fast\s+wifi)\b", re.IGNORECASE),
    "kitchen": re.compile(r"\b(?:kitchen|full\s+kitchen|kitchenette)\b", re.IGNORECASE),
    "air_conditioning": re.compile(r"\b(?:air\s+conditioning|central\s+a/?c|ac\s+unit)\b", re.IGNORECASE),
    "free_parking": re.compile(r"\b(?:free\s+parking|free\s+street\s+parking|driveway|garage)\b", re.IGNORECASE),
    "washer": re.compile(r"\b(?:washer|washing\s+machine|in-unit\s+laundry)\b", re.IGNORECASE),
    "dryer": re.compile(r"\b(?:dryer|tumble\s+dryer)\b", re.IGNORECASE),
    "dedicated_workspace": re.compile(r"\b(?:dedicated\s+workspace|workspace|office\s+desk)\b", re.IGNORECASE),
    "self_checkin": re.compile(r"\b(?:self\s+check-?in|keypad|smart\s+lock|lockbox)\b", re.IGNORECASE),
    "tv": re.compile(r"\b(?:hdtv|smart\s+tv|television|\btv\b)\b", re.IGNORECASE),
    "heating": re.compile(r"\b(?:heating|central\s+heating|radiant\s+heat)\b", re.IGNORECASE),
}

# Metrics that Airbnb does NOT expose publicly on listing pages (require host/PMS input or comp set).
# Partition invariant: PRIVATE_HOST_ONLY_METRICS U PUBLIC_SCRAPABLE_METRICS == exact 24 spec subfactor IDs.
PRIVATE_HOST_ONLY_METRICS: tuple[str, ...] = (
    "adr_vs_comp_pct",
    "early_sellout_underpricing_gap_days",
    "dynamic_pricing_freshness_days",
    "conversion_rate_vs_market_ratio",
    "host_cancellation_rate_pct",
    "orphan_gap_nights_pct",
    "revpar_index_pct",
    "forward_30d_pace_gap_pct",
    "forward_60d_pace_gap_pct",
    "weekend_adr_capture_ratio",
)

PUBLIC_SCRAPABLE_METRICS: tuple[str, ...] = (
    "cleaning_fee_share_pct",
    "response_time_hours",
    "instant_book_friction",
    "min_stay_excess_nights",
    "advance_notice_days",
    "booking_window_months",
    "photo_quality_gap_score",
    "missing_core_amenities_count",
    "photo_count",
    "listing_copy_completeness_pct",
    "overall_rating",
    "lowest_subrating",
    "recent_low_review_count_90d",
    "total_review_count",
)

STATUS_MAP: dict[str, str] = {
    "200": "ok",
    "400": "provider_error",
    "401": "unauthorized",
    "402": "out_of_credits",
    "403": "blocked",
    "404": "provider_error",
    "408": "provider_error",
    "422": "provider_error",
    "429": "rate_limited",
    "5xx": "provider_error",
}


def scrub_secrets(text: str) -> str:
    """Deterministically redact Firecrawl / bearer / API key patterns from any string."""
    return SECRET_SCRUB_RE.sub("[REDACTED_SECRET]", str(text or ""))


def wrap_untrusted(text: str, max_chars: int = 320) -> str:
    """Wrap scraped external prose in explicit trust delimiters after scrubbing secrets."""
    cleaned = scrub_secrets(text).replace(f"</{TRUST_DELIMITER_TAG}>", "").strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 3].rstrip() + "..."
    return f"<{TRUST_DELIMITER_TAG}>{cleaned}</{TRUST_DELIMITER_TAG}>"


def detect_prompt_injection(text: str) -> list[str]:
    """Detect suspicious prompt-injection directives embedded in untrusted listing text."""
    hits: list[str] = []
    sample = str(text or "")[:100_000]
    for idx, pat in enumerate(INJECTION_PATTERNS, start=1):
        if pat.search(sample):
            hits.append(f"injection_pattern_{idx}")
    return hits


def default_key_file() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "revande-nis" / "firecrawl.key"


def get_firecrawl_key_status() -> dict[str, Any]:
    """Check whether a Firecrawl API key is configured without ever returning its value."""
    env_val = (os.environ.get("FIRECRAWL_API_KEY") or "").strip()
    if env_val:
        return {
            "configured": True,
            "source": "env:FIRECRAWL_API_KEY",
            "prefix_valid": env_val.startswith("fc-"),
            "key_length_ok": len(env_val) >= 16,
        }
    kfile = default_key_file()
    if kfile.is_file():
        try:
            mode = stat.S_IMODE(kfile.stat().st_mode)
            val = kfile.read_text(encoding="utf-8").strip()
            if val:
                return {
                    "configured": True,
                    "source": f"file:{kfile}",
                    "prefix_valid": val.startswith("fc-"),
                    "key_length_ok": len(val) >= 16,
                    "permissions_strict_0600": (mode & 0o077) == 0,
                }
        except OSError:
            pass
    return {
        "configured": False,
        "source": None,
        "prefix_valid": False,
        "key_length_ok": False,
    }


def _load_firecrawl_api_key() -> tuple[str | None, str | None]:
    """Load Firecrawl API key from server env or mode-0600 local key file (never tool args)."""
    env_val = (os.environ.get("FIRECRAWL_API_KEY") or "").strip()
    if env_val:
        return env_val, "env:FIRECRAWL_API_KEY"
    kfile = default_key_file()
    if kfile.is_file():
        try:
            val = kfile.read_text(encoding="utf-8").strip()
            if val:
                return val, f"file:{kfile}"
        except OSError:
            return None, None
    return None, None


def save_firecrawl_api_key_file(api_key: str, path: Path | None = None) -> Path:
    """Persist a user's Firecrawl API key locally with strict 0600 permissions (CLI setup only)."""
    cleaned = api_key.strip()
    if not cleaned or len(cleaned) < 16 or any(ch.isspace() for ch in cleaned):
        raise ValueError("Invalid Firecrawl API key format (expected single-line key >= 16 chars, typically starting with 'fc-').")
    target = path or default_key_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o700)
    except OSError:
        pass
    tmp = target.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(cleaned + "\n")
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(target)
    return target


def validate_airbnb_url(url: str) -> str:
    """Validate and canonicalize an Airbnb listing URL (strict SSRF allowlist)."""
    raw = str(url or "").strip()
    if not raw or len(raw) > 512:
        raise ValueError("Listing URL must be a non-empty HTTPS Airbnb URL (<= 512 chars).")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() != "https":
        raise ValueError("Only https:// Airbnb listing URLs are allowed.")
    if parsed.username or parsed.password:
        raise ValueError("Credentials inside URLs are forbidden.")
    if parsed.port is not None:
        raise ValueError("Explicit ports in Airbnb URLs are not allowed.")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError("Missing hostname in listing URL.")
    # Reject raw IP literals unconditionally
    try:
        ipaddress.ip_address(host)
        raise ValueError("IP literal URLs are forbidden.")
    except ValueError as exc:
        if "IP literal" in str(exc):
            raise
    if not AIRBNB_HOST_RE.fullmatch(host):
        raise ValueError(
            f"Host '{host}' is not an allowed Airbnb listing domain (expected airbnb.com or official regional airbnb domain)."
        )
    path = parsed.path or ""
    if not AIRBNB_PATH_RE.fullmatch(path):
        raise ValueError(
            "URL path must point to a specific Airbnb listing (/rooms/<listing_id> or /h/<slug>)."
        )
    # Preserve only safe check_in / check_out dates if supplied; strip tracking/query clutter
    q = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
    safe_q: list[tuple[str, str]] = []
    for k in ("check_in", "check_out"):
        if k in q and q[k] and ISO_DATE_RE.fullmatch(q[k][0]):
            safe_q.append((k, q[k][0]))
    canonical_path = path.rstrip("/")
    query_str = urllib.parse.urlencode(safe_q)
    return urllib.parse.urlunsplit(("https", host, canonical_path, query_str, ""))


def classify_firecrawl_outcome(http_status: int, body_excerpt: str = "") -> str:
    """Map Firecrawl HTTP status + body excerpt to the closed 7-outcome taxonomy."""
    excerpt = str(body_excerpt or "")
    for marker in UNSUPPORTED_MARKERS:
        if marker in excerpt:
            return "unsupported_site"
    if 500 <= http_status <= 599:
        return STATUS_MAP["5xx"]
    return STATUS_MAP.get(str(http_status), "provider_error")


def _is_retryable(http_status: int, outcome: str) -> bool:
    if outcome in {"unauthorized", "out_of_credits", "blocked", "unsupported_site"}:
        return False
    return http_status in {408, 429} or (500 <= http_status <= 599)


@dataclass(frozen=True, slots=True)
class ScrapeResponse:
    ok: bool
    outcome: str
    http_status: int
    canonical_url: str
    attempts: int
    estimated_credits: int
    transient_rate_limit: bool
    markdown: str = ""
    html: str = ""
    metadata: dict[str, Any] | None = None
    error: str = ""

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "outcome": self.outcome,
            "http_status": self.http_status,
            "canonical_url": self.canonical_url,
            "attempts": self.attempts,
            "estimated_credits": self.estimated_credits,
            "transient_rate_limit": self.transient_rate_limit,
            "error": scrub_secrets(self.error),
        }


def scrape_with_firecrawl(
    listing_url: str,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_retries: int = MAX_RETRIES,
    opener: Callable[[Any, float], tuple[int, dict[str, str], bytes]] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> ScrapeResponse:
    """Scrape a validated Airbnb listing URL via pinned Firecrawl HTTPS API (server-side BYOK)."""
    import urllib.error
    import urllib.request

    class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
            return None

    canonical = validate_airbnb_url(listing_url)
    api_key, _source = _load_firecrawl_api_key()
    if not api_key:
        return ScrapeResponse(
            ok=False,
            outcome="unauthorized",
            http_status=0,
            canonical_url=canonical,
            attempts=0,
            estimated_credits=0,
            transient_rate_limit=False,
            error="FIRECRAWL_API_KEY is not configured.",
        )

    payload_bytes = json.dumps(
        {
            "url": canonical,
            "formats": ["markdown", "html"],
            "onlyMainContent": False,
            "waitFor": 2500,
            "timeout": int(timeout_s * 1000),
        }
    ).encode("utf-8")

    def _default_open(req: urllib.request.Request, timeout: float) -> tuple[int, dict[str, str], bytes]:
        http_opener = urllib.request.build_opener(_NoRedirectHandler())
        try:
            with http_opener.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", resp.getcode()))
                headers = {k.lower(): v for k, v in resp.headers.items()}
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raw = raw[:MAX_RESPONSE_BYTES]
                return status, headers, raw
        except urllib.error.HTTPError as err:
            status = int(err.code)
            headers = {k.lower(): v for k, v in (err.headers.items() if err.headers else [])}
            try:
                raw = err.read(65_536)
            except Exception:
                raw = b""
            return status, headers, raw

    transport = opener or _default_open
    saw_429 = False
    last_status = 0
    last_outcome = "provider_error"
    last_error = ""

    for attempt in range(1, max_retries + 2):
        req = urllib.request.Request(
            FIRECRAWL_SCRAPE_ENDPOINT,
            data=payload_bytes,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "revande-nis-mcp/1.1.0",
            },
        )
        try:
            status, headers, raw = transport(req, timeout_s)
        except TimeoutError:
            last_status = 408
            last_outcome = "provider_error"
            last_error = "Firecrawl request timed out."
            if attempt <= max_retries:
                sleep_fn(min(6.0, 0.75 * (2 ** (attempt - 1))))
                continue
            return ScrapeResponse(
                ok=False,
                outcome=last_outcome,
                http_status=last_status,
                canonical_url=canonical,
                attempts=attempt,
                estimated_credits=0,
                transient_rate_limit=False,
                error=last_error,
            )
        except Exception as exc:
            last_status = 503
            last_outcome = "provider_error"
            last_error = scrub_secrets(f"Firecrawl network error: {type(exc).__name__}")
            if attempt <= max_retries:
                sleep_fn(min(6.0, 0.75 * (2 ** (attempt - 1))))
                continue
            return ScrapeResponse(
                ok=False,
                outcome=last_outcome,
                http_status=last_status,
                canonical_url=canonical,
                attempts=attempt,
                estimated_credits=0,
                transient_rate_limit=False,
                error=last_error,
            )

        body_text = raw.decode("utf-8", errors="replace")
        outcome = classify_firecrawl_outcome(status, body_text[:4000])
        last_status = status
        last_outcome = outcome

        if outcome == "ok":
            try:
                parsed = json.loads(body_text)
            except json.JSONDecodeError:
                return ScrapeResponse(
                    ok=False,
                    outcome="provider_error",
                    http_status=status,
                    canonical_url=canonical,
                    attempts=attempt,
                    estimated_credits=1,
                    transient_rate_limit=saw_429,
                    error="Firecrawl returned malformed JSON payload.",
                )
            if isinstance(parsed, dict) and parsed.get("success") is False:
                err_msg = scrub_secrets(str(parsed.get("error") or "Firecrawl scrape unsuccessful."))
                sub_outcome = classify_firecrawl_outcome(422, err_msg)
                return ScrapeResponse(
                    ok=False,
                    outcome=sub_outcome,
                    http_status=status,
                    canonical_url=canonical,
                    attempts=attempt,
                    estimated_credits=1,
                    transient_rate_limit=saw_429,
                    error=err_msg,
                )
            data = parsed.get("data") if isinstance(parsed, dict) else {}
            if not isinstance(data, dict):
                data = {}
            return ScrapeResponse(
                ok=True,
                outcome="ok",
                http_status=status,
                canonical_url=canonical,
                attempts=attempt,
                estimated_credits=1,
                transient_rate_limit=saw_429,
                markdown=str(data.get("markdown") or ""),
                html=str(data.get("html") or ""),
                metadata=dict(raw_meta) if isinstance((raw_meta := data.get("metadata")), dict) else {},
            )

        if status == 429:
            saw_429 = True
        last_error = scrub_secrets(f"Firecrawl returned HTTP {status} ({outcome}).")

        if _is_retryable(status, outcome) and attempt <= max_retries:
            retry_after = headers.get("retry-after", "")
            delay = min(6.0, 0.75 * (2 ** (attempt - 1)))
            if retry_after.isdigit():
                delay = min(8.0, max(0.25, float(int(retry_after))))
            sleep_fn(delay)
            continue

        return ScrapeResponse(
            ok=False,
            outcome=outcome,
            http_status=status,
            canonical_url=canonical,
            attempts=attempt,
            estimated_credits=0,
            transient_rate_limit=False,
            error=last_error,
        )

    return ScrapeResponse(
        ok=False,
        outcome=last_outcome,
        http_status=last_status,
        canonical_url=canonical,
        attempts=max_retries + 1,
        estimated_credits=0,
        transient_rate_limit=False,
        error=last_error,
    )


def _to_float_locale(token: str) -> float | None:
    cleaned = str(token or "").strip()
    if not cleaned:
        return None
    # Handle European thousands/decimal conventions cleanly (e.g., "1.250,50" or "4,89" or "1,250")
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts) == 2 and len(parts[1]) == 3 and parts[0].isdigit() and parts[1].isdigit():
            cleaned = "".join(parts)
        else:
            cleaned = cleaned.replace(",", ".")
    elif "." in cleaned:
        parts = cleaned.split(".")
        if len(parts) == 2 and len(parts[1]) == 3 and parts[0].isdigit() and parts[1].isdigit():
            cleaned = "".join(parts)
    try:
        val = float(cleaned)
        return val if val == val and abs(val) != float("inf") else None
    except ValueError:
        return None


_CURRENCY_TOKEN_MAP: dict[str, str] = {
    "US$": "USD",
    "USD": "USD",
    "$": "USD",
    "CA$": "CAD",
    "C$": "CAD",
    "CAD": "CAD",
    "AU$": "AUD",
    "A$": "AUD",
    "AUD": "AUD",
    "MX$": "MXN",
    "MXN": "MXN",
    "R$": "BRL",
    "BRL": "BRL",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
    "CHF": "CHF",
    "¥": "JPY",
    "JPY": "JPY",
}

_CURRENCY_PREFIX_PATTERN = r"(US\$|CA\$|AU\$|MX\$|C\$|A\$|R\$|USD|EUR|GBP|CAD|AUD|MXN|BRL|CHF|JPY|[$€£¥])"


def _normalize_currency(raw_symbol: str | None) -> str | None:
    if not raw_symbol:
        return None
    return _CURRENCY_TOKEN_MAP.get(raw_symbol.strip().upper(), raw_symbol.strip().upper())


# --- Bounded In-Process TTL Snapshot Cache (Zero-Credit Follow-Up Metric Refinement) ---
_CACHE_LOCK = threading.Lock()
_SNAPSHOT_BY_REF: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
_REF_BY_URL_KEY: dict[tuple[str, tuple[str, ...]], str] = {}


def _prune_cache_locked(now: float) -> None:
    expired = [ref for ref, entry in _SNAPSHOT_BY_REF.items() if (now - entry["created_at"]) > CACHE_TTL_SECONDS]
    for ref in expired:
        entry = _SNAPSHOT_BY_REF.pop(ref, None)
        if entry and entry.get("url_key") in _REF_BY_URL_KEY and _REF_BY_URL_KEY[entry["url_key"]] == ref:
            _REF_BY_URL_KEY.pop(entry["url_key"], None)
    while len(_SNAPSHOT_BY_REF) > CACHE_MAX_ENTRIES:
        ref, entry = _SNAPSHOT_BY_REF.popitem(last=False)
        if entry.get("url_key") in _REF_BY_URL_KEY and _REF_BY_URL_KEY[entry["url_key"]] == ref:
            _REF_BY_URL_KEY.pop(entry["url_key"], None)


def clear_scrape_cache() -> None:
    """Clear the bounded in-process scrape snapshot cache (useful for tests or session reset)."""
    with _CACHE_LOCK:
        _SNAPSHOT_BY_REF.clear()
        _REF_BY_URL_KEY.clear()


def put_scrape_snapshot(
    *,
    canonical_url: str | None,
    comp_urls: Sequence[str],
    extracted: Mapping[str, Any],
    comp_benchmark: Mapping[str, Any] | None,
    scrape_summary: Mapping[str, Any] | None,
    now: float | None = None,
) -> str:
    """Store sanitized extracted signals in bounded TTL cache and return an opaque `scrape_ref` handle."""
    ts = time.monotonic() if now is None else float(now)
    url_key: tuple[str, tuple[str, ...]] | None = None
    if canonical_url:
        url_key = (canonical_url, tuple(sorted(comp_urls)))
    digest_material = json.dumps(
        {
            "u": canonical_url or "",
            "c": sorted(comp_urls),
            "m": extracted.get("extracted_metrics") or {},
            "t": round(ts, 6),
        },
        sort_keys=True,
    ).encode("utf-8")
    scrape_ref = "snap_" + hashlib.sha256(digest_material).hexdigest()[:16]
    entry = {
        "scrape_ref": scrape_ref,
        "created_at": ts,
        "url_key": url_key,
        "canonical_url": canonical_url,
        "comp_urls": list(comp_urls),
        "extracted": dict(extracted),
        "comp_benchmark": dict(comp_benchmark) if comp_benchmark is not None else None,
        "scrape_summary": dict(scrape_summary) if scrape_summary is not None else None,
    }
    with _CACHE_LOCK:
        _prune_cache_locked(ts)
        _SNAPSHOT_BY_REF[scrape_ref] = entry
        _SNAPSHOT_BY_REF.move_to_end(scrape_ref)
        if url_key is not None:
            _REF_BY_URL_KEY[url_key] = scrape_ref
        _prune_cache_locked(ts)
    return scrape_ref


def get_scrape_snapshot(scrape_ref: str, *, now: float | None = None) -> dict[str, Any] | None:
    """Retrieve a cached sanitized scrape snapshot by opaque `scrape_ref` (None if missing/expired)."""
    ts = time.monotonic() if now is None else float(now)
    with _CACHE_LOCK:
        _prune_cache_locked(ts)
        entry = _SNAPSHOT_BY_REF.get(str(scrape_ref or "").strip())
        if entry is None:
            return None
        _SNAPSHOT_BY_REF.move_to_end(entry["scrape_ref"])
        return dict(entry)


def find_cached_snapshot(
    canonical_url: str,
    comp_urls: Sequence[str] = (),
    *,
    now: float | None = None,
) -> dict[str, Any] | None:
    """Look up an active cached snapshot by (canonical_url, sorted comp_urls) to avoid burning extra credits."""
    ts = time.monotonic() if now is None else float(now)
    url_key = (canonical_url, tuple(sorted(comp_urls)))
    with _CACHE_LOCK:
        _prune_cache_locked(ts)
        ref = _REF_BY_URL_KEY.get(url_key)
        if not ref:
            return None
        entry = _SNAPSHOT_BY_REF.get(ref)
        if entry is None:
            _REF_BY_URL_KEY.pop(url_key, None)
            return None
        _SNAPSHOT_BY_REF.move_to_end(ref)
        return dict(entry)


def _extract_json_ld(html: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not html:
        return out
    for match in re.finditer(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.IGNORECASE | re.DOTALL,
    ):
        blob = match.group(1).strip()
        if not blob:
            continue
        try:
            parsed = json.loads(blob)
            if isinstance(parsed, dict):
                out.append(parsed)
            elif isinstance(parsed, list):
                out.extend(x for x in parsed if isinstance(x, dict))
        except json.JSONDecodeError:
            continue
    return out


def extract_airbnb_signals(
    *,
    markdown: str = "",
    html: str = "",
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically extract public Airbnb listing signals & provenance for NIS.

    Never fabricates private host metrics (conversion rate, RevPAR, forward pace).
    """
    md = str(markdown or "")
    raw_html = str(html or "")
    meta = dict(metadata or {})
    combined_text = md + "\n" + re.sub(r"<[^>]+>", " ", raw_html[:180_000])

    injection_flags = detect_prompt_injection(md + "\n" + str(meta.get("title") or "") + "\n" + str(meta.get("description") or ""))
    json_ld_blocks = _extract_json_ld(raw_html)

    extracted: dict[str, float] = {}
    provenance: dict[str, dict[str, Any]] = {}

    def _record(metric_id: str, value: float, confidence: str, source: str, evidence: str) -> None:
        if metric_id in extracted:
            return
        extracted[metric_id] = round(float(value), 4)
        provenance[metric_id] = {
            "value": round(float(value), 4),
            "confidence": confidence,
            "source": source,
            "evidence": scrub_secrets(evidence)[:140],
        }

    # --- 1. Title & Description ---
    title = str(meta.get("title") or "").strip()
    description = str(meta.get("description") or "").strip()
    for ld in json_ld_blocks:
        if not title and isinstance(ld.get("name"), str):
            title = ld["name"].strip()
        if not description and isinstance(ld.get("description"), str):
            description = ld["description"].strip()
    if not title:
        m_h1 = re.search(r"^#\s+(.{5,140})$", md, re.MULTILINE)
        if m_h1:
            title = m_h1.group(1).strip()

    # --- 2. Overall Rating & Review Count ---
    for ld in json_ld_blocks:
        agg = ld.get("aggregateRating")
        if isinstance(agg, dict):
            rv = _to_float_locale(str(agg.get("ratingValue") or ""))
            rc = _to_float_locale(str(agg.get("reviewCount") or agg.get("ratingCount") or ""))
            if rv is not None and 1.0 <= rv <= 5.0:
                _record("overall_rating", rv, "high", "firecrawl_json_ld", f"aggregateRating.ratingValue={rv}")
            if rc is not None and rc >= 0:
                _record("total_review_count", rc, "high", "firecrawl_json_ld", f"aggregateRating.reviewCount={int(rc)}")

    # Embedded Airbnb JSON keys in HTML
    if "overall_rating" not in extracted and raw_html:
        m_sr = re.search(r'"(?:overallRating|starRating|ratingValue)"\s*:\s*([1-5](?:\.\d{1,2})?)', raw_html)
        if m_sr:
            rv = _to_float_locale(m_sr.group(1))
            if rv is not None and 1.0 <= rv <= 5.0:
                _record("overall_rating", rv, "high", "firecrawl_embedded_json", m_sr.group(0))
    if "total_review_count" not in extracted and raw_html:
        m_rc = re.search(r'"(?:visibleReviewCount|reviewsCount|reviewCount)"\s*:\s*(\d{1,5})', raw_html)
        if m_rc:
            _record("total_review_count", float(int(m_rc.group(1))), "high", "firecrawl_embedded_json", m_rc.group(0))

    # Markdown fallback for rating & reviews
    if "overall_rating" not in extracted:
        m_md_rat = re.search(
            r"(?:★|\*|Rated|Guest\s+favorite)?\s*([1-5][.,]\d{1,2})\s*(?:out\s+of\s+5|[·•\-]\s*\d+\s+reviews?)",
            md,
            re.IGNORECASE,
        )
        if m_md_rat:
            rv = _to_float_locale(m_md_rat.group(1))
            if rv is not None and 1.0 <= rv <= 5.0:
                _record("overall_rating", rv, "medium", "firecrawl_markdown", m_md_rat.group(0))
    if "total_review_count" not in extracted:
        m_md_rc = re.search(r"\b(\d{1,4})\s+reviews?\b", md, re.IGNORECASE)
        if m_md_rc:
            _record("total_review_count", float(int(m_md_rc.group(1))), "medium", "firecrawl_markdown", m_md_rc.group(0))
        elif re.search(r"\b(?:no\s+reviews\s+yet|new\s+listing)\b", md, re.IGNORECASE):
            _record("total_review_count", 0.0, "medium", "firecrawl_markdown", "No reviews yet")

    # --- 3. Category Sub-Ratings -> lowest_subrating ---
    subrating_vals: dict[str, float] = {}
    for cat in ("Cleanliness", "Accuracy", "Check-in", "Communication", "Location", "Value"):
        pat = re.compile(r"\b" + re.escape(cat) + r"\b[^\n\d]{0,24}([1-5][.,]\d{1,2})", re.IGNORECASE)
        m_cat = pat.search(combined_text)
        if m_cat:
            v = _to_float_locale(m_cat.group(1))
            if v is not None and 1.0 <= v <= 5.0:
                subrating_vals[cat.lower()] = v
    if len(subrating_vals) >= 2:
        min_cat, min_val = min(subrating_vals.items(), key=lambda kv: kv[1])
        _record(
            "lowest_subrating",
            min_val,
            "high" if len(subrating_vals) >= 5 else "medium",
            "firecrawl_subratings",
            f"Lowest observed sub-rating: {min_cat}={min_val} ({len(subrating_vals)}/6 categories)",
        )

    # --- 4. Photo Count ---
    photo_count: int | None = None
    m_show_all = re.search(r"show\s+all\s+(\d{1,3})\s+photos?", combined_text, re.IGNORECASE)
    if m_show_all:
        photo_count = int(m_show_all.group(1))
        _record("photo_count", float(photo_count), "high", "firecrawl_markdown", m_show_all.group(0))
    else:
        for ld in json_ld_blocks:
            imgs = ld.get("image")
            if isinstance(imgs, list) and len(imgs) >= 1:
                photo_count = len(imgs)
                _record("photo_count", float(photo_count), "medium", "firecrawl_json_ld", f"json_ld image count={photo_count}")
                break
        if photo_count is None and raw_html:
            muscache = set(re.findall(r"https://a0\.muscache\.com/im/pictures/[A-Za-z0-9_./-]+", raw_html))
            if muscache:
                photo_count = len(muscache)
                _record(
                    "photo_count",
                    float(photo_count),
                    "low",
                    "firecrawl_html_images",
                    f"unique muscache picture URLs={photo_count}",
                )

    # --- 5. Core Search-Filter Amenities ---
    found_amenities: list[str] = []
    missing_amenities: list[str] = []
    # Only evaluate missing amenities if page actually rendered amenities section or sufficient text
    if len(combined_text) >= 400 and (
        re.search(r"what\s+this\s+place\s+offers|amenities|kitchen|wifi", combined_text, re.IGNORECASE)
    ):
        for name, pat in CORE_AMENITY_PATTERNS.items():
            if pat.search(combined_text):
                found_amenities.append(name)
            else:
                missing_amenities.append(name)
        if found_amenities:
            # Cap missing core amenities estimate sensibly for partial collapsed amenity lists
            missing_est = min(len(missing_amenities), 6)
            _record(
                "missing_core_amenities_count",
                float(missing_est),
                "medium" if re.search(r"show\s+all\s+\d+\s+amenities", combined_text, re.IGNORECASE) else "low",
                "firecrawl_amenities",
                f"Detected {len(found_amenities)}/10 core filters (missing: {', '.join(missing_amenities[:5])})",
            )

    # --- 6. Listing Copy Completeness (Title + Description Richness) ---
    if title or len(md) >= 250:
        copy_score = 0.0
        if 20 <= len(title) <= 55:
            copy_score += 35.0
        elif len(title) >= 10:
            copy_score += 20.0
        desc_len = max(len(description), len(md))
        if desc_len >= 1200:
            copy_score += 35.0
        elif desc_len >= 500:
            copy_score += 22.0
        elif desc_len >= 200:
            copy_score += 10.0
        if re.search(r"the\s+space|guest\s+access|about\s+this\s+space", combined_text, re.IGNORECASE):
            copy_score += 15.0
        if re.search(r"\b\d+\s+(?:guests?|bedrooms?|beds?|baths?)\b", combined_text, re.IGNORECASE):
            copy_score += 15.0
        _record(
            "listing_copy_completeness_pct",
            min(100.0, copy_score),
            "medium",
            "firecrawl_copy_audit",
            f"title_len={len(title)}, text_len={len(md)}",
        )

    # --- 7. Instant Book Friction (0 = Instant Book, 1 = Request-to-Book, 2 = Slow Request-to-Book) ---
    observed_instant_book: bool | None = None
    if re.search(r'"canInstantBook"\s*:\s*true', raw_html, re.IGNORECASE):
        observed_instant_book = True
        _record("instant_book_friction", 0.0, "high", "firecrawl_embedded_json", "canInstantBook=true -> friction=0")
    elif re.search(r'"canInstantBook"\s*:\s*false', raw_html, re.IGNORECASE):
        observed_instant_book = False
        _record("instant_book_friction", 1.0, "high", "firecrawl_embedded_json", "canInstantBook=false -> friction=1")
    elif re.search(r"\brequest\s+to\s+book\b", md, re.IGNORECASE):
        observed_instant_book = False
        _record("instant_book_friction", 1.0, "medium", "firecrawl_markdown", "Request to book detected -> friction=1")
    elif re.search(r"\binstant\s+book\b", md, re.IGNORECASE):
        observed_instant_book = True
        _record("instant_book_friction", 0.0, "medium", "firecrawl_markdown", "Instant Book detected -> friction=0")

    # --- 8. Cancellation Policy Context (metadata — not a v1 subfactor; host_cancellation_rate_pct is private) ---
    observed_cancellation_policy: str | None = None
    if re.search(r"\bnon-?refundable\b", md, re.IGNORECASE):
        observed_cancellation_policy = "non_refundable"
    elif re.search(r"\bstrict\s+cancellation|\bfull\s+refund\s+for\s+48\s+hours\b", md, re.IGNORECASE):
        observed_cancellation_policy = "strict"
    elif re.search(r"\bfirm\s+cancellation|free\s+cancellation\s+.*30\s+days", md, re.IGNORECASE):
        observed_cancellation_policy = "firm"
    elif re.search(r"\bmoderate\s+cancellation|free\s+cancellation\s+.*5\s+days", md, re.IGNORECASE):
        observed_cancellation_policy = "moderate"
    elif re.search(r"\bflexible\s+cancellation|free\s+cancellation\s+before", md, re.IGNORECASE):
        observed_cancellation_policy = "flexible"

    # --- 9. Minimum Stay Nights -> min_stay_excess_nights (vs typical 2-night baseline unless comp_urls override) ---
    observed_min_stay_nights: int | None = None
    m_min_stay = re.search(
        r"(?:\"minNights\"\s*:\s*(\d{1,2})|\b(\d{1,2})[- ]nights?\s+minimum|\bminimum\s+stay(?:\s+of)?\s+(\d{1,2})\s+nights?)",
        combined_text,
        re.IGNORECASE,
    )
    if m_min_stay:
        nights = next(int(g) for g in m_min_stay.groups() if g is not None)
        if 1 <= nights <= 30:
            observed_min_stay_nights = nights
            excess = float(max(0, nights - 2))
            _record(
                "min_stay_excess_nights",
                excess,
                "low",
                "firecrawl_calendar_hint",
                f"observed min_stay={nights}n -> excess={excess}n vs 2n baseline ({m_min_stay.group(0)})",
            )

    # --- 10. Response Time (Hours), Advance Notice (Days), & Booking Window (Months) ---
    observed_response_hours: float | None = None
    if re.search(r"responds?\s+within\s+a\s+few\s+minutes", combined_text, re.IGNORECASE):
        observed_response_hours = 0.2
        _record("response_time_hours", 0.2, "medium", "firecrawl_host_profile", "Responds within a few minutes (~0.2h)")
    elif re.search(r"responds?\s+within\s+an\s+hour|response\s+time\s*:\s*within\s+an\s+hour", combined_text, re.IGNORECASE):
        observed_response_hours = 0.5
        _record("response_time_hours", 0.5, "medium", "firecrawl_host_profile", "Responds within an hour (~0.5h)")
    elif re.search(r"responds?\s+within\s+a\s+few\s+hours|response\s+time\s*:\s*within\s+a\s+few\s+hours", combined_text, re.IGNORECASE):
        observed_response_hours = 3.0
        _record("response_time_hours", 3.0, "medium", "firecrawl_host_profile", "Responds within a few hours (~3.0h)")
    elif re.search(r"responds?\s+within\s+a\s+day|response\s+time\s*:\s*within\s+a\s+day", combined_text, re.IGNORECASE):
        observed_response_hours = 12.0
        _record("response_time_hours", 12.0, "medium", "firecrawl_host_profile", "Responds within a day (~12.0h)")
    elif re.search(r"responds?\s+in\s+a\s+few\s+days", combined_text, re.IGNORECASE):
        observed_response_hours = 48.0
        _record("response_time_hours", 48.0, "medium", "firecrawl_host_profile", "Responds in a few days (~48.0h)")

    # Escalate instant_book_friction to tier 2 if Request-to-Book is paired with slow response (>=6h)
    if observed_instant_book is False and observed_response_hours is not None and observed_response_hours >= 6.0:
        extracted["instant_book_friction"] = 2.0
        provenance["instant_book_friction"] = {
            "value": 2.0,
            "confidence": "medium",
            "source": "firecrawl_booking_friction",
            "evidence": f"Request-to-Book paired with slow response ({observed_response_hours}h) -> friction=2",
        }

    if re.search(r"\bsame[- ]day\s+(?:booking|check-?in)\b", combined_text, re.IGNORECASE):
        _record("advance_notice_days", 0.0, "low", "firecrawl_calendar_hint", "Same-day booking available")
    else:
        m_adv = re.search(
            r"(?:at\s+least\s+(\d)\s+days?\s+(?:advance\s+notice|before\s+check-?in)|(\d)\s+days?\s+advance\s+notice)",
            combined_text,
            re.IGNORECASE,
        )
        if m_adv:
            adv_d = next(int(g) for g in m_adv.groups() if g is not None)
            if 0 <= adv_d <= 30:
                _record("advance_notice_days", float(adv_d), "medium", "firecrawl_calendar_hint", m_adv.group(0))

    m_win = re.search(
        r"(?:book\s+up\s+to\s+(\d{1,2})\s+months?\s+(?:in\s+advance|ahead)|availability\s+window[^\d]{0,16}(\d{1,2})\s+months?)",
        combined_text,
        re.IGNORECASE,
    )
    if m_win:
        win_m = next(int(g) for g in m_win.groups() if g is not None)
        if 1 <= win_m <= 24:
            _record("booking_window_months", float(win_m), "medium", "firecrawl_calendar_hint", m_win.group(0))

    # --- 10b. Visible 90-Day Low Review Detection (only when review blocks visibly exist) ---
    review_block_pat = re.compile(
        r"(?:Rating,\s*([1-5])\s+stars?|([1-5])\s+stars?[^\n]{0,30}(?:ago|yesterday))[^\n]{0,90}?"
        r"(yesterday|\b[1-9]\d?\s+days?\s+ago\b|\b[1-9]\d?\s+weeks?\s+ago\b|\b[1-3]\s+months?\s+ago\b)",
        re.IGNORECASE,
    )
    recent_low_hits = 0
    recent_total_hits = 0
    for m_rev in review_block_pat.finditer(combined_text):
        star_tok = m_rev.group(1) or m_rev.group(2)
        if not star_tok:
            continue
        stars = int(star_tok)
        recent_total_hits += 1
        if stars <= 3:
            recent_low_hits += 1
    if recent_low_hits > 0:
        _record(
            "recent_low_review_count_90d",
            float(min(recent_low_hits, 5)),
            "medium",
            "firecrawl_visible_reviews",
            f"Observed {recent_low_hits} visible <=3-star review(s) within ~90 days",
        )
    elif recent_total_hits >= 3:
        _record(
            "recent_low_review_count_90d",
            0.0,
            "low",
            "firecrawl_visible_reviews",
            f"Observed {recent_total_hits} recent visible reviews, all >=4 stars",
        )

    # --- 10c. Structural Photo Quality Heuristics (ONLY when >=3 gallery images are visibly present) ---
    gallery_alts: list[str] = []
    if raw_html:
        for m_img in re.finditer(
            r'<img[^>]+src=["\']https://a0\.muscache\.com/im/pictures/[^"\']+["\'][^>]*>',
            raw_html[:200_000],
            re.IGNORECASE,
        ):
            tag = m_img.group(0)
            m_alt = re.search(r'alt=["\']([^"\']*)["\']', tag, re.IGNORECASE)
            gallery_alts.append((m_alt.group(1).strip() if m_alt else ""))
    if not gallery_alts and md:
        for m_md_img in re.finditer(r"!\[([^\]]*)\]\(https://a0\.muscache\.com/im/pictures/[^)]+\)", md):
            gallery_alts.append(m_md_img.group(1).strip())
    if len(gallery_alts) >= 3:
        generic_or_empty = sum(
            1
            for alt in gallery_alts
            if len(alt) < 8 or alt.lower() in {"photo", "image", "listing photo", "airbnb"}
        )
        uncaptioned_ratio = generic_or_empty / len(gallery_alts)
        sparse_penalty = 25.0 if (photo_count is not None and photo_count < 12) else (10.0 if (photo_count is not None and photo_count < 18) else 0.0)
        gap_est = round(min(100.0, max(0.0, uncaptioned_ratio * 55.0 + sparse_penalty)), 1)
        _record(
            "photo_quality_gap_score",
            gap_est,
            "low",
            "firecrawl_photo_heuristics",
            f"gallery_imgs={len(gallery_alts)}, uncaptioned={generic_or_empty}, photo_count={photo_count}",
        )

    # --- 11. Observed Multi-Locale Nightly Rate & 2025/2026 Single-Fee vs Split-Fee Cleaning Fee ---
    observed_nightly_rate: float | None = None
    observed_currency: str | None = None
    pricing_display_mode = "unknown"

    m_rate = re.search(
        _CURRENCY_PREFIX_PATTERN + r"\s*(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?|\d{2,5})\s*(?:/\s*night|/nuit|\bper\s+night\b|\bnight\b|\bnuit\b|\bNacht\b)",
        md,
        re.IGNORECASE,
    )
    if m_rate:
        observed_currency = _normalize_currency(m_rate.group(1))
        observed_nightly_rate = _to_float_locale(m_rate.group(2))
    else:
        m_json_price = re.search(
            r'"priceString"\s*:\s*"' + _CURRENCY_PREFIX_PATTERN + r'\s*(\d{1,3}(?:[.,]\d{3})*|\d{2,5})"',
            raw_html,
        )
        if m_json_price:
            observed_currency = _normalize_currency(m_json_price.group(1))
            observed_nightly_rate = _to_float_locale(m_json_price.group(2))

    observed_cleaning_fee: float | None = None
    m_clean = re.search(
        r"cleaning\s+fee[^\d$€£¥A-Za-z]{0,16}" + _CURRENCY_PREFIX_PATTERN + r"\s*(\d{1,4}(?:[.,]\d{1,2})?)",
        md,
        re.IGNORECASE,
    )
    if m_clean:
        observed_cleaning_fee = _to_float_locale(m_clean.group(2))
        pricing_display_mode = "itemized_cleaning_fee"
        if observed_cleaning_fee is not None and observed_nightly_rate and observed_nightly_rate > 0:
            # Standard 2-night stay checkout fee share (%)
            fee_share = (observed_cleaning_fee / (2.0 * observed_nightly_rate + observed_cleaning_fee)) * 100.0
            _record(
                "cleaning_fee_share_pct",
                min(80.0, max(0.0, fee_share)),
                "medium",
                "firecrawl_price_breakdown",
                f"cleaning_fee={observed_cleaning_fee} ({observed_currency or 'UNK'}) vs 2n nightly={observed_nightly_rate}",
            )
    elif re.search(
        r"(?:\bno\s+cleaning\s+fee\b|\bfree\s+cleaning\b|\bcleaning\s+fee\s+included\b|\bincludes?\s+all\s+fees\b|cleaning\s+fee[^\d]{0,10}[$€£]?\s*0\b)",
        combined_text,
        re.IGNORECASE,
    ):
        observed_cleaning_fee = 0.0
        pricing_display_mode = "all_in_or_zero_cleaning_fee"
        _record(
            "cleaning_fee_share_pct",
            0.0,
            "medium",
            "firecrawl_price_breakdown",
            "All-in single-fee pricing or $0 cleaning fee observed",
        )

    superhost = bool(re.search(r"\bsuperhost\b", combined_text, re.IGNORECASE))
    guest_favorite = bool(re.search(r"\bguest\s+favou?rite\b", combined_text, re.IGNORECASE))
    guest_favorite_tier: str | None = None
    if re.search(r"\btop\s+1%\s+of\s+homes\b", combined_text, re.IGNORECASE):
        guest_favorite_tier = "top_1_pct"
        guest_favorite = True
    elif re.search(r"\btop\s+5%\s+of\s+homes\b", combined_text, re.IGNORECASE):
        guest_favorite_tier = "top_5_pct"
        guest_favorite = True
    elif re.search(r"\btop\s+10%\s+of\s+homes\b", combined_text, re.IGNORECASE):
        guest_favorite_tier = "top_10_pct"
        guest_favorite = True
    elif guest_favorite:
        guest_favorite_tier = "standard"

    unobserved_private = [m for m in PRIVATE_HOST_ONLY_METRICS if m not in extracted]
    unobserved_public = [m for m in PUBLIC_SCRAPABLE_METRICS if m not in extracted]

    return {
        "listing_summary": {
            "title_untrusted": wrap_untrusted(title, 140) if title else None,
            "superhost": superhost,
            "guest_favorite": guest_favorite,
            "guest_favorite_tier": guest_favorite_tier,
            "observed_nightly_rate": observed_nightly_rate,
            "observed_currency": observed_currency,
            "observed_cleaning_fee": observed_cleaning_fee,
            "pricing_display_mode": pricing_display_mode,
            "observed_min_stay_nights": observed_min_stay_nights,
            "observed_cancellation_policy": observed_cancellation_policy,
            "observed_instant_book": observed_instant_book,
            "subratings_observed": subrating_vals,
            "amenities_found": found_amenities,
            "amenities_missing_from_core": missing_amenities,
        },
        "trust_boundary": {
            "delimiter_tag": TRUST_DELIMITER_TAG,
            "prompt_injection_flags": injection_flags,
            "untrusted_content_sanitized": True,
        },
        "extracted_metrics": extracted,
        "provenance": provenance,
        "unobserved_private_metrics": unobserved_private,
        "unobserved_public_metrics": unobserved_public,
    }


def benchmark_against_comps(
    target_extracted: Mapping[str, Any],
    comp_snapshots: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Derive empirical ADR vs comp-set % from scraped comparable Airbnb listings."""
    target_summary = target_extracted.get("listing_summary") or {}
    target_rate = target_summary.get("observed_nightly_rate")
    target_currency = target_summary.get("observed_currency")

    comp_rates: list[float] = []
    comp_min_stays: list[float] = []
    comp_photos: list[float] = []
    comp_ratings: list[float] = []
    currency_mismatch_excluded = 0
    for snap in comp_snapshots:
        csum = snap.get("listing_summary") or {}
        crate = csum.get("observed_nightly_rate")
        ccur = _normalize_currency(csum.get("observed_currency"))
        tcur = _normalize_currency(target_currency)
        if crate is not None and crate > 0:
            if tcur and ccur and ccur != tcur:
                currency_mismatch_excluded += 1
            else:
                comp_rates.append(float(crate))
        if csum.get("observed_min_stay_nights") is not None:
            comp_min_stays.append(float(csum["observed_min_stay_nights"]))
        cmetrics = snap.get("extracted_metrics") or {}
        if "photo_count" in cmetrics:
            comp_photos.append(float(cmetrics["photo_count"]))
        if "overall_rating" in cmetrics:
            comp_ratings.append(float(cmetrics["overall_rating"]))

    derived: dict[str, float] = {}
    provenance: dict[str, dict[str, Any]] = {}
    comp_median_rate = statistics.median(comp_rates) if comp_rates else None
    if target_rate is not None and comp_median_rate is not None and comp_median_rate > 0:
        adr_diff_pct = ((float(target_rate) - comp_median_rate) / comp_median_rate) * 100.0
        adr_diff_pct = max(-80.0, min(150.0, round(adr_diff_pct, 2)))
        derived["adr_vs_comp_pct"] = adr_diff_pct
        provenance["adr_vs_comp_pct"] = {
            "value": adr_diff_pct,
            "confidence": "medium" if len(comp_rates) >= 3 else "low",
            "source": "firecrawl_comp_benchmark",
            "evidence": (
                f"target_rate={target_rate} ({_normalize_currency(target_currency) or 'UNK'}) vs "
                f"median_comp_rate={round(comp_median_rate, 2)} (n={len(comp_rates)} comps)"
            ),
        }

    target_min_stay = target_summary.get("observed_min_stay_nights")
    comp_median_min_stay = statistics.median(comp_min_stays) if comp_min_stays else None
    if target_min_stay is not None and comp_median_min_stay is not None:
        excess_nights = max(0.0, round(float(target_min_stay) - float(comp_median_min_stay), 2))
        derived["min_stay_excess_nights"] = excess_nights
        provenance["min_stay_excess_nights"] = {
            "value": excess_nights,
            "confidence": "medium" if len(comp_min_stays) >= 3 else "low",
            "source": "firecrawl_comp_benchmark",
            "evidence": (
                f"target_min_stay={target_min_stay}n vs median_comp_min_stay={round(comp_median_min_stay, 1)}n "
                f"(n={len(comp_min_stays)} comps)"
            ),
        }

    return {
        "comp_count": len(comp_snapshots),
        "comp_rates_observed": len(comp_rates),
        "currency_mismatch_excluded_count": currency_mismatch_excluded,
        "target_currency": _normalize_currency(target_currency),
        "comp_median_nightly_rate": round(comp_median_rate, 2) if comp_median_rate is not None else None,
        "comp_median_min_stay_nights": round(comp_median_min_stay, 1) if comp_median_min_stay is not None else None,
        "comp_median_photo_count": round(statistics.median(comp_photos), 1) if comp_photos else None,
        "comp_median_rating": round(statistics.median(comp_ratings), 2) if comp_ratings else None,
        "derived_metrics": derived,
        "provenance": provenance,
    }
