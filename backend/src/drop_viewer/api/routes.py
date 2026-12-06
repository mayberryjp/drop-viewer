import hmac
import json
from typing import Any, get_args

from bottle import Bottle, HTTPError, request, response
from pydantic import ValidationError
from sqlalchemy import Engine, select

from drop_viewer import repository
from drop_viewer.config import Settings
from drop_viewer.db import drops
from drop_viewer.sando import SandoSync
from drop_viewer.schemas import (
    Action,
    Direction,
    DropBatch,
    PatternNotes,
    PatternSort,
    PatternVisibility,
    Reason,
    timestamp_key,
)


def fail(status: int, code: str, message: str, detail: str = "") -> HTTPError:
    return HTTPError(status, {"status": "error", "code": code, "error": message, "detail": detail})


def register_routes(app: Bottle, settings: Settings, engine: Engine, sando: SandoSync) -> None:
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "drop-viewer"}

    def ready() -> dict[str, str]:
        with engine.connect() as connection:
            connection.execute(select(drops.c.id).limit(1))
        return {"status": "ok"}

    def receive_drops() -> str:
        auth = request.environ.get("HTTP_AUTHORIZATION", "")
        scheme, _, token = auth.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            token.encode("utf-8"), settings.ingest_token.get_secret_value().encode("ascii")
        ):
            error = fail(401, "unauthenticated", "A valid bearer token is required")
            error.set_header("WWW-Authenticate", "Bearer")
            raise error
        data = read_json()
        if (
            isinstance(data, dict)
            and isinstance(data.get("events"), list)
            and len(data["events"]) > 500
        ):
            raise fail(413, "batch_too_large", "A batch may contain at most 500 events")
        try:
            batch = DropBatch.model_validate(data)
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
                for error in exc.errors(include_input=False, include_context=False)[:10]
            )
            raise fail(400, "validation_error", "Invalid schema or events", details) from exc
        with sando.lock:
            repository.save_batch(
                engine, batch, request.environ["drop_viewer.received_at"], sando.matcher.matches,
                sando.management_matches,
            )
        response.status = 204
        return ""

    def read_json() -> Any:
        if request.content_type.split(";", 1)[0].strip().lower() != "application/json":
            raise fail(400, "invalid_content_type", "Content-Type must be application/json")
        length = request.content_length
        if length > settings.max_body_bytes:
            raise fail(413, "batch_too_large", "Request body exceeds MAX_BODY_BYTES")
        stream = request.environ["wsgi.input"]
        if length < 0 and not request.environ.get("wsgi.input_terminated"):
            raise fail(400, "invalid_body", "Content-Length is required")
        body = stream.read(
            min(length, settings.max_body_bytes + 1) if length >= 0 else settings.max_body_bytes + 1
        )
        if len(body) > settings.max_body_bytes:
            raise fail(413, "batch_too_large", "Request body exceeds MAX_BODY_BYTES")
        try:
            return json.loads(body)
        except (ValueError, UnicodeDecodeError, RecursionError) as exc:
            raise fail(400, "invalid_json", "Request body must be valid JSON") from exc
    def set_patterns_hidden() -> dict[str, Any]:
        try:
            selection = PatternVisibility.model_validate(read_json())
        except ValidationError as exc:
            raise fail(
                400, "validation_error",
                "Select 1-1000 valid sample event IDs and a hidden boolean",
            ) from exc
        updated = repository.set_patterns_hidden(
            engine, selection.sample_event_ids, selection.hidden,
        )
        return {"status": "ok", "updated": updated}

    def save_pattern_notes() -> dict[str, str]:
        try:
            selection = PatternNotes.model_validate(read_json())
        except ValidationError as exc:
            raise fail(
                400, "validation_error", "Provide a valid sample event ID and notes string",
            ) from exc
        if not repository.save_pattern_notes(engine, selection.sample_event_id, selection.notes):
            raise fail(404, "pattern_not_found", "The selected pattern was not found")
        return {"status": "ok", "notes": selection.notes}

    def get_drops(*, aggregate: bool = False) -> dict[str, Any]:
        def integer(name: str, minimum: int, maximum: int | None = None) -> int | None:
            raw = request.query.get(name)
            if raw is None:
                return None
            try:
                value = int(raw)
            except ValueError as exc:
                raise fail(400, "invalid_filter", f"{name} must be an integer") from exc
            if value < minimum or (maximum is not None and value > maximum):
                raise fail(400, "invalid_filter", f"{name} is outside the allowed range")
            return value

        def choice(name: str, allowed: tuple[str, ...]) -> str | None:
            value: str | None = request.query.get(name)
            if value is not None and value not in allowed:
                raise fail(400, "invalid_filter", f"Invalid {name}")
            return value

        since: str | None = request.query.get("since")
        until: str | None = request.query.get("until")
        try:
            if since is not None:
                timestamp_key(since)
            if until is not None:
                timestamp_key(until)
            if (
                since is not None
                and until is not None
                and timestamp_key(since) > timestamp_key(until)
            ):
                raise ValueError("since must not be later than until")
        except ValueError as exc:
            raise fail(400, "invalid_filter", "Invalid time range", str(exc)) from exc
        result = repository.list_drops(
            engine,
            limit=integer("limit", 1, 1000),
            offset=integer("offset", 0) or 0,
            search=request.query.get("search", ""),
            action=choice("action", get_args(Action)),
            direction=choice("direction", get_args(Direction)),
            reason=choice("reason", get_args(Reason)),
            hostname=request.query.get("hostname"),
            protocol=integer("protocol", 0, 255),
            since=since,
            until=until,
            aggregate=aggregate,
            sort=(choice("sort", get_args(PatternSort)) or "count") if aggregate else "count",
            sort_direction=choice("sort_direction", ("asc", "desc")) or "desc",
            include_hidden=choice("include_hidden", ("true", "false")) == "true",
            include_sando_allowed=choice("include_sando_allowed", ("true", "false")) == "true",
        )
        return sando.enrich(result, aggregate=aggregate)

    def get_patterns() -> dict[str, Any]:
        return get_drops(aggregate=True)

    app.get("/health")(health)
    app.get("/ready")(ready)
    app.get("/v1/sando/status")(sando.status)
    app.post("/v1/firewall/drops")(receive_drops)
    app.get("/v1/firewall/drops")(get_drops)
    app.get("/v1/firewall/drop-patterns")(get_patterns)
    app.patch("/v1/firewall/drop-patterns")(set_patterns_hidden)
    app.put("/v1/firewall/drop-patterns/notes")(save_pattern_notes)
