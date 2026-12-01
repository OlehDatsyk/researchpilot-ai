# ResearchPilot AI - Project Review and Audit

**Version:** 1.0.0 · **Review date:** 2026-12-01 · **Reviewer:** automated build-and-audit session (Claude Code)

This document records what was built, how it was audited, what was found and fixed, and what risks remain.
It does not claim that AI-generated research is accurate; the product is designed to make claims checkable.

## 1. Audit scope

Backend (FastAPI, models, migrations, auth, RBAC, pipeline, providers, fetcher, worker, exports), frontend
(React app, API client, rendering of untrusted content), Docker image, Docker Compose, Render Blueprint,
start scripts and CI workflow. Live paid APIs were **not** called; all provider behaviour was tested with
mocked HTTP transports and deterministic, labelled fixtures.

## 2. Architecture assessment

| Area | Assessment |
|---|---|
| Structure | Clear separation: routers -> services (research, reports, search, ai) -> models. Providers sit behind small abstract interfaces, so adding a provider is one class. |
| Background jobs | Database-backed queue avoids Redis. Atomic claim + partial unique index prevent duplicate execution; heartbeat + stale recovery prevent permanently "running" jobs; checkpointed steps allow resume/retry. |
| Data model | 18 tables with foreign keys, `ON DELETE` cascades, check constraints for enums, unique constraints (membership, source per project, collection name) and indexes on workspace/time access paths. Timezone-aware timestamps on SQLite and PostgreSQL. |
| Frontend | Route-level code splitting, React Query for loading/error states and polling, accessible Radix primitives, no raw HTML rendering. |
| Deployment | One Docker image serving API + UI from one origin; migrations on start; health/readiness endpoints. |
| Dead code / duplication | Unused helpers found during review were removed; shared logic (citation finalisation, source maps) lives in one module used by the pipeline and by report refresh. |

## 3. Security findings

Tested by automated tests (see section 7) and manual review/probing.

