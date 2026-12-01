"""Usage recording, cost estimation and usage limits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import ACTIVE_RUN_STATUSES, Conversation, Message, ResearchRun, UsageRecord


class UsageLimitExceeded(Exception):
    pass


def estimate_cost(
    settings: Settings, model: str, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    """Estimated cost from MODEL_PRICING_JSON. Returns None when pricing is not configured."""
    if input_tokens is None and output_tokens is None:
        return None
    pricing = settings.model_pricing().get(model)
    if pricing is None:
        # Allow versioned model names (e.g. "model-2025-01-01") to match a configured base name.
        for name, prices in settings.model_pricing().items():
            if model.startswith(name):
                pricing = prices
                break
    if pricing is None:
        return None
    cost = (input_tokens or 0) / 1_000_000 * pricing["input_per_million"]
    cost += (output_tokens or 0) / 1_000_000 * pricing["output_per_million"]
    return round(cost, 6)


def record_usage(
    db: Session,
    settings: Settings,
    *,
    workspace_id: str,
    kind: str,
    provider: str = "",
    model: str = "",
    purpose: str = "",
    success: bool = True,
    user_id: str | None = None,
    run_id: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
) -> UsageRecord:
    record = UsageRecord(
        workspace_id=workspace_id,
        user_id=user_id,
        run_id=run_id,
        kind=kind,
        provider=provider,
        model=model,
        purpose=purpose,
        success=success,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_usd=estimate_cost(settings, model, input_tokens, output_tokens)
        if kind == "ai_request"
        else None,
    )
    db.add(record)
    return record


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def check_can_start_run(db: Session, settings: Settings, workspace_id: str) -> None:
    runs_this_month = (
        db.scalar(
            select(func.count(ResearchRun.id)).where(
                ResearchRun.workspace_id == workspace_id, ResearchRun.created_at >= month_start()
            )
        )
        or 0
    )
    if runs_this_month >= settings.max_runs_per_workspace_per_month:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Monthly research run limit reached ({settings.max_runs_per_workspace_per_month}). "
                "Adjust MAX_RUNS_PER_WORKSPACE_PER_MONTH to change it."
            ),
        )
    active = (
        db.scalar(
            select(func.count(ResearchRun.id)).where(
                ResearchRun.workspace_id == workspace_id,
                ResearchRun.status.in_(("queued", "running")),
            )
        )
        or 0
    )
    if active >= settings.max_concurrent_runs_per_workspace:
        raise HTTPException(
            status_code=429,
            detail=(
                f"This workspace already has {active} research run(s) in progress "
                f"(limit {settings.max_concurrent_runs_per_workspace}). Wait for one to finish."
            ),
        )


def check_chat_quota(db: Session, settings: Settings, user_id: str) -> None:
    since = datetime.now(UTC) - timedelta(days=1)
    sent = (
        db.scalar(
            select(func.count(Message.id))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.user_id == user_id, Message.role == "user", Message.created_at >= since)
        )
        or 0
    )
    if sent >= settings.max_chat_messages_per_user_per_day:
        raise HTTPException(status_code=429, detail="Daily chat message limit reached. Try again tomorrow.")


__all__ = [
    "ACTIVE_RUN_STATUSES",
    "UsageLimitExceeded",
    "check_can_start_run",
    "check_chat_quota",
    "estimate_cost",
    "record_usage",
]
