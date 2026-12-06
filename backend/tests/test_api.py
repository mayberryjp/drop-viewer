import copy
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, tzinfo
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from alembic.config import Config
from conftest import TOKEN
from sqlalchemy import Engine, text
from sqlalchemy import event as sqlalchemy_event
from webtest import TestApp

from alembic import command
from drop_viewer import repository
from drop_viewer.db import arrival_time, create_database, migrate
from drop_viewer.schemas import DropBatch, local_timestamp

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


@pytest.mark.parametrize(("source_port", "destination_port"), [
    (42000, 443), (443, 42000), (None, None), (None, 443), (42000, None),
    (443, 443), (42000, 0), (0, 42000),
])
def test_pattern_index_upgrade_preserves_existing_events_visibility_and_notes(
    client: TestApp, engine: Engine, event: dict[str, Any],
    source_port: int | None, destination_port: int | None,
) -> None:
    event["source"]["port"] = source_port
    event["destination"]["port"] = destination_port
    send(client, [event])
    client.put_json("/v1/firewall/drop-patterns/notes", {
        "sample_event_id": event["event_id"], "notes": "Keep these notes",
    })
    client.patch_json("/v1/firewall/drop-patterns", {
        "sample_event_ids": [event["event_id"]], "hidden": True,
    })
    expected = client.get("/v1/firewall/drop-patterns?include_hidden=true").json["items"]
    config = Config("alembic.ini")
    config.set_main_option("script_location", "alembic")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0003")
    migrate(engine)
    assert client.get("/v1/firewall/drop-patterns").json["items"] == []
    assert client.get(
        "/v1/firewall/drop-patterns?include_hidden=true",
    ).json["items"] == expected
    send(client, [{**event, "event_id": str(uuid4())}])
    pattern = client.get("/v1/firewall/drop-patterns?include_hidden=true").json["items"][0]
    assert pattern["count"] == 2
    assert pattern["hidden"] is True
    assert pattern["notes"] == "Keep these notes"
    assert client.get("/v1/firewall/drops").json["total"] == 0


def test_pattern_queries_use_indexes_for_grouping_and_hidden_lookups(
    client: TestApp, engine: Engine, event: dict[str, Any],
) -> None:
    send(client, [event])
    client.patch_json("/v1/firewall/drop-patterns", {
        "sample_event_ids": [event["event_id"]], "hidden": True,
    })
    statements: list[tuple[str, Any]] = []

    def capture(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool,
    ) -> None:
        if statement.startswith("SELECT"):
            statements.append((statement, parameters))

    sqlalchemy_event.listen(engine, "before_cursor_execute", capture)
    try:
        client.get("/v1/firewall/drop-patterns?limit=50")
        client.get("/v1/firewall/drops?limit=50")
    finally:
        sqlalchemy_event.remove(engine, "before_cursor_execute", capture)
    with engine.connect() as connection:
        for statement, parameters in statements:
            plan = "\n".join(
                row[3] for row in connection.exec_driver_sql(
                    "EXPLAIN QUERY PLAN " + statement, parameters,
                )
            )
            assert "SEARCH drop_viewer_hidden_patterns USING COVERING INDEX" in plan
            assert "SCAN drop_viewer_hidden_patterns" not in plan
            if "GROUP BY" in statement:
                assert (
                    "USING INDEX ix_drop_viewer_sando_pattern "
                    "(sando_allowed=? AND management_closing=?)"
                ) in plan
                assert "USE TEMP B-TREE FOR GROUP BY" not in plan
            elif "ORDER BY" in statement:
                assert "USING INDEX ix_drop_viewer_sando_id (sando_allowed=?)" in plan
                assert "USE TEMP B-TREE FOR ORDER BY" not in plan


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


