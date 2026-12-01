"""Research projects and research runs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import audit
from app.config import Settings
from app.db import get_db
from app.deps import WorkspaceContext, get_project_or_404, researcher, settings_dep, viewer
from app.models import (
    ACTIVE_RUN_STATUSES,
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
from app.research.depth import DEPTH_PROFILES
from app.research.pipeline import ensure_tasks
from app.schemas import (
    EvidenceOut,
    FindingOut,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    RunOut,
    RunSummary,
    SearchQueryOut,
    TaskOut,
)
from app.search import get_search_provider
from app.usage import check_can_start_run, record_usage

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["projects"])


def _latest_runs(db: Session, project_ids: list[str]) -> dict[str, ResearchRun]:
    if not project_ids:
        return {}
    sub = (
        select(ResearchRun.project_id, func.max(ResearchRun.created_at).label("latest"))
        .where(ResearchRun.project_id.in_(project_ids))
        .group_by(ResearchRun.project_id)
        .subquery()
    )
    rows = db.scalars(
        select(ResearchRun).join(
            sub, (ResearchRun.project_id == sub.c.project_id) & (ResearchRun.created_at == sub.c.latest)
        )
    ).all()
    return {r.project_id: r for r in rows}


def _project_out(db: Session, projects: list[ResearchProject]) -> list[ProjectOut]:
    ids = [p.id for p in projects]
    counts = (
        dict(
            db.execute(
                select(Source.project_id, func.count(Source.id))
                .where(Source.project_id.in_(ids), Source.duplicate_of_id.is_(None))
                .group_by(Source.project_id)
            ).all()
        )
        if ids
        else {}
    )
    reports: dict[str, str] = {}
    if ids:
        for pid, rid in db.execute(
            select(Report.project_id, Report.id).where(Report.project_id.in_(ids)).order_by(Report.created_at)
        ).all():
            reports[pid] = rid  # latest wins
    latest = _latest_runs(db, ids)
    result = []
    for p in projects:
        out = ProjectOut.model_validate(p)
        out.source_count = int(counts.get(p.id, 0))
        out.report_id = reports.get(p.id)
        run = latest.get(p.id)
        out.latest_run = RunSummary.model_validate(run) if run else None
        result.append(out)
    return result


@router.get("/research/depths")
def list_depths(ctx: WorkspaceContext = Depends(viewer)) -> list[dict[str, object]]:
    return [p.as_dict() for p in DEPTH_PROFILES.values()]


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(
    status: str | None = Query(default=None, max_length=20),
    q: str | None = Query(default=None, max_length=200),
    ctx: WorkspaceContext = Depends(viewer),
    db: Session = Depends(get_db),
) -> list[ProjectOut]:
    stmt = select(ResearchProject).where(ResearchProject.workspace_id == ctx.workspace.id)
    if status:
        stmt = stmt.where(ResearchProject.status == status)
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            func.lower(ResearchProject.title).like(like) | func.lower(ResearchProject.question).like(like)
        )
    projects = list(db.scalars(stmt.order_by(ResearchProject.updated_at.desc()).limit(500)))
    return _project_out(db, projects)


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(
    body: ProjectCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> ProjectOut:
    project = ResearchProject(
        workspace_id=ctx.workspace.id,
        created_by_id=ctx.user.id,
        title=body.title,
        question=body.question,
        objectives=body.objectives,
        depth=body.depth,
        source_categories=list(body.source_categories),
        instructions=body.instructions,
        status="draft",
    )
    db.add(project)
    db.flush()
    audit.record(
        db,
        "project.created",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="project",
        target_id=project.id,
        request=request,
    )
    db.commit()
    return _project_out(db, [project])[0]


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> ProjectOut:
    return _project_out(db, [get_project_or_404(db, ctx.workspace.id, project_id)])[0]


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: str,
    body: ProjectUpdate,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> ProjectOut:
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    if project.status in ("queued", "running"):
        raise HTTPException(status_code=409, detail="Pause or cancel the running research before editing")
    data = body.model_dump(exclude_unset=True)
    for key, value in data.items():
        if value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
        setattr(project, key, value)
    audit.record(
        db,
        "project.updated",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="project",
        target_id=project.id,
        details={"fields": sorted(data)},
        request=request,
    )
    db.commit()
    return _project_out(db, [project])[0]


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(
    project_id: str,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> Response:
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    if project.created_by_id != ctx.user.id and not ctx.has_role("admin"):
        raise HTTPException(
            status_code=403, detail="Only the creator or an administrator can delete this project"
        )
    # Stop any active run first; the worker notices the cascade-deleted run and stops.
    for run in db.scalars(
        select(ResearchRun).where(
            ResearchRun.project_id == project.id, ResearchRun.status.in_(ACTIVE_RUN_STATUSES)
        )
    ):
        run.cancel_requested = True
    audit.record(
        db,
        "project.deleted",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="project",
        target_id=project.id,
        details={"title": project.title},
        request=request,
    )
    db.delete(project)
    db.commit()
    return Response(status_code=204)


# ------------------------------------------------------------------ runs


def _run_out(db: Session, run: ResearchRun) -> RunOut:
    out = RunOut.model_validate(run, from_attributes=True)
    tasks = db.scalars(
        select(ResearchTask).where(ResearchTask.run_id == run.id).order_by(ResearchTask.step_order)
    )
    out.tasks = [TaskOut.model_validate(t) for t in tasks]
    return out


def _get_run(db: Session, workspace_id: str, project_id: str, run_id: str) -> ResearchRun:
    run = db.scalar(
        select(ResearchRun).where(
            ResearchRun.id == run_id,
            ResearchRun.project_id == project_id,
            ResearchRun.workspace_id == workspace_id,
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.post("/projects/{project_id}/runs", response_model=RunOut, status_code=201)
def start_run(
    project_id: str,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> RunOut:
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    if get_search_provider(settings) is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Research cannot start: no web search provider is configured. An administrator must set "
                "BRAVE_SEARCH_API_KEY, TAVILY_API_KEY or SERPER_API_KEY on the server."
            ),
        )
    active = db.scalar(
        select(ResearchRun.id).where(
            ResearchRun.project_id == project.id, ResearchRun.status.in_(ACTIVE_RUN_STATUSES)
        )
    )
    if active:
        raise HTTPException(status_code=409, detail="This project already has an active research run")
    check_can_start_run(db, settings, ctx.workspace.id)
    run = ResearchRun(
        project_id=project.id,
        workspace_id=ctx.workspace.id,
        requested_by_id=ctx.user.id,
        status="queued",
        depth=project.depth,
        stats={},
        limitations=[],
    )
    db.add(run)
    try:
        db.flush()
    except IntegrityError as exc:  # unique partial index: concurrent start
        db.rollback()
        raise HTTPException(
            status_code=409, detail="This project already has an active research run"
        ) from exc
    ensure_tasks(db, run)
    project.status = "queued"
    record_usage(
        db,
        settings,
        workspace_id=ctx.workspace.id,
        user_id=ctx.user.id,
        run_id=run.id,
        kind="research_run",
        purpose=project.depth,
    )
    audit.record(
        db,
        "run.started",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="run",
        target_id=run.id,
        details={"project_id": project.id, "depth": project.depth},
        request=request,
    )
    db.commit()
    return _run_out(db, run)


@router.get("/projects/{project_id}/runs", response_model=list[RunSummary])
def list_runs(
    project_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[ResearchRun]:
    get_project_or_404(db, ctx.workspace.id, project_id)
    return list(
        db.scalars(
            select(ResearchRun)
            .where(ResearchRun.project_id == project_id)
            .order_by(ResearchRun.created_at.desc())
        )
    )


@router.get("/projects/{project_id}/runs/{run_id}", response_model=RunOut)
def get_run(
    project_id: str, run_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> RunOut:
    return _run_out(db, _get_run(db, ctx.workspace.id, project_id, run_id))


@router.post("/projects/{project_id}/runs/{run_id}/{action}", response_model=RunOut)
def control_run(
    project_id: str,
    run_id: str,
    action: str,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> RunOut:
    run = _get_run(db, ctx.workspace.id, project_id, run_id)
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    if action == "cancel":
        if run.status == "queued" or run.status == "paused":
            run.status = "cancelled"
            run.finished_at = utcnow()
            project.status = "cancelled"
            for t in db.scalars(
                select(ResearchTask).where(
                    ResearchTask.run_id == run.id, ResearchTask.status.in_(("pending", "running"))
                )
            ):
                t.status = "skipped"
                t.detail = "Cancelled by user"
        elif run.status == "running":
            run.cancel_requested = True
        else:
            raise HTTPException(status_code=409, detail=f"A {run.status} run cannot be cancelled")
    elif action == "pause":
        if run.status == "running":
            run.pause_requested = True
        elif run.status == "queued":
            run.status = "paused"
            project.status = "paused"
        else:
            raise HTTPException(status_code=409, detail=f"A {run.status} run cannot be paused")
    elif action in ("resume", "retry"):
        allowed = ("paused",) if action == "resume" else ("failed", "cancelled")
        if run.status not in allowed:
            raise HTTPException(status_code=409, detail=f"A {run.status} run cannot be {action}d")
        if get_search_provider(settings) is None:
            raise HTTPException(status_code=503, detail="No web search provider is configured on the server.")
        other_active = db.scalar(
            select(ResearchRun.id).where(
                ResearchRun.project_id == project.id,
                ResearchRun.status.in_(ACTIVE_RUN_STATUSES),
                ResearchRun.id != run.id,
            )
        )
        if other_active:
            raise HTTPException(status_code=409, detail="This project already has an active research run")
        if action == "retry":
            check_can_start_run(db, settings, ctx.workspace.id)
        for t in db.scalars(
            select(ResearchTask).where(
                ResearchTask.run_id == run.id, ResearchTask.status.in_(("failed", "running", "skipped"))
            )
        ):
            if t.status == "skipped" and t.detail != "Cancelled by user":
                continue
            t.status = "pending"
            t.error = None
        run.status = "queued"
        run.cancel_requested = False
        run.pause_requested = False
        run.error_message = None
        run.finished_at = None
        run.attempt = 0
        run.worker_id = None
        project.status = "queued"
    else:
        raise HTTPException(status_code=404, detail="Unknown action")
    audit.record(
        db,
        f"run.{action}",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="run",
        target_id=run.id,
        request=request,
    )
    db.commit()
    return _run_out(db, run)


@router.get("/projects/{project_id}/search-queries", response_model=list[SearchQueryOut])
def project_search_queries(
    project_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[SearchQuery]:
    get_project_or_404(db, ctx.workspace.id, project_id)
    return list(
        db.scalars(
            select(SearchQuery)
            .where(SearchQuery.project_id == project_id)
            .order_by(SearchQuery.created_at.desc())
        )
    )


@router.get("/projects/{project_id}/evidence", response_model=list[EvidenceOut])
def project_evidence(
    project_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[EvidenceItem]:
    get_project_or_404(db, ctx.workspace.id, project_id)
    return list(
        db.scalars(
            select(EvidenceItem)
            .where(EvidenceItem.project_id == project_id)
            .order_by(EvidenceItem.topic, EvidenceItem.created_at)
        )
    )


@router.get("/projects/{project_id}/findings", response_model=list[FindingOut])
def project_findings(
    project_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[Finding]:
    get_project_or_404(db, ctx.workspace.id, project_id)
    latest = db.scalar(
        select(ResearchRun.id)
        .where(ResearchRun.project_id == project_id)
        .order_by(ResearchRun.created_at.desc())
        .limit(1)
    )
    if latest is None:
        return []
    return list(
        db.scalars(
            select(Finding).where(Finding.run_id == latest).order_by(Finding.finding_type, Finding.topic)
        )
    )
