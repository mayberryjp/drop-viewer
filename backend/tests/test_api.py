import copy
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from uuid import uuid4

import pytest
from conftest import TOKEN
from sqlalchemy import Engine, text
from sqlalchemy import event as sqlalchemy_event
from webtest import TestApp

from drop_viewer import repository
from drop_viewer.db import arrival_time, create_database, migrate
from drop_viewer.schemas import DropBatch

AUTH = {"Authorization": f"Bearer {TOKEN}"}


def send(client: TestApp, events: list[dict[str, Any]], status: int = 204) -> Any:
    return client.post_json(
        "/v1/firewall/drops", {"schema_version": 1, "events": events}, headers=AUTH, status=status
    )


def test_accept_retry_and_preserve_precision(client: TestApp, event: dict[str, Any]) -> None:
    assert send(client, [event, event]).body == b""
    assert send(client, [event]).status_int == 204
    result = client.get("/v1/firewall/drops").json
    assert result["total"] == 1
    assert result["items"][0]["timestamp"] == event["timestamp"]
    assert datetime.fromisoformat(result["items"][0]["received_at"]).utcoffset() is not None
    assert result["summary"] == {"total": 1, "dropped": 1, "would_drop": 0, "hosts": 1}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("timestamp", "2026-02-30T09:00:00Z"),
        ("timestamp", "2026-12-02T09:00:00.1234567890Z"),
        ("timestamp", "2026-12-02T09:00:00+09:00"),
        ("event_id", "not-a-uuid"),
        ("packet_bytes", True),
        ("packet_bytes", -1),
        ("protocol", 256),
        ("ip_version", True),
        ("ip_version", 4.0),
        ("policy_generation", -1),
        ("action", "ALLOW"),
        ("reason", "other"),
        ("tcp_flags", ["SYN", "SYN"]),
        ("source", {"ip": "invalid", "port": 42}),
        ("source", {"ip": "::1", "port": 42}),
        ("destination", {"ip": None, "port": 65536}),
    ],
)
def test_invalid_event_rejects_entire_batch(
    client: TestApp, event: dict[str, Any], field: str, value: Any
) -> None:
    invalid = {**event, "event_id": str(uuid4()), field: value}
    result = send(client, [event, invalid], status=400)
    assert result.json["code"] == "validation_error"
    assert client.get("/v1/firewall/drops").json["total"] == 0


def test_non_tcp_ipv6_and_null_fields(client: TestApp, event: dict[str, Any]) -> None:
    event.update(ip_version=6, protocol=58)
    event["source"] = {"ip": "2001:db8::1", "port": None}
    event["destination"] = {"ip": None, "port": None}
    send(client, [event], status=400)
    del event["tcp_flags"]
    send(client, [event])
    event.update(event_id=str(uuid4()), ip_version=None, protocol=None)
    event["source"] = {"ip": None, "port": None}
    send(client, [event])
    assert client.get("/v1/firewall/drops").json["total"] == 2


def test_schema_and_request_errors(client: TestApp, event: dict[str, Any]) -> None:
    for data in (
        {"schema_version": 2, "events": [event]},
        {"schema_version": True, "events": [event]},
        {"schema_version": 1, "events": []},
        {"schema_version": 1, "events": [event], "unknown": True},
        [],
    ):
        client.post_json("/v1/firewall/drops", data, headers=AUTH, status=400)
    client.post(
        "/v1/firewall/drops", "{", headers=AUTH, content_type="application/json", status=400
    )
    client.post("/v1/firewall/drops", "{}", headers=AUTH, content_type="text/plain", status=400)
    assert send(client, [event] * 500).status_int == 204
    assert send(client, [event] * 501, status=413).json["code"] == "batch_too_large"
    client.post(
        "/v1/firewall/drops",
        " " * 2_097_153,
        headers=AUTH,
        content_type="application/json",
        status=413,
    )


def test_authentication_and_public_read(client: TestApp, event: dict[str, Any]) -> None:
    batch = {"schema_version": 1, "events": [event]}
    for auth in ("", "Bearer wrong", "Basic abc", f"Bearer {TOKEN}\u00e9"):
        result = client.post_json(
            "/v1/firewall/drops", batch, headers={"Authorization": auth}, status=401
        )
        assert result.headers["WWW-Authenticate"] == "Bearer"
    assert client.get("/v1/firewall/drops").status_int == 200
    assert client.options("/v1/firewall/drops").headers["Access-Control-Allow-Origin"] == "*"