@pytest.mark.parametrize(
    ("zone", "first", "last", "expected_first", "expected_last"),
    [
        (
            "Asia/Tokyo",
            "2026-12-31T16:00:00.123456788Z", "2026-12-31T17:00:00.123456789Z",
            "2027-01-01T01:00:00.123456788+09:00", "2027-01-01T02:00:00.123456789+09:00",
        ),
        (
            "America/New_York",
            "2026-11-01T05:30:00.123456788Z", "2026-11-01T06:15:00.123456789Z",
            "2026-11-01T01:30:00.123456788-04:00", "2026-11-01T01:15:00.123456789-05:00",
        ),
    ],
)
def test_pattern_times_use_api_local_timezone_without_changing_sort_or_original_events(
    client: TestApp, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    zone: str, first: str, last: str, expected_first: str, expected_last: str,
) -> None:
    class ContainerDateTime(datetime):
        def astimezone(self, tz: tzinfo | None = None) -> datetime:
            return super().astimezone(tz if tz is not None else ZoneInfo(zone))

    monkeypatch.setattr("drop_viewer.schemas.datetime", ContainerDateTime)
    monkeypatch.setattr("drop_viewer.db.datetime", ContainerDateTime)
    older = {**event, "timestamp": first}
    newer = {**event, "event_id": str(uuid4()), "timestamp": last}
    other_pattern = {
        **event, "event_id": str(uuid4()), "timestamp": first,
        "destination": {"ip": "203.0.113.11", "port": 443},
    }
    send(client, [older, newer, other_pattern])
    result = client.get("/v1/firewall/drop-patterns?sort=last_seen").json
    pattern = result["items"][0]
    assert pattern["count"] == 2
    assert pattern["first_seen"] == expected_first
    assert pattern["last_seen"] == expected_last
    assert pattern["sample"]["timestamp"] == last
    assert pattern["sample"]["timestamp_local"] == expected_last
    assert datetime.fromisoformat(result["server_time"]).utcoffset() == (
        datetime.now(ZoneInfo(zone)).utcoffset()
    )
    raw = client.get("/v1/firewall/drops").json
    original = next(item for item in raw["items"] if item["event_id"] == event["event_id"])
    assert original["timestamp"] == first
    assert original["timestamp_local"] == expected_first


def test_patterns_normalize_connections_count_retries_and_sort_before_pagination(
    client: TestApp, event: dict[str, Any]
) -> None:
    changed_port = copy.deepcopy(event)
    changed_port.update(event_id=str(uuid4()), timestamp="2026-12-02T09:00:00.123456788Z")
    changed_port["source"]["port"] = 51000
    reverse = copy.deepcopy(event)
    reverse.update(
        event_id=str(uuid4()), direction="egress",
        source=event["destination"], destination=event["source"],
    )
    newest = {
        **event, "event_id": str(uuid4()),
        "destination": {"ip": "203.0.113.11", "port": 443},
        "timestamp": "2026-12-02T09:00:00.123456790Z",
    }
    send(client, [newest, event, changed_port, reverse, event])
    result = client.get("/v1/firewall/drop-patterns?limit=1").json
    assert result["total"] == 2
    assert result["summary"]["total"] == 4
    pattern = result["items"][0]
    assert pattern["count"] == 3
    assert pattern["client_ip"] == event["source"]["ip"]
    assert pattern["server_ip"] == event["destination"]["ip"]
    assert pattern["server_port"] == 443
    assert pattern["first_seen"] == local_timestamp(changed_port["timestamp"])
    assert pattern["last_seen"] == local_timestamp(event["timestamp"])
    assert pattern["sample"]["event_id"] == reverse["event_id"]
    assert "received_at" in pattern["sample"]
    recent = client.get("/v1/firewall/drop-patterns?sort=last_seen&limit=1").json
    assert recent["items"][0]["sample"]["event_id"] == newest["event_id"]
    second = client.get("/v1/firewall/drop-patterns?limit=1&offset=1").json
    assert second["items"] == recent["items"]
    assert len(client.get("/v1/firewall/drops").json["items"]) == 4
    assert client.get("/v1/firewall/drop-patterns?sort=invalid", status=400).json["code"] == (
        "invalid_filter"
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source", {"ip": "10.0.0.3", "port": 42000}),
        ("destination", {"ip": "203.0.113.10", "port": 80}),
        ("destination", {"ip": "203.0.113.11", "port": 443}),
    ],
)
def test_patterns_keep_distinct_connection_tuples_separate(
    client: TestApp, event: dict[str, Any], field: str, value: Any
) -> None:
    other = {**event, "event_id": str(uuid4()), field: value}
    send(client, [event, other])
    result = client.get("/v1/firewall/drop-patterns").json
    assert result["total"] == 2
    assert [item["count"] for item in result["items"]] == [1, 1]


