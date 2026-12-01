"""Audit logging helpers."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import AuditEvent
from app.ratelimit import client_ip

_SENSITIVE_KEYS = {"password", "token", "secret", "api_key", "authorization"}


def _scrub(details: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in details.items():
        if any(s in key.lower() for s in _SENSITIVE_KEYS):
            continue
        if isinstance(value, str) and len(value) > 500:
            value = value[:500] + "..."
        clean[key] = value
    return clean


def record(
    db: Session,
    action: str,
    *,
    user_id: str | None = None,
    workspace_id: str | None = None,
    target_type: str = "",
    target_id: str = "",
    details: dict[str, Any] | None = None,
    request: Request | None = None,
) -> AuditEvent:
    event = AuditEvent(
        action=action,
        user_id=user_id,
        workspace_id=workspace_id,
        target_type=target_type,
        target_id=target_id,
        details=_scrub(details or {}),
        ip_address=client_ip(request) if request else "",
    )
    db.add(event)
    return event
