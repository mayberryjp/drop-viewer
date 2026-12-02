from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine
from webtest import TestApp

from drop_viewer.api.app import create_app
from drop_viewer.config import Settings
from drop_viewer.db import create_database, migrate

TOKEN = "test-only-ingestion-token-not-for-production"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_database(f"sqlite:///{tmp_path / 'test.db'}")
    migrate(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def client(engine: Engine) -> TestApp:
    return TestApp(create_app(Settings(ingest_token=TOKEN), engine))


@pytest.fixture
def event() -> dict[str, Any]:
    return {
        "event_id": "ea39c6c0-7de7-47cb-b8d7-258978501edf",
        "timestamp": "2026-12-02T09:00:00.123456789Z",
        "hostname": "docker-host-01",
        "interface": "veth_app",
        "action": "DROP",
        "direction": "ingress",
        "ip_version": 4,
        "source": {"ip": "10.0.0.2", "port": 42000},
        "destination": {"ip": "203.0.113.10", "port": 443},
        "protocol": 6,
        "tcp_flags": ["SYN"],
        "packet_bytes": 60,
        "rule_id": "deny-external-https",
        "policy_generation": 1,
        "reason": "rule-deny",
    }
