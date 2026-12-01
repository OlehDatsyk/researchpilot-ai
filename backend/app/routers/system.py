"""Health checks and capability status (no secrets are ever returned)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.ai import configured_ai_providers, get_ai_provider
from app.config import Settings
from app.db import get_db
from app.deps import settings_dep
from app.research.depth import DEPTH_PROFILES
from app.search import configured_search_providers, get_search_provider

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/health/ready", response_model=None)
def ready(db: Session = Depends(get_db)) -> dict[str, str] | JSONResponse:
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable", "database": "error"})
    return {"status": "ok", "database": "ok"}


@router.get("/system/status")
def system_status(settings: Settings = Depends(settings_dep)) -> dict[str, Any]:
    search = get_search_provider(settings)
    ai = get_ai_provider(settings)
    return {
        "version": __version__,
        "environment": settings.app_env,
        "search": {
            "configured": search is not None,
            "active_provider": search.name if search else None,
            "active_label": search.label if search else None,
            "available_providers": configured_search_providers(settings),
            "message": None
            if search
            else (
                "No web search provider is configured. Research runs are disabled until an administrator sets "
                "BRAVE_SEARCH_API_KEY, TAVILY_API_KEY or SERPER_API_KEY."
            ),
        },
        "ai": {
            "configured": ai is not None,
            "active_provider": ai.name if ai else None,
            "active_label": ai.label if ai else None,
            "model": ai.model if ai else None,
            "available_providers": configured_ai_providers(settings),
            "message": None
            if ai
            else (
                "No AI provider is configured. Research runs collect sources and verbatim excerpts only; "
                "AI analysis, report synthesis and research chat are unavailable."
            ),
        },
        "features": {
            "page_fetching": settings.fetch_enabled,
            "password_reset_email": settings.email_enabled,
            "cost_estimates": bool(settings.model_pricing()),
        },
        "depths": [p.as_dict() for p in DEPTH_PROFILES.values()],
    }
