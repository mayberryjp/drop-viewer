import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event, Thread

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from drop_viewer.repository import purge_expired

logger = logging.getLogger(__name__)
RETENTION_DAYS = 30
CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60


def cleanup(engine: Engine) -> None:
    cutoff = (datetime.now(UTC) - timedelta(days=RETENTION_DAYS)).isoformat(
        timespec="microseconds",
    )
    events, hidden, notes = purge_expired(engine, cutoff)
    logger.info(
        "Retention cleanup cutoff=%s events_deleted=%s hidden_patterns_deleted=%s notes_deleted=%s",
        cutoff, events, hidden, notes,
    )


def _run(engine: Engine, stop: Event) -> None:
    while not stop.wait(CLEANUP_INTERVAL_SECONDS):
        try:
            cleanup(engine)
        except SQLAlchemyError:
            logger.exception("Retention cleanup failed; retrying at the next daily cleanup")


@contextmanager
def retention_worker(engine: Engine) -> Iterator[None]:
    try:
        cleanup(engine)
    except SQLAlchemyError:
        logger.exception("Startup retention cleanup failed")
        raise
    stop = Event()
    worker = Thread(target=_run, args=(engine, stop), name="drop-retention", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