def test_filters_pagination_and_nanosecond_boundaries(
    client: TestApp, event: dict[str, Any]
) -> None:
    older = copy.deepcopy(event)
    older.update(event_id=str(uuid4()), timestamp="2026-12-02T09:00:00.123456788Z")
    newer = copy.deepcopy(event)
    newer.update(event_id=str(uuid4()), action="WOULD_DROP", hostname="host_2", direction="egress")
    send(client, [older, event, newer])
    result = client.get("/v1/firewall/drops?limit=1&offset=1").json
    assert result["total"] == 3
    assert result["items"][0]["event_id"] == event["event_id"]
    assert len(client.get("/v1/firewall/drops").json["items"]) == 3
    assert client.get("/v1/firewall/drops?search=%25").json["total"] == 0
    assert client.get("/v1/firewall/drops?search=host_2").json["total"] == 1
    assert client.get("/v1/firewall/drops?action=WOULD_DROP&direction=egress").json["total"] == 1
    assert client.get("/v1/firewall/drops?protocol=17").json["total"] == 0
    assert (
        client.get(
            "/v1/firewall/drops", params={"since": event["timestamp"], "until": event["timestamp"]}
        ).json["total"]
        == 2
    )
    for query in ("limit=0", "offset=-1", "protocol=abc", "action=ALLOW", "since=yesterday"):
        assert client.get(f"/v1/firewall/drops?{query}", status=400).json["status"] == "error"


def test_database_failure_is_retryable_and_atomic(
    client: TestApp, engine: Engine, event: dict[str, Any]
) -> None:
    count = 0

    def fail_second_insert(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        nonlocal count
        if statement.startswith("INSERT"):
            count += 1
            if count == 2:
                from sqlalchemy.exc import OperationalError

                raise OperationalError(statement, parameters, Exception("simulated failure"))

    sqlalchemy_event.listen(engine, "before_cursor_execute", fail_second_insert)
    second = {**event, "event_id": str(uuid4())}
    try:
        result = send(client, [event, second], status=503)
        assert result.headers["Retry-After"] == "5"
        assert result.json["code"] == "database_unavailable"
    finally:
        sqlalchemy_event.remove(engine, "before_cursor_execute", fail_second_insert)
    assert client.get("/v1/firewall/drops").json["total"] == 0
    send(client, [event, second])


def test_concurrent_retries(client: TestApp, event: dict[str, Any]) -> None:
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: send(client, [event]).status_int, range(8)))
    assert results == [204] * 8
    assert client.get("/v1/firewall/drops").json["total"] == 1


def test_migration_restart_and_storage(
    client: TestApp, engine: Engine, event: dict[str, Any]
) -> None:
    send(client, [event])
    reopened = create_database(str(engine.url))
    try:
        migrate(reopened)
        with reopened.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM drop_viewer_events")).scalar() == 1
            payload = connection.execute(
                text("SELECT payload FROM drop_viewer_events")
            ).scalar_one()
            assert json.loads(payload)["timestamp"] == event["timestamp"]
    finally:
        reopened.dispose()


def test_summary_and_page_share_a_snapshot(
    client: TestApp, engine: Engine, event: dict[str, Any]
) -> None:
    send(client, [event])
    second = DropBatch.model_validate(
        {"schema_version": 1, "events": [{**event, "event_id": str(uuid4())}]}
    )
    inserted = False

    def insert_after_count(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        nonlocal inserted
        if statement.startswith("SELECT count(") and not inserted:
            inserted = True
            repository.save_batch(engine, second, arrival_time())

    sqlalchemy_event.listen(engine, "after_cursor_execute", insert_after_count)
    try:
        result = client.get("/v1/firewall/drops").json
        assert result["total"] == len(result["items"]) == 1
    finally:
        sqlalchemy_event.remove(engine, "after_cursor_execute", insert_after_count)
    assert client.get("/v1/firewall/drops").json["total"] == 2


def test_arrival_uses_local_offset() -> None:
    received = datetime.fromisoformat(arrival_time())
    expected = datetime.now().astimezone()
    assert received.utcoffset() == expected.utcoffset()
    assert abs((expected - received).total_seconds()) < 2
