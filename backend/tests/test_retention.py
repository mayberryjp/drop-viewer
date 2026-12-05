import threading
from datetime import datetime
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alembic.config import Config
from conftest import TOKEN
from sqlalchemy import Engine, select
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from alembic import command
from drop_viewer import main as server
from drop_viewer import repository, retention
from drop_viewer.db import drops, hidden_patterns, migrate, pattern_notes
from drop_viewer.schemas import DropBatch

CUTOFF = "2026-11-05T07:30:00.000000+00:00"


def save_event(engine: Engine, event: dict[str, Any], received_at: str) -> None:
    repository.save_batch(
        engine, DropBatch.model_validate({"schema_version": 1, "events": [event]}), received_at,
    )


def test_received_retention_preserves_exact_boundary_offsets_and_retry_arrival(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    expired = {**event, "timestamp": "2030-01-01T00:00:00Z"}
    boundary = {**event, "event_id": str(uuid4())}
    recent = {**event, "event_id": str(uuid4()), "timestamp": "2020-01-01T00:00:00Z"}
    save_event(engine, expired, "2026-11-05T16:29:59.999999+09:00")
    save_event(engine, boundary, "2026-11-05T02:30:00.000000-05:00")
    save_event(engine, recent, "2026-12-05T07:30:00.000000+00:00")
    save_event(engine, expired, "2026-12-05T07:30:00.000000+00:00")

    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime.fromisoformat("2026-12-05T07:30:00+00:00")
    monkeypatch.setattr(retention, "datetime", clock)
    retention.cleanup(engine)
    result = repository.list_drops(engine, include_hidden=True)
    assert {item["event_id"] for item in result["items"]} == {
        boundary["event_id"], recent["event_id"],
    }
    assert result["total"] == 2
    assert repository.purge_expired(engine, CUTOFF) == (0, 0, 0)


def test_cleanup_prunes_only_orphaned_metadata_with_null_endpoints_and_port_zero(
    engine: Engine, event: dict[str, Any],
) -> None:
    expired = {
        **event, "source": {"ip": None, "port": None},
        "destination": {"ip": None, "port": None},
    }
    surviving = {
        **expired, "event_id": str(uuid4()),
        "source": {"ip": None, "port": 42000}, "destination": {"ip": None, "port": 0},
    }
    old_member = {**surviving, "event_id": str(uuid4())}
    save_event(engine, expired, "2026-11-01T00:00:00+00:00")
    save_event(engine, old_member, "2026-11-01T00:00:00+00:00")
    save_event(engine, surviving, CUTOFF)
    for item in (expired, surviving):
        assert repository.set_patterns_hidden(engine, [item["event_id"]], True) == 1
        assert repository.save_pattern_notes(engine, item["event_id"], item["event_id"])

    assert repository.purge_expired(engine, CUTOFF) == (2, 1, 1)
    patterns = repository.list_drops(engine, aggregate=True, include_hidden=True)["items"]
    assert len(patterns) == 1
    assert patterns[0]["hidden"] is True
    assert patterns[0]["notes"] == surviving["event_id"]
    assert patterns[0]["count"] == 1
    assert patterns[0]["server_port"] == 0

    save_event(engine, expired, "2026-12-05T00:00:00+00:00")
    visible = repository.list_drops(engine, aggregate=True)["items"]
    assert len(visible) == 1
    assert visible[0]["hidden"] is False
    assert visible[0]["notes"] == ""


def test_cleanup_rolls_back_events_and_metadata_if_deletion_fails(
    engine: Engine, event: dict[str, Any],
) -> None:
    save_event(engine, event, "2026-11-01T00:00:00+00:00")
    repository.set_patterns_hidden(engine, [event["event_id"]], True)
    repository.save_pattern_notes(engine, event["event_id"], "Keep on failure")

    def fail_notes(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool,
    ) -> None:
        if statement.startswith("DELETE FROM drop_viewer_pattern_notes"):
            raise OperationalError(statement, parameters, RuntimeError("Injected deletion failure"))

    sqlalchemy_event.listen(engine, "before_cursor_execute", fail_notes)
    try:
        with pytest.raises(OperationalError, match="Injected deletion failure"):
            repository.purge_expired(engine, CUTOFF)
    finally:
        sqlalchemy_event.remove(engine, "before_cursor_execute", fail_notes)
    patterns = repository.list_drops(engine, aggregate=True, include_hidden=True)["items"]
    assert patterns[0]["count"] == 1
    assert patterns[0]["hidden"] is True
    assert patterns[0]["notes"] == "Keep on failure"
    assert repository.purge_expired(engine, CUTOFF) == (1, 1, 1)


@pytest.mark.parametrize("record_count", [1, 1001])
def test_retention_migration_backfills_local_arrivals_without_changing_events_or_metadata(
    engine: Engine, event: dict[str, Any], record_count: int,
) -> None:
    received = "2026-11-05T16:29:59.999999+09:00"
    events = [event, *[{**event, "event_id": str(uuid4())} for _ in range(record_count - 1)]]
    for offset in range(0, record_count, 500):
        repository.save_batch(
            engine,
            DropBatch.model_validate({"schema_version": 1, "events": events[offset:offset + 500]}),
            received,
        )
    repository.set_patterns_hidden(engine, [event["event_id"]], True)
    repository.save_pattern_notes(engine, event["event_id"], "Preserve during migration")
    config = Config("alembic.ini")
    config.set_main_option("script_location", "alembic")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0004")
    migrate(engine)
    with engine.connect() as connection:
        rows = connection.execute(select(drops.c.received_at, drops.c.received_at_key)).all()
        assert len(rows) == record_count
        assert all(row.received_at == received for row in rows)
        assert all(row.received_at_key == "2026-11-05T07:29:59.999999+00:00" for row in rows)
        assert connection.execute(select(hidden_patterns.c.id)).one()
        assert connection.execute(select(pattern_notes.c.notes)).scalar_one() == (
            "Preserve during migration"
        )
        plan = connection.exec_driver_sql(
            "EXPLAIN QUERY PLAN DELETE FROM drop_viewer_events WHERE received_at_key < ?",
            (CUTOFF,),
        ).all()
        assert any("USING INDEX ix_drop_viewer_received" in row[3] for row in plan)
    assert repository.purge_expired(engine, CUTOFF) == (record_count, 1, 1)


def test_retention_runs_at_startup_and_repeats_until_shutdown(
    engine: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    completed = threading.Event()
    calls: list[Engine] = []

    def cleanup(database: Engine) -> None:
        calls.append(database)
        if len(calls) >= 2:
            completed.set()

    monkeypatch.setattr(retention, "cleanup", cleanup)
    monkeypatch.setattr(retention, "CLEANUP_INTERVAL_SECONDS", 0.01)
    with retention.retention_worker(engine):
        assert calls[0] is engine
        assert completed.wait(2)
    assert not any(thread.name == "drop-retention" for thread in threading.enumerate())


def test_daily_cleanup_logs_database_failure_and_retries(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    cleanup = Mock(side_effect=[SQLAlchemyError("Database unavailable"), None])
    stop = Mock(spec=threading.Event)
    stop.wait.side_effect = [False, False, True]
    monkeypatch.setattr(retention, "cleanup", cleanup)
    retention._run(engine, stop)
    assert cleanup.call_count == 2
    assert stop.wait.call_args.args == (86400,)
    assert "Retention cleanup failed" in caplog.text


def test_startup_cleanup_failure_is_logged_and_prevents_worker_start(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(retention, "cleanup", Mock(side_effect=SQLAlchemyError("Unavailable")))
    with pytest.raises(SQLAlchemyError, match="Unavailable"), retention.retention_worker(engine):
        pytest.fail("Backend must not start after a failed startup cleanup")
    assert "Startup retention cleanup failed" in caplog.text
    assert not any(thread.name == "drop-retention" for thread in threading.enumerate())


def test_backend_cleans_up_before_serving_and_stops_worker_on_exit(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save_event(engine, event, "2020-01-01T00:00:00+00:00")
    monkeypatch.setenv("INGEST_TOKEN", TOKEN)
    monkeypatch.setattr(server, "create_database", lambda url: engine)
    served = []

    def serve(app: Any, **kwargs: Any) -> None:
        assert repository.list_drops(engine)["total"] == 0
        served.append(app)

    monkeypatch.setattr(server, "serve", serve)
    server.main()
    assert len(served) == 1
    assert not any(thread.name == "drop-retention" for thread in threading.enumerate())
