import sqlite3
from datetime import UTC, datetime
from typing import Any

from alembic.config import Config
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Computed,
    Connection,
    Engine,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    event,
)

from alembic import command

metadata = MetaData()
drops = Table(
    "drop_viewer_events",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("event_id", String, nullable=False, unique=True),
    Column("timestamp_key", String, nullable=False),
    Column("received_at", String, nullable=False),
    Column("received_at_key", String, nullable=False, server_default=""),
    Column("hostname", String, nullable=False),
    Column("interface", String, nullable=False),
    Column("action", String, nullable=False),
    Column("direction", String, nullable=False),
    Column("reason", String, nullable=False),
    Column("source_ip", String),
    Column("destination_ip", String),
    Column("rule_id", String, nullable=False),
    Column("protocol", Integer),
    Column("sando_allowed", Boolean, nullable=False, server_default="0"),
    Column("management_closing", Boolean, nullable=False, server_default="0"),
    Column("payload", JSON, nullable=False),
    Column("client_ip", String, Computed(
        "CASE WHEN json_extract(payload, '$.source.port')"
        " < json_extract(payload, '$.destination.port')"
        " THEN destination_ip ELSE source_ip END",
        persisted=False,
    )),
    Column("server_ip", String, Computed(
        "CASE WHEN json_extract(payload, '$.source.port')"
        " < json_extract(payload, '$.destination.port')"
        " THEN source_ip ELSE destination_ip END",
        persisted=False,
    )),
    Column("server_port", Integer, Computed(
        "CASE WHEN json_extract(payload, '$.source.port')"
        " < json_extract(payload, '$.destination.port')"
        " THEN json_extract(payload, '$.source.port')"
        " ELSE json_extract(payload, '$.destination.port') END",
        persisted=False,
    )),
)
Index("ix_drop_viewer_timestamp", drops.c.timestamp_key)
Index("ix_drop_viewer_received", drops.c.received_at_key)
Index("ix_drop_viewer_host_id", drops.c.hostname, drops.c.id)
Index("ix_drop_viewer_action_id", drops.c.action, drops.c.id)
Index(
    "ix_drop_viewer_pattern", drops.c.client_ip, drops.c.server_ip, drops.c.server_port,
    drops.c.timestamp_key, drops.c.action, drops.c.hostname,
    drops.c.management_closing,
)
Index(
    "ix_drop_viewer_sando_pattern", drops.c.sando_allowed, drops.c.management_closing,
    drops.c.client_ip, drops.c.server_ip, drops.c.server_port,
    drops.c.timestamp_key, drops.c.action, drops.c.hostname,
)
Index(
    "ix_drop_viewer_sando_id", drops.c.sando_allowed, drops.c.id,
    drops.c.client_ip, drops.c.server_ip, drops.c.server_port, drops.c.action, drops.c.hostname,
)

hidden_patterns = Table(
    "drop_viewer_hidden_patterns",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("client_ip", String),
    Column("server_ip", String),
    Column("server_port", Integer),
)
Index(
    "ix_drop_viewer_hidden_pattern",
    hidden_patterns.c.client_ip, hidden_patterns.c.server_ip, hidden_patterns.c.server_port,
)

pattern_notes = Table(
    "drop_viewer_pattern_notes",
    metadata,
    Column("pattern_key", String, primary_key=True),
    Column("notes", Text, nullable=False),
)

sando_snapshots = Table(
    "drop_viewer_sando_snapshots",
    metadata,
    Column("url", String, primary_key=True),
    Column("etag", String),
    Column("rules", JSON, nullable=False),
)

sando_status = Table(
    "drop_viewer_sando_status",
    metadata,
    Column("url", String, primary_key=True),
    Column("last_attempt", String),
    Column("last_sync", String),
    Column("entry_count", Integer, nullable=False, server_default="0"),
    Column("error", Text),
)

sando_localhosts = Table(
    "drop_viewer_sando_localhosts",
    metadata,
    Column("url", String, primary_key=True),
    Column("etag", String),
    Column("hosts", JSON),
    Column("last_attempt", String),
    Column("last_sync", String),
    Column("entry_count", Integer, nullable=False, server_default="0"),
    Column("error", Text),
)


def create_database(url: str) -> Engine:
    engine = create_engine(
        url, connect_args={"timeout": 10, "check_same_thread": False}, hide_parameters=True
    )

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: sqlite3.Connection, _record: Any) -> None:
        # Override sqlite3 legacy mode so reads share a real transaction too.
        connection.isolation_level = None
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA busy_timeout=10000")

    @event.listens_for(engine, "begin")
    def begin_transaction(connection: Connection) -> None:
        connection.exec_driver_sql("BEGIN")

    return engine


def migrate(engine: Engine) -> None:
    from pathlib import Path

    root = Path.cwd()
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def arrival_time() -> str:
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def arrival_time_key(value: str) -> str:
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() is None:
        raise ValueError("received_at must include a timezone offset")
    return timestamp.astimezone(UTC).isoformat(timespec="microseconds")
