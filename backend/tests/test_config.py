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
