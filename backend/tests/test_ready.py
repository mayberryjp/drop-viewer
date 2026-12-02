from sqlalchemy import Engine, text
from webtest import TestApp


def test_ready(client: TestApp, engine: Engine) -> None:
    assert client.get("/ready").json["status"] == "ok"
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE drop_viewer_events"))
    result = client.get("/ready", status=503)
    assert result.json["code"] == "database_unavailable"
    assert "DROP TABLE" not in result.text
