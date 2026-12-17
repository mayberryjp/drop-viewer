import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from ipaddress import ip_address
from itertools import product
from threading import Event, Lock, RLock, Thread
from time import monotonic
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, BeforeValidator, ConfigDict, TypeAdapter, field_validator
from sqlalchemy import Engine, and_, bindparam, delete, func, literal, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.elements import ColumnElement

from drop_viewer.db import arrival_time, drops, sando_localhosts, sando_snapshots, sando_status
from drop_viewer.schemas import DropEvent

logger = logging.getLogger(__name__)
REFRESH_INTERVAL_SECONDS = 60
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
HISTORY_BATCH_SIZE = 1000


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


class LocalHost(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)
    ip_address: str | None = None
    ip6_address: str | None = None
    local_description: str | None = None

    @field_validator("ip_address", "ip6_address")
    @classmethod
    def validate_address(cls, value: str | None) -> str | None:
        return str(ip_address(value)) if value else None


HOSTS = TypeAdapter(list[LocalHost])


@dataclass(frozen=True)
class Snapshot:
    etag: str | None
    rules: tuple[IgnoreRule, ...]


@dataclass(frozen=True)
class HostSnapshot:
    etag: str | None
    hosts: tuple[LocalHost, ...]


@dataclass(frozen=True)
class EndpointStatus:
    url: str
    last_attempt: str | None = None
    last_sync: str | None = None
    entry_count: int = 0
    error: str | None = None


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


def _history_candidates(previous: Matcher, current: Matcher) -> ColumnElement[bool]:
    added = current.keys - previous.keys
    removed = previous.keys - current.keys
    changed = added | removed

    def field(column: ColumnElement[Any], index: int) -> ColumnElement[bool]:
        values = {key[index] for key in changed}
        # Bound SQL parameters; broad filters are safe because Matcher checks candidates.
        if "*" in values or len(values) > 100:
            return literal(True)
        condition: ColumnElement[bool] = column.in_(values)
        if index < 2 and any(isinstance(value, str) and ":" in value for value in values):
            # Stored IPv6 spelling is preserved, so equality cannot exclude other spellings.
            condition = or_(condition, column.contains(":"))
        return condition

    condition = or_(*[
        and_(
            field(source, 0), field(destination, 1), field(port, 2),
            field(drops.c.protocol, 3),
        )
        for source, destination, port in (
            (
                drops.c.source_ip, drops.c.destination_ip,
                drops.c.payload["destination"]["port"].as_integer(),
            ),
            (
                drops.c.destination_ip, drops.c.source_ip,
                drops.c.payload["source"]["port"].as_integer(),
            ),
        )
    ])
    if not removed:
        return and_(drops.c.sando_allowed.is_(False), condition)
    if not added:
        return and_(drops.c.sando_allowed.is_(True), condition)
    return condition


def _fetch_json(url: str, path: str, etag: str | None) -> tuple[str | None, bytes | None]:
    parsed = urlsplit(url)
    connection_class = HTTPSConnection if parsed.scheme == "https" else HTTPConnection
    connection = connection_class(parsed.hostname or "", port=parsed.port, timeout=60)
    headers = {"Accept": "application/json"}
    if etag is not None:
        headers["If-None-Match"] = etag
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        if response.status == 304 and etag is not None:
            return etag, None
        if response.status != 200:
            raise ValueError(f"Sando returned HTTP {response.status}")
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError(f"Sando {path} exceeds response size limit")
        return response.getheader("ETag"), body
    finally:
        connection.close()


def fetch_snapshot(url: str, previous: Snapshot | None) -> Snapshot:
    etag, body = _fetch_json(url, "/api/ignorelist", previous.etag if previous else None)
    if body is None and previous is not None:
        return previous
    if body is None:
        raise ValueError("Sando returned 304 without a cached ignore list")
    return Snapshot(etag, tuple(RULES.validate_json(body)))


def fetch_hosts(url: str, previous: HostSnapshot | None) -> HostSnapshot:
    etag, body = _fetch_json(url, "/api/localhosts", previous.etag if previous else None)
    if body is None and previous is not None:
        return previous
    if body is None:
        raise ValueError("Sando returned 304 without cached hosts")
    return HostSnapshot(etag, tuple(HOSTS.validate_json(body)))


