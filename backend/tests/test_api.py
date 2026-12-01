"""API endpoints: system status, projects, runs, sources, collections, reports, chat, dashboard, usage."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.ai.base import AIProviderError
from app.models import ResearchRun, UsageRecord
from app.research.pipeline import ResearchPipeline
from tests.conftest import create_project, make_settings, register
from tests.fakes import FakeAI, FakeFetcher, FakeSearch


def test_health_and_status_without_providers(client: TestClient) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/health/ready").json() == {"status": "ok", "database": "ok"}
    status = client.get("/api/system/status").json()
    assert status["search"]["configured"] is False and "BRAVE_SEARCH_API_KEY" in status["search"]["message"]
    assert status["ai"]["configured"] is False
    r = client.get("/api/health")
    assert (
        r.headers["X-Content-Type-Options"] == "nosniff"
        and "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    )


def test_status_never_returns_secret_values(app: Any, settings: Any) -> None:
    from pydantic import SecretStr

    settings.openai_api_key = SecretStr("sk-very-secret-value")
    settings.brave_search_api_key = SecretStr("brave-very-secret")
    with TestClient(app) as c:
        body = c.get("/api/system/status").text
    assert "sk-very-secret-value" not in body and "brave-very-secret" not in body
    assert '"active_provider":"openai"' in body.replace(" ", "")


def test_start_run_requires_search_provider(client: TestClient) -> None:
    user = register(client, "a@example.com")
    project = create_project(client, user)
    r = client.post(
        f"/api/workspaces/{user['workspace_id']}/projects/{project['id']}/runs", headers=user["headers"]
    )
    assert r.status_code == 503 and "no web search provider" in r.json()["detail"].lower()


def test_project_validation(client: TestClient) -> None:
    user = register(client, "v@example.com")
    ws = user["workspace_id"]
    bad = client.post(
        f"/api/workspaces/{ws}/projects", json={"title": "", "question": "short"}, headers=user["headers"]
    )
    assert bad.status_code == 422 and bad.json()["errors"]
    bad_depth = client.post(
        f"/api/workspaces/{ws}/projects",
        json={"title": "t", "question": "long enough question?", "depth": "ultra"},
        headers=user["headers"],
    )
    assert bad_depth.status_code == 422
    huge = client.post(
        f"/api/workspaces/{ws}/projects", json={"title": "t", "question": "q" * 5000}, headers=user["headers"]
    )
    assert huge.status_code == 422


@pytest.fixture
def search_settings(settings: Any) -> Any:
    from pydantic import SecretStr

    settings.brave_search_api_key = SecretStr("test-brave-key")
    return settings


def run_pipeline_for(db: Any, run_id: str, ai: Any = None) -> None:
    ResearchPipeline(db, make_settings(), FakeSearch(), ai, FakeFetcher()).execute(run_id)


def test_full_workflow(
    client: TestClient, db: Any, search_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = register(client, "flow@example.com")
    ws, h = user["workspace_id"], user["headers"]
    project = create_project(client, user)
    base = f"/api/workspaces/{ws}/projects/{project['id']}"

    run = client.post(f"{base}/runs", headers=h)
    assert run.status_code == 201, run.text
    run_body = run.json()
    assert run_body["status"] == "queued" and len(run_body["tasks"]) == 12
    assert client.post(f"{base}/runs", headers=h).status_code == 409, "duplicate active run must be rejected"

    run_pipeline_for(db, run_body["id"], FakeAI())
    detail = client.get(f"{base}/runs/{run_body['id']}", headers=h).json()
    assert detail["status"] == "completed" and detail["progress"] == 100

    proj = client.get(base, headers=h).json()
    assert proj["status"] == "completed" and proj["report_id"] and proj["source_count"] >= 3

    sources = client.get(f"/api/workspaces/{ws}/sources?project_id={project['id']}", headers=h).json()
    assert sources["total"] >= 3
    assert sources["items"][0]["relevance_score"] >= sources["items"][-1]["relevance_score"]
    assert any(s["cited_in_report"] for s in sources["items"])
    with_dupes = client.get(f"/api/workspaces/{ws}/sources?include_duplicates=true", headers=h).json()
    assert with_dupes["total"] == sources["total"] + 1
    by_domain = client.get(f"/api/workspaces/{ws}/sources?domain=costs.example.com", headers=h).json()
    assert by_domain["total"] == 1
    by_cat = client.get(f"/api/workspaces/{ws}/sources?category=academic", headers=h).json()
    assert all(s["category"] == "academic" for s in by_cat["items"]) and by_cat["total"] >= 1
    dated = client.get(
        f"/api/workspaces/{ws}/sources?published_from=2023-01-01&published_to=2023-12-31", headers=h
    ).json()
    assert dated["total"] == 1
    search = client.get(f"/api/workspaces/{ws}/sources?q=installation", headers=h).json()
    assert search["total"] == 1
    assert client.get(f"/api/workspaces/{ws}/sources/domains", headers=h).json()

    # Report viewer + exports
    report = client.get(f"/api/workspaces/{ws}/reports/{proj['report_id']}", headers=h).json()
    assert report["content"]["bibliography"]
    s1 = next(b for b in report["content"]["bibliography"] if b["ref"] == "S1")
    for fmt, ctype in (
        ("pdf", "application/pdf"),
        ("docx", "officedocument"),
        ("md", "text/markdown"),
        ("csv", "text/csv"),
    ):
        r = client.get(f"/api/workspaces/{ws}/reports/{proj['report_id']}/export/{fmt}", headers=h)
        assert r.status_code == 200 and ctype in r.headers["content-type"]
        assert r.headers["content-disposition"].startswith('attachment; filename="researchpilot-')
        assert r.headers["cache-control"] == "no-store"
    md = client.get(f"/api/workspaces/{ws}/reports/{proj['report_id']}/export/md", headers=h).text
    assert s1["url"] in md
    assert (
        client.get(f"/api/workspaces/{ws}/reports/{proj['report_id']}/export/exe", headers=h).status_code
        == 422
    )

    # Remove S1 from the report -> citations re-validated
    r = client.patch(
        f"/api/workspaces/{ws}/sources/{s1['source_id']}",
        json={"excluded_from_report": True, "notes": "Paywalled", "user_rating": "unreliable"},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["user_rating"] == "unreliable"
    report2 = client.get(f"/api/workspaces/{ws}/reports/{proj['report_id']}", headers=h).json()
    assert "S1" not in {b["ref"] for b in report2["content"]["bibliography"]}
    assert report2["content"]["executive_summary"]["support_level"] == "no_citation"
    r = client.patch(
        f"/api/workspaces/{ws}/sources/{s1['source_id']}", json={"clear_rating": True}, headers=h
    )
    assert r.json()["user_rating"] is None

    # Collections
    coll = client.post(f"/api/workspaces/{ws}/collections", json={"name": "Key studies"}, headers=h)
    assert coll.status_code == 201
    cid = coll.json()["id"]
    assert (
        client.post(f"/api/workspaces/{ws}/collections", json={"name": "Key studies"}, headers=h).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/workspaces/{ws}/collections/{cid}/sources", json={"source_id": s1["source_id"]}, headers=h
        ).status_code
        == 204
    )
    colls = client.get(f"/api/workspaces/{ws}/collections", headers=h).json()
    assert colls[0]["source_count"] == 1
    in_coll = client.get(f"/api/workspaces/{ws}/sources?collection_id={cid}", headers=h).json()
    assert in_coll["total"] == 1 and in_coll["items"][0]["is_saved"] is True
    assert (
        client.delete(
            f"/api/workspaces/{ws}/collections/{cid}/sources/{s1['source_id']}", headers=h
        ).status_code
        == 204
    )

    # Dashboard & usage are real numbers
    dash = client.get(f"/api/workspaces/{ws}/dashboard", headers=h).json()
    assert (
        dash["total_projects"] == 1 and dash["completed_reports"] == 1 and dash["research_in_progress"] == 0
    )
    assert dash["recent_searches"] and len(dash["activity"]) == 30
    assert sum(d["runs"] for d in dash["activity"]) == 1
    usage = client.get(f"/api/workspaces/{ws}/usage", headers=h).json()
    assert usage["totals"]["research_runs"] == 1 and usage["totals"]["search_requests"] >= 1
    assert usage["totals"]["estimated_cost_usd"] is None and "not provider invoices" in usage["cost_notice"]

    # Chat without AI -> clear 503
    conv = client.post(f"{base}/conversations", json={}, headers=h).json()
    r = client.post(
        f"{base}/conversations/{conv['id']}/messages", json={"content": "What about costs?"}, headers=h
    )
    assert r.status_code == 503 and "AI provider" in r.json()["detail"]

    # Chat with mocked AI: invalid citations stripped, injection kept as data
    fake = FakeAI(
        responses={
            "ChatAnswer": {
                "answer": "Costs vary with home size.",
                "evidence_statements": [
                    {"statement": "Costs vary with home size.", "source_refs": ["S1", "S50"]}
                ],
                "interpretation": "Get quotes.",
                "evidence_sufficient": True,
            }
        }
    )
    monkeypatch.setattr("app.routers.chat.get_ai_provider", lambda s: fake)
    r = client.post(
        f"{base}/conversations/{conv['id']}/messages",
        json={"content": "How much does installation cost?"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    reply = r.json()[1]
    assert reply["role"] == "assistant" and reply["payload"]["invalid_citations_removed"] == 1
    assert reply["payload"]["citations"][0]["ref"] == "S1"
    assert reply["payload"]["evidence_statements"][0]["supported"] is True
    prompt = fake.prompts[0][2]
    assert "<untrusted_source_data>" in prompt and "How much does installation cost?" in prompt
    msgs = client.get(f"{base}/conversations/{conv['id']}/messages", headers=h).json()
    assert [m["role"] for m in msgs] == ["user", "assistant"]

    # AI provider error is reported, not hidden
    monkeypatch.setattr(
        "app.routers.chat.get_ai_provider",
        lambda s: FakeAI(
            fail_with=AIProviderError("AI provider rate limit or quota reached", kind="rate_limit")
        ),
    )
    r = client.post(f"{base}/conversations/{conv['id']}/messages", json={"content": "Another?"}, headers=h)
    assert r.status_code == 502 and "rate limit" in r.json()["detail"]

    # Project deletion cascades
    assert client.delete(base, headers=h).status_code == 204
    assert client.get(base, headers=h).status_code == 404
    assert client.get(f"/api/workspaces/{ws}/sources", headers=h).json()["total"] == 0
    assert client.get(f"/api/workspaces/{ws}/reports/{proj['report_id']}", headers=h).status_code == 404


def test_run_controls(client: TestClient, db: Any, search_settings: Any) -> None:
    user = register(client, "ctl@example.com")
    ws, h = user["workspace_id"], user["headers"]
    project = create_project(client, user, depth="quick")
    base = f"/api/workspaces/{ws}/projects/{project['id']}"
    run = client.post(f"{base}/runs", headers=h).json()
    assert client.post(f"{base}/runs/{run['id']}/pause", headers=h).json()["status"] == "paused"
    assert client.post(f"{base}/runs/{run['id']}/resume", headers=h).json()["status"] == "queued"
    assert client.post(f"{base}/runs/{run['id']}/cancel", headers=h).json()["status"] == "cancelled"
    assert client.post(f"{base}/runs/{run['id']}/pause", headers=h).status_code == 409
    assert client.post(f"{base}/runs/{run['id']}/explode", headers=h).status_code == 404
    retried = client.post(f"{base}/runs/{run['id']}/retry", headers=h).json()
    assert retried["status"] == "queued"
    run_pipeline_for(db, run["id"])
    assert client.get(f"{base}/runs/{run['id']}", headers=h).json()["status"] == "completed"
    # editing while running is blocked
    run2 = client.post(f"{base}/runs", headers=h).json()
    assert client.patch(base, json={"title": "New"}, headers=h).status_code == 409
    client.post(f"{base}/runs/{run2['id']}/cancel", headers=h)
    assert client.patch(base, json={"title": "New", "depth": "deep"}, headers=h).json()["depth"] == "deep"
    assert len(client.get(f"{base}/runs", headers=h).json()) == 2
    assert client.get(f"{base}/search-queries", headers=h).json()
    assert client.get(f"{base}/evidence", headers=h).status_code == 200
    assert client.get(f"{base}/findings", headers=h).status_code == 200


def test_usage_limits(client: TestClient, db: Any, search_settings: Any) -> None:
    search_settings.max_runs_per_workspace_per_month = 1
    user = register(client, "lim@example.com")
    ws, h = user["workspace_id"], user["headers"]
    p1 = create_project(client, user)
    p2 = create_project(client, user, title="Second")
    assert client.post(f"/api/workspaces/{ws}/projects/{p1['id']}/runs", headers=h).status_code == 201
    r = client.post(f"/api/workspaces/{ws}/projects/{p2['id']}/runs", headers=h)
    assert r.status_code == 429 and "Monthly research run limit" in r.json()["detail"]
    search_settings.max_runs_per_workspace_per_month = 100
    search_settings.max_concurrent_runs_per_workspace = 1
    r = client.post(f"/api/workspaces/{ws}/projects/{p2['id']}/runs", headers=h)
    assert r.status_code == 429 and "in progress" in r.json()["detail"]


def test_chat_daily_quota(client: TestClient, settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    settings.max_chat_messages_per_user_per_day = 1
    user = register(client, "q@example.com")
    project = create_project(client, user)
    base = f"/api/workspaces/{user['workspace_id']}/projects/{project['id']}"
    conv = client.post(f"{base}/conversations", json={"title": "t"}, headers=user["headers"]).json()
    monkeypatch.setattr("app.routers.chat.get_ai_provider", lambda s: FakeAI(responses={}))
    first = client.post(
        f"{base}/conversations/{conv['id']}/messages", json={"content": "hi"}, headers=user["headers"]
    )
    assert first.status_code == 201 and "no collected sources" in first.json()[1]["content"]
    second = client.post(
        f"{base}/conversations/{conv['id']}/messages", json={"content": "again"}, headers=user["headers"]
    )
    assert second.status_code == 429


def test_cost_estimates_when_pricing_configured(db: Any) -> None:
    from tests.test_pipeline import setup_run

    run = setup_run(db, depth="quick")
    s = make_settings(
        model_pricing_json='{"fake-model": {"input_per_million": 1.0, "output_per_million": 2.0}}'
    )
    ResearchPipeline(db, s, FakeSearch(), FakeAI(), None).execute(run.id)
    rec = db.scalars(
        select(UsageRecord).where(UsageRecord.run_id == run.id, UsageRecord.kind == "ai_request")
    ).first()
    assert rec.estimated_cost_usd == pytest.approx(100 / 1e6 * 1.0 + 40 / 1e6 * 2.0)
    assert db.get(ResearchRun, run.id).status == "completed"


def test_oversized_body_rejected(client: TestClient) -> None:
    r = client.post("/api/auth/login", content=b"x" * 1_100_000, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_spa_not_served_when_disabled(client: TestClient) -> None:
    assert client.get("/dashboard").status_code == 404
    assert client.get("/api/nope").status_code == 404
