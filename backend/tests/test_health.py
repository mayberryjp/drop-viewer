from webtest import TestApp


def test_health(client: TestApp) -> None:
    assert client.get("/health").json["status"] == "ok"
