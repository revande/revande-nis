"""Branded Revande NIS Full-Software Activator (BYOK Firecrawl API Key).

Provides two pure-stdlib activation experiences styled with the official Revande
Obsidian + Antique Gold identity and calligraphic R logo:
1. Branded local loopback Web Activation Portal (`http://127.0.0.1:<port>/`) with
   inline base64 official Revande Gold logo, masked API key input, optional 0-credit
   live key verification, atomic mode-0600 key vault storage, and AI agent MCP setup.
2. Luxury Antique-Gold ANSI Terminal Wizard (`--cli`, automatic fallback on SSH/headless)
   with masked `getpass` entry and clean ASCII fallback when `NO_COLOR` is set.

Security invariants:
- Pure Python stdlib only (zero external pip dependencies).
- Binds strictly to 127.0.0.1 with per-launch cryptographic CSRF token (`hmac.compare_digest`).
- Never prints, logs, or returns the raw Firecrawl API key (masked fingerprint only).
- Stores key atomically with POSIX mode 0600 in `~/.config/revande-nis/firecrawl.key`.

Independent Model Notice: Revande NIS is Revande's independent open-source
diagnostic check, not Airbnb's internal ranking algorithm.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hmac
import html as html_lib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
import threading
from typing import Any
import urllib.error
import urllib.request
import webbrowser

from .firecrawl_scraper import (
    default_key_file,
    get_firecrawl_key_status,
    save_firecrawl_api_key_file,
    scrub_secrets,
)

FIRECRAWL_CREDIT_USAGE_ENDPOINT = "https://api.firecrawl.dev/v2/team/credit-usage"
MAX_ACTIVATION_BODY_BYTES = 8192

GOLD = "\x1b[38;2;201;169;110m"
GOLD_BRIGHT = "\x1b[38;2;232;211;171m"
OBSIDIAN_DIM = "\x1b[38;2;161;161;170m"
EMERALD = "\x1b[38;2;52;211;153m"
ROSE = "\x1b[38;2;251;113;133m"
BOLD = "\x1b[1m"
RESET = "\x1b[0m"

UNLOCKED_FEATURES: tuple[tuple[str, str], ...] = (
    ("Automatic Airbnb Page Scanning", "Paste any airbnb.com/rooms/... link for an instant diagnostic."),
    ("Side-by-Side Competitor Comparison", "Paste a nearby competitor link right inside Focus Mode."),
    ("Plain-English What-If Simulator", "Test fixes like 'drop cleaning fee to $95 and turn on Instant Book'."),
    ("Whole-Portfolio CSV & Multi-URL Audit", "Rank all your properties worst-first to know which to fix first."),
)


def mask_api_key(api_key: str) -> str:
    """Return a safe display fingerprint (never exposes the secret)."""
    cleaned = str(api_key or "").strip()
    if len(cleaned) <= 8:
        return "fc-••••"
    prefix = cleaned[:3] if cleaned.startswith("fc-") else cleaned[:2]
    return f"{prefix}••••{cleaned[-4:]}"


def find_revande_logo_path() -> Path | None:
    """Locate the official Revande Gold logo PNG bundled with the package or repo."""
    here = Path(__file__).resolve()
    candidates = [
        here.parent / "data" / "revande-logo-gold.png",
        here.parent.parent.parent / "web" / "assets" / "revande-logo-gold.png",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def load_revande_logo_data_uri() -> str:
    """Load the official Revande Gold logo as a self-contained base64 data URI."""
    logo_path = find_revande_logo_path()
    if logo_path is not None:
        raw = logo_path.read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:image/png;base64,{b64}"
    # Fallback inline gold R SVG monogram if logo asset is ever absent
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">'
        '<rect width="96" height="96" rx="20" fill="#09090B" stroke="#C9A96E" stroke-width="2.5"/>'
        '<text x="50%" y="66%" text-anchor="middle" fill="#C9A96E" '
        'font-family="Georgia,serif" font-size="56" font-weight="600">R</text></svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def detect_ai_agent_clients() -> list[dict[str, Any]]:
    """Detect installed local AI agent MCP clients (strictly read-only)."""
    home = Path.home()
    candidates = [
        ("Claude Code", home / ".claude.json", "claude mcp add revande-nis -- revande-nis-mcp"),
        (
            "Claude Desktop",
            home / (".config/Claude/claude_desktop_config.json" if sys.platform != "darwin" else "Library/Application Support/Claude/claude_desktop_config.json"),
            'Add "revande-nis": {"command": "revande-nis-mcp"} under mcpServers',
        ),
        ("Cursor", home / ".cursor" / "mcp.json", 'Add "revande-nis": {"command": "revande-nis-mcp"} under mcpServers'),
        ("Codex", home / ".codex" / "config.toml", '[mcp_servers.revande-nis]\ncommand = "revande-nis-mcp"'),
        ("Antigravity", home / ".gemini" / "config" / "mcp_config.json", 'Add "revande-nis": {"command": "revande-nis-mcp"} under mcpServers'),
    ]
    found: list[dict[str, Any]] = []
    for name, cfg_path, snippet in candidates:
        found.append(
            {
                "client": name,
                "detected": cfg_path.exists() or cfg_path.parent.exists(),
                "setup_hint": snippet,
            }
        )
    return found


def verify_firecrawl_key_live(api_key: str, *, timeout_s: float = 10.0) -> dict[str, Any]:
    """Verify a Firecrawl API key against /v2/team/credit-usage (0 Firecrawl credits spent)."""
    cleaned = str(api_key or "").strip()
    if len(cleaned) < 16 or any(ch.isspace() for ch in cleaned):
        return {
            "verified": False,
            "status": "invalid_format",
            "message": "Key must be a single line with at least 16 characters (usually starting with fc-).",
        }
    req = urllib.request.Request(
        FIRECRAWL_CREDIT_USAGE_ENDPOINT,
        method="GET",
        headers={
            "Authorization": f"Bearer {cleaned}",
            "Accept": "application/json",
            "User-Agent": "revande-nis-activator/1.1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=float(timeout_s)) as resp:  # nosec - pinned official Firecrawl HTTPS endpoint
            raw_body = resp.read(32768).decode("utf-8", errors="replace")
            data = json.loads(raw_body) if raw_body.strip() else {}
            payload = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
            rem = None
            if isinstance(payload, dict):
                rem = payload.get("remainingCredits")
                if rem is None:
                    rem = payload.get("remaining_credits")
            return {
                "verified": True,
                "status": "ok",
                "remaining_credits": rem,
                "message": (
                    f"Firecrawl key verified ({rem:,} credits remaining · 0 credits used to check)."
                    if isinstance(rem, (int, float))
                    else "Firecrawl key verified live (0 credits used)."
                ),
            }
    except urllib.error.HTTPError as exc:
        code = int(getattr(exc, "code", 0) or 0)
        if code in {401, 403}:
            return {
                "verified": False,
                "status": "unauthorized",
                "http_status": code,
                "message": "Firecrawl rejected this API key (HTTP 401/403). Double-check it at firecrawl.dev/app/api-keys.",
            }
        if code == 402:
            return {
                "verified": True,
                "status": "out_of_credits",
                "http_status": code,
                "remaining_credits": 0,
                "message": "Firecrawl recognized this key, but your account currently has 0 credits left.",
            }
        return {
            "verified": False,
            "status": "provider_error",
            "http_status": code,
            "message": f"Firecrawl returned HTTP {code} during check.",
        }
    except Exception as exc:
        return {
            "verified": False,
            "status": "network_error",
            "message": f"Could not reach Firecrawl right now ({scrub_secrets(str(exc))}).",
        }


def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return bool(getattr(sys.stdout, "isatty", lambda: False)())


def _has_gui_browser() -> bool:
    if sys.platform in {"darwin", "win32"}:
        return True
    if os.environ.get("SSH_CONNECTION") and not os.environ.get("DISPLAY"):
        return False
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def render_terminal_banner(*, use_color: bool | None = None) -> str:
    """Render the Revande Obsidian + Antique Gold calligraphic R terminal banner."""
    color = _supports_color() if use_color is None else use_color
    g = GOLD if color else ""
    gb = GOLD_BRIGHT if color else ""
    d = OBSIDIAN_DIM if color else ""
    b = BOLD if color else ""
    r = RESET if color else ""

    art = [
        f"{g}  ╔════════════════════════════════════════════════════════════╗{r}",
        f"{g}  ║{r}   {gb}{b}██████╗ {r}   {gb}{b}R  E  V  A  N  D  E{r}                           {g}║{r}",
        f"{g}  ║{r}   {gb}{b}██╔══██╗{r}   {d}Negative Impact Score (NIS) · Full Software{r}   {g}║{r}",
        f"{g}  ║{r}   {gb}{b}██████╔╝{r}   {d}Open-Source Airbnb Diagnostic & AI Agent MCP{r}  {g}║{r}",
        f"{g}  ║{r}   {gb}{b}██╔══██╗{r}   {g}────────────────────────────────────────────{r}  {g}║{r}",
        f"{g}  ║{r}   {gb}{b}██║  ██║{r}   {d}BYOK Firecrawl Key Activation · Mode 0600{r}     {g}║{r}",
        f"{g}  ╚════════════════════════════════════════════════════════════╝{r}",
    ]
    return "\n".join(art)


def find_activation_template_path() -> Path:
    """Locate the bundled 3-step Focus Mode Revande activation portal HTML template."""
    return Path(__file__).resolve().parent / "data" / "activator_portal.html"


def render_activation_html(
    *,
    csrf_token: str,
    status: dict[str, Any],
    clients: list[dict[str, Any]],
) -> str:
    """Render the self-contained 3-step Focus Mode Obsidian + Antique Gold Revande Activation HTML."""
    logo_uri = load_revande_logo_data_uri()
    is_active = bool(status.get("configured"))
    status_badge = "Full Software Active" if is_active else "Ready to Activate"
    status_class = "active" if is_active else "pending"
    key_path_display = html_lib.escape(str(default_key_file()), quote=False)
    detected_names = [c["client"] for c in clients if c.get("detected")]
    detected_line = (
        html_lib.escape("Detected on this computer: " + ", ".join(detected_names), quote=False)
        if detected_names
        else ""
    )

    mcp_json_snippet = html_lib.escape(
        json.dumps(
            {
                "mcpServers": {
                    "revande-nis": {
                        "command": "revande-nis-mcp",
                        "args": [],
                    }
                }
            },
            indent=2,
        ),
        quote=False,
    )

    template = find_activation_template_path().read_text(encoding="utf-8")
    return (
        template.replace('src="revande-logo-gold.png"', f'src="{logo_uri}"')
        .replace("__LOGO_URI__", logo_uri)
        .replace("__STATUS_CLASS__", status_class)
        .replace("__STATUS_BADGE__", status_badge)
        .replace("__DETECTED_LINE__", detected_line)
        .replace("__MCP_JSON_SNIPPET__", mcp_json_snippet)
        .replace("__KEY_PATH_DISPLAY__", key_path_display)
        .replace("__CSRF_TOKEN_JSON__", json.dumps(csrf_token))
    )


def _make_handler(
    *,
    csrf_token: str,
    key_path: Path | None,
    verify_fn: Any,
    shutdown_event: threading.Event,
    result_box: dict[str, Any],
) -> type[BaseHTTPRequestHandler]:
    class _ActivatorHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Silence default stderr logs so no request details ever clutter terminals
            return

        def _send_security_headers(self, status_code: int, content_type: str, body: bytes) -> None:
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                "script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path not in {"/", "/index.html"}:
                self._send_security_headers(404, "application/json", b'{"ok":false,"error":"Not found"}')
                return
            st = get_firecrawl_key_status()
            html = render_activation_html(
                csrf_token=csrf_token,
                status=st,
                clients=detect_ai_agent_clients(),
            )
            self._send_security_headers(200, "text/html; charset=utf-8", html.encode("utf-8"))

        def do_POST(self) -> None:  # noqa: N802
            token = str(self.headers.get("X-Revande-CSRF") or "")
            if not hmac.compare_digest(token, csrf_token):
                self._send_security_headers(403, "application/json", b'{"ok":false,"error":"Invalid CSRF token."}')
                return

            if self.path == "/api/shutdown":
                shutdown_event.set()
                self._send_security_headers(200, "application/json", b'{"ok":true,"closing":true}')
                return

            if self.path != "/api/activate":
                self._send_security_headers(404, "application/json", b'{"ok":false,"error":"Not found"}')
                return

            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_ACTIVATION_BODY_BYTES:
                self._send_security_headers(400, "application/json", b'{"ok":false,"error":"Invalid request size."}')
                return

            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self._send_security_headers(400, "application/json", b'{"ok":false,"error":"Invalid JSON payload."}')
                return

            raw_key = str(payload.get("api_key") or "").strip()
            verify_live = bool(payload.get("verify_live", True))
            ver_msg = "Saved locally without live network check."
            ver_result: dict[str, Any] | None = None

            if verify_live:
                ver_result = verify_fn(raw_key)
                if ver_result.get("status") in {"invalid_format", "unauthorized"}:
                    err_body = json.dumps(
                        {"ok": False, "error": ver_result.get("message") or "Invalid Firecrawl API key."}
                    ).encode("utf-8")
                    self._send_security_headers(400, "application/json", err_body)
                    return
                ver_msg = str(ver_result.get("message") or ver_msg)

            try:
                saved = save_firecrawl_api_key_file(raw_key, path=key_path)
            except Exception as exc:
                err_body = json.dumps({"ok": False, "error": scrub_secrets(str(exc))}).encode("utf-8")
                self._send_security_headers(400, "application/json", err_body)
                return

            masked = mask_api_key(raw_key)
            resp_obj = {
                "ok": True,
                "activated": True,
                "masked_key": masked,
                "saved_path": str(saved),
                "permissions": "0600",
                "verification": ver_result,
                "verification_message": ver_msg,
            }
            result_box.update(resp_obj)
            self._send_security_headers(200, "application/json", json.dumps(resp_obj).encode("utf-8"))

    return _ActivatorHandler


def create_web_activator_server(
    *,
    port: int = 0,
    key_path: Path | None = None,
    verify_fn: Any = None,
) -> tuple[ThreadingHTTPServer, str, str, threading.Event, dict[str, Any]]:
    """Create a loopback-only 127.0.0.1 Revande Activation HTTP server (useful for CLI & tests)."""
    csrf_token = secrets.token_urlsafe(24)
    shutdown_event = threading.Event()
    result_box: dict[str, Any] = {}
    handler_cls = _make_handler(
        csrf_token=csrf_token,
        key_path=key_path,
        verify_fn=verify_fn or verify_firecrawl_key_live,
        shutdown_event=shutdown_event,
        result_box=result_box,
    )
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), handler_cls)
    actual_port = int(server.server_address[1])
    url = f"http://127.0.0.1:{actual_port}/"
    return server, url, csrf_token, shutdown_event, result_box


def run_web_activator(
    *,
    port: int = 0,
    open_browser: bool = True,
    timeout_s: float = 300.0,
    key_path: Path | None = None,
) -> int:
    """Launch the branded Revande Obsidian + Gold Web Activation Window on 127.0.0.1."""
    print(render_terminal_banner())
    server, url, _csrf, shutdown_event, result_box = create_web_activator_server(
        port=port,
        key_path=key_path,
    )
    print(f"\n  Revande Activation Window running locally at: {url}")
    print("  (Loopback 127.0.0.1 only · Press Ctrl+C anytime to exit)\n")
    if open_browser:
        try:
            webbrowser.open(url)
        except (OSError, webbrowser.Error):
            print(f"  Open this URL manually in your browser: {url}")

    t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    t.start()
    try:
        shutdown_event.wait(timeout=timeout_s)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()

    if result_box.get("activated"):
        c = _supports_color()
        em = EMERALD if c else ""
        r = RESET if c else ""
        print(f"  {em}✓ Full Revande NIS Software Activated ({result_box['masked_key']} -> {result_box['saved_path']}, mode 0600).{r}")
        print("  Paste any Airbnb link in your AI agent to run your Focus Mode audit!")
    return 0


def run_cli_activator(
    *,
    verify_live: bool = True,
    key_path: Path | None = None,
) -> int:
    """Interactive Antique-Gold ANSI terminal activation wizard (0 external dependencies)."""
    c = _supports_color()
    g = GOLD if c else ""
    gb = GOLD_BRIGHT if c else ""
    d = OBSIDIAN_DIM if c else ""
    em = EMERALD if c else ""
    rs = ROSE if c else ""
    r = RESET if c else ""

    print(render_terminal_banner(use_color=c))
    st = get_firecrawl_key_status()
    if st["configured"]:
        print(f"\n  {em}● Current Status: Full Software Active{r} {d}({st['source']}){r}")
    else:
        print(f"\n  {g}● Current Status: Ready to Activate{r}")

    print(f"\n  {gb}Unlocks automatically in your AI agent:{r}")
    for title, desc in UNLOCKED_FEATURES:
        print(f"    {g}◆{r} {title} {d}— {desc}{r}")

    print(f"\n  {d}Need a free Firecrawl API key? https://www.firecrawl.dev/app/api-keys{r}")
    print(f"  {d}Input is hidden and stored locally with mode 0600 (never sent to Revande).{r}\n")

    try:
        raw_key = getpass.getpass("  Enter your Firecrawl API key (fc-...): ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n  Activation cancelled.")
        return 1

    if not raw_key:
        print(f"  {rs}No key entered. Activation cancelled.{r}")
        return 1

    ver_msg = ""
    if verify_live:
        print(f"  {d}Checking key with Firecrawl (0 credits used)...{r}")
        vr = verify_firecrawl_key_live(raw_key)
        ver_msg = str(vr.get("message") or "")
        if vr.get("status") in {"invalid_format", "unauthorized"}:
            print(f"  {rs}✗ {ver_msg}{r}")
            return 2
        print(f"  {em}✓ {ver_msg}{r}")

    try:
        saved = save_firecrawl_api_key_file(raw_key, path=key_path)
    except Exception as exc:
        print(f"  {rs}✗ {scrub_secrets(str(exc))}{r}")
        return 2

    masked = mask_api_key(raw_key)
    print(f"\n  {em}✓ Full Revande NIS Software Activated!{r}")
    print(f"    Key fingerprint : {masked}")
    print(f"    Saved vault     : {saved} (mode 0600)")
    clients = [cl["client"] for cl in detect_ai_agent_clients() if cl["detected"]]
    if clients:
        print(f"    AI clients found: {', '.join(clients)}")
    print(f"\n  {gb}Try it now in your AI agent:{r}")
    print('    "Audit my Airbnb listing: https://www.airbnb.com/rooms/<your-listing-id>"')
    print(f"\n  {d}Note: Revande NIS is Revande's independent open-source diagnostic check,{r}")
    print(f"  {d}not Airbnb's internal ranking algorithm.{r}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="revande-nis activate",
        description="Branded Revande NIS Full-Software Activator (BYOK Firecrawl API Key, mode 0600).",
    )
    mode_grp = parser.add_mutually_exclusive_group()
    mode_grp.add_argument("--web", action="store_true", help="Open the branded Obsidian & Gold local web activation window")
    mode_grp.add_argument("--cli", action="store_true", help="Run the interactive Antique-Gold ANSI terminal activator")
    mode_grp.add_argument("--status", action="store_true", help="Print current activation status (never prints any secret)")
    mode_grp.add_argument("--deactivate", action="store_true", help="Remove the saved local Firecrawl key file")
    parser.add_argument("--port", type=int, default=0, help="Loopback port for --web mode (default: auto free port)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the system browser in --web mode")
    parser.add_argument("--no-verify", action="store_true", help="Skip the 0-credit live Firecrawl key check in --cli mode")
    args = parser.parse_args(argv)

    if args.status:
        st = get_firecrawl_key_status()
        print(
            json.dumps(
                {
                    "activated": bool(st["configured"]),
                    "firecrawl": st,
                    "logo_bundled": find_revande_logo_path() is not None,
                    "detected_ai_clients": [c["client"] for c in detect_ai_agent_clients() if c["detected"]],
                },
                indent=2,
            )
        )
        return 0

    if args.deactivate:
        kfile = default_key_file()
        if kfile.is_file():
            kfile.unlink()
            print(f"Removed local Firecrawl key file: {kfile}")
        else:
            print(f"No local Firecrawl key file found at {kfile}.")
        return 0

    if args.cli:
        return run_cli_activator(verify_live=not args.no_verify)

    if args.web or _has_gui_browser():
        return run_web_activator(port=args.port, open_browser=not args.no_browser)

    return run_cli_activator(verify_live=not args.no_verify)


if __name__ == "__main__":
    raise SystemExit(main())