| # | Finding | Severity | Status |
|---|---|---|---|
| S1 | No request body size limit - a client could post very large JSON bodies | Medium | **Fixed**: 1 MB limit (413), chunked bodies without length rejected; test added |
| S2 | Uvicorn trusted `X-Forwarded-For` from any peer in the container start script, allowing per-IP rate-limit bypass when the container is directly reachable (e.g. Docker Compose) | Medium | **Fixed**: default `FORWARDED_ALLOW_IPS=127.0.0.1`; only `render.yaml` sets `*` (Render's proxy is the sole client) |
| S3 | Deleting a project during a run made the worker log a crash trace | Low | **Fixed**: pipeline detects the deleted run and stops cleanly (`deleted`); test added |
| S4 | Bandit B311 (random for retry jitter), B406 (`saxutils.escape`) | Info | False positives - annotated with justification |
| S5 | Registration discloses existing e-mails (409) | Low | Accepted, rate limited, documented |
| S6 | In-process rate limits are per instance | Low | Accepted, documented |

Verified controls (all covered by tests unless noted):

* **Authentication bypass / token forgery**: missing, malformed, wrong-secret, `alg=none`, expired and wrong-type
  tokens rejected; password change/reset invalidates existing access tokens; refresh-token reuse revokes the family.
* **Broken access control / IDOR / cross-workspace leakage**: another user's workspace endpoints return 404;
  object ids from workspace A used through workspace B (projects, runs, sources, reports, exports, collections)
  return 404; viewer/researcher/admin/owner permissions enforced; last owner protected.
* **SQL injection**: ORM with bound parameters only; search/filter values never interpolated.
* **XSS**: React text rendering only (ESLint bans `dangerouslySetInnerHTML`); `javascript:`/`data:` URLs are
  never rendered as links (frontend test); Markdown export escapes titles; strict CSP verified on responses.
* **CSRF**: cookie endpoints require a custom header (test); API uses bearer tokens.
* **SSRF / URL bypass / DNS rebinding / redirects**: 27 parametrised unsafe URLs rejected (localhost, decimal,
  hex and octal IPs, RFC 1918, `169.254.169.254`, CGNAT, `[::1]`, `[::ffff:127.0.0.1]`, ULA, link-local,
  `.internal`, credentials, non-HTTP schemes, non-standard ports, CRLF injection); host names resolving to any
  private address rejected; connection pinned to the validated IP; redirect to the metadata endpoint blocked.
  There is **no user-facing endpoint** that fetches arbitrary URLs - only search-result URLs are opened.
* **Secret exposure**: status endpoint verified not to return key values; secrets never logged; `.env` ignored.
* **Insecure exports**: authenticated, in-memory, `no-store`, attachment disposition; CSV formula injection
  neutralised (test).
* **Sensitive information in logs**: request logs omit query strings and bodies; audit details scrub
  password/token/secret keys. Exception: development-only reset links (documented).

## 4. Research accuracy findings

| Check | Result |
|---|---|
| Results originate from configured providers | Pipeline refuses to run without a provider; every request is stored with provider, status and error. |
| URLs preserved | Original URL stored and exported; normalised URL used only for deduplication (test). |
| Duplicates handled | Exact (tracking params, `www`, trailing slash) and near-duplicate titles (test). |
| Publication dates not invented | Only provider-reported absolute dates or page metadata; relative dates ("3 days ago") discarded; basis shown everywhere (tests). |
| Claims have relevant citations | Refs must exist, not be excluded/duplicates; lexical overlap flag for likely mis-citations; unsupported statements labelled (tests). |
| Contradictions represented | Separate report section and per-topic lists (test). |
| Failed searches reported honestly | All-fail -> run fails with the provider error; partial failures listed as limitations (tests). |
| Not described as verified | UI/exports say "cited by", "retrieved", "accessible", "provider-reported, unconfirmed"; never "verified". |
| Fabricated quotations/statistics | Evidence excerpts kept only if verbatim in source text; a fixture with an invented "400%" quote and a fabricated "73%" claim is discarded/labelled unsupported (tests). |

Residual risk: a model can still paraphrase a real excerpt into an overstated claim while citing a valid
source. The overlap flag catches only some of these; users must read the cited source for important claims.

## 5. AI safety findings

* Web content, snippets and page text are passed as JSON in an `<untrusted_source_data>` block; closing-tag
  look-alikes are removed (test confirms an injected `</untrusted_source_data>` cannot close the block).
* System rules instruct the model to ignore embedded instructions, never reveal prompts/secrets and keep to the
  provided sources; user research instructions are explicitly subordinate to these rules.
* The model has no tools, no network access and no data outside the current project's evidence; outputs are
  schema-validated, citations restricted to provided ids, and chat citations outside the evidence are removed
  (test).
* Follow-up chat states when evidence is insufficient and separates evidence from interpretation.
* Not testable offline: how a specific live model responds to novel injection strings. Structural defences
  (validation, verbatim checks, no tools, no secrets in context) limit the impact of a successful injection to
  misleading text in that project's own report.

## 6. Performance and reliability

* Duplicate execution: atomic claim + unique partial index (tests). Retry/backoff for 429/5xx/timeouts (tests).
* Stuck jobs: heartbeat thread, stale recovery re-queues then fails (tests); wall-clock limit (test).
* Runaway loops: per-run search/AI/token budgets, monthly and concurrent quotas (tests).
* Cancellation and pause checked between steps and inside search/fetch loops (tests).
* Queries: project/source lists use aggregated queries (counts, latest run, latest report) rather than per-row
  queries; indexed by workspace and time. Dashboard activity loads only 30 days of timestamps.
* Memory: page bodies capped at 2 MB, extracted text at 200 KB, AI context capped per source.

## 7. Test results (2026-12-01, this machine)

| Check | Result |
|---|---|
| Backend tests (SQLite) | **106 passed** |
| Backend tests (PostgreSQL 16 container) | **106 passed** |
| Frontend tests (Vitest) | **7 passed** |
| Ruff lint + format check | passed |
| mypy (app) | no issues in 42 files |
| Bandit | no issues (3 justified false positives annotated) |
| pip-audit | no known vulnerabilities |
| npm audit | 0 vulnerabilities |
| TypeScript (`tsc -b`) / ESLint (`--max-warnings 0`) | passed |
| Production build (Vite) | passed, route-level chunks |
| Alembic migrations | upgrade/downgrade tested on SQLite; upgrade verified on PostgreSQL |
| Docker build | passed |
| Docker Compose smoke test (PostgreSQL) | 15/15 checks passed (health, SPA, headers, docs hidden, provider status, register, login, refresh, workspace, project, run refusal without search key, dashboard, delete, logout) |
| Browser walkthrough | registration, dashboard, new research, draft project, usage, settings, source library, report rendering (mock-provider run), mobile 375 px without horizontal overflow; no unexpected console errors |

Not performed: runs against live paid search/AI APIs (requires your keys and consent); deployment to Render.

## 8. Remaining risks

1. AI analysis quality depends on the model; citations are structural, not semantic, verification.
2. Live provider response formats can change; adapters are tested against documented formats with mocks only.
3. Default model names (`gpt-5-mini`, `claude-sonnet-5-5`, `gemini-2.5-flash`) may need updating for your accounts.
4. In-process rate limiting; use a shared limiter for multi-instance deployments.
5. Free Render plans sleep and expire; runs pause while the service sleeps.
6. No invitation e-mails; users must register before being added to a workspace.

## 9. Production readiness

Ready for public repository review and for deployment behind HTTPS with PostgreSQL, a strong
`JWT_SECRET_KEY`, and at least one search provider key. No critical or high-severity issues remain open from
this audit. Recommended before heavy use: run one supervised research job with your real provider keys,
configure SMTP for password reset, and review provider terms and costs.