def test_patterns_group_only_by_normalized_source_destination_and_destination_port(
    client: TestApp, event: dict[str, Any]
) -> None:
    changes = [
        {"hostname": "another-host"},
        {"interface": "another-container-interface"},
        {"action": "WOULD_DROP"},
        {"reason": "default-deny"},
        {"rule_id": "another-rule"},
        {"protocol": 17},
        {"ip_version": None},
        {"policy_generation": 2},
        {"packet_bytes": 100},
        {"tcp_flags": ["ACK"]},
    ]
    events = [event]
    for change in changes:
        other = {**event, **change, "event_id": str(uuid4())}
        if other["protocol"] != 6:
            del other["tcp_flags"]
        events.append(other)
    send(client, events)
    for sort in ("count", "last_seen"):
        result = client.get(f"/v1/firewall/drop-patterns?sort={sort}&limit=1").json
        assert result["total"] == len(result["items"]) == 1
        pattern = result["items"][0]
        assert pattern["count"] == result["summary"]["total"] == len(events)
        assert (pattern["client_ip"], pattern["server_ip"], pattern["server_port"]) == (
            event["source"]["ip"], event["destination"]["ip"], event["destination"]["port"],
        )
        assert pattern["sample"]["event_id"] == events[-1]["event_id"]
    filtered = client.get("/v1/firewall/drop-patterns?hostname=another-host").json
    assert filtered["total"] == filtered["items"][0]["count"] == 1


@pytest.mark.parametrize(("source_port", "destination_port"), [
    (None, None), (None, 443), (42000, None), (443, 443), (42000, 0), (0, 42000),
])
def test_pattern_port_edge_cases(
    client: TestApp, event: dict[str, Any],
    source_port: int | None, destination_port: int | None,
) -> None:
    event["source"]["port"] = source_port
    event["destination"]["port"] = destination_port
    send(client, [event])
    item = client.get("/v1/firewall/drop-patterns").json["items"][0]
    reverse = (
        source_port is not None and destination_port is not None
        and source_port < destination_port
    )
    assert item["server_port"] == (source_port if reverse else destination_port)
    assert item["server_ip"] == event["source" if reverse else "destination"]["ip"]


def test_patterns_filter_before_grouping_and_empty_results(
    client: TestApp, event: dict[str, Any]
) -> None:
    empty = client.get("/v1/firewall/drop-patterns").json
    assert empty["items"] == []
    assert empty["total"] == empty["summary"]["total"] == 0
    older = {**event, "event_id": str(uuid4()), "timestamp": "2026-12-02T09:00:00Z"}
    send(client, [older, event])
    result = client.get("/v1/firewall/drop-patterns", params={
        "search": event["destination"]["ip"], "since": event["timestamp"],
        "until": event["timestamp"], "action": "DROP", "protocol": 6,
    }).json
    assert result["total"] == result["items"][0]["count"] == 1
    assert result["summary"]["total"] == 1
    assert client.get("/v1/firewall/drop-patterns?search=missing").json["total"] == 0


def test_patterns_summary_and_page_share_snapshot(
    client: TestApp, engine: Engine, event: dict[str, Any]
) -> None:
    send(client, [event])
    second = DropBatch.model_validate({
        "schema_version": 1,
        "events": [{
            **event, "event_id": str(uuid4()),
            "destination": {"ip": "203.0.113.11", "port": 443},
        }],
    })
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
        result = client.get("/v1/firewall/drop-patterns").json
        assert result["summary"]["total"] == result["total"] == len(result["items"]) == 1
    finally:
        sqlalchemy_event.remove(engine, "after_cursor_execute", insert_after_count)
    assert client.get("/v1/firewall/drop-patterns").json["total"] == 2


@pytest.mark.parametrize("sort", [
    "count", "first_seen", "last_seen", "hostname", "action", "client_ip",
    "server_ip", "server_port", "protocol", "rule_id",
])
def test_pattern_columns_sort_both_directions_before_pagination(
    client: TestApp, event: dict[str, Any], sort: str,
) -> None:
    other = {
        **event, "event_id": str(uuid4()), "hostname": "zzz-host", "action": "WOULD_DROP",
        "timestamp": "2026-12-02T10:00:00Z", "rule_id": "zzz-rule",
        "source": {"ip": "10.0.0.9", "port": 52000},
        "destination": {"ip": "203.0.113.99", "port": 8443},
        "protocol": 17,
    }
    other.pop("tcp_flags")
    send(client, [event, other, {**other, "event_id": str(uuid4())}])
    for direction, expected in (("asc", event), ("desc", other)):
        result = client.get("/v1/firewall/drop-patterns", params={
            "sort": sort, "sort_direction": direction, "limit": 1,
        }).json
        assert result["total"] == 2
        assert result["items"][0]["sample"]["hostname"] == expected["hostname"]
    client.get("/v1/firewall/drop-patterns?sort_direction=invalid", status=400)


