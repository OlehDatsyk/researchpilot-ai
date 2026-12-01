"""Workspaces and memberships."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.deps import WorkspaceContext, admin, get_current_user, owner, viewer
from app.models import ROLE_RANK, AuditEvent, Membership, User, Workspace
from app.schemas import MemberAdd, MemberOut, MemberUpdate, WorkspaceCreate, WorkspaceOut, WorkspaceUpdate

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def _out(ws: Workspace, role: str | None) -> WorkspaceOut:
    return WorkspaceOut(
        id=ws.id, name=ws.name, description=ws.description, created_at=ws.created_at, role=role
    )


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[WorkspaceOut]:
    rows = db.execute(
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user.id)
        .order_by(Workspace.created_at)
    ).all()
    return [_out(ws, role) for ws, role in rows]


@router.post("", response_model=WorkspaceOut, status_code=201)
def create_workspace(
    body: WorkspaceCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkspaceOut:
    count = db.scalar(
        select(func.count(Membership.id)).where(Membership.user_id == user.id, Membership.role == "owner")
    )
    if (count or 0) >= 20:
        raise HTTPException(status_code=400, detail="You can own at most 20 workspaces")
    ws = Workspace(name=body.name, description=body.description, created_by_id=user.id)
    db.add(ws)
    db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=user.id, role="owner"))
    audit.record(db, "workspace.created", user_id=user.id, workspace_id=ws.id, request=request)
    db.commit()
    return _out(ws, "owner")


@router.get("/{workspace_id}", response_model=WorkspaceOut)
def get_workspace(ctx: WorkspaceContext = Depends(viewer)) -> WorkspaceOut:
    return _out(ctx.workspace, ctx.role)


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(
    body: WorkspaceUpdate,
    request: Request,
    ctx: WorkspaceContext = Depends(admin),
    db: Session = Depends(get_db),
) -> WorkspaceOut:
    ctx.workspace.name = body.name
    ctx.workspace.description = body.description
    audit.record(db, "workspace.updated", user_id=ctx.user.id, workspace_id=ctx.workspace.id, request=request)
    db.commit()
    return _out(ctx.workspace, ctx.role)


@router.delete("/{workspace_id}", status_code=204)
def delete_workspace(
    request: Request,
    ctx: WorkspaceContext = Depends(owner),
    db: Session = Depends(get_db),
) -> Response:
    audit.record(
        db,
        "workspace.deleted",
        user_id=ctx.user.id,
        workspace_id=None,
        details={"workspace_id": ctx.workspace.id, "name": ctx.workspace.name},
        request=request,
    )
    db.delete(ctx.workspace)
    db.commit()
    return Response(status_code=204)


@router.get("/{workspace_id}/members", response_model=list[MemberOut])
def list_members(ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)) -> list[MemberOut]:
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == ctx.workspace.id)
        .order_by(Membership.created_at)
    ).all()
    return [
        MemberOut(
            id=m.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=m.role,
            created_at=m.created_at,
        )
        for m, u in rows
    ]


@router.post("/{workspace_id}/members", response_model=MemberOut, status_code=201)
def add_member(
    body: MemberAdd,
    request: Request,
    ctx: WorkspaceContext = Depends(admin),
    db: Session = Depends(get_db),
) -> MemberOut:
    if body.role == "owner" and ctx.role != "owner":
        raise HTTPException(status_code=403, detail="Only owners can add owners")
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        raise HTTPException(
            status_code=404,
            detail="No ResearchPilot account uses this e-mail. Ask the person to register first, then add them.",
        )
    exists = db.scalar(
        select(Membership).where(Membership.workspace_id == ctx.workspace.id, Membership.user_id == user.id)
    )
    if exists:
        raise HTTPException(status_code=409, detail="This user is already a member")
    m = Membership(workspace_id=ctx.workspace.id, user_id=user.id, role=body.role)
    db.add(m)
    audit.record(
        db,
        "member.added",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="user",
        target_id=user.id,
        details={"role": body.role},
        request=request,
    )
    db.commit()
    return MemberOut(
        id=m.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=body.role,
        created_at=m.created_at,
    )


def _owner_count(db: Session, workspace_id: str) -> int:
    return (
        db.scalar(
            select(func.count(Membership.id)).where(
                Membership.workspace_id == workspace_id, Membership.role == "owner"
            )
        )
        or 0
    )


@router.patch("/{workspace_id}/members/{member_id}", response_model=MemberOut)
def update_member(
    member_id: str,
    body: MemberUpdate,
    request: Request,
    ctx: WorkspaceContext = Depends(admin),
    db: Session = Depends(get_db),
) -> MemberOut:
    m = db.scalar(
        select(Membership).where(Membership.id == member_id, Membership.workspace_id == ctx.workspace.id)
    )
    if m is None:
        raise HTTPException(status_code=404, detail="Member not found")
    # Admins cannot change owners or grant roles above their own.
    if ctx.role != "owner" and (m.role == "owner" or ROLE_RANK[body.role] >= ROLE_RANK["owner"]):
        raise HTTPException(status_code=403, detail="Only owners can change owner roles")
    if m.role == "owner" and body.role != "owner" and _owner_count(db, ctx.workspace.id) <= 1:
        raise HTTPException(status_code=400, detail="A workspace must keep at least one owner")
    old = m.role
    m.role = body.role
    audit.record(
        db,
        "member.role_changed",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="user",
        target_id=m.user_id,
        details={"from": old, "to": body.role},
        request=request,
    )
    db.commit()
    user = db.get(User, m.user_id)
    assert user is not None
    return MemberOut(
        id=m.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=m.role,
        created_at=m.created_at,
    )


@router.delete("/{workspace_id}/members/{member_id}", status_code=204)
def remove_member(
    member_id: str,
    request: Request,
    ctx: WorkspaceContext = Depends(viewer),
    db: Session = Depends(get_db),
) -> Response:
    m = db.scalar(
        select(Membership).where(Membership.id == member_id, Membership.workspace_id == ctx.workspace.id)
    )
    if m is None:
        raise HTTPException(status_code=404, detail="Member not found")
    leaving_self = m.user_id == ctx.user.id
    if not leaving_self:
        if not ctx.has_role("admin"):
            raise HTTPException(status_code=403, detail="Your role does not permit this action")
        if m.role == "owner" and ctx.role != "owner":
            raise HTTPException(status_code=403, detail="Only owners can remove owners")
    if m.role == "owner" and _owner_count(db, ctx.workspace.id) <= 1:
        raise HTTPException(status_code=400, detail="A workspace must keep at least one owner")
    db.delete(m)
    audit.record(
        db,
        "member.removed",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="user",
        target_id=m.user_id,
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.get("/{workspace_id}/audit-events")
def list_audit_events(
    limit: int = 100,
    ctx: WorkspaceContext = Depends(admin),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = db.execute(
        select(AuditEvent, User.email)
        .outerjoin(User, User.id == AuditEvent.user_id)
        .where(AuditEvent.workspace_id == ctx.workspace.id)
        .order_by(AuditEvent.created_at.desc())
        .limit(max(1, min(limit, 500)))
    ).all()
    return [
        {
            "id": e.id,
            "action": e.action,
            "user_email": email,
            "target_type": e.target_type,
            "target_id": e.target_id,
            "details": e.details,
            "created_at": e.created_at.isoformat(),
        }
        for e, email in rows
    ]
