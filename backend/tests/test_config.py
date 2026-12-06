from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine
from webtest import TestApp

from drop_viewer.api.app import create_app
from drop_viewer.config import Settings


def test_short_token_can_start_and_authenticate(engine: Engine, event: dict[str, Any]) -> None:
    client = TestApp(create_app(Settings(ingest_token="short"), engine))
    result = client.post_json(
        "/v1/firewall/drops",
        {"schema_version": 1, "events": [event]},
        headers={"Authorization": "Bearer short"},
        status=204,
    )
    assert result.body == b""
    client.post_json(
        "/v1/firewall/drops",
        {"schema_version": 1, "events": [event]},
        headers={"Authorization": "Bearer wrong"},
        status=401,
    )


@pytest.mark.parametrize("token", ["", " short", "short ", "\u00e9"])
def test_invalid_token_is_rejected(token: str) -> None:
    with pytest.raises(ValidationError, match="nonempty ASCII without outer spaces"):
        Settings(ingest_token=token)


def test_sando_urls_accept_multiple_origins_and_normalize() -> None:
    settings = Settings(
        ingest_token="test",
        sando_urls=" http://sando.test:8044/, https://other.test, http://sando.test:8044 ",
    )
    assert settings.sando_urls == "http://sando.test:8044,https://other.test"
    assert Settings(ingest_token="test", sando_urls="").sando_urls == ""


@pytest.mark.parametrize("urls", [
    "file:///tmp/list", "http://", "http://sando.test/api/ignorelist",
    "http://user:password@sando.test", "http://sando.test?key=value",
    "http://sando.test#fragment", "http://sando.test:0", "http://sando.test:99999",
    "http://sando.test,",
])
def test_sando_urls_reject_invalid_origins(urls: str) -> None:
    with pytest.raises(ValidationError):
        Settings(ingest_token="test", sando_urls=urls)


def test_management_hosts_accept_multiple_ips_and_normalize() -> None:
    settings = Settings(
        ingest_token="test",
        trusted_management_hosts=" 192.168.5.12,192.168.5.7,2001:0db8::1,2001:db8::1 ",
    )
    assert settings.trusted_management_hosts == "192.168.5.12,192.168.5.7,2001:db8::1"
    assert Settings(ingest_token="test").trusted_management_hosts == ""


@pytest.mark.parametrize("hosts", [
    "management.example.test", "192.168.5.0/24", "invalid", "192.168.5.12,",
    "192.168.5.12,,192.168.5.7", "fe80::1%eth0",
])
def test_management_hosts_reject_invalid_entries(hosts: str) -> None:
    with pytest.raises(ValidationError):
        Settings(ingest_token="test", trusted_management_hosts=hosts)
