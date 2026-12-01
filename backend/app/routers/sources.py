"""Source library, source management and saved collections."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.deps import WorkspaceContext, researcher, viewer
from app.models import CollectionSource, Report, ResearchProject, SavedCollection, Source
from app.reports.service import refresh_report
from app.schemas import (
    CollectionCreate,
    CollectionOut,
    CollectionSourceAdd,
    SourceOut,
    SourcePage,
    SourceUpdate,
)

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["sources"])


def cited_source_ids(report: Report | None) -> set[str]:
    if report is None:
        return set()
    content = report.content or {}
    ref_to_id = {b["ref"]: b["source_id"] for b in content.get("bibliography", [])}
    refs: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for r in node.get("source_refs") or []:
                refs.add(r)
            if "source_ref" in node:
                refs.add(node["source_ref"])
            for v in node.values():
                if isinstance(v, dict | list):
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk({k: v for k, v in content.items() if k != "bibliography"})
    return {ref_to_id[r] for r in refs if r in ref_to_id}


def _latest_reports(db: Session, project_ids: set[str]) -> dict[str, Report]:
    result: dict[str, Report] = {}
    if not project_ids:
        return result
    for report in db.scalars(
        select(Report).where(Report.project_id.in_(project_ids)).order_by(Report.created_at)
    ):
        result[report.project_id] = report
    return result


def _to_out(db: Session, sources: list[Source]) -> list[SourceOut]:
    project_ids = {s.project_id for s in sources}
    titles = (
        dict(
            db.execute(
                select(ResearchProject.id, ResearchProject.title).where(ResearchProject.id.in_(project_ids))
            ).all()
        )
        if project_ids
        else {}
    )
    reports = _latest_reports(db, project_ids)
    cited: dict[str, set[str]] = {pid: cited_source_ids(r) for pid, r in reports.items()}
    out = []
    for s in sources:
        item = SourceOut.model_validate(s)
        item.project_title = titles.get(s.project_id)
        item.cited_in_report = s.id in cited.get(s.project_id, set())
        out.append(item)
    return out


def _get_source(db: Session, workspace_id: str, source_id: str) -> Source:
    source = db.scalar(select(Source).where(Source.id == source_id, Source.workspace_id == workspace_id))
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return source


@router.get("/sources", response_model=SourcePage)
def list_sources(
    ctx: WorkspaceContext = Depends(viewer),
    db: Session = Depends(get_db),
    q: str | None = Query(default=None, max_length=200),
    project_id: str | None = Query(default=None, max_length=36),
    collection_id: str | None = Query(default=None, max_length=36),
    domain: str | None = Query(default=None, max_length=255),
    category: str | None = Query(default=None, max_length=20),
    accessibility: str | None = Query(default=None, max_length=30),
    rating: Literal["useful", "unreliable", "unrated"] | None = None,
    saved: bool | None = None,
    include_duplicates: bool = False,
    include_excluded: bool = True,
    published_from: date | None = None,
    published_to: date | None = None,
    sort: Literal["relevance", "newest", "published", "title", "domain"] = "relevance",
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=25, ge=1, le=100),
) -> SourcePage:
    stmt = select(Source).where(Source.workspace_id == ctx.workspace.id)
    if project_id:
        stmt = stmt.where(Source.project_id == project_id)
    if collection_id:
        coll = db.scalar(
            select(SavedCollection).where(
                SavedCollection.id == collection_id, SavedCollection.workspace_id == ctx.workspace.id
            )
        )
        if coll is None:
            raise HTTPException(status_code=404, detail="Collection not found")
        stmt = stmt.join(CollectionSource, CollectionSource.source_id == Source.id).where(
            CollectionSource.collection_id == collection_id
        )
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Source.title).like(like),
                func.lower(Source.excerpt).like(like),
                func.lower(Source.url).like(like),
                func.lower(Source.notes).like(like),
            )
        )
    if domain:
        d = domain.strip().lower().removeprefix("www.")
        stmt = stmt.where(or_(Source.domain == d, Source.domain.like(f"%.{d}")))
    if category:
        stmt = stmt.where(Source.category == category)
    if accessibility:
        stmt = stmt.where(Source.accessibility_status == accessibility)
    if rating == "unrated":
        stmt = stmt.where(Source.user_rating.is_(None))
    elif rating:
        stmt = stmt.where(Source.user_rating == rating)
    if saved is not None:
        stmt = stmt.where(Source.is_saved == saved)
    if not include_duplicates:
        stmt = stmt.where(Source.duplicate_of_id.is_(None))
    if not include_excluded:
        stmt = stmt.where(Source.excluded_from_report.is_(False))
    if published_from:
        stmt = stmt.where(Source.published_date >= published_from)
    if published_to:
        stmt = stmt.where(Source.published_date <= published_to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = {
        "relevance": (Source.relevance_score.desc(), Source.created_at.desc()),
        "newest": (Source.created_at.desc(),),
        "published": (Source.published_date.desc().nulls_last(), Source.created_at.desc()),
        "title": (Source.title.asc(),),
        "domain": (Source.domain.asc(), Source.relevance_score.desc()),
    }[sort]
    rows = list(db.scalars(stmt.order_by(*order, Source.id).offset((page - 1) * page_size).limit(page_size)))
    return SourcePage(items=_to_out(db, rows), total=total, page=page, page_size=page_size)


@router.get("/sources/domains")
def list_domains(
    ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Source.domain, func.count(Source.id))
        .where(Source.workspace_id == ctx.workspace.id, Source.duplicate_of_id.is_(None))
        .group_by(Source.domain)
        .order_by(func.count(Source.id).desc())
        .limit(200)
    ).all()
    return [{"domain": d, "count": c} for d, c in rows]


@router.get("/sources/{source_id}", response_model=SourceOut)
def get_source(
    source_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> SourceOut:
    return _to_out(db, [_get_source(db, ctx.workspace.id, source_id)])[0]


@router.patch("/sources/{source_id}", response_model=SourceOut)
def update_source(
    source_id: str,
    body: SourceUpdate,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> SourceOut:
    source = _get_source(db, ctx.workspace.id, source_id)
    changed: list[str] = []
    if body.notes is not None:
        source.notes = body.notes.strip()
        changed.append("notes")
    if body.is_saved is not None:
        source.is_saved = body.is_saved
        changed.append("is_saved")
    if body.clear_rating:
        source.user_rating = None
        changed.append("user_rating")
    elif body.user_rating is not None:
        source.user_rating = body.user_rating
        changed.append("user_rating")
    exclusion_changed = (
        body.excluded_from_report is not None and body.excluded_from_report != source.excluded_from_report
    )
    if body.excluded_from_report is not None:
        source.excluded_from_report = body.excluded_from_report
        changed.append("excluded_from_report")
    db.flush()
    if exclusion_changed:
        for report in db.scalars(select(Report).where(Report.project_id == source.project_id)):
            refresh_report(db, report)
    audit.record(
        db,
        "source.updated",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="source",
        target_id=source.id,
        details={"fields": changed},
        request=request,
    )
    db.commit()
    return _to_out(db, [source])[0]


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(
    source_id: str,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> Response:
    source = _get_source(db, ctx.workspace.id, source_id)
    project_id = source.project_id
    db.delete(source)
    db.flush()
    for report in db.scalars(select(Report).where(Report.project_id == project_id)):
        refresh_report(db, report)
    audit.record(
        db,
        "source.deleted",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="source",
        target_id=source_id,
        request=request,
    )
    db.commit()
    return Response(status_code=204)


# ------------------------------------------------------------ collections


def _get_collection(db: Session, workspace_id: str, collection_id: str) -> SavedCollection:
    coll = db.scalar(
        select(SavedCollection).where(
            SavedCollection.id == collection_id, SavedCollection.workspace_id == workspace_id
        )
    )
    if coll is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    return coll


@router.get("/collections", response_model=list[CollectionOut])
def list_collections(
    ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[CollectionOut]:
    rows = db.execute(
        select(SavedCollection, func.count(CollectionSource.source_id))
        .outerjoin(CollectionSource, CollectionSource.collection_id == SavedCollection.id)
        .where(SavedCollection.workspace_id == ctx.workspace.id)
        .group_by(SavedCollection.id)
        .order_by(SavedCollection.name)
    ).all()
    result = []
    for coll, count in rows:
        out = CollectionOut.model_validate(coll)
        out.source_count = count
        result.append(out)
    return result


@router.post("/collections", response_model=CollectionOut, status_code=201)
def create_collection(
    body: CollectionCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> CollectionOut:
    if db.scalar(
        select(SavedCollection.id).where(
            SavedCollection.workspace_id == ctx.workspace.id, SavedCollection.name == body.name
        )
    ):
        raise HTTPException(status_code=409, detail="A collection with this name already exists")
    coll = SavedCollection(
        workspace_id=ctx.workspace.id,
        created_by_id=ctx.user.id,
        name=body.name,
        description=body.description.strip(),
    )
    db.add(coll)
    audit.record(
        db,
        "collection.created",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="collection",
        target_id=coll.id,
        request=request,
    )
    db.commit()
    return CollectionOut.model_validate(coll)


@router.delete("/collections/{collection_id}", status_code=204)
def delete_collection(
    collection_id: str,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> Response:
    coll = _get_collection(db, ctx.workspace.id, collection_id)
    db.delete(coll)
    audit.record(
        db,
        "collection.deleted",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="collection",
        target_id=collection_id,
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.post("/collections/{collection_id}/sources", status_code=204)
def add_to_collection(
    collection_id: str,
    body: CollectionSourceAdd,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> Response:
    coll = _get_collection(db, ctx.workspace.id, collection_id)
    source = _get_source(db, ctx.workspace.id, body.source_id)
    if db.get(CollectionSource, (coll.id, source.id)) is None:
        db.add(CollectionSource(collection_id=coll.id, source_id=source.id))
        source.is_saved = True
        db.commit()
    return Response(status_code=204)


@router.delete("/collections/{collection_id}/sources/{source_id}", status_code=204)
def remove_from_collection(
    collection_id: str,
    source_id: str,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> Response:
    coll = _get_collection(db, ctx.workspace.id, collection_id)
    link = db.get(CollectionSource, (coll.id, source_id))
    if link is None:
        raise HTTPException(status_code=404, detail="Source is not in this collection")
    db.delete(link)
    db.commit()
    return Response(status_code=204)


@router.get("/sources/{source_id}/collections", response_model=list[str])
def source_collections(
    source_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[str]:
    _get_source(db, ctx.workspace.id, source_id)
    return list(
        db.scalars(select(CollectionSource.collection_id).where(CollectionSource.source_id == source_id))
    )
