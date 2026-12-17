"""Application configuration loaded from environment variables and .env files."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Any, Final, Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _BACKEND_DIR.parent
_DEFAULT_ENV_FILES: Final[tuple[Path, Path]] = (_REPO_ROOT / ".env", _BACKEND_DIR / ".env")

EnvName = Literal["dev", "prod"]
AppMode = Literal["demo", "self_hosted"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

DEFAULT_DATABASE_URL: Final[str] = (
    "postgresql+psycopg://postgres:postgres@localhost:5432/invest_kongming"
)
_COOKIE_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:3000",
    "http://localhost:5173",
    "http://localhost:8000",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:8000",
)


def _validate_origin(origin: str) -> str:
    if origin == "*":
        raise ValueError("CORS_ORIGINS cannot contain wildcard '*' when allow_credentials=True")
    parsed = urlsplit(origin)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path != ""
        or parsed.query != ""
        or parsed.fragment != ""
    ):
        raise ValueError(
            f"Invalid CORS origin {origin!r}: expected 'http(s)://host[:port]' "
            "without path, query, or trailing slash"
        )
    return origin


def _normalize_postgres_url(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("DATABASE_URL must be a string")
    raw = value.strip()
    if not raw:
        raise ValueError("DATABASE_URL must not be empty")

    if raw.startswith("postgres://"):
        raw = "postgresql+psycopg://" + raw.removeprefix("postgres://")
    elif raw.startswith("postgresql://"):
        raw = "postgresql+psycopg://" + raw.removeprefix("postgresql://")
    elif not raw.startswith("postgresql+psycopg://"):
        raise ValueError(
            "DATABASE_URL must use a PostgreSQL scheme "
            "('postgresql://', 'postgres://', or 'postgresql+psycopg://')"
        )

    parsed = urlsplit(raw)
    query_params = parse_qs(parsed.query)
    has_socket_host = bool(query_params.get("host") and query_params["host"][0].strip())
    db_name = parsed.path.lstrip("/")
    if not db_name:
        raise ValueError("DATABASE_URL must specify a database name")
    if parsed.hostname is None and not has_socket_host:
        raise ValueError("DATABASE_URL must specify a host or Unix socket 'host' query parameter")
    return raw


class Settings(BaseSettings):
    """Validated runtime settings for Invest Kongming backend."""

    model_config = SettingsConfigDict(
        env_file=_DEFAULT_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        populate_by_name=True,
    )

    env: EnvName = Field(
        default="dev",
        validation_alias=AliasChoices("ENV", "KONGMING_ENV"),
    )
    app_mode: AppMode = Field(
        default="self_hosted",
        validation_alias=AliasChoices("APP_MODE", "KONGMING_APP_MODE"),
    )
    log_level: LogLevel = Field(
        default="INFO",
        validation_alias=AliasChoices("LOG_LEVEL", "KONGMING_LOG_LEVEL"),
    )
    database_url: str = Field(
        default=DEFAULT_DATABASE_URL,
        validation_alias=AliasChoices("DATABASE_URL", "KONGMING_DATABASE_URL"),
    )
    db_pool_size: int = Field(
        default=5,
        ge=1,
        le=100,
        validation_alias=AliasChoices("DB_POOL_SIZE", "KONGMING_DB_POOL_SIZE"),
    )
    db_max_overflow: int = Field(
        default=10,
        ge=0,
        le=100,
        validation_alias=AliasChoices("DB_MAX_OVERFLOW", "KONGMING_DB_MAX_OVERFLOW"),
    )
    db_pool_timeout: int = Field(
        default=30,
        ge=1,
        le=300,
        validation_alias=AliasChoices("DB_POOL_TIMEOUT", "KONGMING_DB_POOL_TIMEOUT"),
    )
    db_echo: bool = Field(
        default=False,
        validation_alias=AliasChoices("DB_ECHO", "KONGMING_DB_ECHO"),
    )
    demo_session_ttl_hours: int = Field(
        default=24,
        ge=1,
        le=720,
        validation_alias=AliasChoices("DEMO_SESSION_TTL_HOURS", "KONGMING_DEMO_SESSION_TTL_HOURS"),
    )
    demo_cookie_name: str = Field(
        default="kongming_demo_session",
        validation_alias=AliasChoices("DEMO_COOKIE_NAME", "KONGMING_DEMO_COOKIE_NAME"),
    )
    demo_max_active_sessions: int = Field(
        default=500,
        ge=1,
        le=100000,
        validation_alias=AliasChoices(
            "DEMO_MAX_ACTIVE_SESSIONS", "KONGMING_DEMO_MAX_ACTIVE_SESSIONS"
        ),
    )
    demo_max_symbols_per_session: int = Field(
        default=20,
        ge=1,
        le=1000,
        validation_alias=AliasChoices(
            "DEMO_MAX_SYMBOLS_PER_SESSION", "KONGMING_DEMO_MAX_SYMBOLS_PER_SESSION"
        ),
    )
    demo_max_lots_per_symbol: int = Field(
        default=100,
        ge=1,
        le=10000,
        validation_alias=AliasChoices(
            "DEMO_MAX_LOTS_PER_SYMBOL", "KONGMING_DEMO_MAX_LOTS_PER_SYMBOL"
        ),
    )
    demo_max_orders_per_session: int = Field(
        default=200,
        ge=1,
        le=10000,
        validation_alias=AliasChoices(
            "DEMO_MAX_ORDERS_PER_SESSION", "KONGMING_DEMO_MAX_ORDERS_PER_SESSION"
        ),
    )
    rate_limit_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("RATE_LIMIT_ENABLED", "KONGMING_RATE_LIMIT_ENABLED"),
    )
    rate_limit_window_seconds: int = Field(
        default=60,
        ge=1,
        le=3600,
        validation_alias=AliasChoices(
            "RATE_LIMIT_WINDOW_SECONDS", "KONGMING_RATE_LIMIT_WINDOW_SECONDS"
        ),
    )
    rate_limit_api_per_window: int = Field(
        default=120,
        ge=1,
        le=100000,
        validation_alias=AliasChoices(
            "RATE_LIMIT_API_PER_WINDOW", "KONGMING_RATE_LIMIT_API_PER_WINDOW"
        ),
    )
    rate_limit_demo_session_per_window: int = Field(
        default=10,
        ge=1,
        le=10000,
        validation_alias=AliasChoices(
            "RATE_LIMIT_DEMO_SESSION_PER_WINDOW", "KONGMING_RATE_LIMIT_DEMO_SESSION_PER_WINDOW"
        ),
    )
    rate_limit_market_per_window: int = Field(
        default=10,
        ge=1,
        le=10000,
        validation_alias=AliasChoices(
            "RATE_LIMIT_MARKET_PER_WINDOW", "KONGMING_RATE_LIMIT_MARKET_PER_WINDOW"
        ),
    )
    rate_limit_market_per_day: int = Field(
        default=20,
        ge=1,
        le=100000,
        validation_alias=AliasChoices(
            "RATE_LIMIT_MARKET_PER_DAY", "KONGMING_RATE_LIMIT_MARKET_PER_DAY"
        ),
    )
    market_upstream_cooldown_seconds: int = Field(
        default=180,
        ge=0,
        le=86400,
        validation_alias=AliasChoices(
            "MARKET_UPSTREAM_COOLDOWN_SECONDS", "KONGMING_MARKET_UPSTREAM_COOLDOWN_SECONDS"
        ),
    )
    cors_origins: Annotated[tuple[str, ...], NoDecode] = Field(
        default=(),
        validation_alias=AliasChoices("CORS_ORIGINS", "KONGMING_CORS_ORIGINS"),
    )
    static_dir: Path | None = Field(
        default=None,
        validation_alias=AliasChoices("STATIC_DIR", "KONGMING_STATIC_DIR"),
    )

    @field_validator("env", "app_mode", mode="before")
    @classmethod
    def _normalize_lowercase_literal(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("database_url", mode="before")
    @classmethod
    def _validate_database_url(cls, value: Any) -> str:
        return _normalize_postgres_url(value)

    @field_validator("demo_cookie_name", mode="before")
    @classmethod
    def _validate_demo_cookie_name(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("DEMO_COOKIE_NAME must be a string")
        stripped = value.strip()
        if not _COOKIE_NAME_RE.match(stripped):
            raise ValueError(
                "DEMO_COOKIE_NAME must be 1-64 characters of letters, digits, '_' or '-'"
            )
        return stripped

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("static_dir", mode="before")
    @classmethod
    def _normalize_static_dir(cls, value: Any) -> Path | None:
        if value is None:
            return None
        if isinstance(value, Path):
            return value
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            return Path(stripped)
        raise ValueError("STATIC_DIR must be a path string or Path")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> tuple[str, ...]:
        items: list[str]
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return ()
            if raw.startswith("["):
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSON in CORS_ORIGINS: {exc.msg}") from exc
                if not isinstance(parsed, list) or not all(
                    isinstance(item, str) for item in parsed
                ):
                    raise ValueError("CORS_ORIGINS JSON must be a list of origin strings")
                items = [item.strip() for item in parsed if item.strip()]
                if not items and parsed:
                    raise ValueError("CORS_ORIGINS JSON list cannot contain only blank strings")
            else:
                items = [part.strip() for part in raw.split(",") if part.strip()]
                if not items:
                    raise ValueError("CORS_ORIGINS must contain valid origins or be empty")
        elif isinstance(value, (list, tuple, set)):
            if not all(isinstance(item, str) for item in value):
                raise ValueError("CORS_ORIGINS elements must be strings")
            items = [item.strip() for item in value if item.strip()]
            if not items and value:
                raise ValueError("CORS_ORIGINS sequence cannot contain only blank strings")
        else:
            raise ValueError("CORS_ORIGINS must be a comma-separated string or sequence of origins")

        return tuple(_validate_origin(origin) for origin in items)

    @model_validator(mode="after")
    def _apply_env_defaults(self) -> Settings:
        if "cors_origins" not in self.model_fields_set and self.env == "dev":
            object.__setattr__(self, "cors_origins", DEFAULT_CORS_ORIGINS)
        return self

    @classmethod
    def from_env(
        cls,
        *,
        env_file: Path | str | tuple[Path | str, ...] | None = _DEFAULT_ENV_FILES,
    ) -> Settings:
        """Load and validate settings from environment variables and optional .env file(s)."""
        return cls(_env_file=env_file)  # type: ignore[call-arg]
