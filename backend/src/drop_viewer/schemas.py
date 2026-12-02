import re
from datetime import datetime
from ipaddress import ip_address
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

Action = Literal["DROP", "WOULD_DROP"]
Direction = Literal["ingress", "egress"]
Reason = Literal[
    "default-deny",
    "rule-deny",
    "malformed",
    "unsupported-or-fragment",
    "state-table-full",
    "policy-unavailable",
]
Flag = Literal["FIN", "SYN", "RST", "PSH", "ACK", "URG", "ECE", "CWR"]
Nonempty = Annotated[str, Field(min_length=1, max_length=1024)]
TIMESTAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(?:Z|\+00:00)$")


def timestamp_key(value: str) -> str:
    match = TIMESTAMP.fullmatch(value)
    if match is None:
        raise ValueError("timestamp must be UTC RFC3339 with at most nine fractional digits")
    datetime.strptime(match[1], "%Y-%m-%dT%H:%M:%S")
    return f"{match[1]}.{(match[2] or '').ljust(9, '0')}Z"


def local_timestamp(value: str) -> str:
    key = timestamp_key(value)
    local = datetime.fromisoformat(f"{key[:19]}+00:00").astimezone().isoformat()
    # Convert whole seconds separately so datetime cannot truncate nanoseconds.
    return f"{local[:19]}.{key[20:29]}{local[19:]}"


def strict_integer(value: object) -> object:
    if type(value) is not int:
        raise ValueError("must be an integer")
    return value


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Endpoint(StrictModel):
    ip: str | None
    port: Annotated[int, Field(ge=0, le=65535)] | None

    @field_validator("ip")
    @classmethod
    def validate_ip(cls, value: str | None) -> str | None:
        if value is not None:
            if "%" in value:
                raise ValueError("scoped IPv6 addresses are not supported")
            ip_address(value)
        return value


class DropEvent(StrictModel):
    event_id: str
    timestamp: str
    hostname: Nonempty
    interface: Nonempty
    action: Action
    direction: Direction
    ip_version: Annotated[Literal[4, 6], BeforeValidator(strict_integer)] | None
    source: Endpoint
    destination: Endpoint
    protocol: Annotated[int, Field(ge=0, le=255)] | None
    tcp_flags: list[Flag] = Field(default_factory=list, max_length=8)
    packet_bytes: Annotated[int, Field(ge=0)]
    rule_id: Nonempty
    policy_generation: Annotated[int, Field(ge=0)]
    reason: Reason

    @field_validator("event_id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, value: str) -> str:
        timestamp_key(value)
        return value

    @model_validator(mode="after")
    def validate_packet(self) -> "DropEvent":
        if self.protocol != 6 and "tcp_flags" in self.model_fields_set:
            raise ValueError("tcp_flags must be omitted for non-TCP events")
        if len(set(self.tcp_flags)) != len(self.tcp_flags):
            raise ValueError("tcp_flags must not contain duplicates")
        for endpoint in (self.source, self.destination):
            if (
                endpoint.ip is not None
                and self.ip_version is not None
                and ip_address(endpoint.ip).version != self.ip_version
            ):
                raise ValueError("IP address family must match ip_version")
        return self


class DropBatch(StrictModel):
    schema_version: Annotated[Literal[1], BeforeValidator(strict_integer)]
    events: list[DropEvent] = Field(min_length=1, max_length=500)


PatternSort = Literal[
    "count", "first_seen", "last_seen", "hostname", "action", "client_ip",
    "server_ip", "server_port", "protocol", "rule_id",
]


class PatternVisibility(StrictModel):
    sample_event_ids: list[str] = Field(min_length=1, max_length=1000)
    hidden: bool

    @field_validator("sample_event_ids")
    @classmethod
    def validate_ids(cls, values: list[str]) -> list[str]:
        return [str(UUID(value)) for value in values]


class PatternNotes(StrictModel):
    sample_event_id: str
    notes: str

    @field_validator("sample_event_id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return str(UUID(value))

    @field_validator("notes")
    @classmethod
    def trim_notes(cls, value: str) -> str:
        return value.strip()
