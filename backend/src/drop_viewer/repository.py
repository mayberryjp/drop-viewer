from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine, Integer, and_, case, delete, func, literal, or_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.sql.elements import ColumnElement

from drop_viewer.db import arrival_time, arrival_time_key, drops, hidden_patterns, pattern_notes
from drop_viewer.schemas import DropBatch, DropEvent, local_timestamp, timestamp_key


def pattern_dimensions() -> list[ColumnElement[Any]]:
    return [drops.c.client_ip, drops.c.server_ip, drops.c.server_port]


def pattern_key() -> ColumnElement[str]:
    # JSON keeps null endpoints and port zero distinct in a non-null key.
    return func.json_array(*pattern_dimensions())


def save_pattern_notes(engine: Engine, sample_event_id: str, notes: str) -> bool:
    statement = insert(pattern_notes).from_select(
        ["pattern_key", "notes"],
        select(pattern_key(), literal(notes)).where(drops.c.event_id == sample_event_id),
    ).on_conflict_do_update(
        index_elements=["pattern_key"], set_={"notes": notes},
    )
    with engine.begin() as connection:
        return connection.execute(statement).rowcount > 0


def pattern_is_hidden(dimensions: list[ColumnElement[Any]]) -> ColumnElement[bool]:
    return select(1).select_from(hidden_patterns).where(
        and_(*[
            dimension.is_not_distinct_from(hidden_patterns.c[dimension.name])
            for dimension in dimensions
        ])
    ).exists()


def set_patterns_hidden(engine: Engine, sample_event_ids: list[str], hidden: bool) -> int:
    dimensions = pattern_dimensions()
    selected = (
        select(*dimensions)
        .where(drops.c.event_id.in_(sample_event_ids))
        .distinct()
        .subquery()
    )
    with engine.begin() as connection:
        if hidden:
            result = connection.execute(
                insert(hidden_patterns).from_select(
                    ["client_ip", "server_ip", "server_port"],
                    select(selected).where(~pattern_is_hidden(list(selected.c))),
                )
            )
        else:
            matching = select(1).select_from(selected).where(
                and_(*[
                    selected.c[name].is_not_distinct_from(hidden_patterns.c[name])
                    for name in ("client_ip", "server_ip", "server_port")
                ])
            ).correlate(hidden_patterns)
            result = connection.execute(delete(hidden_patterns).where(matching.exists()))
        return result.rowcount


def save_batch(
    engine: Engine, batch: DropBatch, received_at: str,
    sando_matches: Callable[[DropEvent], bool] | None = None,
    management_matches: Callable[[DropEvent], bool] | None = None,
) -> None:
    received_at_key = arrival_time_key(received_at)
    with engine.begin() as connection:
        for event in batch.events:
            payload = event.model_dump(exclude_unset=True)
            connection.execute(
                insert(drops)
                .values(
                    event_id=event.event_id,
                    timestamp_key=timestamp_key(event.timestamp),
                    received_at=received_at,
                    received_at_key=received_at_key,
                    hostname=event.hostname,
                    interface=event.interface,
                    action=event.action,
                    direction=event.direction,
                    reason=event.reason,
                    source_ip=event.source.ip,
                    destination_ip=event.destination.ip,
                    rule_id=event.rule_id,
                    protocol=event.protocol,
                    sando_allowed=sando_matches(event) if sando_matches is not None else False,
                    management_closing=(
                        management_matches(event) if management_matches is not None else False
                    ),
                    payload=payload,
                )
                .on_conflict_do_nothing(index_elements=["event_id"])
            )


def purge_expired(engine: Engine, cutoff: str) -> tuple[int, int, int]:
    remaining_hidden = select(1).select_from(drops).where(
        and_(*[
            dimension.is_not_distinct_from(hidden_patterns.c[dimension.name])
            for dimension in pattern_dimensions()
        ])
    ).correlate(hidden_patterns).exists()
    remaining_notes = select(1).select_from(drops).where(
        pattern_key() == pattern_notes.c.pattern_key,
    ).correlate(pattern_notes).exists()
    with engine.begin() as connection:
        events_deleted = connection.execute(
            delete(drops).where(drops.c.received_at_key < arrival_time_key(cutoff)),
        ).rowcount
        hidden_deleted = connection.execute(
            delete(hidden_patterns).where(~remaining_hidden),
        ).rowcount
        notes_deleted = connection.execute(
            delete(pattern_notes).where(~remaining_notes),
        ).rowcount
    return events_deleted, hidden_deleted, notes_deleted