def test_hide_pattern_preserves_logs_and_suppresses_future_normalized_events(
    client: TestApp, engine: Engine, event: dict[str, Any],
) -> None:
    reverse = {
        **event, "event_id": str(uuid4()), "hostname": "hidden-host",
        "source": event["destination"], "destination": {"ip": event["source"]["ip"], "port": 51000},
    }
    unrelated = {
        **event, "event_id": str(uuid4()),
        "destination": {"ip": "203.0.113.99", "port": 443},
    }
    send(client, [event, reverse, unrelated])
    filtered = client.get("/v1/firewall/drop-patterns", params={"search": event["event_id"]}).json
    assert filtered["items"][0]["count"] == 1
    selection = {"sample_event_ids": [filtered["items"][0]["sample"]["event_id"]], "hidden": True}
    result = client.patch_json("/v1/firewall/drop-patterns", selection).json
    assert result == {"status": "ok", "updated": 1}
    remaining = client.get("/v1/firewall/drops").json
    assert remaining["total"] == remaining["summary"]["total"] == 1
    assert remaining["items"][0]["event_id"] == unrelated["event_id"]
    assert client.patch_json("/v1/firewall/drop-patterns", selection).json["updated"] == 0
    send(client, [{**event, "event_id": str(uuid4())}])
    assert client.get("/v1/firewall/drop-patterns").json["total"] == 1
    all_patterns = client.get("/v1/firewall/drop-patterns?include_hidden=true").json
    assert all_patterns["total"] == 2
    assert all_patterns["summary"]["total"] == 4
    assert all_patterns["items"][0]["hidden"] is True
    assert all_patterns["items"][0]["count"] == 3
    assert all_patterns["items"][1]["hidden"] is False
    assert client.get("/v1/firewall/drops?include_hidden=true").json["total"] == 4
    reopened = create_database(str(engine.url))
    try:
        migrate(reopened)
        assert repository.list_drops(reopened)["total"] == 1
    finally:
        reopened.dispose()
    # The old destructive endpoint must not remain usable.
    client.delete_json("/v1/firewall/drop-patterns", selection, status=405)
    restored = client.patch_json(
        "/v1/firewall/drop-patterns", {**selection, "hidden": False},
    ).json
    assert restored["updated"] == 1
    visible = client.get("/v1/firewall/drop-patterns").json
    assert visible["total"] == 2
    assert visible["summary"]["total"] == 4
    assert all(not item["hidden"] for item in visible["items"])
    assert client.patch_json(
        "/v1/firewall/drop-patterns", {**selection, "hidden": False},
    ).json["updated"] == 0
    send(client, [event])
    assert client.get("/v1/firewall/drops").json["total"] == 4


def test_bulk_hide_and_restore_handles_nulls_port_zero_duplicates_and_missing_samples(
    client: TestApp, event: dict[str, Any],
) -> None:
    unknown = {
        **event, "event_id": str(uuid4()),
        "source": {"ip": None, "port": None}, "destination": {"ip": None, "port": None},
    }
    zero = {**event, "event_id": str(uuid4()), "destination": {"ip": None, "port": 0}}
    send(client, [event, unknown, zero])
    selection = {
        "sample_event_ids": [unknown["event_id"], zero["event_id"], zero["event_id"], str(uuid4())],
        "hidden": True,
    }
    result = client.patch_json("/v1/firewall/drop-patterns", selection).json
    assert result["updated"] == 2
    assert client.get("/v1/firewall/drops").json["items"][0]["event_id"] == event["event_id"]
    assert client.patch_json("/v1/firewall/drop-patterns", selection).json["updated"] == 0
    hidden = client.get("/v1/firewall/drop-patterns?include_hidden=true&limit=1").json
    assert hidden["items"][0]["hidden"] is True
    assert hidden["total"] == hidden["summary"]["total"] == 3
    assert client.patch_json(
        "/v1/firewall/drop-patterns", {**selection, "hidden": False},
    ).json["updated"] == 2
    assert client.get("/v1/firewall/drops").json["total"] == 3


