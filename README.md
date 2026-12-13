# ResearchPilot AI

> **Live demo:** [researchpilot-ai-hhbe.onrender.com](https://researchpilot-ai-hhbe.onrender.com) · **Repository:** [OlehDatsyk/researchpilot-ai](https://github.com/OlehDatsyk/researchpilot-ai)
>
> Hosted on Render's free plan, so the first visit after a quiet spell can take up to a minute while the service wakes up.

An AI-assisted research workspace. You describe a research question; ResearchPilot plans subtopics,
searches the web through a configured search API, collects and de-duplicates sources, groups verbatim
evidence by topic, identifies agreement, contradictions and gaps, and writes a structured report in which
every claim points to the sources it relies on. You can then ask follow-up questions grounded in the same
evidence and export the report as PDF, DOCX, Markdown or a CSV source list.

> **Honesty by design.** ResearchPilot never pretends a search happened, never invents publication dates,
> drops citations that do not match collected sources, and labels unsupported statements. AI output can
> still be wrong - the product makes claims *checkable*, it does not guarantee they are correct.

## Features

| Area | What is implemented |
|---|---|
| Accounts | Registration, login/logout, Argon2 password hashing, JWT access tokens (15 min, in memory) + rotating httpOnly refresh cookie with reuse detection, password reset by e-mail, profile, password change, account deletion |
| Workspaces | Multiple workspaces, memberships, roles **Owner / Administrator / Researcher / Viewer**, audit log; every endpoint is workspace-scoped |
| Research projects | Question, objectives, depth (Quick / Standard / Deep), preferred source categories, instructions; start, pause, resume, cancel, retry from the last completed step |
| Research engine | 12 persisted steps: interpret question -> subtopics -> queries -> search -> collect -> de-duplicate -> accessibility & date check -> group evidence -> agreement/disagreement -> gaps -> report -> citation validation |
| Sources | Title, URL, domain, publisher, publication date **with its basis**, retrieval date, excerpts, category, relevance, accessibility status, user rating (useful/unreliable), notes, saved flag, remove-from-report, duplicate flag |
| Source library | Full-text search, domain / category / date / accessibility / rating / project / collection filters, relevance & date sorting, duplicates toggle, saved collections |
| Reports | Research question, executive summary, methodology (generated from real run statistics), key findings, topic analysis, verbatim supporting evidence, contradictory evidence, trends, recommendations, limitations, open questions, conclusion, bibliography |
| Exports | PDF (ReportLab), DOCX (python-docx), Markdown, CSV - citations stay clickable links |
| Research chat | Follow-up questions answered only from the project's evidence; evidence vs. interpretation separated; "evidence does not answer this" stated explicitly |
| Usage | Research runs, search requests, AI requests, tokens, page fetches; optional cost **estimates** from configured prices; per-run and per-workspace limits |
| Dashboard | Projects, completed reports, runs in progress, saved sources, recent searches, 30-day activity, monthly usage - all from database rows |

## Architecture

```
frontend/  React 19 + TypeScript + Vite + Tailwind CSS v4 + shadcn/ui-style components (Radix) + Lucide + Recharts
backend/   FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic, PostgreSQL (SQLite for local development)
  app/
    routers/        auth, users, workspaces, projects & runs, sources & collections, reports, chat, dashboard, system
    research/       depth profiles, pipeline, source categorisation/relevance/dedup, text utilities
    search/         provider-independent search interface + Brave, Tavily, Serper adapters
    ai/             provider-independent structured-output interface + OpenAI, Anthropic, Gemini adapters, prompts
    reports/        citation validation, Markdown rendering, PDF/DOCX/CSV exports
    fetcher.py      SSRF-safe page retrieval (robots.txt, IP pinning, redirect validation, size/time limits)
    worker.py       database-backed job queue (atomic claim, heartbeat, stale-run recovery)
```

* **One deployable service.** The Docker image builds the frontend and FastAPI serves it, so the API and UI
  share an origin (no CORS, `SameSite` refresh cookie works). A separate frontend host is possible via
  `VITE_API_URL` + `CORS_ORIGINS` + `COOKIE_SAMESITE=none`.
* **Background processing without Redis.** Runs are rows in `research_runs`. A worker claims a run with an
  atomic conditional `UPDATE ... WHERE status='queued'`; a partial unique index allows only one active run per
  project. A heartbeat thread keeps long runs alive; runs whose heartbeat stops are re-queued (max
  `MAX_RUN_ATTEMPTS`) and then failed, so nothing stays "running" forever. Each step's output is checkpointed,
  so pause/resume and retries continue where they stopped. By default the worker runs as a thread inside the
  API process (`EMBEDDED_WORKER=true`); `python -m app.worker` runs a dedicated worker.
* **Provider-independent AI.** Every AI call requests JSON matching a Pydantic schema (OpenAI `json_schema`
  response format, Anthropic forced tool use, Gemini JSON mode), validates it, and retries once with the
  validation error. Transient errors use exponential backoff.

## External providers (all optional, all paid/metered third-party services)

| Purpose | Provider | Variable | Notes |
|---|---|---|---|
| Web search | Brave Search API | `BRAVE_SEARCH_API_KEY` | `SEARCH_PROVIDER=brave` |
| Web search | Tavily | `TAVILY_API_KEY` | `SEARCH_PROVIDER=tavily` |
| Web search | Serper (Google results API) | `SERPER_API_KEY` | `SEARCH_PROVIDER=serper` |
| AI | OpenAI | `OPENAI_API_KEY`, `OPENAI_MODEL` (default `gpt-5-mini`) | `AI_PROVIDER=openai` |
| AI | Anthropic | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` (default `claude-sonnet-5-5`) | `AI_PROVIDER=anthropic` |
| AI | Google Gemini | `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-2.5-flash`) | `AI_PROVIDER=gemini` |
| E-mail | Any SMTP server | `SMTP_HOST`, `SMTP_FROM`, ... | Password reset e-mails |

Model names change over time - set the `*_MODEL` variables to models your account can use.
If `SEARCH_PROVIDER`/`AI_PROVIDER` is empty, the first provider with a key is used.

**What works without credentials**

| Configured | Behaviour |
|---|---|
| Nothing | App starts; accounts, workspaces, projects (drafts), settings work. Starting research is disabled with an explanation. |
| Search only | Research runs collect sources, check accessibility, select verbatim excerpts by keyword overlap and produce a **sources-only** report clearly labelled as containing no synthesised findings. Chat is disabled. |
| Search + AI | Full pipeline, AI analysis/synthesis and research chat. |
| AI only | Same as nothing - research needs a real search provider. |

## Source relevance & categories (documented methodology)

* **Relevance** = 0.6 × share of question/objective keywords found in title+snippet + 0.4 × 1/(1+provider
  rank) + 0.1 if the category is one you preferred (clipped to 0-1). It measures topical match, **not quality
  or credibility**.
* **Category** is inferred from the domain only (`.gov` -> government, `.edu`/`.ac.xx` and known scholarly
  hosts -> academic, known news hosts -> news, ...). It is a filter aid, not a judgement.
* **Duplicates**: identical normalised URLs (tracking parameters, `www.`, fragments, trailing slashes removed)
  and identical normalised titles of 25+ characters (syndicated copies).
* **Verification states are kept separate**: *retrieved* (returned by the search API), *accessible* (page
  opened successfully, robots.txt respected), *publication date* (`page_metadata` = found in the page,
  `provider_reported` = from the search API, unconfirmed), *cited in report* (the model relied on it).
  A claim citation is shown as "cited by one/multiple sources" - never as "verified".

## Quick start

**Windows:** double-click `Start App.bat`. **macOS:** double-click `Start App (Mac).command`
(first time: `chmod +x "Start App (Mac).command"` if macOS refuses). Both need Python 3.12+ and Node.js 20+,
create `.env` with a random JWT secret, install dependencies, build the frontend, migrate a local SQLite
database and open <http://127.0.0.1:8000>.

**Docker (PostgreSQL):**

```bash
cp .env.example .env        # set JWT_SECRET_KEY (32+ chars) and any provider keys
docker compose up --build   # http://localhost:8000
```

**Manual development:**

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -e ".[dev]"   # Windows: .venv\Scripts\...
alembic upgrade head
uvicorn app.main:get_app --factory --reload          # API on :8000
cd ../frontend && npm ci && npm run dev               # UI on :5173 (proxies /api to :8000)
```

See [INSTRUCTION.md](INSTRUCTION.md) for the full guide and every environment variable.

## Testing

```bash
cd backend && pytest                 # 106 tests - search & AI providers are mocked, no network
ruff check . && ruff format --check . && mypy app && bandit -q -r app -s B101,B104
cd frontend && npm test && npm run lint && npm run typecheck && npm run build
```

Tests cover authentication, RBAC and cross-workspace isolation (IDOR), the full pipeline with deterministic
fixtures, provider outages/timeouts/malformed responses, search and AI adapters (mocked HTTP), SSRF and URL
validation, deduplication, citation validation, exports (PDF/DOCX/MD/CSV incl. formula injection), usage
limits, worker claiming/recovery and Alembic migrations. Fixtures are fictional and labelled as sample data.

## Deployment

`render.yaml` defines a Render Blueprint: one PostgreSQL database and one Docker web service (API + UI +
embedded worker). Provider keys are entered in the Render Dashboard; the blueprint does not create any
external accounts. `render.free.yaml` is a $0 demo variant without a database service (SQLite, data is
erased whenever the free instance restarts or sleeps). Details and alternatives (dedicated worker) are in [INSTRUCTION.md](INSTRUCTION.md#deployment-on-render).

## Limitations

* Research quality depends on the search provider's results and the AI model; citations show what the model
  relied on and are validated structurally, but a cited source can still be misread.
* Only public HTML/text pages are opened; PDFs, paywalled and login-protected pages are not read.
* Rate limiting is in-process (per instance). Use a shared store if you run several instances.
* Members must register before an administrator can add them (no invitation e-mails).
* Cost figures are estimates from `MODEL_PRICING_JSON`, never provider invoices.

## Documentation

[INSTRUCTION.md](INSTRUCTION.md) · [SECURITY.md](SECURITY.md) · [PROJECT_REVIEW.md](PROJECT_REVIEW.md) ·
[CHANGELOG.md](CHANGELOG.md) · [LICENSE](LICENSE) (MIT)
