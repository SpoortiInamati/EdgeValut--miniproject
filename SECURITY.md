# Security Policy

## Reporting a Vulnerability

Please do not open a public issue for security vulnerabilities. Report them privately to the repository maintainers via GitHub Security Advisories or direct contact with the project owner.

## Configuration Guidelines

- Always set `EDGEVAULT_SECRET_KEY` to a long random value in production; leaving it unset generates an ephemeral per-process key.
- Set `EDGEVAULT_REQUIRE_AUTH=true` in production so `get_current_user` fails closed (`HTTP 401`) without a valid Bearer token.
- Restrict `EDGEVAULT_ALLOWED_ORIGINS` to the exact origins serving your UI.
- Tune `EDGEVAULT_AUTH_RATE_LIMIT` (default `20` requests/min/IP) and place the app behind TLS and a reverse proxy.
- Leave `SUPABASE_*` environment variables blank unless you intentionally enable cloud sync.
- Rotate any credentials that may have been committed in earlier Git history before deploying.

## Current Security Controls

- Passwords are hashed with PBKDF2-HMAC-SHA256 (200,000 iterations) and verified with `hmac.compare_digest`. Legacy `sha256$` hashes remain verifiable for existing accounts; plaintext values are rejected.
- `POST /api/auth/register` rejects duplicate emails with `409 Conflict` and does not forward plaintext passwords to Supabase.
- `POST /api/auth/login` ignores `role_session` to prevent privilege escalation, and auth endpoints apply sliding-window rate limiting (`HTTP 429`).
- Responses include defensive security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`) and `X-Request-ID`.
- Note: When `EDGEVAULT_REQUIRE_AUTH=false` (the local demo default), some read/diagnostic endpoints remain open for convenience. Do not expose the server directly to the public internet without setting `EDGEVAULT_REQUIRE_AUTH=true` and enforcing role checks on every route.