@pytest.mark.parametrize("selection", [
    {}, {"sample_event_ids": []}, {"sample_event_ids": ["invalid"]},
    {"sample_event_ids": [1]}, {"sample_event_ids": [str(uuid4())] * 1001},
    {"sample_event_ids": [str(uuid4())], "all": True},
    {"sample_event_ids": [str(uuid4())], "hidden": "true"},
    {"sample_event_ids": [str(uuid4())], "hidden": 1},
])
def test_hide_rejects_invalid_selection_without_changing_visibility(
    client: TestApp, event: dict[str, Any], selection: Any,
) -> None:
    send(client, [event])
    assert client.patch_json(
        "/v1/firewall/drop-patterns", {"hidden": True, **selection}, status=400,
    ).json["code"] == "validation_error"
    assert client.get("/v1/firewall/drops").json["total"] == 1


def test_hide_database_failure_is_explicit_and_preserves_logs(
    client: TestApp, engine: Engine, event: dict[str, Any],
) -> None:
    send(client, [event])

    def fail_hide(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool,
    ) -> None:
        if statement.startswith("INSERT INTO drop_viewer_hidden_patterns"):
            from sqlalchemy.exc import OperationalError

            raise OperationalError(statement, parameters, Exception("simulated failure"))

    sqlalchemy_event.listen(engine, "before_cursor_execute", fail_hide)
    try:
        result = client.patch_json("/v1/firewall/drop-patterns", {
            "sample_event_ids": [event["event_id"]], "hidden": True,
        }, status=503)
        assert result.json["code"] == "database_unavailable"
    finally:
        sqlalchemy_event.remove(engine, "before_cursor_execute", fail_hide)
    assert client.get("/v1/firewall/drops").json["total"] == 1


def test_pattern_notes_follow_normalized_connection_and_survive_restart_and_hiding(
    client: TestApp, engine: Engine, event: dict[str, Any],
) -> None:
    send(client, [event])
    assert client.get("/v1/firewall/drop-patterns").json["items"][0]["notes"] == ""
    notes = "Checked the service.\nNext: investigate the firewall rule."
    selection = {"sample_event_id": event["event_id"], "notes": f"  {notes}\n"}
    assert client.put_json("/v1/firewall/drop-patterns/notes", selection).json == {
        "status": "ok", "notes": notes,
    }
    reverse = {
        **event, "event_id": str(uuid4()), "hostname": "another-host",
        "source": event["destination"], "destination": {"ip": event["source"]["ip"], "port": 51000},
    }
    unrelated = {
        **event, "event_id": str(uuid4()), "destination": {"ip": "203.0.113.99", "port": 443},
    }
    send(client, [reverse, unrelated])
    patterns = client.get("/v1/firewall/drop-patterns").json
    assert patterns["total"] == 2
    assert patterns["summary"]["total"] == 3
    assert patterns["items"][0]["notes"] == notes
    assert patterns["items"][0]["sample"]["event_id"] == reverse["event_id"]
    assert patterns["items"][1]["notes"] == ""
    filtered = client.get(
        "/v1/firewall/drop-patterns", params={"search": event["event_id"]},
    ).json["items"][0]
    assert filtered["notes"] == notes
    assert filtered["count"] == 1
    assert client.put_json("/v1/firewall/drop-patterns/notes", {
        "sample_event_id": reverse["event_id"], "notes": "Updated findings",
    }).json["notes"] == "Updated findings"
    visibility = {"sample_event_ids": [event["event_id"]], "hidden": True}
    client.patch_json("/v1/firewall/drop-patterns", visibility)
    assert client.get("/v1/firewall/drop-patterns").json["items"][0]["notes"] == ""
    reopened = create_database(str(engine.url))
    try:
        migrate(reopened)
        hidden = repository.list_drops(reopened, aggregate=True, include_hidden=True)["items"][0]
        assert hidden["hidden"] is True
        assert hidden["notes"] == "Updated findings"
    finally:
        reopened.dispose()
    client.put_json("/v1/firewall/drop-patterns/notes", {
        **selection, "notes": "Edited while hidden",
    })
    client.patch_json("/v1/firewall/drop-patterns", {**visibility, "hidden": False})
    restored = client.get("/v1/firewall/drop-patterns").json["items"][0]
    assert restored["notes"] == "Edited while hidden"
    assert client.put_json("/v1/firewall/drop-patterns/notes", {
        **selection, "notes": " \n\t ",
    }).json["notes"] == ""
    assert client.get("/v1/firewall/drop-patterns").json["items"][0]["notes"] == ""
    raw = client.get("/v1/firewall/drops").json
    assert raw["total"] == 3
    assert next(item for item in raw["items"] if item["event_id"] == event["event_id"]) == {
        **event,
        "received_at": raw["items"][-1]["received_at"],
        "timestamp_local": local_timestamp(event["timestamp"]),
        "sando_allowed": False,
    }


