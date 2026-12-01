# Security Policy

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's **Security -> Report a vulnerability** form on this
repository. Do not open public issues for security problems. Include steps to reproduce and the affected
version. You should receive an acknowledgement within a few days.

## Supported versions

Only the latest release on the `main` branch receives fixes.

## Security design

| Control | Implementation |
|---|---|
| Passwords | Argon2id (`argon2-cffi`), rehash on parameter change, constant-time comparison incl. unknown users |
| Sessions | 15-minute JWT access token kept in memory (HS256, `exp`/`iat`/`type`/`ver` validated); 14-day opaque refresh token in an `httpOnly`, `Secure` (production), `SameSite=Lax` cookie scoped to `/api/auth`, stored as SHA-256 hash, rotated on every use, token-family revocation on reuse |
| Session revocation | Password change/reset increments `token_version` (invalidates access tokens) and revokes refresh tokens |
| Password reset | Single-use random token, stored hashed, 60-minute expiry, link token in URL fragment, identical response for unknown e-mails, per-e-mail and per-IP rate limits |
| CSRF | Bearer tokens for the API; cookie endpoints (`/refresh`, `/logout`) require a custom `X-Requested-With` header; `SameSite` cookie |
| Access control | Every workspace route resolves membership first; non-members get 404 (no existence disclosure); objects are always queried with their `workspace_id`; roles Owner > Admin > Researcher > Viewer; last owner cannot be removed or demoted |
| Input validation | Pydantic v2 models with length limits on every field; 1 MB request body limit; enums for roles/depth/categories |
| SQL injection | SQLAlchemy ORM / bound parameters only |
| XSS | React escapes all text; no `dangerouslySetInnerHTML` (enforced by ESLint rule); only `http(s)` URLs become links (`rel="noopener noreferrer nofollow"`); strict CSP (`script-src 'self'`, `frame-ancestors 'none'`) |
| SSRF | Server-side fetching only for URLs returned by the search provider; http/https only, ports 80/443 only, no credentials, internal host names rejected, every resolved address must be globally routable (blocks loopback, RFC 1918, link-local incl. `169.254.169.254`, CGNAT, IPv6 ULA, IPv4-mapped forms, numeric/octal/hex hosts); the connection is pinned to the validated IP (DNS-rebinding safe) with TLS SNI/certificate checks on the host name; each redirect is re-validated (max 3); proxies from the environment are ignored; 10 s timeout; 2 MB cap; robots.txt honoured (5xx = disallow) |
| Prompt injection | Retrieved content is passed as JSON inside a delimited untrusted block (delimiter look-alikes removed); system rules forbid following embedded instructions; outputs are schema-validated; citations must reference provided source ids; quoted evidence must appear verbatim; the model has no tools and no access to secrets or other workspaces |
| Rate limiting | Per-IP API limit, stricter limits for auth/reset/export/chat, per-run search/AI/token budgets, monthly and concurrent run quotas |
| Secrets | Only from environment variables; never returned by the API (status endpoint lists provider *names*); never logged; `.env` is git-ignored; production refuses to start without a 32+ character JWT secret |
| Exports | Generated in memory per authorised request, `Content-Disposition: attachment`, `Cache-Control: no-store`, sanitised file names, CSV formula-injection neutralised |
| Logging | Method, path (no query string), status, duration and request id; audit events store actions without passwords/tokens |
| Headers | CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, HSTS in production; API docs disabled in production |
| Data deletion | Sources, projects, workspaces and accounts can be deleted; database cascades remove dependent rows |
| Containers | Non-root user, no secrets baked into the image, `.dockerignore` excludes `.env` and databases |

## Known limitations

* Rate limits are held in process memory and apply per instance.
* `X-Forwarded-For` is trusted only from `FORWARDED_ALLOW_IPS` (default `127.0.0.1`; Render sets `*` because its
  load balancer is the only client).
* Registration reveals whether an e-mail is already registered (HTTP 409) - mitigated by rate limits.
* In development without SMTP the password-reset link is printed to the server console. This never happens
  with `APP_ENV=production`.
* `/api/system/status` is public and lists which provider *types* and models are configured (no keys).
