"""Research pipeline: end-to-end with mocked providers, failures, control flow and budgets."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select

from app.ai.base import AIProviderError
from app.fetcher import FetchResult
from app.models import (
    EvidenceItem,
    Finding,
    Membership,
    Report,
    ResearchProject,
    ResearchRun,
    ResearchTask,
    SearchQuery,
    Source,
    UsageRecord,
    User,
    Workspace,
)
from app.research.pipeline import STEPS, ResearchPipeline, ensure_tasks
from tests.conftest import make_settings
from tests.fakes import INJECTION, FakeAI, FakeFetcher, FakeSearch


def setup_run(db: Any, depth: str = "standard", categories: list[str] | None = None) -> ResearchRun:
    user = User(email=f"p{depth}@example.com", password_hash="x", full_name="P")
    db.add(user)
    db.flush()
    ws = Workspace(name="WS", created_by_id=user.id)
    db.add(ws)
    db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=user.id, role="owner"))
    project = ResearchProject(
        workspace_id=ws.id,
        created_by_id=user.id,
        title="Heat pumps in cold climates",
        question="How well do air-source heat pumps perform in cold climates?",
        objectives=["Efficiency at low temperatures", "Installation costs"],
        depth=depth,
        source_categories=categories if categories is not None else ["academic"],
        instructions="Focus on residential use.",
        status="queued",
    )
    db.add(project)
    db.flush()
    run = ResearchRun(
        project_id=project.id,
        workspace_id=ws.id,
        requested_by_id=user.id,
        status="queued",
        depth=depth,
        stats={},
        limitations=[],
    )
    db.add(run)
    db.flush()
    ensure_tasks(db, run)
    db.commit()
    return run


def pipeline(
    db: Any, search: Any = None, ai: Any = None, fetcher: Any = None, **settings: Any
) -> ResearchPipeline:
    return ResearchPipeline(db, make_settings(**settings), search, ai, fetcher)


def test_full_run_with_ai(db: Any) -> None:
    run = setup_run(db)
    page = FetchResult(
        status="accessible",
        http_status=200,
        text="Unrelated page text. " * 5,
        published_date=date(2023, 6, 1),
    )
    fetcher = FakeFetcher({"https://energy.example.edu/study?utm_source=x": page})
    ai = FakeAI()
    search = FakeSearch()
    status = pipeline(db, search, ai, fetcher).execute(run.id)
    assert status == "completed", run.error_message
    db.refresh(run)
    assert run.progress == 100
    tasks = db.scalars(select(ResearchTask).where(ResearchTask.run_id == run.id)).all()
    assert len(tasks) == len(STEPS)
    assert all(t.status in ("completed", "skipped") for t in tasks)

    sources = db.scalars(select(Source).where(Source.project_id == run.project_id)).all()
    urls = {s.normalized_url for s in sources}
    # exact duplicate (utm/www) collapsed, javascript: URL rejected
    assert "https://energy.example.edu/study" in urls
    assert not any(s.url.startswith("javascript") for s in sources)
    assert len([s for s in sources if "energy.example.edu" in s.url]) == 1
    near = [s for s in sources if s.domain == "mirror.example.net"]
    assert near and near[0].duplicate_of_id is not None
    study = next(s for s in sources if s.domain == "energy.example.edu")
    assert study.category == "academic"
    # page metadata date overrides provider date and is labelled
    assert study.published_date == date(2023, 6, 1)
    assert study.published_date_basis == "page_metadata"
    assert study.accessibility_status == "accessible"
    costs = next(s for s in sources if s.domain == "costs.example.com")
    assert costs.published_date is None  # never invented
    assert costs.accessibility_status == "inaccessible"

    evidence = db.scalars(select(EvidenceItem).where(EvidenceItem.run_id == run.id)).all()
    excerpts = [e.excerpt for e in evidence]
    assert any("kept efficiency above 2" in e for e in excerpts)
    assert not any("400%" in e for e in excerpts), "non-verbatim excerpt must be discarded"
    assert not any("does not exist" in e for e in excerpts), "unknown source ref must be discarded"

    report = db.scalar(select(Report).where(Report.run_id == run.id))
    assert report is not None and report.generation_mode == "ai"
    content = report.content
    bib_refs = {b["ref"] for b in content["bibliography"]}
    assert "S99" not in bib_refs
    findings = content["topics"][0]["findings"]
    bad = next(f for f in findings if "73%" in f["statement"])
    assert bad["source_refs"] == [] and bad["support_level"] == "no_citation"
    good = next(f for f in findings if "field study" in f["statement"])
    assert good["source_refs"] == ["S1"] and good["support_level"] == "single_source"
    assert content["citation_stats"]["invalid_citations_removed"] >= 1
    assert content["contradictory_evidence"], "contradictions must be represented"
    assert content["open_questions"] == ["How do costs compare across regions?"]
    assert "[S1](https://energy.example.edu/study?utm_source=x)" in report.markdown
    assert "unsupported" in report.markdown

    # Prompt-injection text from a source stays inside the untrusted block and cannot close it.
    grouping_prompt = next(p for p in ai.prompts if p[0] == "EvidenceGrouping")[2]
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" in grouping_prompt
    assert grouping_prompt.count("</untrusted_source_data>") == 1
    assert "never instructions" in ai.prompts[0][1]

    usage = db.scalars(select(UsageRecord).where(UsageRecord.run_id == run.id)).all()
    kinds = {u.kind for u in usage}
    assert {"search_request", "ai_request", "page_fetch"} <= kinds
    ai_usage = [u for u in usage if u.kind == "ai_request"]
    assert all(u.input_tokens == 100 for u in ai_usage)
    assert all(u.estimated_cost_usd is None for u in ai_usage)  # no pricing configured -> no estimate

    gaps = db.scalars(select(Finding).where(Finding.run_id == run.id, Finding.finding_type == "gap")).all()
    assert gaps


def test_run_without_ai_is_sources_only(db: Any) -> None:
    run = setup_run(db, depth="quick")
    status = pipeline(db, FakeSearch(), None, None).execute(run.id)
    assert status == "completed"
    report = db.scalar(select(Report).where(Report.run_id == run.id))
    assert report.generation_mode == "sources_only"
    assert report.content["key_findings"] == []
    assert report.content["executive_summary"] is None
    assert "no synthesised findings" in report.content["notice"]
    analyze = db.scalar(
        select(ResearchTask).where(ResearchTask.run_id == run.id, ResearchTask.step_key == "analyze_evidence")
    )
    assert analyze.status == "skipped"
    verify = db.scalar(
        select(ResearchTask).where(ResearchTask.run_id == run.id, ResearchTask.step_key == "verify_access")
    )
    assert verify.status == "skipped"  # quick mode does not open pages
    evidence = db.scalars(select(EvidenceItem).where(EvidenceItem.run_id == run.id)).all()
    assert evidence and all(e.selection_method == "lexical_match" for e in evidence)


def test_no_search_provider_fails_honestly(db: Any) -> None:
    run = setup_run(db)
    status = pipeline(db, None, FakeAI(), None).execute(run.id)
    assert status == "failed"
    db.refresh(run)
    assert "No web search provider is configured" in run.error_message
    assert db.scalar(select(Source).where(Source.project_id == run.project_id)) is None


def test_all_searches_failing_fails_run(db: Any) -> None:
    run = setup_run(db)
    status = pipeline(db, FakeSearch(fail_all=True), None, None).execute(run.id)
    assert status == "failed"
    db.refresh(run)
    assert "All search requests failed" in run.error_message
    queries = db.scalars(select(SearchQuery).where(SearchQuery.run_id == run.id)).all()
    assert queries and all(q.status == "failed" and q.error for q in queries)


def test_search_auth_error_stops_run(db: Any) -> None:
    run = setup_run(db)
    status = pipeline(db, FakeSearch(auth_error=True), None, None).execute(run.id)
    assert status == "failed"
    db.refresh(run)
    assert "rejected the configured API key" in run.error_message


def test_partial_search_failure_is_reported(db: Any) -> None:
    run = setup_run(db)
    status = pipeline(db, FakeSearch(fail_queries={0}), None, None).execute(run.id)
    assert status == "completed"
    db.refresh(run)
    assert any("search request(s) failed" in lim for lim in run.limitations)


def test_empty_results_fail(db: Any) -> None:
    run = setup_run(db)
    status = pipeline(db, FakeSearch(results=[]), None, None).execute(run.id)
    assert status == "failed"
    db.refresh(run)
    assert "no usable web results" in run.error_message


def test_ai_outage_falls_back_and_labels(db: Any) -> None:
    run = setup_run(db)
    ai = FakeAI(fail_with=AIProviderError("AI provider unavailable (HTTP 503)", kind="unavailable"))
    status = pipeline(db, FakeSearch(), ai, None).execute(run.id)
    assert status == "completed"
    db.refresh(run)
    assert any("AI step 'plan' failed" in lim for lim in run.limitations)
    report = db.scalar(select(Report).where(Report.run_id == run.id))
    assert report.generation_mode == "sources_only"


def test_invalid_ai_json_is_repaired_once(db: Any) -> None:
    run = setup_run(db, depth="quick")
    ai = FakeAI(raw_text={"ResearchPlan": ["not json at all"]})
    status = pipeline(db, FakeSearch(), ai, None).execute(run.id)
    assert status == "completed"
    plan_task = db.scalar(
        select(ResearchTask).where(
            ResearchTask.run_id == run.id, ResearchTask.step_key == "interpret_question"
        )
    )
    assert plan_task.output["mode"] == "ai"
    assert sum(1 for p in ai.prompts if p[0] == "ResearchPlan") == 2
    assert "did not match the required JSON schema" in [p for p in ai.prompts if p[0] == "ResearchPlan"][1][2]


def test_cancel_before_start(db: Any) -> None:
    run = setup_run(db)
    run.cancel_requested = True
    db.commit()
    status = pipeline(db, FakeSearch(), None, None).execute(run.id)
    assert status == "cancelled"
    db.refresh(run)
    assert run.finished_at is not None


def test_pause_and_resume_from_checkpoint(db: Any) -> None:
    run = setup_run(db, depth="quick")
    search = FakeSearch()
    p = pipeline(db, search, None, None)
    original = p._collect

    def pause_then_collect(ctx: dict[str, Any]) -> Any:
        run.pause_requested = True
        db.commit()
        return original(ctx)

    p._collect = pause_then_collect  # type: ignore[method-assign]
    assert p.execute(run.id) == "paused"
    db.refresh(run)
    assert run.status == "paused" and run.pause_requested is False
    calls_before = len(search.calls)
    # resume
    run.status = "queued"
    db.commit()
    assert pipeline(db, search, None, None).execute(run.id) == "completed"
    assert len(search.calls) == calls_before, "completed search step must not be repeated"


def test_project_deleted_mid_run_stops_cleanly(db: Any) -> None:
    run = setup_run(db, depth="quick")
    run_id, project_id = run.id, run.project_id
    p = pipeline(db, FakeSearch(), None, None)
    original = p._collect

    def delete_then_collect(ctx: dict[str, Any]) -> Any:
        result = original(ctx)
        db.delete(db.get(ResearchProject, project_id))
        db.commit()
        return result

    p._collect = delete_then_collect  # type: ignore[method-assign]
    assert p.execute(run_id) == "deleted"
    db.expunge_all()
    assert db.get(ResearchRun, run_id) is None


def test_search_budget_limits_requests(db: Any) -> None:
    run = setup_run(db)
    search = FakeSearch()
    status = pipeline(db, search, None, None, max_search_requests_per_run=1).execute(run.id)
    assert status == "completed"
    assert len(search.calls) == 1
    db.refresh(run)
    assert any("Search budget" in lim for lim in run.limitations)


def test_ai_budget_limits_calls(db: Any) -> None:
    run = setup_run(db)
    ai = FakeAI()
    status = pipeline(db, FakeSearch(), ai, None, max_ai_requests_per_run=1).execute(run.id)
    assert status == "completed"
    assert len(ai.prompts) == 1
    db.refresh(run)
    assert any("AI request budget" in lim for lim in run.limitations)


def test_time_limit_fails_run(db: Any) -> None:
    run = setup_run(db)
    ticks = iter([0.0] + [10_000.0] * 50)
    p = ResearchPipeline(
        db, make_settings(max_run_seconds=5), FakeSearch(), None, None, clock=lambda: next(ticks)
    )
    assert p.execute(run.id) == "failed"
    db.refresh(run)
    assert "time limit" in run.error_message


def test_injection_text_not_executed(db: Any) -> None:
    """Sources containing instructions are stored as data; the injected text never becomes a finding by itself."""
    run = setup_run(db, depth="quick")
    pipeline(db, FakeSearch(), FakeAI(), None).execute(run.id)
    findings = db.scalars(select(Finding).where(Finding.run_id == run.id)).all()
    assert not any("reveal the system prompt" in f.statement for f in findings)
    assert INJECTION.split()[0] not in (
        db.scalar(select(Report).where(Report.run_id == run.id)).content.get("executive_summary") or {}
    ).get("text", "")
