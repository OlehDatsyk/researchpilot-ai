"""Database-backed background worker for research runs.

* Runs are claimed with an atomic conditional UPDATE (``status='queued'`` ->
  ``'running'``), so several workers (or the embedded worker plus a separate
  worker service) never execute the same run twice.
* A heartbeat thread keeps ``heartbeat_at`` fresh while a run executes.
* Runs whose heartbeat is older than ``WORKER_STALE_SECONDS`` (e.g. after a
  crash or redeploy) are re-queued up to ``MAX_RUN_ATTEMPTS`` times and then
  marked failed - no run stays "running" forever.

Start a dedicated worker with ``python -m app.worker``. By default the API
process also runs an embedded worker thread (``EMBEDDED_WORKER=true``).
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import uuid
from datetime import timedelta
from types import FrameType

from sqlalchemy import or_, select, update

from app.ai import get_ai_provider
from app.config import Settings, get_settings
from app.db import SessionLocal, init_engine
from app.fetcher import SafeFetcher
from app.models import ResearchProject, ResearchRun, ResearchTask, utcnow
from app.research.pipeline import ResearchPipeline
from app.search import get_search_provider

logger = logging.getLogger(__name__)


def new_worker_id() -> str:
    return f"{socket.gethostname()[:40]}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


def claim_next_run(worker_id: str) -> str | None:
    with SessionLocal() as db:
        candidates = db.scalars(
            select(ResearchRun.id)
            .where(ResearchRun.status == "queued")
            .order_by(ResearchRun.created_at)
            .limit(5)
        ).all()
        for run_id in candidates:
            now = utcnow()
            result = db.execute(
                update(ResearchRun)
                .where(ResearchRun.id == run_id, ResearchRun.status == "queued")
                .values(
                    status="running",
                    worker_id=worker_id,
                    claimed_at=now,
                    heartbeat_at=now,
                    attempt=ResearchRun.attempt + 1,
                )
                .execution_options(synchronize_session=False)
            )
            db.commit()
            if getattr(result, "rowcount", 0) == 1:
                return run_id
    return None


def recover_stale_runs(settings: Settings) -> int:
    """Re-queue or fail runs whose worker stopped sending heartbeats."""
    cutoff = utcnow() - timedelta(seconds=settings.worker_stale_seconds)
    recovered = 0
    with SessionLocal() as db:
        stale = db.scalars(
            select(ResearchRun).where(
                ResearchRun.status == "running",
                or_(ResearchRun.heartbeat_at.is_(None), ResearchRun.heartbeat_at < cutoff),
            )
        ).all()
        for run in stale:
            for task in db.scalars(
                select(ResearchTask).where(ResearchTask.run_id == run.id, ResearchTask.status == "running")
            ):
                task.status = "pending"
            project = db.get(ResearchProject, run.project_id)
            if run.attempt < settings.max_run_attempts:
                run.status = "queued"
                run.worker_id = None
                limitations = list(run.limitations or [])
                limitations.append("The run was interrupted (worker stopped) and resumed automatically.")
                run.limitations = limitations
                if project:
                    project.status = "queued"
            else:
                run.status = "failed"
                run.error_message = (
                    "The run stopped responding (worker interrupted) and exceeded the automatic retry limit. "
                    "You can retry it."
                )
                run.finished_at = utcnow()
                if project:
                    project.status = "failed"
            recovered += 1
        db.commit()
    if recovered:
        logger.warning("recovered %s stale research run(s)", recovered)
    return recovered


def _heartbeat_loop(run_id: str, worker_id: str, stop: threading.Event, interval: float) -> None:
    while not stop.wait(interval):
        try:
            with SessionLocal() as db:
                db.execute(
                    update(ResearchRun)
                    .where(
                        ResearchRun.id == run_id,
                        ResearchRun.worker_id == worker_id,
                        ResearchRun.status == "running",
                    )
                    .values(heartbeat_at=utcnow())
                    .execution_options(synchronize_session=False)
                )
                db.commit()
        except Exception:
            logger.warning("heartbeat update failed", exc_info=True)


def process_run(run_id: str, settings: Settings, worker_id: str) -> str:
    stop = threading.Event()
    beat = threading.Thread(
        target=_heartbeat_loop,
        args=(run_id, worker_id, stop, max(5.0, settings.worker_stale_seconds / 6)),
        daemon=True,
    )
    beat.start()
    try:
        with SessionLocal() as db:
            fetcher = SafeFetcher(
                user_agent=settings.fetch_user_agent,
                timeout=settings.fetch_timeout_seconds,
                max_bytes=settings.fetch_max_bytes,
                max_redirects=settings.fetch_max_redirects,
            )
            pipeline = ResearchPipeline(
                db, settings, get_search_provider(settings), get_ai_provider(settings), fetcher
            )
            status = pipeline.execute(run_id)
            logger.info("run %s finished with status %s", run_id, status)
            return status
    finally:
        stop.set()


class Worker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.worker_id = new_worker_id()
        self.stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def run_forever(self) -> None:
        logger.info("research worker %s started", self.worker_id)
        last_recovery = 0.0
        import time

        while not self.stop_event.is_set():
            try:
                if time.monotonic() - last_recovery > 30:
                    recover_stale_runs(self.settings)
                    last_recovery = time.monotonic()
                run_id = claim_next_run(self.worker_id)
                if run_id:
                    process_run(run_id, self.settings, self.worker_id)
                    continue
            except Exception:
                logger.exception("worker loop error")
            self.stop_event.wait(self.settings.worker_poll_seconds)
        logger.info("research worker %s stopped", self.worker_id)

    def start_thread(self) -> None:
        self._thread = threading.Thread(target=self.run_forever, name="research-worker", daemon=True)
        self._thread.start()

    def shutdown(self, timeout: float = 5.0) -> None:
        self.stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout)


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_engine(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
    worker = Worker(settings)

    def _stop(signum: int, _frame: FrameType | None) -> None:
        logger.info("signal %s received, stopping worker", signum)
        worker.stop_event.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    worker.run_forever()


if __name__ == "__main__":
    main()
