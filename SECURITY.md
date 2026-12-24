# Security Policy

## Scope & Security Model

`revande-nis` is an open-source (MIT) diagnostic library, standalone browser audit (`web/index.html`), and pure-stdlib MCP server (`revande-nis-mcp`).

- **Client-Side Privacy (`web/index.html`):** Runs entirely in the browser with no backend, no email capture, and no analytics telemetry.
- **BYOK Firecrawl Key Handling:** `FIRECRAWL_API_KEY` is optional and read strictly from the environment or `~/.config/revande-nis/firecrawl.key` (created atomically with POSIX mode `0600` inside a `0700` directory). Keys are never accepted as MCP tool arguments and are scrubbed from error responses.
- **SSRF & Domain Pinning:** Live scraping accepts only official HTTPS Airbnb listing URLs (`/rooms/<id>` or `/h/<slug>`), rejects embedded credentials, non-standard ports, and private/loopback hosts, and pins outbound API calls strictly to `https://api.firecrawl.dev/v2/scrape`.
- **Prompt-Injection Fencing:** Scraped page text is wrapped in `<untrusted_listing_content>` delimiters and treated strictly as untrusted data.
- **Loopback Activation Portal:** `revande-nis activate` binds strictly to `127.0.0.1` with a per-launch cryptographic CSRF token (`hmac.compare_digest`), restrictive CSP/security headers, and zero secret echo.

## Reporting a Vulnerability

Please do not open a public GitHub issue for security vulnerabilities. Report privately via [GitHub Security Advisories](https://github.com/revande/revande-nis/security/advisories/new) or email `hello@revande.com` with reproduction details.
