# ResearchPilot AI - Setup and Operations Guide

## 1. Requirements

* Python 3.12+ and Node.js 20+ (Node 24 is used in Docker/CI)
* Optional: Docker Desktop (for the PostgreSQL stack)
* Optional: API keys for a web search provider and an AI provider (see section 4)

## 2. Running locally

### One-click scripts

* Windows: `Start App.bat`
* macOS: `Start App (Mac).command` (`chmod +x` it once if needed)

The scripts create `.env` from `.env.example` with a random `JWT_SECRET_KEY`, create `backend/.venv`,
install dependencies, build the frontend, run `alembic upgrade head` against SQLite
(`backend/researchpilot.db`) and start the server on <http://127.0.0.1:8000>.

### Manual

```bash
cp .env.example .env                       # edit as needed
cd backend
python -m venv .venv
.venv/bin/pip install -e ".[dev]"          # Windows: .venv\Scripts\pip ...
alembic upgrade head
uvicorn app.main:get_app --factory --reload --port 8000

cd ../frontend
npm ci
npm run dev                                # http://localhost:5173, proxies /api to :8000
```

`.env` is read from the repository root and from `backend/.env` (backend wins). Real environment variables
override both.

### Docker Compose (PostgreSQL)

```bash
cp .env.example .env       # JWT_SECRET_KEY is required
docker compose up --build
```

The compose file runs PostgreSQL 16 and the app image with `APP_ENV=production` and `COOKIE_SECURE=false`
(plain HTTP on localhost). Use `COOKIE_SECURE=true` behind HTTPS.

## 3. Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `production` enforces a strong JWT secret, secure cookies, HSTS and hides API docs |
| `DATABASE_URL` | `sqlite:///./researchpilot.db` | `postgres://` and `postgresql://` URLs are converted to the psycopg driver automatically |
| `JWT_SECRET_KEY` | - | 32+ random characters; required in production |
| `ACCESS_TOKEN_MINUTES` / `REFRESH_TOKEN_DAYS` | 15 / 14 | Token lifetimes |
| `FRONTEND_URL` | `http://localhost:5173` | Base for password-reset links |
| `BACKEND_URL` | `http://localhost:8000` | Informational |
| `CORS_ORIGINS` | empty | Comma-separated origins, only for a separately hosted frontend |
| `COOKIE_SECURE` / `COOKIE_SAMESITE` | auto / `lax` | Refresh-cookie flags |
| `SEARCH_PROVIDER` | empty | `brave`, `tavily`, `serper`; empty = first configured |
| `BRAVE_SEARCH_API_KEY`, `TAVILY_API_KEY`, `SERPER_API_KEY` | empty | Search credentials |
| `SEARCH_REQUESTS_PER_SECOND` | 1.0 | Client-side rate limit toward the search API |
| `AI_PROVIDER` | empty | `openai`, `anthropic`, `gemini`; empty = first configured |
| `OPENAI_API_KEY` / `OPENAI_MODEL` / `OPENAI_BASE_URL` | - / `gpt-5-mini` / OpenAI | OpenAI settings |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_MODEL` | - / `claude-sonnet-5-5` | Anthropic settings |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | - / `gemini-2.5-flash` | Gemini settings |
| `AI_TIMEOUT_SECONDS`, `AI_MAX_OUTPUT_TOKENS`, `AI_MAX_RETRIES` | 120, 4000, 2 | AI call limits |
| `MODEL_PRICING_JSON` | empty | `{"model": {"input_per_million": x, "output_per_million": y}}` for cost **estimates** |
| `FETCH_ENABLED` | `true` | Open source pages to check accessibility/dates (SSRF-protected) |
| `FETCH_TIMEOUT_SECONDS`, `FETCH_MAX_BYTES`, `FETCH_MAX_REDIRECTS` | 10, 2000000, 3 | Page retrieval limits |
| `MAX_RUNS_PER_WORKSPACE_PER_MONTH` | 100 | Monthly run quota |
| `MAX_CONCURRENT_RUNS_PER_WORKSPACE` | 2 | Parallel runs per workspace |
| `MAX_SEARCH_REQUESTS_PER_RUN` / `MAX_AI_REQUESTS_PER_RUN` / `MAX_TOKENS_PER_RUN` | 40 / 12 / 250000 | Per-run budgets (runaway-loop protection) |
| `MAX_RUN_SECONDS` | 1200 | Wall-clock limit per run |
| `MAX_CHAT_MESSAGES_PER_USER_PER_DAY` | 200 | Chat quota |
| `MAX_SOURCES_PER_PROJECT` | 300 | Stored sources per project |
| `EMBEDDED_WORKER` | `true` | Run the research worker inside the API process |
| `WORKER_STALE_SECONDS`, `MAX_RUN_ATTEMPTS` | 300, 2 | Stale-run recovery |
| `AUTH_RATE_LIMIT_PER_MINUTE`, `API_RATE_LIMIT_PER_MINUTE` | 10, 300 | Per-IP limits |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` | - | Password reset e-mail |
| `SERVE_FRONTEND`, `FRONTEND_DIST` | `true`, `../frontend/dist` | Serve the built UI from FastAPI |
| `FORWARDED_ALLOW_IPS` (container) | `127.0.0.1` | Proxies trusted for `X-Forwarded-For`; Render uses `*` |
| `RUN_MIGRATIONS`, `ROLE` (container) | `true`, `web` | `ROLE=worker` starts only the worker |

