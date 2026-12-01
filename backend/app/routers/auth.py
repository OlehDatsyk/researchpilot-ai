"""Registration, login, token refresh, logout and password reset."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.config import Settings
from app.db import get_db
from app.deps import settings_dep
from app.emailer import send_password_reset
from app.models import Membership, PasswordResetToken, RefreshToken, User, Workspace, utcnow
from app.ratelimit import client_ip, enforce
from app.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.security import (
    create_access_token,
    hash_password,
    hash_token,
    new_opaque_token,
    password_needs_rehash,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
REFRESH_COOKIE = "rp_refresh"
CSRF_HEADER = "X-Requested-With"


def _set_refresh_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=settings.refresh_token_days * 86400,
        httponly=True,
        secure=settings.secure_cookies,
        samesite=settings.cookie_samesite,
        path="/api/auth",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path="/api/auth",
        secure=settings.secure_cookies,
        httponly=True,
        samesite=settings.cookie_samesite,
    )


def _issue_tokens(
    db: Session, settings: Settings, user: User, response: Response, family_id: str | None = None
) -> TokenResponse:
    raw = new_opaque_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(raw),
            family_id=family_id or str(uuid.uuid4()),
            expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        )
    )
    access, expires_in = create_access_token(settings, user.id, user.token_version)
    _set_refresh_cookie(response, settings, raw)
    return TokenResponse(access_token=access, expires_in=expires_in)


def _require_csrf_header(request: Request) -> None:
    # Cookie-authenticated endpoints require a custom header, which cross-site forms cannot send
    # and which forces a CORS pre-flight for cross-origin scripts.
    if request.headers.get(CSRF_HEADER, "").lower() != "researchpilot":
        raise HTTPException(status_code=403, detail="Missing request header")


@router.post("/register", response_model=TokenResponse, status_code=201)
def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    enforce(f"register:{client_ip(request)}", settings.auth_rate_limit_per_minute)
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this e-mail already exists")
    user = User(email=email, password_hash=hash_password(body.password), full_name=body.full_name)
    db.add(user)
    db.flush()
    workspace = Workspace(
        name=body.workspace_name or (f"{body.full_name}'s workspace" if body.full_name else "My workspace"),
        created_by_id=user.id,
    )
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    audit.record(db, "user.register", user_id=user.id, workspace_id=workspace.id, request=request)
    tokens = _issue_tokens(db, settings, user, response)
    db.commit()
    return tokens


@router.post("/login", response_model=TokenResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    email = body.email.lower()
    enforce(f"login-ip:{client_ip(request)}", settings.auth_rate_limit_per_minute)
    enforce(f"login-email:{email}", settings.auth_rate_limit_per_minute)
    user = db.scalar(select(User).where(User.email == email))
    if (
        not verify_password(body.password, user.password_hash if user else None)
        or user is None
        or not user.is_active
    ):
        audit.record(db, "user.login_failed", user_id=user.id if user else None, request=request)
        db.commit()
        raise HTTPException(status_code=401, detail="Incorrect e-mail or password")
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    audit.record(db, "user.login", user_id=user.id, request=request)
    tokens = _issue_tokens(db, settings, user, response)
    db.commit()
    return tokens


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    _require_csrf_header(request)
    enforce(f"refresh:{client_ip(request)}", max(30, settings.auth_rate_limit_per_minute * 3))
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)))
    if token is None:
        _clear_refresh_cookie(response, settings)
        raise HTTPException(status_code=401, detail="Session expired")
    if token.revoked_at is not None:
        # Reuse of a rotated token: assume theft and revoke the whole token family.
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        audit.record(db, "user.refresh_reuse_detected", user_id=token.user_id, request=request)
        db.commit()
        raise HTTPException(status_code=401, detail="Session expired")
    if token.expires_at < datetime.now(UTC):
        raise HTTPException(status_code=401, detail="Session expired")
    user = db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Session expired")
    token.revoked_at = utcnow()
    tokens = _issue_tokens(db, settings, user, response, family_id=token.family_id)
    db.commit()
    return tokens


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> Response:
    _require_csrf_header(request)
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)))
        if token is not None:
            db.execute(
                update(RefreshToken)
                .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=utcnow())
            )
            audit.record(db, "user.logout", user_id=token.user_id, request=request)
            db.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    _clear_refresh_cookie(response, settings)
    return response


@router.post("/forgot-password", status_code=202)
def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> dict[str, str]:
    enforce(f"forgot:{client_ip(request)}", settings.auth_rate_limit_per_minute)
    enforce(f"forgot-email:{body.email.lower()}", 3, 900)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is not None and user.is_active:
        raw = new_opaque_token()
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_token(raw),
                expires_at=utcnow() + timedelta(minutes=settings.password_reset_minutes),
            )
        )
        audit.record(db, "user.password_reset_requested", user_id=user.id, request=request)
        db.commit()
        link = f"{settings.frontend_url.rstrip('/')}/reset-password#token={raw}"
        background.add_task(send_password_reset, settings, user.email, link)
    # Same response whether or not the account exists (no account enumeration).
    return {"detail": "If an account exists for that e-mail, a reset link has been sent."}


@router.post("/reset-password")
def reset_password(
    body: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> dict[str, str]:
    enforce(f"reset:{client_ip(request)}", settings.auth_rate_limit_per_minute)
    token = db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(body.token))
    )
    if token is None or token.used_at is not None or token.expires_at < datetime.now(UTC):
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired")
    user = db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    token.used_at = utcnow()
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    audit.record(db, "user.password_reset", user_id=user.id, request=request)
    db.commit()
    return {"detail": "Password updated. Please sign in."}