class SandoSync:
    def __init__(
        self, engine: Engine, urls: str, trusted_management_hosts: str = "",
    ) -> None:
        self.engine = engine
        self.urls = tuple(urls.split(",")) if urls else ()
        self.management_hosts = (
            frozenset(trusted_management_hosts.split(","))
            if trusted_management_hosts else frozenset()
        )
        self.lock = RLock()
        self.refresh_lock = Lock()
        with engine.connect() as connection:
            self.snapshots = {
                row.url: Snapshot(row.etag, tuple(RULES.validate_python(row.rules)))
                for row in connection.execute(select(sando_snapshots))
                if row.url in self.urls
            }
            stored_status = {
                row.url: EndpointStatus(
                    row.url, row.last_attempt, row.last_sync, row.entry_count, row.error,
                )
                for row in connection.execute(select(sando_status))
            }
            host_rows = connection.execute(select(sando_localhosts)).all()
            self.host_snapshots = {
                row.url: HostSnapshot(row.etag, tuple(HOSTS.validate_python(row.hosts)))
                for row in host_rows
                if row.url in self.urls and row.hosts is not None
            }
            stored_host_status = {
                row.url: EndpointStatus(
                    row.url, row.last_attempt, row.last_sync, row.entry_count, row.error,
                )
                for row in host_rows
            }
        self.host_statuses = {
            url: stored_host_status.get(url, EndpointStatus(url)) for url in self.urls
        }
        self.descriptions = self._descriptions(self.host_snapshots)
        self.statuses = {
            url: stored_status.get(
                url, EndpointStatus(
                    url, entry_count=len(self.snapshots[url].rules) if url in self.snapshots else 0,
                ),
            )
            for url in self.urls
        }
        self.matcher = self._matcher(self.snapshots)
        self.initialized = False
        self.reclassifying = False
        self.reclassification_error: str | None = None

    @staticmethod
    def _matcher(snapshots: dict[str, Snapshot]) -> Matcher:
        return Matcher(rule for snapshot in snapshots.values() for rule in snapshot.rules)

    def _descriptions(self, snapshots: dict[str, HostSnapshot]) -> dict[str, str]:
        descriptions: dict[str, str] = {}
        # Configured URL order determines precedence when instances disagree.
        for url in self.urls:
            snapshot = snapshots.get(url)
            if snapshot is None:
                continue
            for host in snapshot.hosts:
                if host.local_description and host.local_description.strip():
                    for address in (host.ip_address, host.ip6_address):
                        if address:
                            descriptions.setdefault(address, host.local_description.strip())
        return descriptions

    def enrich(self, result: dict[str, Any], *, aggregate: bool) -> dict[str, Any]:
        with self.lock:
            descriptions = self.descriptions

        def description(address: str | None) -> str | None:
            return descriptions.get(str(ip_address(address))) if address else None

        for item in result["items"]:
            event = item["sample"] if aggregate else item
            for endpoint in ("source", "destination"):
                name = description(event[endpoint]["ip"])
                if name is not None:
                    event[endpoint] = {**event[endpoint], "local_description": name}
            if aggregate:
                item["client_description"] = description(item["client_ip"])
                item["server_description"] = description(item["server_ip"])
        return result

    def refresh(self) -> None:
        with self.refresh_lock:
            self._refresh()

    def management_matches(self, event: DropEvent) -> bool:
        return (
            event.protocol == 6
            and ("FIN" in event.tcp_flags or "RST" in event.tcp_flags)
            and event.destination.ip is not None
            and str(ip_address(event.destination.ip)) in self.management_hosts
        )

    def status(self) -> dict[str, Any]:
        with self.lock:
            return {
                "status": "ok",
                "items": [
                    {
                        **asdict(self.statuses[url]), "cached": url in self.snapshots,
                        "localhosts": {
                            **asdict(self.host_statuses[url]),
                            "cached": url in self.host_snapshots,
                        },
                    }
                    for url in self.urls
                ],
                "refresh_interval_seconds": REFRESH_INTERVAL_SECONDS,
                "reclassifying": self.reclassifying,
                "reclassification_error": self.reclassification_error,
                "server_time": arrival_time(),
            }

    def _refresh(self) -> None:
        snapshots = dict(self.snapshots)
        statuses = dict(self.statuses)
        host_snapshots = dict(self.host_snapshots)
        host_statuses = dict(self.host_statuses)
        for url in self.urls:
            attempted = arrival_time()
            try:
                snapshots[url] = fetch_snapshot(url, snapshots.get(url))
                statuses[url] = EndpointStatus(
                    url, attempted, arrival_time(), len(snapshots[url].rules),
                )
            except (OSError, HTTPException, ValueError) as exc:
                statuses[url] = replace(
                    statuses[url], last_attempt=attempted, error=str(exc),
                )
                logger.exception(
                    "Sando refresh failed url=%s; retaining last successful list "
                    "(cached=%s); retrying in one minute",
                    url, url in snapshots,
                )
            host_attempted = arrival_time()
            try:
                host_snapshots[url] = fetch_hosts(url, host_snapshots.get(url))
                host_statuses[url] = EndpointStatus(
                    url, host_attempted, arrival_time(), len(host_snapshots[url].hosts),
                )
            except (OSError, HTTPException, ValueError) as exc:
                host_statuses[url] = replace(
                    host_statuses[url], last_attempt=host_attempted, error=str(exc),
                )
                logger.exception(
                    "Sando localhost refresh failed url=%s; retaining last successful hosts "
                    "(cached=%s); retrying in one minute",
                    url, url in host_snapshots,
                )
        matcher = self._matcher(snapshots)
        with self.lock:
            reclassify = not self.initialized or matcher.keys != self.matcher.keys
            history_filter = (
                _history_candidates(self.matcher, matcher) if self.initialized else None
            )
            with self.engine.begin() as connection:
                connection.execute(
                    delete(sando_snapshots).where(sando_snapshots.c.url.not_in(self.urls)),
                )
                connection.execute(
                    delete(sando_status).where(sando_status.c.url.not_in(self.urls)),
                )
                connection.execute(
                    delete(sando_localhosts).where(sando_localhosts.c.url.not_in(self.urls)),
                )
                for url, status in host_statuses.items():
                    snapshot = host_snapshots.get(url)
                    values = {
                        **asdict(status),
                        "etag": snapshot.etag if snapshot else None,
                        "hosts": [host.model_dump() for host in snapshot.hosts]
                        if snapshot else None,
                    }
                    updates = {key: value for key, value in values.items() if key != "url"}
                    if snapshot == self.host_snapshots.get(url):
                        updates.pop("etag")
                        updates.pop("hosts")
                    connection.execute(
                        insert(sando_localhosts).values(**values).on_conflict_do_update(
                            index_elements=["url"],
                            set_=updates,
                        ),
                    )
                for url, snapshot in snapshots.items():
                    if snapshot == self.snapshots.get(url):
                        continue
                    values = {
                        "etag": snapshot.etag,
                        "rules": [rule.model_dump() for rule in snapshot.rules],
                    }
                    connection.execute(
                        insert(sando_snapshots).values(url=url, **values).on_conflict_do_update(
                            index_elements=["url"], set_=values,
                        ),
                    )
                for status in statuses.values():
                    values = asdict(status)
                    connection.execute(
                        insert(sando_status).values(**values).on_conflict_do_update(
                            index_elements=["url"],
                            set_={key: value for key, value in values.items() if key != "url"},
                        ),
                    )
                high_water = connection.execute(select(func.max(drops.c.id))).scalar_one() or 0
            self.snapshots = snapshots
            self.matcher = matcher
            self.statuses = statuses
            self.host_snapshots = host_snapshots
            self.host_statuses = host_statuses
            self.descriptions = self._descriptions(host_snapshots)
            self.reclassifying = reclassify
            self.initialized = not reclassify
            self.reclassification_error = None
        changed = 0
        try:
            if reclassify:
                changed = self._reclassify(matcher, high_water, history_filter)
        except (SQLAlchemyError, ValueError) as exc:
            with self.lock:
                self.reclassification_error = str(exc)
            logger.exception("Sando history classification failed; retrying in one minute")
            raise
        else:
            with self.lock:
                self.initialized = True
        finally:
            with self.lock:
                self.reclassifying = False
        logger.info(
            "Sando refresh endpoints=%s cached=%s rules=%s events_reclassified=%s",
            len(self.urls), len(snapshots), len(matcher.keys), changed,
        )

    def _reclassify(
        self, matcher: Matcher, high_water: int,
        history_filter: ColumnElement[bool] | None = None,
    ) -> int:
        started = monotonic()
        last_id = 0
        changed = 0
        scanned = 0
        logger.info(
            "Sando history classification started mode=%s high_water=%s",
            "incremental" if history_filter is not None else "full", high_water,
        )
        while last_id < high_water:
            query = (
                select(
                    drops.c.id, drops.c.payload, drops.c.sando_allowed,
                    drops.c.management_closing,
                )
                .where(drops.c.id > last_id, drops.c.id <= high_water)
                .order_by(drops.c.id).limit(HISTORY_BATCH_SIZE)
            )
            if history_filter is not None:
                query = query.where(history_filter)
            with self.engine.connect() as connection:
                rows = connection.execute(query).all()
            if not rows:
                break
            scanned += len(rows)
            updates = []
            for row in rows:
                event = DropEvent.model_validate(row.payload)
                allowed = matcher.matches(event)
                management_closing = self.management_matches(event)
                if allowed != row.sando_allowed or management_closing != row.management_closing:
                    updates.append({
                        "row_id": row.id, "allowed": allowed,
                        "management_closing": management_closing,
                    })
            if updates:
                with self.engine.begin() as connection:
                    connection.execute(
                        update(drops).where(drops.c.id == bindparam("row_id"))
                        .values(
                            sando_allowed=bindparam("allowed"),
                            management_closing=bindparam("management_closing"),
                        ),
                        updates,
                    )
                changed += len(updates)
            last_id = rows[-1].id
        logger.info(
            "Sando history classification completed candidates_scanned=%s "
            "events_reclassified=%s duration_ms=%.2f",
            scanned, changed, (monotonic() - started) * 1000,
        )
        return changed


def _run(sync: SandoSync, stop: Event) -> None:
    while not stop.wait(REFRESH_INTERVAL_SECONDS):
        try:
            sync.refresh()
        except (SQLAlchemyError, ValueError):
            logger.exception("Sando classification refresh failed; retrying in one minute")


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
