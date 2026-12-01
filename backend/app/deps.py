"""FastAPI dependencies: authentication, workspace membership and RBAC."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Path, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import ROLE_RANK, Membership, ResearchProject, User, Workspace
from app.security import decode_access_token


def settings_dep() -> Settings:
    return get_settings()


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> User:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _unauthorized()
    payload = decode_access_token(settings, token.strip())
    if payload is None:
        raise _unauthorized("Invalid or expired token")
    user = db.get(User, str(payload["sub"]))
    if user is None or not user.is_active or user.token_version != payload.get("ver"):
        raise _unauthorized("Invalid or expired token")
    return user


@dataclass
class WorkspaceContext:
    user: User
    workspace: Workspace
    membership: Membership

    @property
    def role(self) -> str:
        return self.membership.role

    def has_role(self, minimum: str) -> bool:
        return ROLE_RANK[self.membership.role] >= ROLE_RANK[minimum]


def require_role(minimum: str) -> Callable[..., WorkspaceContext]:
    """Dependency factory: caller must be a workspace member with at least ``minimum`` role.

    Non-members receive 404 so the existence of a workspace is not disclosed.
    """

    def dependency(
        workspace_id: str = Path(..., max_length=36),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> WorkspaceContext:
        membership = db.scalar(
            select(Membership).where(Membership.workspace_id == workspace_id, Membership.user_id == user.id)
        )
        if membership is None:
            raise HTTPException(status_code=404, detail="Workspace not found")
        if ROLE_RANK[membership.role] < ROLE_RANK[minimum]:
            raise HTTPException(status_code=403, detail="Your role does not permit this action")
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise HTTPException(status_code=404, detail="Workspace not found")
        return WorkspaceContext(user=user, workspace=workspace, membership=membership)

    return dependency


viewer = require_role("viewer")
researcher = require_role("researcher")
admin = require_role("admin")
owner = require_role("owner")


def get_project_or_404(db: Session, workspace_id: str, project_id: str) -> ResearchProject:
    project = db.scalar(
        select(ResearchProject).where(
            ResearchProject.id == project_id, ResearchProject.workspace_id == workspace_id
        )
    )
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project