def test_pattern_notes_keep_nulls_port_zero_and_ipv6_connections_distinct(
    client: TestApp, event: dict[str, Any],
) -> None:
    events = [
        {
            **event, "event_id": str(uuid4()),
            "source": {"ip": None, "port": None}, "destination": {"ip": None, "port": None},
        },
        {
            **event, "event_id": str(uuid4()),
            "source": {"ip": None, "port": None}, "destination": {"ip": None, "port": 0},
        },
        {
            **event, "event_id": str(uuid4()), "ip_version": 6,
            "source": {"ip": "2001:db8::1", "port": 52000},
            "destination": {"ip": "2001:db8::2", "port": 443},
        },
    ]
    send(client, events)
    for index, item in enumerate(events):
        client.put_json("/v1/firewall/drop-patterns/notes", {
            "sample_event_id": item["event_id"], "notes": f"Investigation {index}",
        })
    result = client.get("/v1/firewall/drop-patterns").json
    assert result["total"] == 3
    assert {
        item["sample"]["event_id"]: item["notes"] for item in result["items"]
    } == {item["event_id"]: f"Investigation {index}" for index, item in enumerate(events)}


@pytest.mark.parametrize("changes", [
    {"notes": None}, {"notes": 1}, {"notes": False},
    {"sample_event_id": "invalid"}, {"sample_event_id": 1}, {"unknown": True},
])
def test_pattern_notes_reject_invalid_input(
    client: TestApp, event: dict[str, Any], changes: dict[str, Any],
) -> None:
    send(client, [event])
    client.put_json("/v1/firewall/drop-patterns/notes", {
        "sample_event_id": event["event_id"], "notes": "Findings", **changes,
    }, status=400)
    assert client.get("/v1/firewall/drop-patterns").json["items"][0]["notes"] == ""


def test_pattern_notes_require_fields_and_report_missing_patterns(client: TestApp) -> None:
    for data in ({}, {"sample_event_id": str(uuid4())}, {"notes": "Findings"}):
        client.put_json("/v1/firewall/drop-patterns/notes", data, status=400)
    result = client.put_json("/v1/firewall/drop-patterns/notes", {
        "sample_event_id": str(uuid4()), "notes": "Findings",
    }, status=404)
    assert result.json["code"] == "pattern_not_found"


def test_pattern_notes_database_failure_preserves_previous_notes(
    client: TestApp, engine: Engine, event: dict[str, Any],
) -> None:
    send(client, [event])
    selection = {"sample_event_id": event["event_id"], "notes": "Prior findings"}
    client.put_json("/v1/firewall/drop-patterns/notes", selection)

    def fail_save(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool,
    ) -> None:
        if statement.startswith("INSERT INTO drop_viewer_pattern_notes"):
            from sqlalchemy.exc import OperationalError

            raise OperationalError(statement, parameters, Exception("simulated failure"))

    sqlalchemy_event.listen(engine, "before_cursor_execute", fail_save)
    try:
        result = client.put_json("/v1/firewall/drop-patterns/notes", {
            **selection, "notes": "Unsaved findings",
        }, status=503)
        assert result.json["code"] == "database_unavailable"
        assert result.headers["Retry-After"] == "5"
    finally:
        sqlalchemy_event.remove(engine, "before_cursor_execute", fail_save)
    assert client.get("/v1/firewall/drop-patterns").json["items"][0]["notes"] == "Prior findings"
