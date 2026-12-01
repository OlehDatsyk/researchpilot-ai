"""Authentication: registration, login, JWT, refresh rotation, logout and password reset."""

from __future__ import annotations

from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditEvent, User
from tests.conftest import PASSWORD, TEST_SECRET, register

CSRF = {"X-Requested-With": "researchpilot"}


def test_register_login_me(client: TestClient, db: Any) -> None:
    user = register(client, "alice@example.com")
    me = client.get("/api/users/me", headers=user["headers"])
    assert me.status_code == 200 and me.json()["email"] == "alice@example.com"
    stored = db.scalar(select(User).where(User.email == "alice@example.com"))
    assert stored.password_hash.startswith("$argon2") and PASSWORD not in stored.password_hash
    ws = client.get("/api/workspaces", headers=user["headers"]).json()
    assert ws[0]["role"] == "owner"
    r = client.post("/api/auth/login", json={"email": "ALICE@example.com", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["access_token"]
    assert "rp_refresh" in r.cookies


def test_duplicate_and_weak_registration(client: TestClient) -> None:
    register(client, "bob@example.com")
    assert (
        client.post("/api/auth/register", json={"email": "bob@example.com", "password": PASSWORD}).status_code
        == 409
    )
    weak = client.post("/api/auth/register", json={"email": "c@example.com", "password": "short"})
    assert weak.status_code == 422
    letters = client.post(
        "/api/auth/register", json={"email": "c@example.com", "password": "onlylettershere"}
    )
    assert letters.status_code == 422
    bad_email = client.post("/api/auth/register", json={"email": "not-an-email", "password": PASSWORD})
    assert bad_email.status_code == 422


def test_wrong_password_and_unknown_user(client: TestClient, db: Any) -> None:
    register(client, "carol@example.com")
    assert (
        client.post(
            "/api/auth/login", json={"email": "carol@example.com", "password": "wrong-pass-1"}
        ).status_code
        == 401
    )
    r = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-pass-1"})
    assert r.status_code == 401 and r.json()["detail"] == "Incorrect e-mail or password"
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "user.login_failed")) is not None


@pytest.mark.parametrize(
    "header",
    [
        "",
        "Bearer",
        "Bearer not-a-jwt",
        "Basic abc",
    ],
)
def test_protected_endpoints_reject_bad_tokens(client: TestClient, header: str) -> None:
    assert client.get("/api/users/me", headers={"Authorization": header}).status_code == 401


