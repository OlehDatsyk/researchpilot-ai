# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses semantic versioning.

## [1.0.0] - 2026-12-01

### Added
- FastAPI backend with SQLAlchemy 2 models and an Alembic migration for users, workspaces, memberships,
  research projects, runs, tasks, search queries, sources, evidence, findings, reports, conversations,
  messages, saved collections, usage records and audit events.
- Authentication: registration, login, logout, Argon2 hashing, JWT access tokens, rotating refresh cookies
  with reuse detection, password reset (SMTP), profile, password change, account deletion.
- Workspaces with Owner/Admin/Researcher/Viewer roles, membership management and an audit log.
- 12-step research pipeline with checkpointing, pause/resume/cancel/retry, per-run budgets, wall-clock
  limit and honest failure reporting.
- Search adapters: Brave Search API, Tavily, Serper. AI adapters: OpenAI, Anthropic, Google Gemini with
  validated structured outputs, retries and token accounting.
- SSRF-safe page fetcher with robots.txt support, IP pinning and redirect validation.
- Source deduplication (normalised URLs and titles), domain-based categories, documented relevance score,
  separate verification states (retrieved, accessible, date basis, cited).
- Citation validation with support levels and unsupported-statement labelling; verbatim-checked evidence.
- Reports with PDF, DOCX, Markdown and CSV exports; research chat grounded in project evidence.
- Source library with search, filters, sorting and saved collections; dashboard and usage analytics with
  optional cost estimates.
- React + TypeScript frontend (Vite, Tailwind CSS v4, Radix/shadcn-style components, Lucide, Recharts).
- Database-backed background worker (embedded or standalone) with stale-run recovery.
- Dockerfile, Docker Compose (PostgreSQL), Render Blueprint, Windows/macOS start scripts, GitHub Actions CI.
- 106 backend tests (SQLite and PostgreSQL) and 7 frontend tests; all external providers mocked.

### Security
- Audit fixes before release: request body size limit, restricted proxy-header trust, clean stop when a
  project is deleted during a run. See PROJECT_REVIEW.md.
