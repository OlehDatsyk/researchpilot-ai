"""Dashboard statistics and usage analytics (computed from real database rows)."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_db
from app.deps import WorkspaceContext, settings_dep, viewer
from app.models import Report, ResearchProject, ResearchRun, SearchQuery, Source, UsageRecord
from app.usage import month_start

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["dashboard"])


def _day(dt: datetime) -> str:
    return dt.astimezone(UTC).date().isoformat()


@router.get("/dashboard")
def dashboard(ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)) -> dict[str, Any]:
    ws = ctx.workspace.id
    project_counts = dict(
        db.execute(
            select(ResearchProject.status, func.count(ResearchProject.id))
            .where(ResearchProject.workspace_id == ws)
            .group_by(ResearchProject.status)
        ).all()
    )
    total_projects = sum(project_counts.values())
    completed_reports = db.scalar(select(func.count(Report.id)).where(Report.workspace_id == ws)) or 0
    in_progress = (
        db.scalar(
            select(func.count(ResearchRun.id)).where(
                ResearchRun.workspace_id == ws, ResearchRun.status.in_(("queued", "running", "paused"))
            )
        )
        or 0
    )
    saved_sources = (
        db.scalar(select(func.count(Source.id)).where(Source.workspace_id == ws, Source.is_saved.is_(True)))
        or 0
    )
    total_sources = (
        db.scalar(
            select(func.count(Source.id)).where(Source.workspace_id == ws, Source.duplicate_of_id.is_(None))
        )
        or 0
    )
    recent_searches = [
        {
            "id": q.id,
            "query": q.query_text,
            "status": q.status,
            "result_count": q.result_count,
            "provider": q.provider,
            "project_id": q.project_id,
            "created_at": q.created_at.isoformat(),
        }
        for q in db.scalars(
            select(SearchQuery)
            .where(SearchQuery.workspace_id == ws)
            .order_by(SearchQuery.created_at.desc())
            .limit(8)
        )
    ]
    recent_projects = [
        {
            "id": p.id,
            "title": p.title,
            "status": p.status,
            "depth": p.depth,
            "updated_at": p.updated_at.isoformat(),
        }
        for p in db.scalars(
            select(ResearchProject)
            .where(ResearchProject.workspace_id == ws)
            .order_by(ResearchProject.updated_at.desc())
            .limit(6)
        )
    ]
    since = datetime.now(UTC) - timedelta(days=29)
    activity: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "searches": 0, "sources": 0})
    for (created,) in db.execute(
        select(ResearchRun.created_at).where(ResearchRun.workspace_id == ws, ResearchRun.created_at >= since)
    ):
        activity[_day(created)]["runs"] += 1
    for (created,) in db.execute(
        select(SearchQuery.created_at).where(SearchQuery.workspace_id == ws, SearchQuery.created_at >= since)
    ):
        activity[_day(created)]["searches"] += 1
    for (created,) in db.execute(
        select(Source.created_at).where(Source.workspace_id == ws, Source.created_at >= since)
    ):
        activity[_day(created)]["sources"] += 1
    days = [(since + timedelta(days=i)).date().isoformat() for i in range(30)]
    usage_month = _usage_totals(db, ws, month_start())
    return {
        "total_projects": total_projects,
        "projects_by_status": project_counts,
        "completed_reports": completed_reports,
        "research_in_progress": in_progress,
        "saved_sources": saved_sources,
        "total_sources": total_sources,
        "recent_searches": recent_searches,
        "recent_projects": recent_projects,
        "activity": [{"date": d, **activity[d]} for d in days],
        "usage_this_month": usage_month,
    }


def _usage_totals(db: Session, ws: str, since: datetime) -> dict[str, Any]:
    rows = db.execute(
        select(
            UsageRecord.kind,
            func.count(UsageRecord.id),
            func.sum(UsageRecord.input_tokens),
            func.sum(UsageRecord.output_tokens),
            func.sum(UsageRecord.estimated_cost_usd),
            func.count(UsageRecord.estimated_cost_usd),
        )
        .where(UsageRecord.workspace_id == ws, UsageRecord.created_at >= since)
        .group_by(UsageRecord.kind)
    ).all()
    totals: dict[str, Any] = {
        "research_runs": 0,
        "search_requests": 0,
        "ai_requests": 0,
        "page_fetches": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_usd": None,
        "ai_requests_without_pricing": 0,
    }
    names = {
        "research_run": "research_runs",
        "search_request": "search_requests",
        "ai_request": "ai_requests",
        "page_fetch": "page_fetches",
    }
    for kind, count, tin, tout, cost, priced in rows:
        if kind in names:
            totals[names[kind]] = count
        if kind == "ai_request":
            totals["input_tokens"] = int(tin or 0)
            totals["output_tokens"] = int(tout or 0)
            totals["estimated_cost_usd"] = round(float(cost or 0.0), 4) if priced else None
            totals["ai_requests_without_pricing"] = count - priced
    return totals


@router.get("/usage")
def usage(
    days: int = Query(default=30, ge=1, le=365),
    ctx: WorkspaceContext = Depends(viewer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> dict[str, Any]:
    ws = ctx.workspace.id
    since = datetime.now(UTC) - timedelta(days=days - 1)
    since = since.replace(hour=0, minute=0, second=0, microsecond=0)
    daily: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "search_requests": 0,
            "ai_requests": 0,
            "research_runs": 0,
            "tokens": 0,
            "estimated_cost_usd": 0.0,
        }
    )
    by_provider: dict[tuple[str, str, str], dict[str, Any]] = {}
    failures = 0
    for r in db.scalars(
        select(UsageRecord).where(UsageRecord.workspace_id == ws, UsageRecord.created_at >= since)
    ):
        d = daily[_day(r.created_at)]
        if r.kind == "search_request":
            d["search_requests"] += 1
        elif r.kind == "ai_request":
            d["ai_requests"] += 1
            d["tokens"] += (r.input_tokens or 0) + (r.output_tokens or 0)
            d["estimated_cost_usd"] += r.estimated_cost_usd or 0.0
        elif r.kind == "research_run":
            d["research_runs"] += 1
        if not r.success:
            failures += 1
        if r.kind in ("search_request", "ai_request"):
            key = (r.kind, r.provider, r.model)
            entry = by_provider.setdefault(
                key,
                {
                    "kind": r.kind,
                    "provider": r.provider,
                    "model": r.model,
                    "requests": 0,
                    "failed": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "estimated_cost_usd": None,
                },
            )
            entry["requests"] += 1
            entry["failed"] += 0 if r.success else 1
            entry["input_tokens"] += r.input_tokens or 0
            entry["output_tokens"] += r.output_tokens or 0
            if r.estimated_cost_usd is not None:
                entry["estimated_cost_usd"] = round(
                    (entry["estimated_cost_usd"] or 0.0) + r.estimated_cost_usd, 6
                )
    day_list = [(since + timedelta(days=i)).date().isoformat() for i in range(days)]
    runs_this_month = (
        db.scalar(
            select(func.count(ResearchRun.id)).where(
                ResearchRun.workspace_id == ws, ResearchRun.created_at >= month_start()
            )
        )
        or 0
    )
    return {
        "period_days": days,
        "daily": [
            {"date": d, **{k: (round(v, 6) if isinstance(v, float) else v) for k, v in daily[d].items()}}
            for d in day_list
        ],
        "by_provider": sorted(by_provider.values(), key=lambda e: (e["kind"], -e["requests"])),
        "totals": _usage_totals(db, ws, since),
        "failed_requests": failures,
        "pricing_configured": bool(settings.model_pricing()),
        "cost_notice": (
            "Costs are estimates calculated from token counts reported by the provider and the prices configured "
            "in MODEL_PRICING_JSON. They are not provider invoices; check your provider dashboard for actual charges."
        ),
        "limits": {
            "runs_per_month": settings.max_runs_per_workspace_per_month,
            "runs_used_this_month": runs_this_month,
            "concurrent_runs": settings.max_concurrent_runs_per_workspace,
            "search_requests_per_run": settings.max_search_requests_per_run,
            "ai_requests_per_run": settings.max_ai_requests_per_run,
            "tokens_per_run": settings.max_tokens_per_run,
            "run_time_seconds": settings.max_run_seconds,
            "chat_messages_per_user_per_day": settings.max_chat_messages_per_user_per_day,
        },
    }
