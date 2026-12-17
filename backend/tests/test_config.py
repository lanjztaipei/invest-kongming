"""Tests for pydantic-settings configuration and .env loading."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import DEFAULT_CORS_ORIGINS, DEFAULT_DATABASE_URL, Settings

_SETTINGS_ENV_KEYS = (
    "ENV",
    "KONGMING_ENV",
    "APP_MODE",
    "KONGMING_APP_MODE",
    "LOG_LEVEL",
    "KONGMING_LOG_LEVEL",
    "DATABASE_URL",
    "KONGMING_DATABASE_URL",
    "DB_POOL_SIZE",
    "KONGMING_DB_POOL_SIZE",
    "DB_MAX_OVERFLOW",
    "KONGMING_DB_MAX_OVERFLOW",
    "DB_POOL_TIMEOUT",
    "KONGMING_DB_POOL_TIMEOUT",
    "DB_ECHO",
    "KONGMING_DB_ECHO",
    "DEMO_SESSION_TTL_HOURS",
    "KONGMING_DEMO_SESSION_TTL_HOURS",
    "DEMO_COOKIE_NAME",
    "KONGMING_DEMO_COOKIE_NAME",
    "DEMO_MAX_ACTIVE_SESSIONS",
    "KONGMING_DEMO_MAX_ACTIVE_SESSIONS",
    "DEMO_MAX_SYMBOLS_PER_SESSION",
    "KONGMING_DEMO_MAX_SYMBOLS_PER_SESSION",
    "DEMO_MAX_LOTS_PER_SYMBOL",
    "KONGMING_DEMO_MAX_LOTS_PER_SYMBOL",
    "DEMO_MAX_ORDERS_PER_SESSION",
    "KONGMING_DEMO_MAX_ORDERS_PER_SESSION",
    "RATE_LIMIT_ENABLED",
    "KONGMING_RATE_LIMIT_ENABLED",
    "RATE_LIMIT_WINDOW_SECONDS",
    "KONGMING_RATE_LIMIT_WINDOW_SECONDS",
    "RATE_LIMIT_API_PER_WINDOW",
    "KONGMING_RATE_LIMIT_API_PER_WINDOW",
    "RATE_LIMIT_DEMO_SESSION_PER_WINDOW",
    "KONGMING_RATE_LIMIT_DEMO_SESSION_PER_WINDOW",
    "RATE_LIMIT_MARKET_PER_WINDOW",
    "KONGMING_RATE_LIMIT_MARKET_PER_WINDOW",
    "RATE_LIMIT_MARKET_PER_DAY",
    "KONGMING_RATE_LIMIT_MARKET_PER_DAY",
    "MARKET_UPSTREAM_COOLDOWN_SECONDS",
    "KONGMING_MARKET_UPSTREAM_COOLDOWN_SECONDS",
    "CORS_ORIGINS",
    "KONGMING_CORS_ORIGINS",
    "STATIC_DIR",
    "KONGMING_STATIC_DIR",
)


@pytest.fixture
def clean_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _SETTINGS_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_settings_defaults_without_env_file(clean_settings_env: None) -> None:
    cfg = Settings.from_env(env_file=None)
    assert cfg.env == "dev"
    assert cfg.app_mode == "self_hosted"
    assert cfg.log_level == "INFO"
    assert cfg.database_url == DEFAULT_DATABASE_URL
    assert cfg.db_pool_size == 5
    assert cfg.db_max_overflow == 10
    assert cfg.db_pool_timeout == 30
    assert cfg.db_echo is False
    assert cfg.demo_session_ttl_hours == 24
    assert cfg.demo_cookie_name == "kongming_demo_session"
    assert cfg.demo_max_active_sessions == 500
    assert cfg.demo_max_symbols_per_session == 20
    assert cfg.demo_max_lots_per_symbol == 100
    assert cfg.demo_max_orders_per_session == 200
    assert cfg.rate_limit_enabled is True
    assert cfg.rate_limit_window_seconds == 60
    assert cfg.rate_limit_api_per_window == 120
    assert cfg.rate_limit_demo_session_per_window == 10
    assert cfg.rate_limit_market_per_window == 10
    assert cfg.rate_limit_market_per_day == 20
    assert cfg.market_upstream_cooldown_seconds == 180
    assert cfg.cors_origins == DEFAULT_CORS_ORIGINS
    assert cfg.static_dir is None


def test_settings_loads_dotenv_and_env_overrides_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clean_settings_env: None,
) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "\n".join(
            [
                "ENV=prod",
                "APP_MODE=demo",
                "LOG_LEVEL=debug",
                "DATABASE_URL=postgresql://u:p@db.local:5432/demo_db",
                "CORS_ORIGINS=https://app.example.com, http://localhost:5173",
                "UNRELATED_FRONTEND_VAR=ignored",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    cfg = Settings.from_env(env_file=dotenv)
    assert cfg.env == "prod"
    assert cfg.app_mode == "demo"
    assert cfg.log_level == "DEBUG"
    assert cfg.database_url == "postgresql+psycopg://u:p@db.local:5432/demo_db"
    assert cfg.cors_origins == ("https://app.example.com", "http://localhost:5173")

    # Process environment variable must override .env file
    monkeypatch.setenv("LOG_LEVEL", "warning")
    monkeypatch.setenv("APP_MODE", "self_hosted")
    cfg_override = Settings.from_env(env_file=dotenv)
    assert cfg_override.log_level == "WARNING"
    assert cfg_override.app_mode == "self_hosted"
    assert cfg_override.env == "prod"


def test_settings_supports_kongming_prefix_aliases_and_json_cors(
    monkeypatch: pytest.MonkeyPatch,
    clean_settings_env: None,
) -> None:
    monkeypatch.setenv("KONGMING_ENV", "PROD")
    monkeypatch.setenv("KONGMING_APP_MODE", "DEMO")
    monkeypatch.setenv("KONGMING_LOG_LEVEL", "error")
    monkeypatch.setenv("KONGMING_DATABASE_URL", "postgres://user:pw@pg.internal:5432/kongming")
    monkeypatch.setenv(
        "KONGMING_CORS_ORIGINS",
        '["https://trade.example.com", "http://127.0.0.1:5173"]',
    )

    cfg = Settings.from_env(env_file=None)
    assert cfg.env == "prod"
    assert cfg.app_mode == "demo"
    assert cfg.log_level == "ERROR"
    assert cfg.database_url == "postgresql+psycopg://user:pw@pg.internal:5432/kongming"
    assert cfg.cors_origins == ("https://trade.example.com", "http://127.0.0.1:5173")


def test_settings_is_immutable(clean_settings_env: None) -> None:
    cfg = Settings.from_env(env_file=None)
    with pytest.raises(ValidationError):
        cfg.env = "prod"


@pytest.mark.parametrize(
    ("env_var", "value"),
    [
        ("ENV", "staging"),
        ("ENV", ""),
        ("APP_MODE", "cloud"),
        ("APP_MODE", ""),
        ("LOG_LEVEL", "VERBOSE"),
        ("DATABASE_URL", ""),
        ("DATABASE_URL", "sqlite:///local.db"),
        ("DATABASE_URL", "mysql://user:pass@localhost/db"),
        ("DATABASE_URL", "postgresql://user:pass@localhost/"),
        ("DATABASE_URL", "postgresql://user:pass@/invest_kongming"),
        ("DB_POOL_SIZE", "0"),
        ("DB_MAX_OVERFLOW", "-1"),
        ("DEMO_SESSION_TTL_HOURS", "0"),
        ("DEMO_COOKIE_NAME", "bad cookie!"),
        ("DEMO_MAX_ACTIVE_SESSIONS", "0"),
        ("DEMO_MAX_SYMBOLS_PER_SESSION", "0"),
        ("DEMO_MAX_LOTS_PER_SYMBOL", "0"),
        ("DEMO_MAX_ORDERS_PER_SESSION", "0"),
        ("RATE_LIMIT_WINDOW_SECONDS", "0"),
        ("RATE_LIMIT_API_PER_WINDOW", "0"),
        ("RATE_LIMIT_DEMO_SESSION_PER_WINDOW", "0"),
        ("RATE_LIMIT_MARKET_PER_WINDOW", "0"),
        ("RATE_LIMIT_MARKET_PER_DAY", "0"),
        ("MARKET_UPSTREAM_COOLDOWN_SECONDS", "-1"),
        ("CORS_ORIGINS", ","),
        ("CORS_ORIGINS", '["  "]'),
        ("CORS_ORIGINS", "*"),
        ("CORS_ORIGINS", "http://localhost:5173,*"),
        ("CORS_ORIGINS", "localhost:5173"),
        ("CORS_ORIGINS", "ftp://localhost:5173"),
        ("CORS_ORIGINS", "http://localhost:5173/"),
        ("CORS_ORIGINS", "http://localhost:5173/api"),
        ("CORS_ORIGINS", "http://user:pass@localhost:5173"),
        ("CORS_ORIGINS", "[invalid-json"),
        ("CORS_ORIGINS", '{"not": "a-list"}'),
        ("CORS_ORIGINS", "[123]"),
    ],
)
def test_settings_rejects_invalid_env_values(
    env_var: str,
    value: str,
    monkeypatch: pytest.MonkeyPatch,
    clean_settings_env: None,
) -> None:
    monkeypatch.setenv(env_var, value)
    with pytest.raises(ValidationError):
        Settings.from_env(env_file=None)


def test_settings_database_url_normalization_and_cloud_sql_socket(
    monkeypatch: pytest.MonkeyPatch,
    clean_settings_env: None,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.internal:5432/kongming")
    cfg = Settings.from_env(env_file=None)
    assert cfg.database_url == "postgresql+psycopg://user:pass@db.internal:5432/kongming"

    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@db.internal/kongming")
    cfg_pg = Settings.from_env(env_file=None)
    assert cfg_pg.database_url == "postgresql+psycopg://user:pass@db.internal/kongming"

    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://user:pass@/kongming?host=/cloudsql/proj:us-central1:inst",
    )
    cfg_socket = Settings.from_env(env_file=None)
    assert (
        cfg_socket.database_url
        == "postgresql+psycopg://user:pass@/kongming?host=/cloudsql/proj:us-central1:inst"
    )


def test_settings_rejects_invalid_direct_types(clean_settings_env: None) -> None:
    with pytest.raises(ValidationError):
        Settings(env="dev", log_level="INFO", cors_origins=123)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(env="dev", log_level="INFO", cors_origins=[123])  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(env="dev", log_level="INFO", cors_origins=("   ",))
    with pytest.raises(ValidationError):
        Settings(database_url=123)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(demo_cookie_name=123)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(static_dir=123)  # type: ignore[arg-type]


def test_settings_prod_cors_defaults_empty_and_allows_explicit_disable(
    monkeypatch: pytest.MonkeyPatch,
    clean_settings_env: None,
) -> None:
    # ENV=prod without CORS_ORIGINS -> empty tuple (does NOT fall back to localhost)
    monkeypatch.setenv("ENV", "prod")
    cfg_prod = Settings.from_env(env_file=None)
    assert cfg_prod.env == "prod"
    assert cfg_prod.cors_origins == ()

    # ENV=dev with explicit empty string / whitespace / empty JSON array -> disables CORS
    monkeypatch.setenv("ENV", "dev")
    for raw_empty in ("", "   ", "[]"):
        monkeypatch.setenv("CORS_ORIGINS", raw_empty)
        cfg_disabled = Settings.from_env(env_file=None)
        assert cfg_disabled.cors_origins == ()

    # Direct instantiation with empty tuple also explicitly disables CORS in dev
    cfg_direct = Settings(_env_file=None, env="dev", cors_origins=())  # type: ignore[call-arg]
    assert cfg_direct.cors_origins == ()


def test_settings_rate_limit_and_demo_quota_aliases(
    monkeypatch: pytest.MonkeyPatch,
    clean_settings_env: None,
) -> None:
    monkeypatch.setenv("KONGMING_RATE_LIMIT_ENABLED", "false")
    monkeypatch.setenv("KONGMING_RATE_LIMIT_WINDOW_SECONDS", "30")
    monkeypatch.setenv("KONGMING_RATE_LIMIT_API_PER_WINDOW", "60")
    monkeypatch.setenv("KONGMING_RATE_LIMIT_DEMO_SESSION_PER_WINDOW", "4")
    monkeypatch.setenv("KONGMING_RATE_LIMIT_MARKET_PER_WINDOW", "12")
    monkeypatch.setenv("KONGMING_RATE_LIMIT_MARKET_PER_DAY", "25")
    monkeypatch.setenv("KONGMING_MARKET_UPSTREAM_COOLDOWN_SECONDS", "300")
    monkeypatch.setenv("KONGMING_DEMO_MAX_ACTIVE_SESSIONS", "100")
    monkeypatch.setenv("KONGMING_DEMO_MAX_SYMBOLS_PER_SESSION", "10")
    monkeypatch.setenv("KONGMING_DEMO_MAX_LOTS_PER_SYMBOL", "50")
    monkeypatch.setenv("KONGMING_DEMO_MAX_ORDERS_PER_SESSION", "80")

    cfg = Settings.from_env(env_file=None)
    assert cfg.rate_limit_enabled is False
    assert cfg.rate_limit_window_seconds == 30
    assert cfg.rate_limit_api_per_window == 60
    assert cfg.rate_limit_demo_session_per_window == 4
    assert cfg.rate_limit_market_per_window == 12
    assert cfg.rate_limit_market_per_day == 25
    assert cfg.market_upstream_cooldown_seconds == 300
    assert cfg.demo_max_active_sessions == 100
    assert cfg.demo_max_symbols_per_session == 10
    assert cfg.demo_max_lots_per_symbol == 50
    assert cfg.demo_max_orders_per_session == 80


def test_settings_static_dir_parsing_and_alias(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clean_settings_env: None,
) -> None:
    monkeypatch.setenv("STATIC_DIR", "   ")
    assert Settings.from_env(env_file=None).static_dir is None

    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    assert Settings.from_env(env_file=None).static_dir == tmp_path

    monkeypatch.delenv("STATIC_DIR")
    monkeypatch.setenv("KONGMING_STATIC_DIR", str(tmp_path / "dist"))
    assert Settings.from_env(env_file=None).static_dir == tmp_path / "dist"

    assert Settings(static_dir=tmp_path).static_dir == tmp_path
