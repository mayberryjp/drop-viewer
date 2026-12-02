from typing import Any

from sqlalchemy import Engine, and_, case, func, or_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.sql.elements import ColumnElement

from drop_viewer.db import drops
from drop_viewer.schemas import DropBatch, timestamp_key


def save_batch(engine: Engine, batch: DropBatch, received_at: str) -> None:
    with engine.begin() as connection:
        for event in batch.events:
            payload = event.model_dump(exclude_unset=True)
            connection.execute(
                insert(drops)
                .values(
                    event_id=event.event_id,
                    timestamp_key=timestamp_key(event.timestamp),
                    received_at=received_at,
                    hostname=event.hostname,
                    interface=event.interface,
                    action=event.action,
                    direction=event.direction,
                    reason=event.reason,
                    source_ip=event.source.ip,
                    destination_ip=event.destination.ip,
                    rule_id=event.rule_id,
                    protocol=event.protocol,
                    payload=payload,
                )
                .on_conflict_do_nothing(index_elements=["event_id"])
            )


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
) -> dict[str, Any]:
    clauses: list[ColumnElement[bool]] = []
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
        select(drops.c.payload, drops.c.received_at).where(condition).order_by(drops.c.id.desc())
    )
    if limit is not None:
        query = query.limit(limit)
    if offset:
        query = query.offset(offset)
    if aggregate:
        source_port = drops.c.payload["source"]["port"].as_integer()
        destination_port = drops.c.payload["destination"]["port"].as_integer()
        reverse = source_port < destination_port
        client_ip = case(
            (reverse, drops.c.destination_ip), else_=drops.c.source_ip
        ).label("client_ip")
        server_ip = case(
            (reverse, drops.c.source_ip), else_=drops.c.destination_ip
        ).label("server_ip")
        server_port = case(
            (reverse, source_port), else_=destination_port
        ).label("server_port")
        dimensions = [
            drops.c.hostname, drops.c.interface, drops.c.action, drops.c.reason,
            drops.c.rule_id, drops.c.protocol, drops.c.payload["ip_version"].as_integer(),
            client_ip, server_ip, server_port,
        ]
        patterns = (
            select(
                *dimensions,
                func.count().label("count"),
                func.min(drops.c.timestamp_key).label("first_seen"),
                func.max(drops.c.timestamp_key).label("last_seen"),
                func.max(drops.c.id).label("sample_id"),
            )
            .where(condition)
            .group_by(*dimensions)
            .subquery()
        )
        ordering = (
            [patterns.c.count.desc(), patterns.c.last_seen.desc()]
            if sort == "count"
            else [patterns.c.last_seen.desc(), patterns.c.count.desc()]
        )
        pattern_query = (
            select(
                patterns.c.client_ip, patterns.c.server_ip, patterns.c.server_port,
                patterns.c.count, patterns.c.first_seen, patterns.c.last_seen,
                drops.c.payload, drops.c.received_at,
            )
            .join(drops, drops.c.id == patterns.c.sample_id)
            .order_by(*ordering, patterns.c.sample_id.desc())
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
                    "count": row["count"],
                    "first_seen": row["first_seen"],
                    "last_seen": row["last_seen"],
                    "sample": {**row["payload"], "received_at": row["received_at"]},
                }
                for row in connection.execute(pattern_query).mappings()
            ]
        else:
            total = summary["total"]
            items = [
                {**row.payload, "received_at": row.received_at}
                for row in connection.execute(query)
            ]
    return {"status": "ok", "items": items, "summary": dict(summary), "total": total}
