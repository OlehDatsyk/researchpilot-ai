"""Report viewing, regeneration (citation re-validation) and exports."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.deps import WorkspaceContext, get_project_or_404, researcher, viewer
from app.models import Report, Source
from app.ratelimit import enforce
from app.reports.export import export_docx, export_pdf, export_sources_csv
from app.reports.service import refresh_report
from app.research.text import slugify
from app.schemas import ReportOut, ReportSummary

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["reports"])

MEDIA = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "md": "text/markdown; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
}


def _get_report(db: Session, workspace_id: str, report_id: str) -> Report:
    report = db.scalar(select(Report).where(Report.id == report_id, Report.workspace_id == workspace_id))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


def _download(data: bytes, title: str, ext: str) -> Response:
    filename = f"researchpilot-{slugify(title)}-{datetime.now(UTC):%Y%m%d}.{ext}"
    return Response(
        content=data,
        media_type=MEDIA[ext],
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/reports", response_model=list[ReportSummary])
def list_reports(ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)) -> list[Report]:
    return list(
        db.scalars(
            select(Report)
            .where(Report.workspace_id == ctx.workspace.id)
            .order_by(Report.created_at.desc())
            .limit(200)
        )
    )


@router.get("/projects/{project_id}/reports", response_model=list[ReportSummary])
def project_reports(
    project_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[Report]:
    get_project_or_404(db, ctx.workspace.id, project_id)
    return list(
        db.scalars(select(Report).where(Report.project_id == project_id).order_by(Report.created_at.desc()))
    )


@router.get("/reports/{report_id}", response_model=ReportOut)
def get_report(
    report_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> Report:
    return _get_report(db, ctx.workspace.id, report_id)


@router.post("/reports/{report_id}/refresh", response_model=ReportOut)
def refresh(
    report_id: str,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> Report:
    """Re-validate citations against the current sources (no AI call, no cost)."""
    report = _get_report(db, ctx.workspace.id, report_id)
    refresh_report(db, report)
    audit.record(
        db,
        "report.refreshed",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="report",
        target_id=report.id,
        request=request,
    )
    db.commit()
    return report


@router.get("/reports/{report_id}/export/{fmt}")
def export_report(
    report_id: str,
    fmt: Literal["pdf", "docx", "md", "csv"],
    request: Request,
    ctx: WorkspaceContext = Depends(viewer),
    db: Session = Depends(get_db),
) -> Response:
    enforce(f"export:{ctx.user.id}", 30)
    report = _get_report(db, ctx.workspace.id, report_id)
    content = report.content or {}
    if fmt == "pdf":
        data = export_pdf(content)
    elif fmt == "docx":
        data = export_docx(content)
    elif fmt == "md":
        data = report.markdown.encode("utf-8")
    else:
        ref_by_id = {b["source_id"]: b["ref"] for b in content.get("bibliography", [])}
        sources = list(
            db.scalars(
                select(Source)
                .where(Source.project_id == report.project_id, Source.workspace_id == ctx.workspace.id)
                .order_by(Source.relevance_score.desc())
            )
        )
        data = export_sources_csv(sources, ref_by_id)
    audit.record(
        db,
        "report.exported",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="report",
        target_id=report.id,
        details={"format": fmt},
        request=request,
    )
    db.commit()
    return _download(data, report.title, fmt)


@router.get("/projects/{project_id}/sources/export.csv")
def export_project_sources(
    project_id: str, request: Request, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> Response:
    enforce(f"export:{ctx.user.id}", 30)
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    sources = list(
        db.scalars(
            select(Source).where(Source.project_id == project.id).order_by(Source.relevance_score.desc())
        )
    )
    audit.record(
        db,
        "sources.exported",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="project",
        target_id=project.id,
        request=request,
    )
    db.commit()
    return _download(export_sources_csv(sources), f"{project.title}-sources", "csv")