Without SMTP, password-reset e-mails cannot be sent; in development only, the reset link is written to the
server console.

## 4. Providers

1. Create an account with a search provider (Brave Search API, Tavily or Serper) and copy the key into
   `.env`. Each provider bills per request under its own terms.
2. Optionally add an AI key (OpenAI, Anthropic or Gemini) and set the model variable to a model your
   account can access.
3. Restart the server. **Workspace settings -> Providers on this server** shows what is active (never keys).

Research depth limits (searches / sources / pages opened): Quick 3/15/0, Standard 6/40/8, Deep 10/80/20.
A Standard run with AI typically makes 6 search requests and 5 AI requests.

## 5. Using the app

1. Register (a workspace is created for you) and optionally invite registered colleagues in Workspace settings.
2. **New research**: title, question, objectives, depth, preferred categories, instructions. Save as draft or start.
3. Follow progress on the **Progress** tab; pause, resume, cancel or retry a failed run from its last step.
4. Review **Sources**: open originals, rate them useful/unreliable, add notes, save, add to collections,
   remove from the report (citations are re-validated immediately) or delete.
5. Read the **Report**; export PDF, DOCX, Markdown or the CSV source list.
6. Ask follow-up questions in **Chat**.
7. **Source library** searches all sources in the workspace; **Usage** shows requests, tokens and limits.

## 6. Testing and quality checks

```bash
cd backend
pytest                                   # all external calls mocked
ruff check . && ruff format --check .
mypy app
bandit -q -r app -s B101,B104
pip-audit

cd ../frontend
npm test && npm run lint && npm run typecheck && npm run build
npm audit
```

## 7. Deployment on Render

The repository includes `render.yaml` (Blueprint) and a production `Dockerfile`.

1. Push the repository to GitHub.
2. Render Dashboard -> **New -> Blueprint** -> select the repository. Render creates `researchpilot-db`
   (PostgreSQL) and the `researchpilot-ai` Docker web service. Review the plans first - the blueprint uses
   `free` plans; free databases expire after a limited time and free web services sleep when idle.
3. In the web service's **Environment**, set `FRONTEND_URL` and `BACKEND_URL` to the service URL
   (e.g. `https://researchpilot-ai.onrender.com`) and add the provider keys you want. `JWT_SECRET_KEY` is
   generated by Render; `DATABASE_URL` is linked from the database.
4. Deploy. On start the container runs `alembic upgrade head`, then Uvicorn. Health check: `/api/health/ready`
   (checks the database). `/api/health` is a liveness check.
5. Verify: open the URL, register, create a project. **Workspace settings** shows detected providers.

**Free demo variant.** Render allows one free PostgreSQL database per workspace. If yours is already used,
`render.free.yaml` deploys only the free web service with SQLite in `/tmp` (New -> Blueprint -> Blueprint
path `render.free.yaml`). This costs $0, but the filesystem is ephemeral: every restart, sleep or redeploy
erases all accounts and research. For persistent data, set `DATABASE_URL` to an external PostgreSQL database
(for example a free Neon or Supabase instance) - no other change is needed.

**Worker options.** The default embedded worker needs no extra service. On a sleeping free instance, runs
pause while asleep and resume (stale-run recovery) after it wakes. For heavy use, set `EMBEDDED_WORKER=false`
on the web service and add a Render **Background Worker** from the same Dockerfile with `ROLE=worker`,
`RUN_MIGRATIONS=false` and the same environment (paid service). Redis is not used.

**Scaling note.** Rate limits are in-process; with several web instances, each enforces its own limits.

## 8. Data deletion

* Delete a source, project, workspace (owner) or account (Account settings). Deleting a project removes its
  runs, sources, evidence, reports, conversations and search records. Deleting an account deletes workspaces
  where the user is the only owner.
* Audit events record the deletion without the deleted content.

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| "No web search provider is configured" | Set one search key and restart |
| Runs stay "queued" | `EMBEDDED_WORKER=false` without a separate worker; start `python -m app.worker` |
| Logged out after restart (dev) | `JWT_SECRET_KEY` was empty; the start scripts write one into `.env` |
| 401 after password change | Expected - all sessions are revoked |
| AI step failed in limitations | Check the key/model; the run falls back to deterministic steps and labels the report |
