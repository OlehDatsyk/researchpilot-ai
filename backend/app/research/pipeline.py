"""The multi-step research pipeline.

Each step is persisted as a ``ResearchTask`` with its output, so a paused or
interrupted run resumes from the last completed step. Control flags
(cancel / pause), the wall-clock limit and per-run search/AI budgets are
checked between steps and inside long loops.

Honesty guarantees enforced in code:
* No search provider -> the run fails with a clear message (no fake results).
* Every search request is stored with its real status and error.
* Publication dates come only from the provider or page metadata, labelled as such.
* AI evidence excerpts are kept only if they appear verbatim in the source text.
* Citations are validated against the stored sources before a report is published.
* Without an AI provider the report contains sources and verbatim excerpts only.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError, LLMProvider
from app.ai.prompts import (
    SYSTEM_RULES,
    analysis_prompt,
    gaps_prompt,
    grouping_prompt,
    plan_prompt,
    sanitize_untrusted,
    synthesis_prompt,
)
from app.ai.schemas import EvidenceAnalysis, EvidenceGrouping, GapAnalysis, ReportSynthesis, ResearchPlan
from app.config import Settings
from app.fetcher import SafeFetcher
from app.models import (
    EvidenceItem,
    Finding,
    Report,
    ResearchProject,
    ResearchRun,
    ResearchTask,
    SearchQuery,
    Source,
    utcnow,
)
from app.reports.builder import render_markdown
from app.reports.service import build_source_map, finalize_report
from app.research.depth import get_profile
from app.research.sources import categorize, find_title_duplicates, relevance_score
from app.research.text import best_passages, contains_verbatim, fold, overlap_ratio, term_set
from app.search.base import SearchProvider, SearchProviderError
from app.urlsafety import UnsafeURLError, domain_of, normalize_url, parse_http_url
from app.usage import record_usage

logger = logging.getLogger(__name__)
M = TypeVar("M", bound=BaseModel)

STEPS: list[tuple[str, str]] = [
    ("interpret_question", "Interpret the research question"),
    ("identify_subtopics", "Identify subtopics and objectives"),
    ("generate_queries", "Generate search queries"),
    ("search_sources", "Search configured sources"),
    ("collect_sources", "Collect source metadata and excerpts"),
    ("deduplicate", "Remove duplicate sources"),
    ("verify_access", "Check source accessibility and dates"),
    ("group_evidence", "Group evidence by topic"),
    ("analyze_evidence", "Identify agreement and disagreement"),
    ("identify_gaps", "Identify missing information"),
    ("generate_report", "Generate structured report"),
    ("attach_citations", "Validate and attach citations"),
]

CATEGORY_HINTS = {
    "academic": "research study",
    "government": "government report",
    "news": "latest news",
    "organization": "report statistics",
    "reference": "overview",
    "company": "industry analysis",
    "blog": "expert opinion",
}


class RunControlSignal(Exception):
    pass


class RunCancelled(RunControlSignal):
    pass


class RunPaused(RunControlSignal):
    pass


class PipelineError(Exception):
    """A fatal, user-explainable error that fails the run."""


StepResult = tuple[dict[str, Any], str, str]  # output, status, detail


def ensure_tasks(db: Session, run: ResearchRun) -> dict[str, ResearchTask]:
    existing = {t.step_key: t for t in db.scalars(select(ResearchTask).where(ResearchTask.run_id == run.id))}
    for order, (key, title) in enumerate(STEPS):
        if key not in existing:
            task = ResearchTask(run_id=run.id, step_key=key, step_order=order, title=title, status="pending")
            db.add(task)
            existing[key] = task
    db.flush()
    return existing


class ResearchPipeline:
    def __init__(
        self,
        db: Session,
        settings: Settings,
        search: SearchProvider | None,
        ai: LLMProvider | None,
        fetcher: SafeFetcher | None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.db = db
        self.settings = settings
        self.search = search
        self.ai = ai
        self.fetcher = fetcher
        self.clock = clock
        self._ai_disabled = False

    # ------------------------------------------------------------ helpers

    def _bump(self, key: str, amount: int = 1) -> None:
        stats = dict(self.run.stats or {})
        stats[key] = int(stats.get(key, 0)) + amount
        self.run.stats = stats

    def _stat(self, key: str) -> int:
        return int((self.run.stats or {}).get(key, 0))

    def _limit(self, message: str) -> None:
        current = list(self.run.limitations or [])
        if message not in current:
            current.append(message)
            self.run.limitations = current

    def _heartbeat(self) -> None:
        self.run.heartbeat_at = utcnow()

    def _check_control(self) -> None:
        self._heartbeat()
        self.db.commit()
        self.db.refresh(self.run)
        if self.run.cancel_requested:
            raise RunCancelled()
        if self.run.pause_requested:
            raise RunPaused()
        if self.clock() - self._started > self.settings.max_run_seconds:
            raise PipelineError(
                f"The run exceeded the time limit of {self.settings.max_run_seconds} seconds (MAX_RUN_SECONDS)."
            )

    def _ai(self, output_model: type[M], prompt: str, purpose: str, max_tokens: int = 4000) -> M | None:
        if self.ai is None or self._ai_disabled:
            return None
        if self._stat("ai_requests") >= self.settings.max_ai_requests_per_run:
            self._limit(
                f"AI request budget ({self.settings.max_ai_requests_per_run} per run) reached; "
                f"step '{purpose}' was skipped."
            )
            return None
        if self._stat("ai_tokens") >= self.settings.max_tokens_per_run:
            self._limit(
                f"AI token budget ({self.settings.max_tokens_per_run} per run) reached; "
                f"step '{purpose}' was skipped."
            )
            return None

        def on_usage(provider: str, model: str, inp: int | None, out: int | None, ok: bool) -> None:
            self._bump("ai_requests")
            self._bump("ai_tokens", (inp or 0) + (out or 0))
            record_usage(
                self.db,
                self.settings,
                workspace_id=self.run.workspace_id,
                user_id=self.run.requested_by_id,
                run_id=self.run.id,
                kind="ai_request",
                provider=provider,
                model=model,
                purpose=purpose,
                success=ok,
                input_tokens=inp,
                output_tokens=out,
            )

        try:
            result = self.ai.generate(
                SYSTEM_RULES, prompt, output_model, max_tokens=max_tokens, on_usage=on_usage, purpose=purpose
            )
        except AIProviderError as exc:
            self._limit(f"AI step '{purpose}' failed: {exc}. Deterministic fallback used where possible.")
            if exc.kind in ("auth", "refused") or exc.kind == "rate_limit":
                self._ai_disabled = True
            return None
        finally:
            self.db.commit()
        return result.parsed

    # ------------------------------------------------------------ main loop

    def execute(self, run_id: str) -> str:
        run = self.db.get(ResearchRun, run_id)
        if run is None:
            raise ValueError("run not found")
        project = self.db.get(ResearchProject, run.project_id)
        if project is None:
            raise ValueError("project not found")
        self.run = run
        self.project = project
        self.profile = get_profile(run.depth)
        self._started = self.clock()
        self.query_terms = term_set(" ".join([project.question, *project.objectives]))
        tasks = ensure_tasks(self.db, run)

        if self.search is None:
            return self._fail(
                "No web search provider is configured. Set BRAVE_SEARCH_API_KEY, TAVILY_API_KEY or "
                "SERPER_API_KEY to run research. No results were generated."
            )

        now = utcnow()
        run.status = "running"
        run.started_at = run.started_at or now
        run.heartbeat_at = now
        run.search_provider = self.search.name
        run.ai_provider = self.ai.name if self.ai else None
        run.ai_model = self.ai.model if self.ai else None
        project.status = "running"
        if self.ai is None:
            self._limit(
                "No AI provider configured: sources and verbatim excerpts are collected, "
                "but no AI analysis or synthesis is produced."
            )
        self.db.commit()

        handlers: dict[str, Callable[[dict[str, Any]], StepResult]] = {
            "interpret_question": self._interpret,
            "identify_subtopics": self._subtopics,
            "generate_queries": self._queries,
            "search_sources": self._search,
            "collect_sources": self._collect,
            "deduplicate": self._dedupe,
            "verify_access": self._verify,
            "group_evidence": self._group,
            "analyze_evidence": self._analyze,
            "identify_gaps": self._gaps,
            "generate_report": self._report,
            "attach_citations": self._citations,
        }
        ctx: dict[str, Any] = {}
        current: ResearchTask | None = None
        try:
            for index, (key, _title) in enumerate(STEPS):
                task = tasks[key]
                if task.status in ("completed", "skipped"):
                    ctx[key] = task.output or {}
                    continue
                self._check_control()
                current = task
                task.status = "running"
                task.started_at = utcnow()
                task.attempts += 1
                task.error = None
                run.current_step = key
                self.db.commit()
                output, status, detail = handlers[key](ctx)
                task.output = output
                task.status = status
                task.detail = detail[:2000]
                task.finished_at = utcnow()
                ctx[key] = output
                run.progress = int((index + 1) / len(STEPS) * 100)
                self.db.commit()
                current = None
            run.status = "completed"
            run.progress = 100
            run.current_step = None
            run.finished_at = utcnow()
            project.status = "completed"
            self.db.commit()
            return "completed"
        except RunCancelled:
            self.db.rollback()
            self._reset_current(current, "skipped", "Cancelled by user")
            run.status = "cancelled"
            run.finished_at = utcnow()
            run.current_step = None
            project.status = "cancelled"
            self.db.commit()
            return "cancelled"
        except RunPaused:
            self.db.rollback()
            self._reset_current(current, "pending", "Paused - will resume from this step")
            run.status = "paused"
            run.pause_requested = False
            project.status = "paused"
            self.db.commit()
            return "paused"
        except PipelineError as exc:
            self.db.rollback()
            self._reset_current(current, "failed", str(exc))
            return self._fail(str(exc))
        except SearchProviderError as exc:
            self.db.rollback()
            self._reset_current(current, "failed", str(exc))
            return self._fail(f"Search provider error: {exc}")
        except Exception:
            self.db.rollback()
            if self.db.get(ResearchRun, run_id) is None:
                # The project (and its runs) was deleted while the run executed - nothing left to update.
                logger.info("research run %s stopped: it was deleted", run_id)
                return "deleted"
            logger.exception("research run %s crashed", run_id)
            self._reset_current(current, "failed", "Unexpected internal error")
            return self._fail("An unexpected internal error stopped the run. You can retry it.")

    def _reset_current(self, task: ResearchTask | None, status: str, detail: str) -> None:
        if task is None:
            return
        self.db.refresh(task)
        task.status = status
        task.detail = detail[:2000]
        if status == "failed":
            task.error = detail[:2000]
        task.finished_at = utcnow() if status != "pending" else None

    def _fail(self, message: str) -> str:
        self.db.refresh(self.run)
        self.run.status = "failed"
        self.run.error_message = message[:2000]
        self.run.finished_at = utcnow()
        self.run.current_step = None
        self.project.status = "failed"
        self.db.commit()
        return "failed"

    # ------------------------------------------------------------ steps

    def _heuristic_plan(self) -> dict[str, Any]:
        p = self.project
        objectives = [o.strip() for o in p.objectives if o.strip()]
        subtopics = [{"name": o[:200], "objective": o} for o in objectives[: self.profile.max_subtopics]]
        if not subtopics:
            subtopics = [{"name": "Overview", "objective": p.question[:500]}]
        queries = [{"query": p.question[:300], "subtopic": subtopics[0]["name"]}]
        for s in subtopics:
            if len(queries) >= self.profile.max_queries:
                break
            if s["name"] != "Overview":
                queries.append({"query": f"{p.title[:120]} {s['name'][:150]}", "subtopic": s["name"]})
        return {"mode": "heuristic", "interpretation": p.question, "subtopics": subtopics, "queries": queries}

    def _interpret(self, ctx: dict[str, Any]) -> StepResult:
        p = self.project
        plan = self._ai(
            ResearchPlan,
            plan_prompt(
                p.question,
                p.objectives,
                p.instructions,
                p.source_categories,
                self.profile.max_subtopics,
                self.profile.max_queries,
            ),
            "plan",
            max_tokens=2000,
        )
        if plan is None:
            output = self._heuristic_plan()
            detail = "Plan derived from the question and objectives (no AI)."
        else:
            subtopics: list[dict[str, str]] = []
            seen: set[str] = set()
            for s in plan.subtopics:
                name = sanitize_untrusted(s.name, 200).strip()
                if name and fold(name) not in seen:
                    seen.add(fold(name))
                    subtopics.append(
                        {"name": name, "objective": sanitize_untrusted(s.objective, 500).strip()}
                    )
            subtopics = subtopics[: self.profile.max_subtopics] or self._heuristic_plan()["subtopics"]
            queries: list[dict[str, str]] = []
            seen_q: set[str] = set()
            for q in plan.queries:
                text = sanitize_untrusted(q.query, 300).strip()
                if text and fold(text) not in seen_q:
                    seen_q.add(fold(text))
                    queries.append({"query": text, "subtopic": sanitize_untrusted(q.subtopic, 200).strip()})
            queries = queries[: self.profile.max_queries] or self._heuristic_plan()["queries"]
            output = {
                "mode": "ai",
                "interpretation": sanitize_untrusted(plan.interpretation, 2000).strip(),
                "subtopics": subtopics,
                "queries": queries,
            }
            detail = "Research plan generated by the AI provider."
        return output, "completed", detail

    def _subtopics(self, ctx: dict[str, Any]) -> StepResult:
        subtopics = ctx["interpret_question"].get("subtopics", [])
        return {"subtopics": subtopics}, "completed", f"{len(subtopics)} subtopic(s) identified."

    def _queries(self, ctx: dict[str, Any]) -> StepResult:
        queries = list(ctx["interpret_question"].get("queries", []))[: self.profile.max_queries]
        seen = {fold(q["query"]) for q in queries}
        base = self.project.question[:200]
        for category in self.project.source_categories:
            if len(queries) >= self.profile.max_queries:
                break
            hint = CATEGORY_HINTS.get(category)
            if not hint:
                continue
            text = f"{base} {hint}"
            if fold(text) not in seen:
                seen.add(fold(text))
                queries.append({"query": text, "subtopic": ""})
        return {"queries": queries}, "completed", f"{len(queries)} search queries prepared."

    def _search(self, ctx: dict[str, Any]) -> StepResult:
        assert self.search is not None
        queries = ctx["generate_queries"].get("queries", [])
        done = set(
            self.db.scalars(
                select(SearchQuery.query_text).where(
                    SearchQuery.run_id == self.run.id, SearchQuery.status == "ok"
                )
            )
        )
        last_error = ""
        for q in queries:
            text = q["query"]
            if text in done:
                continue
            self._check_control()
            if self._stat("search_requests") >= self.settings.max_search_requests_per_run:
                self._limit(
                    f"Search budget ({self.settings.max_search_requests_per_run} requests per run) "
                    "reached; remaining queries were not executed."
                )
                break
            self._bump("search_requests")
            record = SearchQuery(
                workspace_id=self.run.workspace_id,
                project_id=self.project.id,
                run_id=self.run.id,
                query_text=text[:500],
                subtopic=q.get("subtopic", "")[:200],
                provider=self.search.name,
                status="ok",
            )
            try:
                results = self.search.search(text, self.profile.results_per_query)
                record.results = [r.to_dict() for r in results]
                record.result_count = len(results)
                ok = True
            except SearchProviderError as exc:
                record.status = "failed"
                record.error = str(exc)[:1000]
                last_error = str(exc)
                ok = False
                if exc.kind == "auth":
                    self.db.add(record)
                    record_usage(
                        self.db,
                        self.settings,
                        workspace_id=self.run.workspace_id,
                        user_id=self.run.requested_by_id,
                        run_id=self.run.id,
                        kind="search_request",
                        provider=self.search.name,
                        purpose="search",
                        success=False,
                    )
                    self.db.commit()
                    raise PipelineError(
                        "The search provider rejected the configured API key. Check the key and try again."
                    ) from exc
            self.db.add(record)
            record_usage(
                self.db,
                self.settings,
                workspace_id=self.run.workspace_id,
                user_id=self.run.requested_by_id,
                run_id=self.run.id,
                kind="search_request",
                provider=self.search.name,
                purpose="search",
                success=ok,
            )
            self.db.commit()

        rows = self.db.scalars(select(SearchQuery).where(SearchQuery.run_id == self.run.id)).all()
        ok_count = sum(1 for r in rows if r.status == "ok")
        failed = sum(1 for r in rows if r.status == "failed")
        if ok_count == 0:
            raise PipelineError(
                "All search requests failed, so no sources were collected."
                + (f" Last error: {last_error}" if last_error else "")
            )
        if failed:
            self._limit(
                f"{failed} of {ok_count + failed} search request(s) failed; coverage may be incomplete."
            )
        total = sum(r.result_count for r in rows)
        return (
            {"queries_ok": ok_count, "queries_failed": failed, "results": total},
            "completed",
            f"{ok_count} search(es) succeeded, {failed} failed, {total} results returned by {self.search.label}.",
        )

    def _run_sources(self, include_duplicates: bool = False) -> list[Source]:
        stmt = select(Source).where(Source.last_run_id == self.run.id)
        if not include_duplicates:
            stmt = stmt.where(Source.duplicate_of_id.is_(None))
        return list(self.db.scalars(stmt.order_by(Source.relevance_score.desc(), Source.id)))

    def _collect(self, ctx: dict[str, Any]) -> StepResult:
        rows = self.db.scalars(
            select(SearchQuery)
            .where(SearchQuery.run_id == self.run.id, SearchQuery.status == "ok")
            .order_by(SearchQuery.created_at)
        ).all()
        candidates: dict[str, dict[str, Any]] = {}
        total = invalid = exact_dupes = 0
        for row in rows:
            for item in row.results or []:
                total += 1
                url = str(item.get("url") or "")
                try:
                    parse_http_url(url)
                    norm = normalize_url(url)
                except UnsafeURLError:
                    invalid += 1
                    continue
                domain = domain_of(url)
                category = categorize(domain, url)
                score = relevance_score(
                    self.query_terms,
                    item.get("title", ""),
                    item.get("snippet", ""),
                    item.get("rank"),
                    category,
                    self.project.source_categories,
                )
                cand = {
                    **item,
                    "normalized_url": norm,
                    "domain": domain,
                    "category": category,
                    "relevance": score,
                    "search_query_id": row.id,
                }
                if norm in candidates:
                    exact_dupes += 1
                    if score <= candidates[norm]["relevance"]:
                        continue
                candidates[norm] = cand
        ordered = sorted(candidates.values(), key=lambda c: (-c["relevance"], c["normalized_url"]))
        limit = self.profile.max_sources
        existing_count = len(
            self.db.scalars(select(Source.id).where(Source.project_id == self.project.id)).all()
        )
        capped = max(0, len(ordered) - limit)
        ordered = ordered[:limit]
        stored = reused = skipped_project_cap = 0
        now = utcnow()
        for cand in ordered:
            existing = self.db.scalar(
                select(Source).where(
                    Source.project_id == self.project.id, Source.normalized_url == cand["normalized_url"]
                )
            )
            published = cand.get("published_date")
            if existing is not None:
                existing.last_run_id = self.run.id
                existing.retrieved_at = now
                existing.relevance_score = cand["relevance"]
                existing.provider_rank = cand.get("rank")
                if cand.get("snippet") and not existing.excerpt:
                    existing.excerpt = cand["snippet"]
                reused += 1
                continue
            if existing_count + stored >= self.settings.max_sources_per_project:
                skipped_project_cap += 1
                continue
            source = Source(
                workspace_id=self.run.workspace_id,
                project_id=self.project.id,
                first_run_id=self.run.id,
                last_run_id=self.run.id,
                search_query_id=cand["search_query_id"],
                title=(cand.get("title") or cand["domain"])[:500],
                url=cand["url"][:2048],
                normalized_url=cand["normalized_url"][:2048],
                domain=cand["domain"][:255],
                publisher=(cand.get("publisher") or "")[:255],
                published_date=datetime.fromisoformat(published).date() if published else None,
                published_date_basis="provider_reported" if published else None,
                retrieved_at=now,
                excerpt=cand.get("snippet") or "",
                category=cand["category"],
                relevance_score=cand["relevance"],
                provider_rank=cand.get("rank"),
            )
            self.db.add(source)
            stored += 1
        self.db.commit()
        if capped:
            self._limit(
                f"{capped} lower-relevance result(s) were not kept because of the depth limit "
                f"({limit} sources)."
            )
        if skipped_project_cap:
            self._limit(
                f"Project source limit ({self.settings.max_sources_per_project}) reached; "
                f"{skipped_project_cap} result(s) not stored."
            )
        if stored + reused == 0:
            raise PipelineError("The search provider returned no usable web results for these queries.")
        return (
            {
                "results_total": total,
                "invalid_urls": invalid,
                "exact_duplicates": exact_dupes,
                "stored": stored,
                "reused": reused,
                "capped": capped,
            },
            "completed",
            f"{stored} new and {reused} previously seen source(s) kept; {exact_dupes} exact duplicate(s) and "
            f"{invalid} invalid URL(s) removed.",
        )

    def _dedupe(self, ctx: dict[str, Any]) -> StepResult:
        sources = self._run_sources(include_duplicates=True)
        pending = [s for s in sources if s.duplicate_of_id is None]
        dupes = find_title_duplicates([(s.id, s.title, s.relevance_score) for s in pending])
        for dup_id, kept_id in dupes.items():
            src = self.db.get(Source, dup_id)
            if src is not None:
                src.duplicate_of_id = kept_id
        self.db.commit()
        exact = ctx.get("collect_sources", {}).get("exact_duplicates", 0)
        return (
            {"near_duplicates": len(dupes), "exact_duplicates": exact},
            "completed",
            f"{exact} exact URL duplicate(s) and {len(dupes)} near-duplicate title(s) removed from analysis.",
        )

    def _verify(self, ctx: dict[str, Any]) -> StepResult:
        n = self.profile.pages_to_check
        if n == 0:
            return {"checked": 0}, "skipped", f"{self.profile.label} does not open pages."
        if not self.settings.fetch_enabled or self.fetcher is None:
            self._limit("Page retrieval is disabled (FETCH_ENABLED=false); accessibility was not checked.")
            return {"checked": 0}, "skipped", "Page retrieval disabled by configuration."
        counts: dict[str, int] = {}
        for source in self._run_sources()[:n]:
            self._check_control()
            result = self.fetcher.fetch(source.url)
            source.accessibility_status = result.status
            source.http_status = result.http_status
            source.accessibility_checked_at = utcnow()
            if result.status == "accessible" and result.text:
                passages = best_passages(result.text, self.query_terms, max_passages=3, max_chars=600)
                source.page_excerpt = "\n\n".join(passages)[:4000]
                if result.published_date:
                    source.published_date = result.published_date
                    source.published_date_basis = "page_metadata"
            counts[result.status] = counts.get(result.status, 0) + 1
            record_usage(
                self.db,
                self.settings,
                workspace_id=self.run.workspace_id,
                user_id=self.run.requested_by_id,
                run_id=self.run.id,
                kind="page_fetch",
                provider="web",
                purpose="accessibility_check",
                success=result.status == "accessible",
            )
            self.db.commit()
        checked = sum(counts.values())
        if counts.get("blocked_by_robots"):
            self._limit(
                f"{counts['blocked_by_robots']} page(s) were not opened because robots.txt disallows it."
            )
        summary = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(counts.items())) or "none"
        return (
            {"checked": checked, "by_status": counts},
            "completed",
            f"{checked} page(s) checked: {summary}.",
        )

    def _ref_map(self) -> tuple[dict[str, str], list[Source]]:
        sources = [s for s in self._run_sources() if not s.excluded_from_report]
        return {f"S{i + 1}": s.id for i, s in enumerate(sources)}, sources

    @staticmethod
    def _source_text(source: Source) -> str:
        return f"{source.excerpt}\n{source.page_excerpt}".strip()

    def _group(self, ctx: dict[str, Any]) -> StepResult:
        ref_map, sources = self._ref_map()
        subtopics = ctx["identify_subtopics"].get("subtopics", [])
        by_ref = {ref: s for ref, s in zip(ref_map.keys(), sources, strict=True)}
        per_topic = self.profile.evidence_per_topic
        topic_names = {fold(t["name"]): t["name"] for t in subtopics}
        items: list[tuple[str, str, str, str]] = []  # topic, ref, excerpt, method
        discarded = 0
        method = "lexical_match"
        if self.ai is not None and sources:
            payload = [
                {
                    "ref": ref,
                    "title": sanitize_untrusted(s.title, 300),
                    "domain": s.domain,
                    "published_date": s.published_date.isoformat() if s.published_date else None,
                    "text": sanitize_untrusted(self._source_text(s), 1500),
                }
                for ref, s in by_ref.items()
            ]
            grouping = self._ai(
                EvidenceGrouping,
                grouping_prompt(self.project.question, subtopics, payload, per_topic),
                "group_evidence",
                max_tokens=4000,
            )
            if grouping is not None:
                counts: dict[str, int] = {}
                for item in grouping.items:
                    ref = item.source_ref.strip().upper()
                    topic = topic_names.get(fold(item.topic))
                    source = by_ref.get(ref)
                    if source is None or topic is None:
                        discarded += 1
                        continue
                    if not contains_verbatim(self._source_text(source), item.excerpt):
                        discarded += 1
                        continue
                    if counts.get(topic, 0) >= per_topic:
                        continue
                    counts[topic] = counts.get(topic, 0) + 1
                    items.append((topic, ref, item.excerpt.strip()[:1500], "ai_selected"))
                if items:
                    method = "ai_selected"
                if discarded:
                    self._limit(
                        f"{discarded} AI-selected excerpt(s) were discarded because they did not appear "
                        "verbatim in the source text or cited an unknown source."
                    )
        if not items:
            for topic in subtopics:
                terms = term_set(f"{topic['name']} {topic.get('objective', '')}") or self.query_terms
                scored = sorted(
                    (
                        (overlap_ratio(terms, f"{s.title} {self._source_text(s)}"), ref, s)
                        for ref, s in by_ref.items()
                    ),
                    key=lambda x: (-x[0], x[1]),
                )
                for score, ref, s in scored[:per_topic]:
                    if score <= 0:
                        break
                    passages = best_passages(self._source_text(s), terms, 1, 500)
                    excerpt = passages[0] if passages else (s.excerpt or s.page_excerpt)[:500]
                    if excerpt:
                        items.append((topic["name"], ref, excerpt, "lexical_match"))
        self.db.execute(delete(EvidenceItem).where(EvidenceItem.run_id == self.run.id))
        for topic, ref, excerpt, item_method in items:
            self.db.add(
                EvidenceItem(
                    project_id=self.project.id,
                    run_id=self.run.id,
                    source_id=ref_map[ref],
                    topic=topic[:200],
                    excerpt=excerpt,
                    selection_method=item_method,
                )
            )
        self.db.commit()
        evidence = [
            {"topic": t, "source_ref": r, "excerpt": e, "selection_method": m} for t, r, e, m in items
        ]
        return (
            {"ref_map": ref_map, "method": method, "evidence": evidence, "discarded": discarded},
            "completed",
            f"{len(items)} evidence excerpt(s) grouped across {len(subtopics)} subtopic(s) "
            f"({'AI selection, verbatim-checked' if method == 'ai_selected' else 'keyword matching'}).",
        )

    def _analyze(self, ctx: dict[str, Any]) -> StepResult:
        if self.ai is None:
            return {}, "skipped", "No AI provider configured."
        group = ctx["group_evidence"]
        evidence = group.get("evidence", [])
        if not evidence:
            self._limit("No evidence excerpts were available for analysis.")
            return {}, "skipped", "No evidence to analyse."
        ref_map: dict[str, str] = group["ref_map"]
        src_by_id = {s.id: s for s in self._run_sources()}
        payload = []
        for e in evidence:
            s = src_by_id.get(ref_map.get(e["source_ref"], ""))
            payload.append(
                {
                    "topic": e["topic"],
                    "ref": e["source_ref"],
                    "excerpt": sanitize_untrusted(e["excerpt"], 1500),
                    "source_title": sanitize_untrusted(s.title, 300) if s else "",
                    "domain": s.domain if s else "",
                    "published_date": s.published_date.isoformat() if s and s.published_date else None,
                }
            )
        analysis = self._ai(
            EvidenceAnalysis,
            analysis_prompt(self.project.question, self.project.instructions, payload),
            "analyze_evidence",
            max_tokens=6000,
        )
        if analysis is None:
            return {}, "skipped", "AI analysis unavailable; see limitations."
        data = analysis.model_dump()
        self.db.execute(delete(Finding).where(Finding.run_id == self.run.id, Finding.finding_type != "gap"))
        for topic in data["topics"]:
            for key, ftype in (
                ("findings", "finding"),
                ("agreements", "agreement"),
                ("contradictions", "contradiction"),
            ):
                for stmt in topic[key]:
                    self._add_finding(topic["topic"], ftype, stmt, ref_map)
        for stmt in data["trends"]:
            self._add_finding("", "trend", stmt, ref_map)
        self.db.commit()
        n = sum(len(t["findings"]) for t in data["topics"])
        c = sum(len(t["contradictions"]) for t in data["topics"])
        return data, "completed", f"{n} finding(s) and {c} contradiction(s) identified."

    def _add_finding(self, topic: str, ftype: str, stmt: dict[str, Any], ref_map: dict[str, str]) -> None:
        refs = [r.strip().upper() for r in stmt.get("source_refs", [])]
        ids = [ref_map[r] for r in refs if r in ref_map]
        self.db.add(
            Finding(
                project_id=self.project.id,
                run_id=self.run.id,
                topic=sanitize_untrusted(topic, 200),
                finding_type=ftype,
                statement=sanitize_untrusted(stmt.get("statement", ""), 4000),
                is_interpretation=stmt.get("kind") == "interpretation",
                source_ids=ids,
                support_level="no_citation" if not ids else "cited",
            )
        )

    def _gaps(self, ctx: dict[str, Any]) -> StepResult:
        subtopics = ctx["identify_subtopics"].get("subtopics", [])
        evidence = ctx["group_evidence"].get("evidence", [])
        covered = {fold(e["topic"]) for e in evidence}
        deterministic = [
            f"No supporting evidence was found for the subtopic '{t['name']}'."
            for t in subtopics
            if fold(t["name"]) not in covered
        ]
        failed = ctx.get("search_sources", {}).get("queries_failed", 0)
        if failed:
            deterministic.append(f"{failed} search request(s) failed, so some angles may be missing.")
        open_questions: list[str] = []
        missing: list[str] = []
        analysis = ctx.get("analyze_evidence") or {}
        if analysis:
            summary_lines = []
            for t in analysis.get("topics", []):
                summary_lines.append(f"{t['topic']}: " + "; ".join(f["statement"] for f in t["findings"][:6]))
            result = self._ai(
                GapAnalysis,
                gaps_prompt(self.project.question, subtopics, "\n".join(summary_lines)),
                "identify_gaps",
                max_tokens=1500,
            )
            if result is not None:
                open_questions = [sanitize_untrusted(q, 500) for q in result.open_questions[:10]]
                missing = [sanitize_untrusted(m, 500) for m in result.missing_information[:10]]
        self.db.execute(delete(Finding).where(Finding.run_id == self.run.id, Finding.finding_type == "gap"))
        for text in [*deterministic, *open_questions, *missing]:
            self.db.add(
                Finding(
                    project_id=self.project.id,
                    run_id=self.run.id,
                    topic="",
                    finding_type="gap",
                    statement=text,
                    is_interpretation=False,
                    source_ids=[],
                    support_level="not_applicable",
                )
            )
        self.db.commit()
        return (
            {
                "deterministic": deterministic,
                "open_questions": open_questions,
                "missing_information": missing,
            },
            "completed",
            f"{len(deterministic) + len(open_questions) + len(missing)} gap(s) or open question(s) recorded.",
        )

    def _methodology(self, ctx: dict[str, Any]) -> str:
        search = ctx.get("search_sources", {})
        collect = ctx.get("collect_sources", {})
        dedupe = ctx.get("deduplicate", {})
        verify = ctx.get("verify_access", {})
        group = ctx.get("group_evidence", {})
        plan_mode = ctx.get("interpret_question", {}).get("mode")
        parts = [
            f"Depth: {self.profile.label}. {self.profile.description}",
            f"Search provider: {self.search.label if self.search else 'none'}. "
            f"{search.get('queries_ok', 0)} search request(s) succeeded and {search.get('queries_failed', 0)} failed, "
            f"returning {search.get('results', 0)} results.",
            f"{collect.get('stored', 0) + collect.get('reused', 0) - dedupe.get('near_duplicates', 0)} unique "
            "sources were kept after removing "
            f"{dedupe.get('exact_duplicates', 0)} exact and {dedupe.get('near_duplicates', 0)} near-duplicate results.",
        ]
        if verify.get("checked"):
            by_status = verify.get("by_status", {})
            parts.append(
                f"{verify['checked']} of the most relevant pages were opened (respecting robots.txt) to check "
                f"accessibility and publication metadata: {by_status.get('accessible', 0)} accessible."
            )
        else:
            parts.append("Source pages were not opened; excerpts are search-result snippets.")
        parts.append(
            "The research plan was generated by AI."
            if plan_mode == "ai"
            else "The research plan was derived directly from the question and objectives."
        )
        if group.get("method") == "ai_selected":
            parts.append(
                "Evidence excerpts were selected by AI and kept only if they appear verbatim in the source text."
            )
        else:
            parts.append("Evidence excerpts were selected by keyword overlap with each subtopic.")
        if self.ai is not None and ctx.get("analyze_evidence"):
            parts.append(
                f"Analysis and synthesis: {self.ai.label} model {self.ai.model}. Citations were validated "
                "against the collected sources; statements without valid citations are labelled unsupported."
            )
        else:
            parts.append("No AI analysis was performed.")
        return " ".join(parts)

    def _report(self, ctx: dict[str, Any]) -> StepResult:
        analysis = ctx.get("analyze_evidence") or {}
        gaps = ctx.get("identify_gaps") or {}
        group = ctx.get("group_evidence") or {}
        subtopics = ctx["identify_subtopics"].get("subtopics", [])
        synthesis = None
        if analysis:
            synthesis = self._ai(
                ReportSynthesis,
                synthesis_prompt(
                    self.project.question,
                    self.project.instructions,
                    analysis,
                    {
                        "open_questions": gaps.get("open_questions", []),
                        "missing_information": gaps.get("missing_information", []),
                    },
                ),
                "synthesize_report",
                max_tokens=4000,
            )
        topics = []
        analysis_by_topic = {fold(t["topic"]): t for t in analysis.get("topics", [])}
        for t in subtopics:
            a = analysis_by_topic.get(fold(t["name"]), {})
            topics.append(
                {
                    "name": t["name"],
                    "objective": t.get("objective", ""),
                    "analysis": a.get("analysis", ""),
                    "findings": a.get("findings", []),
                    "agreements": a.get("agreements", []),
                    "contradictions": a.get("contradictions", []),
                    "evidence": [
                        {
                            "source_ref": e["source_ref"],
                            "excerpt": e["excerpt"],
                            "selection_method": e["selection_method"],
                        }
                        for e in group.get("evidence", [])
                        if fold(e["topic"]) == fold(t["name"])
                    ],
                }
            )
        limitations = list(self.run.limitations or [])
        limitations.append(self.profile.limitations)
        if synthesis is not None:
            limitations += [
                f"(AI-identified) {sanitize_untrusted(x, 500)}" for x in synthesis.limitations[:8]
            ]
        mode = "ai" if analysis else "sources_only"
        raw = {
            "title": self.project.title,
            "question": self.project.question,
            "objectives": self.project.objectives,
            "depth": self.profile.key,
            "depth_label": self.profile.label,
            "generated_at": utcnow().isoformat(),
            "generation_mode": mode,
            "ai_provider": self.ai.name if self.ai and mode == "ai" else None,
            "ai_model": self.ai.model if self.ai and mode == "ai" else None,
            "search_provider": self.search.name if self.search else None,
            "interpretation": ctx["interpret_question"].get("interpretation", ""),
            "executive_summary": synthesis.executive_summary.model_dump() if synthesis else None,
            "methodology": self._methodology(ctx),
            "key_findings": [s.model_dump() for s in synthesis.key_findings] if synthesis else [],
            "topics": topics,
            "trends": analysis.get("trends", []),
            "recommendations": [s.model_dump() for s in synthesis.recommendations] if synthesis else [],
            "limitations": limitations,
            "open_questions": gaps.get("open_questions", []),
            "missing_information": [*gaps.get("deterministic", []), *gaps.get("missing_information", [])],
            "conclusion": synthesis.conclusion.model_dump() if synthesis else None,
            "ref_map": group.get("ref_map", {}),
        }
        report = self.db.scalar(select(Report).where(Report.run_id == self.run.id))
        if report is None:
            report = Report(
                workspace_id=self.run.workspace_id,
                project_id=self.project.id,
                run_id=self.run.id,
                title=self.project.title[:300],
                generation_mode=mode,
            )
            self.db.add(report)
        report.generation_mode = mode
        report.raw_content = raw
        report.content = {}
        report.markdown = ""
        self.db.commit()
        detail = (
            "Report generated with AI synthesis."
            if synthesis
            else (
                "Report generated from analysis without final synthesis."
                if analysis
                else "Sources-only report generated (no AI analysis)."
            )
        )
        return {"report_id": report.id, "generation_mode": mode}, "completed", detail

    def _citations(self, ctx: dict[str, Any]) -> StepResult:
        report = self.db.get(Report, ctx["generate_report"]["report_id"])
        if report is None:
            raise PipelineError("Report record disappeared before citations could be attached.")
        sources = build_source_map(self.db, report.raw_content.get("ref_map") or {})
        content = finalize_report(report.raw_content, sources)
        report.content = content
        report.markdown = render_markdown(content)
        for finding in self.db.scalars(
            select(Finding).where(Finding.run_id == self.run.id, Finding.finding_type != "gap")
        ):
            valid = [
                sid for sid in finding.source_ids if any(v["source_id"] == sid for v in sources.values())
            ]
            domains = {v["domain"] for v in sources.values() if v["source_id"] in valid}
            finding.source_ids = valid
            finding.support_level = (
                "no_citation" if not valid else "multiple_sources" if len(domains) >= 2 else "single_source"
            )
        self.db.commit()
        stats = content["citation_stats"]
        return (
            stats,
            "completed",
            f"{stats['cited_statements']} of {stats['statements']} statement(s) cite valid sources; "
            f"{stats['invalid_citations_removed']} invalid citation(s) removed.",
        )


__all__ = ["STEPS", "PipelineError", "ResearchPipeline", "RunCancelled", "RunPaused", "ensure_tasks"]