def test_forged_and_expired_tokens_rejected(client: TestClient) -> None:
    user = register(client, "dave@example.com")
    payload = jwt.decode(user["token"], TEST_SECRET, algorithms=["HS256"])
    forged = jwt.encode(
        {**payload, "sub": payload["sub"]}, "another-secret-that-is-long-enough-123456", algorithm="HS256"
    )
    assert client.get("/api/users/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    expired = jwt.encode({**payload, "exp": 1}, TEST_SECRET, algorithm="HS256")
    assert client.get("/api/users/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    none_alg = jwt.encode(payload, None, algorithm="none")  # type: ignore[arg-type]
    assert client.get("/api/users/me", headers={"Authorization": f"Bearer {none_alg}"}).status_code == 401
    wrong_type = jwt.encode({**payload, "type": "refresh"}, TEST_SECRET, algorithm="HS256")
    assert client.get("/api/users/me", headers={"Authorization": f"Bearer {wrong_type}"}).status_code == 401


def test_refresh_rotation_and_reuse_detection(client: TestClient) -> None:
    register(client, "erin@example.com")
    old_cookie = client.cookies.get("rp_refresh")
    assert client.post("/api/auth/refresh").status_code == 403  # missing CSRF header
    r = client.post("/api/auth/refresh", headers=CSRF)
    assert r.status_code == 200 and r.json()["access_token"]
    new_cookie = client.cookies.get("rp_refresh")
    assert new_cookie != old_cookie
    # Replaying the rotated token revokes the whole family
    client.cookies.set("rp_refresh", old_cookie, path="/api/auth")
    assert client.post("/api/auth/refresh", headers=CSRF).status_code == 401
    client.cookies.set("rp_refresh", new_cookie, path="/api/auth")
    assert client.post("/api/auth/refresh", headers=CSRF).status_code == 401


def test_logout_revokes_refresh(client: TestClient) -> None:
    register(client, "frank@example.com")
    cookie = client.cookies.get("rp_refresh")
    assert client.post("/api/auth/logout", headers=CSRF).status_code == 204
    client.cookies.set("rp_refresh", cookie, path="/api/auth")
    assert client.post("/api/auth/refresh", headers=CSRF).status_code == 401


def test_password_reset_flow(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    user = register(client, "gina@example.com")
    sent: dict[str, str] = {}

    def fake_send(settings: Any, to: str, link: str) -> bool:
        sent["to"], sent["link"] = to, link
        return True

    monkeypatch.setattr("app.routers.auth.send_password_reset", fake_send)
    r = client.post("/api/auth/forgot-password", json={"email": "gina@example.com"})
    assert r.status_code == 202
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert unknown.json() == r.json(), "responses must not reveal whether an account exists"
    token = sent["link"].split("#token=")[1]
    assert (
        client.post(
            "/api/auth/reset-password", json={"token": "x" * 30, "new_password": "new-password-99"}
        ).status_code
        == 400
    )
    ok = client.post("/api/auth/reset-password", json={"token": token, "new_password": "new-password-99"})
    assert ok.status_code == 200
    # old access token invalidated, token single-use, new password works
    assert client.get("/api/users/me", headers=user["headers"]).status_code == 401
    assert (
        client.post(
            "/api/auth/reset-password", json={"token": token, "new_password": "another-pass-77"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "gina@example.com", "password": "new-password-99"}
        ).status_code
        == 200
    )


def test_change_password_and_profile(client: TestClient) -> None:
    user = register(client, "hank@example.com")
    assert (
        client.patch("/api/users/me", json={"full_name": "  Hank  "}, headers=user["headers"]).json()[
            "full_name"
        ]
        == "Hank"
    )
    bad = client.post(
        "/api/users/me/password",
        json={"current_password": "nope-nope-1", "new_password": "brand-new-pass-1"},
        headers=user["headers"],
    )
    assert bad.status_code == 400
    ok = client.post(
        "/api/users/me/password",
        json={"current_password": PASSWORD, "new_password": "brand-new-pass-1"},
        headers=user["headers"],
    )
    assert ok.status_code == 200
    assert client.get("/api/users/me", headers=user["headers"]).status_code == 401


def test_login_rate_limit(app: Any, settings: Any) -> None:
    settings.auth_rate_limit_per_minute = 3
    with TestClient(app) as c:
        codes = [
            c.post("/api/auth/login", json={"email": "x@example.com", "password": "wrong-pass-1"}).status_code
            for _ in range(5)
        ]
    assert codes[:3] == [401, 401, 401] and codes[3] == 429


def test_delete_account_removes_sole_owner_workspace(client: TestClient) -> None:
    user = register(client, "ivy@example.com")
    ws_id = user["workspace_id"]
    assert (
        client.request(
            "DELETE", "/api/users/me", json={"password": "wrong-pass-1"}, headers=user["headers"]
        ).status_code
        == 400
    )
    assert (
        client.request(
            "DELETE", "/api/users/me", json={"password": PASSWORD}, headers=user["headers"]
        ).status_code
        == 204
    )
    other = register(client, "jack@example.com")
    assert client.get(f"/api/workspaces/{ws_id}", headers=other["headers"]).status_code == 404
    assert (
        client.post("/api/auth/login", json={"email": "ivy@example.com", "password": PASSWORD}).status_code
        == 401
    )
