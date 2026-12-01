"""Helpers that connect stored sources with report finalisation."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Report, Source
from app.reports.builder import finalize_report, render_markdown


def source_info(source: Source) -> dict[str, Any]:
    return {
        "source_id": source.id,
        "title": source.title,
        "url": source.url,
        "domain": source.domain,
        "publisher": source.publisher,
        "published_date": source.published_date.isoformat() if source.published_date else None,
        "published_date_basis": source.published_date_basis,
        "retrieved_at": source.retrieved_at.isoformat() if source.retrieved_at else None,
        "accessibility_status": source.accessibility_status,
        "category": source.category,
        "text": f"{source.excerpt} {source.page_excerpt}",
        "excluded": source.excluded_from_report,
        "duplicate": source.duplicate_of_id is not None,
    }


def build_source_map(db: Session, ref_map: dict[str, str]) -> dict[str, dict[str, Any]]:
    ids = [sid for sid in ref_map.values() if isinstance(sid, str)]
    if not ids:
        return {}
    rows = db.scalars(select(Source).where(Source.id.in_(ids))).all()
    by_id = {s.id: s for s in rows}
    result: dict[str, dict[str, Any]] = {}
    for ref, sid in ref_map.items():
        source = by_id.get(sid)
        if source is not None:
            result[ref] = source_info(source)
    return result


def refresh_report(db: Session, report: Report) -> Report:
    """Re-validate citations against the current source state (e.g. after removing a source)."""
    raw = report.raw_content or {}
    sources = build_source_map(db, raw.get("ref_map") or {})
    content = finalize_report(raw, sources)
    report.content = content
    report.markdown = render_markdown(content)
    return report
