"""Current-user profile, password change and account deletion."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import audit
from app.config import Settings
from app.db import get_db
from app.deps import get_current_user, settings_dep
from app.models import Membership, RefreshToken, User, Workspace, utcnow
from app.ratelimit import enforce
from app.routers.auth import _clear_refresh_cookie
from app.schemas import ChangePasswordRequest, DeleteAccountRequest, UpdateProfileRequest, UserOut
from app.security import hash_password, verify_password

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.patch("/me", response_model=UserOut)
def update_profile(
    body: UpdateProfileRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    user.full_name = body.full_name
    audit.record(db, "user.profile_updated", user_id=user.id, request=request)
    db.commit()
    return user


@router.post("/me/password")
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> dict[str, str]:
    enforce(f"pwchange:{user.id}", settings.auth_rate_limit_per_minute)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    audit.record(db, "user.password_changed", user_id=user.id, request=request)
    db.commit()
    return {"detail": "Password changed. Please sign in again."}


@router.delete("/me", status_code=204)
def delete_account(
    body: DeleteAccountRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> Response:
    """Delete the account. Workspaces where the user is the only owner are deleted with all their data."""
    enforce(f"delete-account:{user.id}", 5)
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Password is incorrect")
    owned = db.scalars(
        select(Membership).where(Membership.user_id == user.id, Membership.role == "owner")
    ).all()
    deleted_workspaces = []
    for membership in owned:
        other_owners = db.scalar(
            select(func.count(Membership.id)).where(
                Membership.workspace_id == membership.workspace_id,
                Membership.role == "owner",
                Membership.user_id != user.id,
            )
        )
        if not other_owners:
            ws = db.get(Workspace, membership.workspace_id)
            if ws is not None:
                deleted_workspaces.append(ws.id)
                db.delete(ws)
    audit.record(
        db,
        "user.account_deleted",
        user_id=None,
        details={"deleted_user_id": user.id, "deleted_workspaces": deleted_workspaces},
        request=request,
    )
    db.delete(user)
    db.commit()
    response.status_code = 204
    _clear_refresh_cookie(response, settings)
    return response
