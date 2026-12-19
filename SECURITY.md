# Security Policy

## Reporting a Vulnerability

Please do not open a public issue for security vulnerabilities. Report them privately to the repository maintainers via GitHub Security Advisories or direct contact with the project owner.

## Configuration Guidelines

- Always set `EDGEVAULT_SECRET_KEY` to a long random value in production; leaving it unset generates an ephemeral per-process key.
- Restrict `EDGEVAULT_ALLOWED_ORIGINS` to the exact origins serving your UI.
- Leave `SUPABASE_*` environment variables blank unless you intentionally enable cloud sync.
- Rotate any credentials that may have been committed in earlier Git history before deploying.

## Current Auth Posture

This project is an academic mini-project:

- Passwords are hashed with PBKDF2-HMAC-SHA256 (200,000 iterations) and verified with `hmac.compare_digest`. Legacy `sha256$` hashes remain verifiable for existing accounts.
- `POST /api/auth/register` rejects duplicate emails with `409 Conflict` and does not forward plaintext passwords to Supabase.
- Some non-auth endpoints (such as storage diagnostics, analytics, ML inference, and user listing) allow unauthenticated access for local demo convenience. Do not expose this server directly to the public internet without adding authentication enforcement on every route and placing it behind TLS.
