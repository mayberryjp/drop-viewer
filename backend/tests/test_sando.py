import json
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alembic.config import Config
from conftest import TOKEN
from pydantic import ValidationError
from sqlalchemy import Engine, select
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy.exc import OperationalError
from webtest import TestApp

from alembic import command
from drop_viewer import repository, sando
from drop_viewer.api.app import create_app
from drop_viewer.config import Settings
from drop_viewer.db import (
    drops,
    migrate,
    pattern_notes,
    sando_localhosts,
    sando_snapshots,
    sando_status,
)
from drop_viewer.sando import (
    HostSnapshot,
    IgnoreRule,
    LocalHost,
    Matcher,
    SandoSync,
    Snapshot,
    fetch_hosts,
)
from drop_viewer.schemas import DropBatch, DropEvent

URL = "http://sando.test:8044"
OTHER_URL = "https://other-sando.test"


@pytest.fixture(autouse=True)
def mock_host_import(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sando, "fetch_hosts", Mock(return_value=HostSnapshot(None, ())))


def test_hosts_enrich_existing_history_and_sync_independently_of_policies(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    ipv6_event = {
        **event, "event_id": str(uuid4()), "ip_version": 6,
        "source": {"ip": "2001:0db8::2", "port": 42000},
        "destination": {"ip": "2001:db8::10", "port": 443},
    }
    save(engine, ipv6_event)
    first = HostSnapshot('"hosts1"', (
        LocalHost(ip_address="10.0.0.2", ip6_address="2001:db8::2",
                  local_description=" Client "),
        LocalHost(ip_address="203.0.113.10", local_description="Server"),
        LocalHost(local_description="MAC-only host"),
    ))
    other = HostSnapshot('"hosts2"', (
        LocalHost(ip_address="10.0.0.2", local_description="Other client"),
        LocalHost(ip_address="2001:db8::10", local_description="IPv6 server"),
    ))
    hosts = Mock(side_effect=[first, other])
    policies = Mock(return_value=Snapshot('"policy"', ()))
    monkeypatch.setattr(sando, "fetch_hosts", hosts)
    monkeypatch.setattr(sando, "fetch_snapshot", policies)
    sync = SandoSync(engine, f"{URL},{OTHER_URL}")
    sync.refresh()
    client = TestApp(create_app(Settings(ingest_token=TOKEN), engine, sync))
    events = client.get("/v1/firewall/drops").json["items"]
    original = next(item for item in events if item["event_id"] == event["event_id"])
    assert original["source"] == {**event["source"], "local_description": "Client"}
    assert original["destination"]["local_description"] == "Server"
    ipv6 = next(item for item in events if item["event_id"] == ipv6_event["event_id"])
    assert ipv6["source"]["local_description"] == "Client"
    assert ipv6["source"]["ip"] == "2001:0db8::2"
    assert ipv6["destination"]["local_description"] == "IPv6 server"
    patterns = client.get("/v1/firewall/drop-patterns").json["items"]
    pattern = next(item for item in patterns if item["client_ip"] == "10.0.0.2")
    assert pattern["client_description"] == "Client"
    assert pattern["server_description"] == "Server"
    assert hosts.call_count == 2  # Viewer reads do not fetch hosts.

    restarted = SandoSync(engine, f"{URL},{OTHER_URL}")
    assert restarted.descriptions == sync.descriptions
    hosts.side_effect = [OSError("hosts offline"), HostSnapshot('"hosts3"', ())]
    policies.side_effect = [Snapshot('"policy2"', (rule(),)), OSError("policy offline")]
    restarted.refresh()
    assert restarted.descriptions["10.0.0.2"] == "Client"
    assert "2001:db8::10" not in restarted.descriptions
    assert restarted.matcher.matches(DropEvent.model_validate(event))
    status = restarted.status()["items"]
    assert status[0]["error"] is None
    assert status[0]["localhosts"]["error"] == "hosts offline"
    assert status[0]["localhosts"]["cached"] is True
    assert status[1]["error"] == "policy offline"
    assert status[1]["localhosts"]["error"] is None
    assert status[1]["localhosts"]["entry_count"] == 0
    assert hosts.call_args_list[-2].args == (URL, first)

    renamed = HostSnapshot('"hosts4"', (
        LocalHost(ip_address="10.0.0.2", local_description="Renamed client"),
    ))
    hosts.side_effect = [renamed, HostSnapshot('"hosts3"', ())]
    policies.side_effect = None
    policies.return_value = Snapshot('"policy2"', (rule(),))
    reclassify = Mock(wraps=restarted._reclassify)
    monkeypatch.setattr(restarted, "_reclassify", reclassify)
    restarted.refresh()
    reclassify.assert_not_called()
    result = restarted.enrich(repository.list_drops(
        engine, aggregate=True, include_sando_allowed=True,
    ), aggregate=True)
    pattern = next(item for item in result["items"] if item["client_ip"] == "10.0.0.2")
    assert pattern["client_description"] == "Renamed client"
    assert pattern["server_description"] is None
    with engine.connect() as connection:
        payload = connection.execute(
            select(drops.c.payload).where(drops.c.event_id == event["event_id"]),
        ).scalar_one()
        assert payload == event
    disabled = SandoSync(engine, "")
    disabled.refresh()
    assert disabled.descriptions == {}
    with engine.connect() as connection:
        assert connection.execute(select(sando_localhosts)).all() == []


def test_host_fetch_validates_contract_and_uses_independent_conditional_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = Mock(status=200)
    response.read.return_value = json.dumps([
        {"ip_address": "10.0.0.2", "local_description": "Client", "mac_address": "ignored"},
        {"ip_address": None, "ip6_address": "", "local_description": None},
    ]).encode()
    response.getheader.return_value = '"hosts1"'
    connection = Mock()
    connection.getresponse.return_value = response
    monkeypatch.setattr(sando, "HTTPConnection", Mock(return_value=connection))
    snapshot = fetch_hosts(URL, None)
    assert snapshot.hosts[0].model_dump() == {
        "ip_address": "10.0.0.2", "ip6_address": None, "local_description": "Client",
    }
    connection.request.assert_called_with(
        "GET", "/api/localhosts", headers={"Accept": "application/json"},
    )
    response.status = 304
    response.read.reset_mock()
    assert fetch_hosts(URL, snapshot) is snapshot
    response.read.assert_not_called()
    connection.request.assert_called_with(
        "GET", "/api/localhosts",
        headers={"Accept": "application/json", "If-None-Match": '"hosts1"'},
    )
    response.status = 200
    for body in (b'{"error":"not a list"}', b'[{"ip_address":"invalid"}]'):
        response.read.return_value = body
        with pytest.raises(ValidationError):
            fetch_hosts(URL, snapshot)
    response.status = 503
    with pytest.raises(ValueError, match="HTTP 503"):
        fetch_hosts(URL, snapshot)
    response.status = 200
    monkeypatch.setattr(sando, "MAX_RESPONSE_BYTES", 5)
    response.read.return_value = b"123456"
    with pytest.raises(ValueError, match="size limit"):
        fetch_hosts(URL, snapshot)
    connection.close.assert_called()


def rule(**overrides: Any) -> IgnoreRule:
    return IgnoreRule.model_validate({
        "src_ip": "10.0.0.2", "dst_ip": "203.0.113.10",
        "dst_port": "443", "protocol": "6", **overrides,
    })


def save(engine: Engine, event: dict[str, Any]) -> None:
    repository.save_batch(
        engine, DropBatch.model_validate({"schema_version": 1, "events": [event]}),
        "2026-12-06T00:00:00+00:00",
    )


@pytest.mark.parametrize("direction", ["ingress", "egress"])
def test_matching_preserves_endpoint_pairing_and_reply_service_port(
    event: dict[str, Any], direction: str,
) -> None:
    matcher = Matcher(iter([rule()]))
    forward = DropEvent.model_validate({**event, "direction": direction})
    assert matcher.matches(forward)
    reply = forward.model_copy(update={
        "source": forward.destination, "destination": forward.source,
    })
    assert matcher.matches(reply)
    wrong_port = forward.model_copy(update={
        "destination": forward.destination.model_copy(update={"port": 80}),
    })
    assert not matcher.matches(wrong_port)
    wrong_pair = forward.model_copy(update={
        "source": forward.source.model_copy(update={"ip": forward.destination.ip}),
    })
    assert not matcher.matches(wrong_pair)
    assert not matcher.matches(forward.model_copy(update={"protocol": 17}))


def test_wildcards_zero_ports_null_endpoints_and_ipv6(event: dict[str, Any]) -> None:
    packet = DropEvent.model_validate(event)
    assert Matcher(iter([rule(src_ip="*", dst_port="*", protocol="*")])).matches(packet)
    zero = packet.model_copy(update={
        "destination": packet.destination.model_copy(update={"port": 0}),
    })
    assert Matcher(iter([rule(dst_port=0)])).matches(zero)
    assert not Matcher(iter([rule(dst_port=0)])).matches(packet)
    ipv6 = packet.model_copy(update={
        "source": packet.source.model_copy(update={"ip": "2001:0db8::1"}),
    })
    assert Matcher(iter([rule(src_ip="2001:db8::1")])).matches(ipv6)
    unknown = packet.model_copy(update={
        "source": packet.source.model_copy(update={"ip": None}),
        "destination": packet.destination.model_copy(update={"ip": None, "port": None}),
        "protocol": None,
    })
    assert not Matcher(iter([rule()])).matches(unknown)
    assert Matcher(iter([rule(src_ip="*", dst_ip="*", dst_port="*", protocol="*")])).matches(
        unknown,
    )


@pytest.mark.parametrize("override", [
    {"src_ip": "invalid"}, {"dst_ip": "10.0.0.0/24"},
    {"dst_port": True}, {"dst_port": -1}, {"dst_port": "65536"},
    {"protocol": "TCP"}, {"protocol": None}, {"protocol": 256},
])
def test_invalid_sando_rules_are_rejected(override: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        rule(**override)


def test_refresh_reclassifies_history_filters_before_pagination_and_preserves_metadata(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    repository.save_pattern_notes(engine, event["event_id"], "Keep these notes")
    snapshot = Snapshot('"v1"', (rule(),))
    fetch = Mock(return_value=snapshot)
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    client = TestApp(create_app(Settings(ingest_token=TOKEN), engine, sync))
    assert client.get("/v1/firewall/drops").json["total"] == 0
    assert client.get("/v1/firewall/drop-patterns").json["total"] == 0
    allowed = client.get("/v1/firewall/drops?include_sando_allowed=true").json["items"][0]
    assert allowed["sando_allowed"] is True
    assert allowed["timestamp"] == event["timestamp"]
    assert "sando_allowed" not in event
    pattern = client.get(
        "/v1/firewall/drop-patterns?include_sando_allowed=true",
    ).json["items"][0]
    assert pattern["sando_allowed"] is True
    assert pattern["sample"]["sando_allowed"] is True
    assert pattern["notes"] == "Keep these notes"

    # Same normalized pattern, but a different protocol not approved by Sando.
    other = {**event, "event_id": str(uuid4()), "protocol": 17}
    del other["tcp_flags"]
    batch = {"schema_version": 1, "events": [event, other]}
    client.post_json(
        "/v1/firewall/drops", batch, headers={"Authorization": f"Bearer {TOKEN}"}, status=204,
    )
    visible = client.get("/v1/firewall/drop-patterns?limit=1").json
    assert visible["summary"]["total"] == 1
    assert visible["items"][0]["count"] == 1
    assert visible["items"][0]["sando_allowed"] is False
    combined = client.get(
        "/v1/firewall/drop-patterns?include_sando_allowed=true",
    ).json["items"][0]
    assert combined["count"] == 2
    assert combined["sando_allowed"] is False
    assert combined["sample"]["sando_allowed"] is False
    assert client.get("/v1/firewall/drops?include_sando_allowed=true").json["total"] == 2
    for path in ("/v1/firewall/drops", "/v1/firewall/drop-patterns"):
        client.get(f"{path}?include_sando_allowed=invalid", status=400)

    fetch.return_value = Snapshot('"v2"', ())
    sync.refresh()
    restored = client.get("/v1/firewall/drop-patterns").json["items"][0]
    assert restored["count"] == 2
    assert restored["sando_allowed"] is False
    assert restored["notes"] == "Keep these notes"
    assert restored["first_seen"] == pattern["first_seen"]
    client.post_json(
        "/v1/firewall/drops", {"schema_version": 1, "events": [event]},
        headers={"Authorization": f"Bearer {TOKEN}"}, status=204,
    )
    original = next(
        item for item in client.get("/v1/firewall/drops").json["items"]
        if item["event_id"] == event["event_id"]
    )
    assert original["received_at"] == allowed["received_at"]


def test_endpoint_outage_keeps_persistent_rules_and_other_endpoints_refresh(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    save(engine, event)
    first = Snapshot('"a"', (rule(),))
    second = Snapshot('"b"', ())
    fetch = Mock(side_effect=[first, second])
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, f"{URL},{OTHER_URL}")
    sync.refresh()
    restarted = SandoSync(engine, f"{URL},{OTHER_URL}")
    fetch.side_effect = [OSError("offline"), Snapshot('"c"', (rule(dst_port=80),))]
    restarted.refresh()
    assert restarted.matcher.matches(DropEvent.model_validate(event))
    assert len(restarted.matcher.keys) == 2
    assert "retaining last successful list (cached=True)" in caplog.text
    assert fetch.call_args_list[-2].args == (URL, first)
    with engine.connect() as connection:
        assert connection.execute(select(drops.c.sando_allowed)).scalar_one() is True
        assert len(connection.execute(select(sando_snapshots)).all()) == 2
    disabled = SandoSync(engine, "")
    disabled.refresh()
    assert repository.list_drops(engine)["total"] == 1
    with engine.connect() as connection:
        assert connection.execute(select(sando_snapshots)).all() == []


def test_new_events_and_replies_are_classified_without_fetching_on_ingestion(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    fetch = Mock(return_value=Snapshot('"a"', (rule(),)))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    client = TestApp(create_app(Settings(ingest_token=TOKEN), engine, sync))
    reply = {
        **event, "event_id": str(uuid4()), "direction": "egress",
        "source": event["destination"], "destination": event["source"],
    }
    client.post_json(
        "/v1/firewall/drops", {"schema_version": 1, "events": [event, reply]},
        headers={"Authorization": f"Bearer {TOKEN}"}, status=204,
    )
    assert fetch.call_count == 1
    assert client.get("/v1/firewall/drops").json["total"] == 0
    all_events = client.get("/v1/firewall/drops?include_sando_allowed=true").json
    assert all_events["total"] == 2
    assert all(item["sando_allowed"] is True for item in all_events["items"])
    repository.set_patterns_hidden(engine, [event["event_id"]], True)
    assert client.get(
        "/v1/firewall/drop-patterns?include_sando_allowed=true",
    ).json["total"] == 0
    assert client.get(
        "/v1/firewall/drop-patterns?include_hidden=true",
    ).json["total"] == 0
    assert client.get(
        "/v1/firewall/drop-patterns?include_hidden=true&include_sando_allowed=true",
    ).json["total"] == 1
    assert fetch.call_count == 1


@pytest.mark.parametrize("incremental", [False, True])
def test_refresh_reclassifies_more_than_one_history_page(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    incremental: bool,
) -> None:
    events = [{**event, "event_id": str(uuid4())} for _ in range(1001)]
    for offset in range(0, len(events), 500):
        repository.save_batch(
            engine,
            DropBatch.model_validate({"schema_version": 1, "events": events[offset:offset + 500]}),
            "2026-12-06T00:00:00+00:00",
        )
    fetch = Mock(return_value=Snapshot('"a"', () if incremental else (rule(),)))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    if incremental:
        fetch.return_value = Snapshot('"b"', (rule(),))
        sync.refresh()
    assert repository.list_drops(engine)["total"] == 0
    result = repository.list_drops(engine, aggregate=True, include_sando_allowed=True)
    assert result["items"][0]["count"] == 1001
    assert result["items"][0]["sando_allowed"] is True


@pytest.mark.parametrize("reply", [False, True])
def test_policy_changes_only_match_candidate_history(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch, reply: bool,
) -> None:
    packet = {
        **event,
        "source": event["destination"] if reply else event["source"],
        "destination": event["source"] if reply else event["destination"],
    }
    save(engine, packet)
    for index in range(20):
        save(engine, {
            **event, "event_id": str(uuid4()),
            "source": {"ip": f"10.1.0.{index + 1}", "port": 42000},
        })
    fetch = Mock(return_value=Snapshot('"a"', ()))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    inspected = []
    original = Matcher.matches

    def match(matcher: Matcher, packet: DropEvent) -> bool:
        inspected.append(packet.event_id)
        return original(matcher, packet)

    monkeypatch.setattr(Matcher, "matches", match)
    fetch.return_value = Snapshot('"b"', (rule(),))
    sync.refresh()
    assert inspected == [event["event_id"]]
    with engine.connect() as connection:
        assert connection.execute(
            select(drops.c.sando_allowed).where(drops.c.event_id == event["event_id"]),
        ).scalar_one() is True
    inspected.clear()
    fetch.return_value = Snapshot('"c"', ())
    sync.refresh()
    assert inspected == [event["event_id"]]
    assert repository.list_drops(engine)["total"] == 21


@pytest.mark.parametrize("reply", [False, True])
@pytest.mark.parametrize(("packet_fields", "rule_fields"), [
    (
        {
            "ip_version": 6,
            "source": {"ip": "2001:0db8:0:0::2", "port": 42000},
            "destination": {"ip": "2001:0DB8::10", "port": 443},
        },
        {"src_ip": "2001:db8::2", "dst_ip": "2001:db8::10"},
    ),
    (
        {"source": {"ip": None, "port": None}, "protocol": None},
        {"src_ip": "*", "protocol": "*"},
    ),
    (
        {"destination": {"ip": None, "port": None}},
        {"dst_ip": "*", "dst_port": "*"},
    ),
    (
        {"destination": {"ip": "203.0.113.10", "port": 0}},
        {"dst_port": 0},
    ),
])
def test_incremental_history_preserves_wildcards_zero_nulls_and_ipv6(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    packet_fields: dict[str, Any], rule_fields: dict[str, Any], reply: bool,
) -> None:
    packet = {**event, **packet_fields}
    if packet["protocol"] != 6:
        packet.pop("tcp_flags")
    if reply:
        packet["source"], packet["destination"] = packet["destination"], packet["source"]
    save(engine, packet)
    fetch = Mock(return_value=Snapshot('"a"', ()))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    fetch.return_value = Snapshot('"b"', (rule(**rule_fields),))
    sync.refresh()
    assert repository.list_drops(engine)["total"] == 0
    fetch.return_value = Snapshot('"c"', ())
    sync.refresh()
    assert repository.list_drops(engine)["total"] == 1


def test_incremental_history_uses_remaining_rules_and_handles_mixed_changes(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    save(engine, {
        **event, "event_id": str(uuid4()),
        "destination": {"ip": "203.0.113.10", "port": 80},
    })
    overlapping = rule(src_ip="*")
    fetch = Mock(return_value=Snapshot('"a"', (rule(), overlapping)))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    fetch.return_value = Snapshot('"b"', (overlapping,))
    sync.refresh()
    assert repository.list_drops(engine)["items"][0]["destination"]["port"] == 80
    fetch.return_value = Snapshot('"c"', (rule(dst_port=80),))
    sync.refresh()
    visible = repository.list_drops(engine)
    assert visible["total"] == 1
    assert visible["items"][0]["destination"]["port"] == 443


def test_failed_incremental_history_repairs_partial_changes_if_policy_reverts(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    save(engine, {**event, "event_id": str(uuid4())})
    fetch = Mock(return_value=Snapshot('"a"', ()))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    monkeypatch.setattr(sando, "HISTORY_BATCH_SIZE", 1)
    sync = SandoSync(engine, URL)
    sync.refresh()
    fetch.return_value = Snapshot('"b"', (rule(),))
    original = Matcher.matches
    calls = 0

    def fail_second(matcher: Matcher, packet: DropEvent) -> bool:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ValueError("Injected classification failure")
        return original(matcher, packet)

    monkeypatch.setattr(Matcher, "matches", fail_second)
    with pytest.raises(ValueError, match="Injected classification failure"):
        sync.refresh()
    assert repository.list_drops(engine)["total"] == 1
    monkeypatch.setattr(Matcher, "matches", original)
    fetch.return_value = Snapshot('"a"', ())
    sync.refresh()
    assert repository.list_drops(engine)["total"] == 2
    assert sync.status()["reclassification_error"] is None


def test_large_policy_change_keeps_candidate_query_bounded_and_classification_exact(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    save(engine, {
        **event, "event_id": str(uuid4()), "source": {"ip": "10.0.0.250", "port": 42000},
    })
    fetch = Mock(return_value=Snapshot('"a"', ()))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    fetch.return_value = Snapshot('"b"', tuple(
        rule(src_ip=f"10.0.0.{index}") for index in range(1, 202)
    ))
    sync.refresh()
    visible = repository.list_drops(engine)
    assert visible["total"] == 1
    assert visible["items"][0]["source"]["ip"] == "10.0.0.250"


def test_failed_history_batch_keeps_new_policy_and_retries_with_unchanged_etag(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    fetch = Mock(return_value=Snapshot('"a"', (rule(),)))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    fetch.return_value = Snapshot('"b"', ())

    def fail_update(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool,
    ) -> None:
        if statement.startswith("UPDATE drop_viewer_events"):
            raise OperationalError(statement, parameters, RuntimeError("Injected failure"))

    sqlalchemy_event.listen(engine, "before_cursor_execute", fail_update)
    try:
        with pytest.raises(OperationalError):
            sync.refresh()
    finally:
        sqlalchemy_event.remove(engine, "before_cursor_execute", fail_update)
    assert not sync.matcher.matches(DropEvent.model_validate(event))
    assert "Injected failure" in sync.status()["reclassification_error"]
    with engine.connect() as connection:
        assert connection.execute(select(sando_snapshots.c.etag)).scalar_one() == '"b"'
        assert connection.execute(select(drops.c.sando_allowed)).scalar_one() is True
    sync.refresh()
    assert repository.list_drops(engine)["total"] == 1
    assert sync.status()["reclassification_error"] is None


def test_fetch_uses_conditional_get_and_rejects_invalid_or_oversized_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = Mock(status=200)
    response.read.return_value = json.dumps([{
        "ignorelist_id": "sample", "added": "2026-12-06",
        **rule().model_dump(),
    }]).encode()
    response.getheader.return_value = '"v1"'
    connection = Mock()
    connection.getresponse.return_value = response
    monkeypatch.setattr(sando, "HTTPConnection", Mock(return_value=connection))
    snapshot = sando.fetch_snapshot(URL, None)
    assert snapshot.rules == (rule(),)
    connection.request.assert_called_with(
        "GET", "/api/ignorelist", headers={"Accept": "application/json"},
    )
    response.status = 304
    response.read.reset_mock()
    assert sando.fetch_snapshot(URL, snapshot) is snapshot
    response.read.assert_not_called()
    connection.request.assert_called_with(
        "GET", "/api/ignorelist",
        headers={"Accept": "application/json", "If-None-Match": '"v1"'},
    )
    response.status = 500
    with pytest.raises(ValueError, match="HTTP 500"):
        sando.fetch_snapshot(URL, snapshot)
    response.status = 200
    response.read.return_value = b'{"error": "not a list"}'
    with pytest.raises(ValidationError):
        sando.fetch_snapshot(URL, snapshot)
    monkeypatch.setattr(sando, "MAX_RESPONSE_BYTES", 5)
    response.read.return_value = b"123456"
    with pytest.raises(ValueError, match="size limit"):
        sando.fetch_snapshot(URL, snapshot)
    connection.close.assert_called()


def test_migration_preserves_existing_events_notes_and_hidden_settings(
    engine: Engine, event: dict[str, Any],
) -> None:
    save(engine, event)
    repository.save_pattern_notes(engine, event["event_id"], "Keep notes")
    repository.set_patterns_hidden(engine, [event["event_id"]], True)
    config = Config("alembic.ini")
    config.set_main_option("script_location", "alembic")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0005")
    migrate(engine)
    result = repository.list_drops(engine, aggregate=True, include_hidden=True)["items"][0]
    assert result["hidden"] is True
    assert result["notes"] == "Keep notes"
    assert result["count"] == 1
    assert result["sando_allowed"] is False
    assert result["sample"]["timestamp"] == event["timestamp"]
    with engine.connect() as connection:
        assert connection.execute(select(sando_snapshots)).all() == []


def test_worker_refreshes_on_startup_and_repeats_until_shutdown(
    engine: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    sync = SandoSync(engine, "")
    completed = threading.Event()
    calls = []

    def refresh() -> None:
        calls.append(True)
        if len(calls) >= 2:
            completed.set()

    monkeypatch.setattr(sync, "refresh", refresh)
    monkeypatch.setattr(sando, "REFRESH_INTERVAL_SECONDS", 0.01)
    with sando.sando_worker(sync):
        assert calls
        assert completed.wait(2)
    assert not any(thread.name == "sando-refresh" for thread in threading.enumerate())


def test_ingestion_does_not_wait_for_slow_history_classification(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    fetch = Mock(return_value=Snapshot('"a"', ()))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    client = TestApp(create_app(Settings(ingest_token=TOKEN), engine, sync))
    fetch.return_value = Snapshot('"b"', (rule(),))
    scanning = threading.Event()
    release = threading.Event()
    original = Matcher.matches

    def slow_match(matcher: Matcher, packet: DropEvent) -> bool:
        if packet.event_id == event["event_id"]:
            scanning.set()
            assert release.wait(5)
        return original(matcher, packet)

    monkeypatch.setattr(Matcher, "matches", slow_match)
    with ThreadPoolExecutor(max_workers=2) as executor:
        refresh = executor.submit(sync.refresh)
        try:
            assert scanning.wait(2)
            status = client.get("/v1/sando/status").json
            assert status["reclassifying"] is True
            incoming = {**event, "event_id": str(uuid4())}
            request = executor.submit(
                client.post_json, "/v1/firewall/drops",
                {"schema_version": 1, "events": [incoming]},
                headers={"Authorization": f"Bearer {TOKEN}"}, status=204,
            )
            assert request.result(timeout=1).status_int == 204
        finally:
            release.set()
        refresh.result(timeout=5)
    assert repository.list_drops(engine)["total"] == 0


def test_status_lists_all_endpoints_and_persists_success_and_failure(
    engine: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Mock(return_value="2026-12-06T10:00:00+09:00")
    monkeypatch.setattr(sando, "arrival_time", clock)
    sync = SandoSync(engine, f"{URL},{OTHER_URL}")
    client = TestApp(create_app(Settings(ingest_token=TOKEN), engine, sync))
    waiting = client.get("/v1/sando/status").json
    assert [item["url"] for item in waiting["items"]] == [URL, OTHER_URL]
    assert all(item["last_sync"] is None for item in waiting["items"])
    assert all(item["entry_count"] == 0 for item in waiting["items"])
    assert waiting["refresh_interval_seconds"] == 60
    fetch = Mock(side_effect=[Snapshot('"a"', (rule(), rule())), OSError("offline")])
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync.refresh()
    status = client.get("/v1/sando/status").json
    assert status["items"][0] == {
        "url": URL, "last_attempt": clock.return_value, "last_sync": clock.return_value,
        "entry_count": 2, "error": None, "cached": True,
        "localhosts": {
            "url": URL, "last_attempt": clock.return_value, "last_sync": clock.return_value,
            "entry_count": 0, "error": None, "cached": True,
        },
    }
    assert status["items"][1] == {
        "url": OTHER_URL, "last_attempt": clock.return_value, "last_sync": None,
        "entry_count": 0, "error": "offline", "cached": False,
        "localhosts": {
            "url": OTHER_URL, "last_attempt": clock.return_value, "last_sync": clock.return_value,
            "entry_count": 0, "error": None, "cached": True,
        },
    }
    restarted = SandoSync(engine, f"{URL},{OTHER_URL}")
    assert restarted.status()["items"] == status["items"]
    assert fetch.call_count == 2
    empty = SandoSync(engine, "")
    assert empty.status()["items"] == []


def test_unchanged_policy_updates_status_without_rewriting_rules_or_scanning_history(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    clock = Mock(return_value="2026-12-06T10:00:00+09:00")
    monkeypatch.setattr(sando, "arrival_time", clock)
    fetch = Mock(return_value=Snapshot('"a"', (rule(),)))
    monkeypatch.setattr(sando, "fetch_snapshot", fetch)
    sync = SandoSync(engine, URL)
    sync.refresh()
    scan = Mock(side_effect=AssertionError("Unchanged rules must not rescan history"))
    monkeypatch.setattr(sync, "_reclassify", scan)
    statements = []

    def capture(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool,
    ) -> None:
        statements.append(statement)

    sqlalchemy_event.listen(engine, "before_cursor_execute", capture)
    try:
        clock.return_value = "2026-12-06T10:01:00+09:00"
        sync.refresh()
        assert sync.status()["items"][0]["last_sync"] == clock.return_value
        assert not any(
            sql.startswith("INSERT INTO drop_viewer_sando_snapshots") for sql in statements
        )
        assert not any(sql.startswith("UPDATE drop_viewer_events") for sql in statements)
        assert not any("drop_viewer_events.payload" in sql for sql in statements)
        fetch.return_value = Snapshot('"b"', (rule(),))
        sync.refresh()
        scan.assert_not_called()
    finally:
        sqlalchemy_event.remove(engine, "before_cursor_execute", capture)
    previous_sync = sync.status()["items"][0]["last_sync"]
    clock.return_value = "2026-12-06T10:02:00+09:00"
    fetch.side_effect = OSError("unavailable")
    sync.refresh()
    status = sync.status()["items"][0]
    assert status["last_sync"] == previous_sync
    assert status["last_attempt"] == clock.return_value
    assert status["entry_count"] == 1
    assert status["error"] == "unavailable"
    assert status["cached"] is True


def test_status_migration_keeps_cached_rules_and_backfills_counts_without_inventing_times(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(engine, event)
    monkeypatch.setattr(sando, "fetch_snapshot", Mock(return_value=Snapshot('"a"', (rule(),))))
    sync = SandoSync(engine, URL)
    sync.refresh()
    config = Config("alembic.ini")
    config.set_main_option("script_location", "alembic")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0006")
    migrate(engine)
    restarted = SandoSync(engine, URL)
    status = restarted.status()["items"][0]
    assert status["entry_count"] == 1
    assert status["last_sync"] is None
    assert status["cached"] is True
    assert restarted.matcher.matches(DropEvent.model_validate(event))
    with engine.connect() as connection:
        assert connection.execute(select(drops.c.sando_allowed)).scalar_one() is True
        assert connection.execute(select(sando_status.c.entry_count)).scalar_one() == 1


def test_worker_checks_policy_each_minute_and_retries_after_failure(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    sync = SandoSync(engine, "")
    refresh = Mock(side_effect=[OperationalError("query", {}, RuntimeError("offline")), None])
    monkeypatch.setattr(sync, "refresh", refresh)
    stop = Mock(spec=threading.Event)
    stop.wait.side_effect = [False, False, True]
    sando._run(sync, stop)
    assert refresh.call_count == 2
    assert all(call.args == (60,) for call in stop.wait.call_args_list)
    assert "retrying in one minute" in caplog.text


def test_mixed_pattern_keeps_sample_approval_separate_from_pattern_approval(
    engine: Engine, event: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = {**event, "event_id": str(uuid4()), "protocol": 17}
    del other["tcp_flags"]
    save(engine, other)
    save(engine, event)
    monkeypatch.setattr(sando, "fetch_snapshot", Mock(return_value=Snapshot('"a"', (rule(),))))
    sync = SandoSync(engine, URL)
    sync.refresh()
    pattern = repository.list_drops(
        engine, aggregate=True, include_sando_allowed=True,
    )["items"][0]
    assert pattern["sando_allowed"] is False
    assert pattern["sample"]["sando_allowed"] is True


def test_management_closing_is_excluded_before_grouping_but_preserved_in_live_events(
    engine: Engine, event: dict[str, Any],
) -> None:
    settings = Settings(
        ingest_token=TOKEN, trusted_management_hosts="192.168.5.12,192.168.5.7",
    )
    client = TestApp(create_app(settings, engine))
    reset = {
        **event, "source": {"ip": "10.0.20.40", "port": 11000},
        "destination": {"ip": "192.168.5.12", "port": 25035},
        "tcp_flags": ["RST"],
    }
    fin = {
        **reset, "event_id": str(uuid4()), "tcp_flags": ["FIN", "ACK"],
        "source": {"ip": "10.0.20.23", "port": 3000},
        "destination": {"ip": "192.168.5.12", "port": 19175},
    }
    ack = {
        **reset, "event_id": str(uuid4()), "tcp_flags": ["ACK"],
        "timestamp": "2026-12-06T01:37:39Z",
    }
    client.post_json(
        "/v1/firewall/drops", {"schema_version": 1, "events": [reset, fin, ack]},
        headers={"Authorization": f"Bearer {TOKEN}"}, status=204,
    )
    repository.save_pattern_notes(engine, reset["event_id"], "Keep investigation notes")
    patterns = client.get("/v1/firewall/drop-patterns?limit=1").json
    assert patterns["total"] == 1
    assert patterns["summary"]["total"] == 1
    assert patterns["items"][0]["count"] == 1
    assert patterns["items"][0]["sample"]["event_id"] == ack["event_id"]
    assert patterns["items"][0]["first_seen"] == patterns["items"][0]["last_seen"]
    assert patterns["items"][0]["notes"] == "Keep investigation notes"
    all_filters = client.get(
        "/v1/firewall/drop-patterns?include_hidden=true&include_sando_allowed=true",
    ).json
    assert all_filters["summary"]["total"] == 1
    raw = client.get("/v1/firewall/drops").json
    assert raw["total"] == 3
    assert {item["event_id"] for item in raw["items"]} == {
        reset["event_id"], fin["event_id"], ack["event_id"],
    }
    assert next(
        item for item in raw["items"] if item["event_id"] == reset["event_id"]
    )["tcp_flags"] == ["RST"]


@pytest.mark.parametrize(("source", "destination", "protocol", "flags", "excluded"), [
    ("10.0.20.40", "192.168.5.12", 6, ["RST"], True),
    ("10.0.20.40", "192.168.5.7", 6, ["FIN", "ACK"], True),
    ("10.0.20.40", "192.168.5.12", 6, ["ACK"], False),
    ("10.0.20.40", "192.168.5.12", 6, ["SYN"], False),
    ("10.0.20.40", "192.168.5.13", 6, ["RST"], False),
    ("192.168.5.12", "10.0.20.40", 6, ["FIN", "ACK"], False),
    ("10.0.20.40", None, 6, ["RST"], False),
    ("10.0.20.40", "192.168.5.12", 17, [], False),
    ("2001:db8::2", "2001:0db8::1", 6, ["RST"], True),
])
def test_management_filter_uses_actual_destination_and_only_tcp_fin_or_rst(
    engine: Engine, event: dict[str, Any], source: str, destination: str | None,
    protocol: int, flags: list[str], excluded: bool,
) -> None:
    settings = Settings(
        ingest_token=TOKEN,
        trusted_management_hosts="192.168.5.12,192.168.5.7,2001:db8::1",
    )
    client = TestApp(create_app(settings, engine))
    packet = {
        **event, "ip_version": None, "source": {"ip": source, "port": 10000},
        "destination": {"ip": destination, "port": 56758},
        "protocol": protocol, "tcp_flags": flags,
    }
    if protocol != 6:
        del packet["tcp_flags"]
    client.post_json(
        "/v1/firewall/drops", {"schema_version": 1, "events": [packet]},
        headers={"Authorization": f"Bearer {TOKEN}"}, status=204,
    )
    assert client.get("/v1/firewall/drop-patterns").json["total"] == (0 if excluded else 1)
    assert client.get("/v1/firewall/drops").json["total"] == 1


def test_management_hosts_reclassify_history_on_restart_without_deleting_metadata(
    engine: Engine, event: dict[str, Any],
) -> None:
    closing = {
        **event, "tcp_flags": ["RST"],
        "destination": {"ip": "192.168.5.12", "port": 25035},
    }
    save(engine, closing)
    repository.save_pattern_notes(engine, closing["event_id"], "Preserve notes")
    repository.set_patterns_hidden(engine, [closing["event_id"]], True)
    assert repository.list_drops(engine, aggregate=True, include_hidden=True)["total"] == 1
    sync = SandoSync(engine, "", "192.168.5.12")
    sync.refresh()
    assert repository.list_drops(engine, aggregate=True, include_hidden=True)["total"] == 0
    assert repository.list_drops(engine, include_hidden=True)["total"] == 1
    with engine.connect() as connection:
        assert connection.execute(select(drops.c.management_closing)).scalar_one() is True
        assert connection.execute(select(pattern_notes.c.notes)).scalar_one() == "Preserve notes"
    disabled = SandoSync(engine, "")
    disabled.refresh()
    restored = repository.list_drops(engine, aggregate=True, include_hidden=True)["items"][0]
    assert restored["hidden"] is True
    assert restored["notes"] == "Preserve notes"
    assert restored["sample"]["timestamp"] == closing["timestamp"]


def test_management_migration_preserves_existing_events_and_defaults_to_visible(
    engine: Engine, event: dict[str, Any],
) -> None:
    closing = {
        **event, "tcp_flags": ["FIN", "ACK"],
        "destination": {"ip": "192.168.5.12", "port": 25035},
    }
    save(engine, closing)
    config = Config("alembic.ini")
    config.set_main_option("script_location", "alembic")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0007")
    migrate(engine)
    with engine.connect() as connection:
        row = connection.execute(select(drops.c.management_closing, drops.c.payload)).one()
        assert row.management_closing is False
        assert row.payload["tcp_flags"] == ["FIN", "ACK"]
        assert row.payload["timestamp"] == closing["timestamp"]
    assert repository.list_drops(engine, aggregate=True)["total"] == 1
    sync = SandoSync(engine, "", "192.168.5.12")
    sync.refresh()
    assert repository.list_drops(engine, aggregate=True)["total"] == 0
    assert repository.list_drops(engine)["total"] == 1