def list_drops(
    engine: Engine,
    *,
    limit: int | None = None,
    offset: int = 0,
    search: str = "",
    action: str | None = None,
    direction: str | None = None,
    reason: str | None = None,
    hostname: str | None = None,
    protocol: int | None = None,
    since: str | None = None,
    until: str | None = None,
    aggregate: bool = False,
    sort: str = "count",
    sort_direction: str = "desc",
    include_hidden: bool = False,
    include_sando_allowed: bool = False,
) -> dict[str, Any]:
    clauses: list[ColumnElement[bool]] = []
    hidden = pattern_is_hidden(pattern_dimensions())
    if not include_hidden:
        clauses.append(~hidden)
    if not include_sando_allowed:
        clauses.append(drops.c.sando_allowed.is_(False))
    if aggregate:
        clauses.append(drops.c.management_closing.is_(False))
    for column, value in (
        (drops.c.action, action),
        (drops.c.direction, direction),
        (drops.c.reason, reason),
        (drops.c.hostname, hostname),
        (drops.c.protocol, protocol),
    ):
        if value is not None:
            clauses.append(column == value)
    if search:
        clauses.append(
            or_(
                *[
                    column.contains(search, autoescape=True)
                    for column in (
                        drops.c.hostname,
                        drops.c.interface,
                        drops.c.source_ip,
                        drops.c.destination_ip,
                        drops.c.rule_id,
                        drops.c.event_id,
                    )
                ]
            )
        )
    if since is not None:
        clauses.append(drops.c.timestamp_key >= timestamp_key(since))
    if until is not None:
        clauses.append(drops.c.timestamp_key <= timestamp_key(until))
    condition = and_(True, *clauses)
    query = (
        select(drops.c.payload, drops.c.received_at, drops.c.sando_allowed)
        .where(condition).order_by(drops.c.id.desc())
    )
    if limit is not None:
        query = query.limit(limit)
    if offset:
        query = query.offset(offset)
    if aggregate:
        dimensions = pattern_dimensions()
        patterns = (
            select(
                *dimensions,
                func.count().label("count"),
                func.min(drops.c.timestamp_key).label("first_seen"),
                func.max(drops.c.timestamp_key).label("last_seen"),
                func.max(drops.c.id).label("sample_id"),
                func.min(drops.c.sando_allowed.cast(Integer)).label("sando_allowed"),
            )
            .where(condition)
            .group_by(*dimensions)
            .subquery()
        )
        sort_columns = {
            "count": patterns.c.count,
            "first_seen": patterns.c.first_seen,
            "last_seen": patterns.c.last_seen,
            "client_ip": patterns.c.client_ip,
            "server_ip": patterns.c.server_ip,
            "server_port": patterns.c.server_port,
            "hostname": drops.c.hostname,
            "action": drops.c.action,
            "protocol": drops.c.protocol,
            "rule_id": drops.c.rule_id,
        }
        sort_column = sort_columns[sort]
        primary_order = sort_column.asc() if sort_direction == "asc" else sort_column.desc()
        pattern_query = (
            select(
                patterns.c.client_ip, patterns.c.server_ip, patterns.c.server_port,
                patterns.c.count, patterns.c.first_seen, patterns.c.last_seen,
                patterns.c.sando_allowed,
                drops.c.payload, drops.c.received_at,
                drops.c.sando_allowed.label("sample_sando_allowed"),
                hidden.label("hidden"),
                func.coalesce(pattern_notes.c.notes, "").label("notes"),
            )
            .select_from(patterns)
            .join(drops, drops.c.id == patterns.c.sample_id)
            .outerjoin(pattern_notes, pattern_notes.c.pattern_key == pattern_key())
            .order_by(
                primary_order, patterns.c.count.desc(), patterns.c.last_seen.desc(),
                patterns.c.sample_id.desc(),
            )
        )
        if limit is not None:
            pattern_query = pattern_query.limit(limit)
        if offset:
            pattern_query = pattern_query.offset(offset)
    with engine.connect() as connection, connection.begin():
        summary = (
            connection.execute(
                select(
                    func.count().label("total"),
                    func.count(case((drops.c.action == "DROP", 1))).label("dropped"),
                    func.count(case((drops.c.action == "WOULD_DROP", 1))).label("would_drop"),
                    func.count(func.distinct(drops.c.hostname)).label("hosts"),
                ).where(condition)
            )
            .mappings()
            .one()
        )
        if aggregate:
            total = connection.execute(select(func.count()).select_from(patterns)).scalar_one()
            items = [
                {
                    "client_ip": row["client_ip"],
                    "server_ip": row["server_ip"],
                    "server_port": row["server_port"],
                    "hidden": row["hidden"],
                    "notes": row["notes"],
                    "sando_allowed": bool(row["sando_allowed"]),
                    "count": row["count"],
                    "first_seen": local_timestamp(row["first_seen"]),
                    "last_seen": local_timestamp(row["last_seen"]),
                    "sample": {
                        **row["payload"], "received_at": row["received_at"],
                        "timestamp_local": local_timestamp(row["payload"]["timestamp"]),
                        "sando_allowed": row["sample_sando_allowed"],
                    },
                }
                for row in connection.execute(pattern_query).mappings()
            ]
        else:
            total = summary["total"]
            items = [
                {
                    **row.payload, "received_at": row.received_at,
                    "timestamp_local": local_timestamp(row.payload["timestamp"]),
                    "sando_allowed": row.sando_allowed,
                }
                for row in connection.execute(query)
            ]
    return {
        "status": "ok", "items": items, "summary": dict(summary), "total": total,
        "server_time": arrival_time(),
    }
