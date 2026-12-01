"""Shared fixtures. All external search, AI and web calls are mocked - tests never hit the network."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-that-is-long-enough-for-hs256-0123456789")

from app.config import Settings
from app.db import Base, SessionLocal, get_engine
from app.deps import settings_dep
from app.main import create_app
from app.ratelimit import limiter

TEST_SECRET = "test-secret-key-that-is-long-enough-for-hs256-0123456789"
PASSWORD = "correct-horse-42"


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "app_env": "test",
        # Set TEST_DATABASE_URL to run the suite against PostgreSQL (tables are created/dropped per test).
        "database_url": os.environ.get("TEST_DATABASE_URL", "sqlite://"),
        "jwt_secret_key": TEST_SECRET,
        "embedded_worker": False,
        "serve_frontend": False,
        "auth_rate_limit_per_minute": 1000,
        "api_rate_limit_per_minute": 100000,
        "brave_search_api_key": None,
        "tavily_api_key": None,
        "serper_api_key": None,
        "openai_api_key": None,
        "anthropic_api_key": None,
        "gemini_api_key": None,
        "smtp_host": "",
        "model_pricing_json": "",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def app(settings: Settings) -> Iterator[Any]:
    limiter.reset()
    application = create_app(settings, start_worker=False)
    Base.metadata.create_all(get_engine())
    application.dependency_overrides[settings_dep] = lambda: settings
    yield application
    Base.metadata.drop_all(get_engine())


@pytest.fixture
def client(app: Any) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(app: Any) -> Iterator[Any]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def register(
    client: TestClient, email: str, password: str = PASSWORD, name: str = "Test User"
) -> dict[str, Any]:
    r = client.post("/api/auth/register", json={"email": email, "password": password, "full_name": name})
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    ws = client.get("/api/workspaces", headers=headers).json()
    return {"token": token, "headers": headers, "workspace_id": ws[0]["id"], "email": email}


def create_project(client: TestClient, user: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    body = {
        "title": "Heat pumps in cold climates",
        "question": "How well do air-source heat pumps perform in cold climates?",
        "objectives": ["Efficiency at low temperatures", "Installation costs"],
        "depth": "standard",
        "source_categories": ["academic"],
        "instructions": "Focus on residential use.",
    }
    body.update(overrides)
    r = client.post(f"/api/workspaces/{user['workspace_id']}/projects", json=body, headers=user["headers"])
    assert r.status_code == 201, r.text
    return r.json()
