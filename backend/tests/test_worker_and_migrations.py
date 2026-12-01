"""Background worker claiming/recovery and Alembic migrations."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command
from app.db import Base
from app.models import ResearchRun, ResearchTask, utcnow
from app.worker import claim_next_run, process_run, recover_stale_runs
from tests.conftest import make_settings
from tests.test_pipeline import setup_run

BACKEND = Path(__file__).resolve().parent.parent


def test_claim_is_exclusive(db: Any) -> None:
    run = setup_run(db)
    assert claim_next_run("worker-a") == run.id
    assert claim_next_run("worker-b") is None, "a claimed run must not be executed twice"
    db.refresh(run)
    assert run.status == "running" and run.worker_id == "worker-a" and run.attempt == 1


def test_stale_runs_are_requeued_then_failed(db: Any) -> None:
    settings = make_settings(worker_stale_seconds=60, max_run_attempts=2)
    run = setup_run(db)
    run.status = "running"
    run.attempt = 1
    run.heartbeat_at = utcnow() - timedelta(minutes=10)
    task = db.query(ResearchTask).filter_by(run_id=run.id, step_key="search_sources").one()
    task.status = "running"
    db.commit()
    assert recover_stale_runs(settings) == 1
    db.refresh(run)
    db.refresh(task)
    assert run.status == "queued" and task.status == "pending"
    assert any("interrupted" in lim for lim in run.limitations)

    run.status = "running"
    run.attempt = 2
    run.heartbeat_at = utcnow() - timedelta(minutes=10)
    db.commit()
    recover_stale_runs(settings)
    db.refresh(run)
    assert run.status == "failed" and "retry limit" in run.error_message
    fresh = setup_run(db, depth="deep")
    fresh.status = "running"
    fresh.heartbeat_at = utcnow()
    db.commit()
    assert recover_stale_runs(settings) == 0


def test_process_run_without_search_provider_fails_cleanly(db: Any) -> None:
    run = setup_run(db)
    assert claim_next_run("w1") == run.id
    status = process_run(run.id, make_settings(), "w1")
    assert status == "failed"
    db.expire_all()
    stored = db.get(ResearchRun, run.id)
    assert stored.status == "failed" and "No web search provider" in stored.error_message


def test_migrations_match_models(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names()) - {"alembic_version"}
    assert tables == set(Base.metadata.tables)
    for name, table in Base.metadata.tables.items():
        cols = {c["name"] for c in inspector.get_columns(name)}
        assert cols == {c.name for c in table.columns}, name
    indexes = {i["name"] for i in inspector.get_indexes("research_runs")}
    assert "uq_active_run_per_project" in indexes
    command.downgrade(cfg, "base")
    assert set(inspect(create_engine(url)).get_table_names()) <= {"alembic_version"}
