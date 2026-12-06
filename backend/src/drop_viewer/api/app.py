import json
import logging
import time
from typing import Any
from uuid import uuid4

from bottle import Bottle, HTTPError, request, response
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from drop_viewer.api.routes import register_routes
from drop_viewer.config import Settings
from drop_viewer.db import arrival_time
from drop_viewer.sando import SandoSync

logger = logging.getLogger(__name__)


def create_app(settings: Settings, engine: Engine, sando: SandoSync | None = None) -> Bottle:
    app = Bottle()

    def before_request() -> None:
        request.environ["drop_viewer.started"] = time.perf_counter()
        request.environ["drop_viewer.request_id"] = str(uuid4())
        request.environ["drop_viewer.received_at"] = arrival_time()

    def after_request() -> None:
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "*"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        request_id = request.environ["drop_viewer.request_id"]
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "method=%s path=%s status_code=%s duration_ms=%.2f request_id=%s",
            request.method,
            request.path,
            response.status_code,
            (time.perf_counter() - request.environ["drop_viewer.started"]) * 1000,
            request_id,
        )

    app.hook("before_request")(before_request)
    app.hook("after_request")(after_request)

    def error_handler(error: HTTPError) -> str:
        response.content_type = "application/json"
        if error.exception is not None:
            logger.error("Unhandled request error", exc_info=error.exception)
        if isinstance(error.body, str) and error.content_type.startswith("application/json"):
            return error.body
        if isinstance(error.body, dict):
            return json.dumps(error.body)
        return json.dumps(
            {
                "status": "error",
                "code": f"http_{error.status_code}",
                "error": "Internal server error" if error.status_code >= 500 else str(error.body),
            }
        )

    for status in (400, 401, 403, 404, 405, 413, 415, 422, 429, 500, 503):
        app.error(status)(error_handler)

    def options(path: str) -> str:
        return ""

    app.route("/<path:path>", method="OPTIONS")(options)

    def database_errors(callback: Any) -> Any:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            try:
                return callback(*args, **kwargs)
            except SQLAlchemyError as exc:
                logger.exception("SQLite operation failed")
                raise HTTPError(
                    503,
                    {
                        "status": "error",
                        "code": "database_unavailable",
                        "error": "Database temporarily unavailable",
                    },
                    **{"Retry-After": "5"},
                ) from exc

        return wrapped

    app.install(database_errors)
    register_routes(
        app, settings, engine,
        sando or SandoSync(engine, settings.sando_urls, settings.trusted_management_hosts),
    )
    return app
