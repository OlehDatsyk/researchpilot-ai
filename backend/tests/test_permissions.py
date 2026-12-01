"""Workspace isolation, RBAC and IDOR protection."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.models import Report, ResearchRun, Source
from tests.conftest import create_project, register


def add_member(client: TestClient, owner: dict[str, Any], email: str, role: str) -> str:
    r = client.post(
        f"/api/workspaces/{owner['workspace_id']}/members",
        json={"email": email, "role": role},
        headers=owner["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def seed_private_data(db: Any, workspace_id: str, project_id: str) -> tuple[str, str, str]:
    run = ResearchRun(
        project_id=project_id,
        workspace_id=workspace_id,
        status="completed",
        depth="quick",
        stats={},
        limitations=[],
    )
    db.add(run)
    db.flush()
    src = Source(
        workspace_id=workspace_id,
        project_id=project_id,
        title="Private source",
        url="https://p.example.com",
        normalized_url="https://p.example.com",
        domain="p.example.com",
        excerpt="secret excerpt",
        category="other",
        last_run_id=run.id,
    )
    db.add(src)
    db.flush()
    report = Report(
        workspace_id=workspace_id,
        project_id=project_id,
        run_id=run.id,
        title="Private report",
        generation_mode="sources_only",
        raw_content={"ref_map": {"S1": src.id}},
        content={"title": "Private report", "bibliography": []},
        markdown="# Private",
    )
    db.add(report)
    db.commit()
    return run.id, src.id, report.id


def test_cross_workspace_access_is_denied(client: TestClient, db: Any) -> None:
    alice = register(client, "alice@example.com")
    mallory = register(client, "mallory@example.com")
    project = create_project(client, alice)
    run_id, source_id, report_id = seed_private_data(db, alice["workspace_id"], project["id"])
    a_ws, m_ws, h = alice["workspace_id"], mallory["workspace_id"], mallory["headers"]

    # Direct access to Alice's workspace -> 404 (existence not disclosed)
    for path in (
        f"/api/workspaces/{a_ws}",
        f"/api/workspaces/{a_ws}/projects",
        f"/api/workspaces/{a_ws}/dashboard",
        f"/api/workspaces/{a_ws}/sources",
        f"/api/workspaces/{a_ws}/reports/{report_id}",
        f"/api/workspaces/{a_ws}/reports/{report_id}/export/pdf",
        f"/api/workspaces/{a_ws}/usage",
        f"/api/workspaces/{a_ws}/members",
    ):
        assert client.get(path, headers=h).status_code == 404, path

    # IDOR: Alice's object ids through Mallory's own workspace -> 404
    for path in (
        f"/api/workspaces/{m_ws}/projects/{project['id']}",
        f"/api/workspaces/{m_ws}/sources/{source_id}",
        f"/api/workspaces/{m_ws}/reports/{report_id}",
        f"/api/workspaces/{m_ws}/reports/{report_id}/export/md",
        f"/api/workspaces/{m_ws}/projects/{project['id']}/runs/{run_id}",
        f"/api/workspaces/{m_ws}/projects/{project['id']}/sources/export.csv",
    ):
        assert client.get(path, headers=h).status_code == 404, path
    assert (
        client.patch(
            f"/api/workspaces/{m_ws}/sources/{source_id}", json={"notes": "pwned"}, headers=h
        ).status_code
        == 404
    )
    assert client.delete(f"/api/workspaces/{m_ws}/projects/{project['id']}", headers=h).status_code == 404
    assert (
        client.post(
            f"/api/workspaces/{a_ws}/projects", json={"title": "x", "question": "a question here?"}, headers=h
        ).status_code
        == 404
    )
    # Mallory's library never contains Alice's sources
    lib = client.get(f"/api/workspaces/{m_ws}/sources", headers=h).json()
    assert lib["total"] == 0
    coll = client.post(f"/api/workspaces/{m_ws}/collections", json={"name": "Mine"}, headers=h).json()
    assert (
        client.post(
            f"/api/workspaces/{m_ws}/collections/{coll['id']}/sources",
            json={"source_id": source_id},
            headers=h,
        ).status_code
        == 404
    )


def test_role_permissions(client: TestClient) -> None:
    owner = register(client, "owner@example.com")
    viewer = register(client, "viewer@example.com")
    researcher = register(client, "res@example.com")
    admin = register(client, "admin@example.com")
    ws = owner["workspace_id"]
    add_member(client, owner, "viewer@example.com", "viewer")
    res_member = add_member(client, owner, "res@example.com", "researcher")
    add_member(client, owner, "admin@example.com", "admin")
    project = create_project(client, owner)

    # Viewer: read-only
    assert client.get(f"/api/workspaces/{ws}/projects", headers=viewer["headers"]).status_code == 200
    assert (
        client.post(
            f"/api/workspaces/{ws}/projects",
            json={"title": "x", "question": "valid question?"},
            headers=viewer["headers"],
        ).status_code
        == 403
    )
    assert (
        client.patch(f"/api/workspaces/{ws}", json={"name": "x"}, headers=viewer["headers"]).status_code
        == 403
    )

    # Researcher: create projects, cannot manage members or delete others' projects
    assert (
        client.post(
            f"/api/workspaces/{ws}/projects",
            json={"title": "R", "question": "researcher question?"},
            headers=researcher["headers"],
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/workspaces/{ws}/members", json={"email": "x@example.com"}, headers=researcher["headers"]
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/workspaces/{ws}/projects/{project['id']}", headers=researcher["headers"]
        ).status_code
        == 403
    )

    # Admin: manage members but not owners, cannot delete the workspace
    members = client.get(f"/api/workspaces/{ws}/members", headers=admin["headers"]).json()
    owner_member = next(m for m in members if m["role"] == "owner")
    assert (
        client.patch(
            f"/api/workspaces/{ws}/members/{res_member}", json={"role": "viewer"}, headers=admin["headers"]
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/workspaces/{ws}/members/{owner_member['id']}",
            json={"role": "viewer"},
            headers=admin["headers"],
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/workspaces/{ws}/members/{res_member}", json={"role": "owner"}, headers=admin["headers"]
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/workspaces/{ws}/members/{owner_member['id']}", headers=admin["headers"]
        ).status_code
        == 403
    )
    assert client.delete(f"/api/workspaces/{ws}", headers=admin["headers"]).status_code == 403
    assert client.get(f"/api/workspaces/{ws}/audit-events", headers=admin["headers"]).status_code == 200
    assert client.get(f"/api/workspaces/{ws}/audit-events", headers=viewer["headers"]).status_code == 403

    # Last owner cannot be demoted or removed
    assert (
        client.patch(
            f"/api/workspaces/{ws}/members/{owner_member['id']}",
            json={"role": "admin"},
            headers=owner["headers"],
        ).status_code
        == 400
    )
    assert (
        client.delete(
            f"/api/workspaces/{ws}/members/{owner_member['id']}", headers=owner["headers"]
        ).status_code
        == 400
    )

    # Members can leave; adding unknown e-mail is explained
    viewer_member = next(m for m in members if m["email"] == "viewer@example.com")
    assert (
        client.delete(
            f"/api/workspaces/{ws}/members/{viewer_member['id']}", headers=viewer["headers"]
        ).status_code
        == 204
    )
    assert client.get(f"/api/workspaces/{ws}", headers=viewer["headers"]).status_code == 404
    r = client.post(
        f"/api/workspaces/{ws}/members", json={"email": "ghost@example.com"}, headers=owner["headers"]
    )
    assert r.status_code == 404 and "register first" in r.json()["detail"]

    # Owner deletes workspace -> data gone
    assert client.delete(f"/api/workspaces/{ws}", headers=owner["headers"]).status_code == 204
    assert client.get(f"/api/workspaces/{ws}/projects", headers=owner["headers"]).status_code == 404
