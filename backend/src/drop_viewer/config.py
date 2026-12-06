from ipaddress import ip_address
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        populate_by_name=True, extra="ignore", hide_input_in_errors=True
    )

    ingest_token: SecretStr = Field(validation_alias="INGEST_TOKEN")
    database_url: str = Field(default="sqlite:///drops.db", validation_alias="DATABASE_URL")
    api_listen_address: str = Field(default="127.0.0.1", validation_alias="API_LISTEN_ADDRESS")
    api_port: int = Field(default=8000, ge=1, le=65535, validation_alias="API_PORT")
    max_body_bytes: int = Field(
        default=2_097_152, ge=1024, le=16_777_216, validation_alias="MAX_BODY_BYTES"
    )
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    sando_urls: str = Field(default="", validation_alias="SANDO_URLS")
    trusted_management_hosts: str = Field(default="", validation_alias="TRUSTED_MANAGEMENT_HOSTS")

    @field_validator("trusted_management_hosts")
    @classmethod
    def validate_management_hosts(cls, value: str) -> str:
        if not value.strip():
            return ""
        hosts = []
        for item in value.split(","):
            host = item.strip()
            if not host or "%" in host:
                raise ValueError("TRUSTED_MANAGEMENT_HOSTS must be comma-separated IP addresses")
            normalized = str(ip_address(host))
            if normalized not in hosts:
                hosts.append(normalized)
        return ",".join(hosts)

    @field_validator("sando_urls")
    @classmethod
    def validate_sando_urls(cls, value: str) -> str:
        urls = []
        for item in value.split(","):
            url = item.strip().rstrip("/")
            if not url:
                if value.strip():
                    raise ValueError("SANDO_URLS must be comma-separated HTTP(S) origins")
                continue
            parsed = urlsplit(url)
            if (
                parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path or parsed.query or parsed.fragment
                or (parsed.port is not None and not 1 <= parsed.port <= 65535)
            ):
                raise ValueError("SANDO_URLS must be comma-separated HTTP(S) origins")
            if url not in urls:
                urls.append(url)
        return ",".join(urls)

    @field_validator("ingest_token")
    @classmethod
    def validate_token(cls, value: SecretStr) -> SecretStr:
        token = value.get_secret_value()
        if not token or token.strip() != token or not token.isascii():
            raise ValueError("INGEST_TOKEN must be nonempty ASCII without outer spaces")
        return value

    @field_validator("database_url")
    @classmethod
    def validate_database(cls, value: str) -> str:
        if not value.startswith("sqlite:///") or value == "sqlite:///:memory:":
            raise ValueError("DATABASE_URL must reference a file-backed SQLite database")
        return value
