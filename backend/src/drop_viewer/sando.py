import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from ipaddress import ip_address
from itertools import product
from threading import Event, RLock, Thread
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, BeforeValidator, ConfigDict, TypeAdapter, field_validator
from sqlalchemy import Engine, bindparam, delete, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError

from drop_viewer.db import drops, sando_snapshots
from drop_viewer.schemas import DropEvent

logger = logging.getLogger(__name__)
REFRESH_INTERVAL_SECONDS = 600
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


def rule_number(value: object) -> int | Literal["*"]:
    if value == "*":
        return "*"
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    if type(value) is int:
        return value
    raise ValueError("Expected an integer or '*'")


RuleNumber = Annotated[int | Literal["*"], BeforeValidator(rule_number)]


class IgnoreRule(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)
    src_ip: str
    dst_ip: str
    dst_port: RuleNumber
    protocol: RuleNumber

    @field_validator("src_ip", "dst_ip")
    @classmethod
    def validate_ip(cls, value: str) -> str:
        return value if value == "*" else str(ip_address(value))

    @field_validator("dst_port")
    @classmethod
    def validate_port(cls, value: int | Literal["*"]) -> int | Literal["*"]:
        if value != "*" and not 0 <= value <= 65535:
            raise ValueError("Port must be between 0 and 65535")
        return value

    @field_validator("protocol")
    @classmethod
    def validate_protocol(cls, value: int | Literal["*"]) -> int | Literal["*"]:
        if value != "*" and not 0 <= value <= 255:
            raise ValueError("Protocol must be between 0 and 255")
        return value


RULES = TypeAdapter(list[IgnoreRule])


@dataclass(frozen=True)
class Snapshot:
    etag: str | None
    rules: tuple[IgnoreRule, ...]


class Matcher:
    def __init__(self, rules: Iterator[IgnoreRule]) -> None:
        self.keys = frozenset(
            (rule.src_ip, rule.dst_ip, rule.dst_port, rule.protocol) for rule in rules
        )

    def matches(self, event: DropEvent) -> bool:
        source = str(ip_address(event.source.ip)) if event.source.ip is not None else None
        destination = (
            str(ip_address(event.destination.ip)) if event.destination.ip is not None else None
        )
        for src, dst, port in (
            (source, destination, event.destination.port),
            (destination, source, event.source.port),
        ):
            if any(
                key in self.keys
                for key in product((src, "*"), (dst, "*"), (port, "*"), (event.protocol, "*"))
            ):
                return True
        return False


def fetch_snapshot(url: str, previous: Snapshot | None) -> Snapshot:
    parsed = urlsplit(url)
    connection_class = HTTPSConnection if parsed.scheme == "https" else HTTPConnection
    connection = connection_class(parsed.hostname or "", port=parsed.port, timeout=10)
    headers = {"Accept": "application/json"}
    if previous is not None and previous.etag is not None:
        headers["If-None-Match"] = previous.etag
    try:
        connection.request("GET", "/api/ignorelist", headers=headers)
        response = connection.getresponse()
        if response.status == 304 and previous is not None:
            return previous
        if response.status != 200:
            raise ValueError(f"Sando returned HTTP {response.status}")
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError("Sando ignore list exceeds response size limit")
        return Snapshot(response.getheader("ETag"), tuple(RULES.validate_json(body)))
    finally:
        connection.close()


class SandoSync:
    def __init__(self, engine: Engine, urls: str) -> None:
        self.engine = engine
        self.urls = tuple(urls.split(",")) if urls else ()
        self.lock = RLock()
        with engine.connect() as connection:
            self.snapshots = {
                row.url: Snapshot(row.etag, tuple(RULES.validate_python(row.rules)))
                for row in connection.execute(select(sando_snapshots))
                if row.url in self.urls
            }
        self.matcher = self._matcher(self.snapshots)
        self.initialized = False

    @staticmethod
    def _matcher(snapshots: dict[str, Snapshot]) -> Matcher:
        return Matcher(rule for snapshot in snapshots.values() for rule in snapshot.rules)

    def refresh(self) -> None:
        snapshots = dict(self.snapshots)
        for url in self.urls:
            try:
                snapshots[url] = fetch_snapshot(url, snapshots.get(url))
            except (OSError, HTTPException, ValueError):
                logger.exception(
                    "Sando refresh failed url=%s; retaining last successful list "
                    "(cached=%s); retrying in ten minutes",
                    url, url in snapshots,
                )
        matcher = self._matcher(snapshots)
        with self.lock:
            if snapshots == self.snapshots and self.initialized:
                return
            with self.engine.begin() as connection:
                connection.execute(
                    delete(sando_snapshots).where(sando_snapshots.c.url.not_in(self.urls)),
                )
                for url, snapshot in snapshots.items():
                    connection.execute(
                        insert(sando_snapshots).values(
                            url=url, etag=snapshot.etag,
                            rules=[rule.model_dump() for rule in snapshot.rules],
                        ).on_conflict_do_update(
                            index_elements=["url"],
                            set_={
                                "etag": snapshot.etag,
                                "rules": [rule.model_dump() for rule in snapshot.rules],
                            },
                        ),
                    )
                changed = 0
                last_id = 0
                while rows := connection.execute(
                    select(drops.c.id, drops.c.payload, drops.c.sando_allowed)
                    .where(drops.c.id > last_id).order_by(drops.c.id).limit(1000),
                ).all():
                    updates = []
                    for row in rows:
                        allowed = matcher.matches(DropEvent.model_validate(row.payload))
                        if allowed != row.sando_allowed:
                            updates.append({"row_id": row.id, "allowed": allowed})
                    if updates:
                        connection.execute(
                            update(drops).where(drops.c.id == bindparam("row_id"))
                            .values(sando_allowed=bindparam("allowed")),
                            updates,
                        )
                        changed += len(updates)
                    last_id = rows[-1].id
            self.snapshots = snapshots
            self.matcher = matcher
            self.initialized = True
        logger.info(
            "Sando refresh endpoints=%s cached=%s rules=%s events_reclassified=%s",
            len(self.urls), len(snapshots), len(matcher.keys), changed,
        )


def _run(sync: SandoSync, stop: Event) -> None:
    while not stop.wait(REFRESH_INTERVAL_SECONDS):
        try:
            sync.refresh()
        except (SQLAlchemyError, ValueError):
            logger.exception("Sando classification refresh failed; retrying in ten minutes")


@contextmanager
def sando_worker(sync: SandoSync) -> Iterator[None]:
    sync.refresh()
    stop = Event()
    worker = Thread(target=_run, args=(sync, stop), name="sando-refresh", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
