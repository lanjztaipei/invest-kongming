"""Tests for pydantic-settings configuration and .env loading."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import DEFAULT_CORS_ORIGINS, DEFAULT_DATABASE_URL, Settings

_SETTINGS_ENV_KEYS = (
    "ENV",
    "ZIFANG_ENV",
    "APP_MODE",
    "ZIFANG_APP_MODE",
    "LOG_LEVEL",
    "ZIFANG_LOG_LEVEL",
    "DATABASE_URL",
    "ZIFANG_DATABASE_URL",
    "DB_POOL_SIZE",
    "ZIFANG_DB_POOL_SIZE",
    "DB_MAX_OVERFLOW",
    "ZIFANG_DB_MAX_OVERFLOW",
    "DB_POOL_TIMEOUT",
    "ZIFANG_DB_POOL_TIMEOUT",
    "DB_ECHO",
    "ZIFANG_DB_ECHO",
    "DEMO_SESSION_TTL_HOURS",
    "ZIFANG_DEMO_SESSION_TTL_HOURS",
    "DEMO_COOKIE_NAME",
    "ZIFANG_DEMO_COOKIE_NAME",
    "CORS_ORIGINS",
    "ZIFANG_CORS_ORIGINS",
    "STATIC_DIR",
    "ZIFANG_STATIC_DIR",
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
    assert cfg.demo_cookie_name == "zifang_demo_session"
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


def test_settings_supports_zifang_prefix_aliases_and_json_cors(
    monkeypatch: pytest.MonkeyPatch,
    clean_settings_env: None,
) -> None:
    monkeypatch.setenv("ZIFANG_ENV", "PROD")
    monkeypatch.setenv("ZIFANG_APP_MODE", "DEMO")
    monkeypatch.setenv("ZIFANG_LOG_LEVEL", "error")
    monkeypatch.setenv("ZIFANG_DATABASE_URL", "postgres://user:pw@pg.internal:5432/zifang")
    monkeypatch.setenv(
        "ZIFANG_CORS_ORIGINS",
        '["https://trade.example.com", "http://127.0.0.1:5173"]',
    )

    cfg = Settings.from_env(env_file=None)
    assert cfg.env == "prod"
    assert cfg.app_mode == "demo"
    assert cfg.log_level == "ERROR"
    assert cfg.database_url == "postgresql+psycopg://user:pw@pg.internal:5432/zifang"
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
        ("DATABASE_URL", "postgresql://user:pass@/quant_zifang"),
        ("DB_POOL_SIZE", "0"),
        ("DB_MAX_OVERFLOW", "-1"),
        ("DEMO_SESSION_TTL_HOURS", "0"),
        ("DEMO_COOKIE_NAME", "bad cookie!"),
        ("CORS_ORIGINS", ""),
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
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.internal:5432/zifang")
    cfg = Settings.from_env(env_file=None)
    assert cfg.database_url == "postgresql+psycopg://user:pass@db.internal:5432/zifang"

    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@db.internal/zifang")
    cfg_pg = Settings.from_env(env_file=None)
    assert cfg_pg.database_url == "postgresql+psycopg://user:pass@db.internal/zifang"

    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://user:pass@/zifang?host=/cloudsql/proj:us-central1:inst",
    )
    cfg_socket = Settings.from_env(env_file=None)
    assert (
        cfg_socket.database_url
        == "postgresql+psycopg://user:pass@/zifang?host=/cloudsql/proj:us-central1:inst"
    )


def test_settings_rejects_invalid_direct_types(clean_settings_env: None) -> None:
    with pytest.raises(ValidationError):
        Settings(env="dev", log_level="INFO", cors_origins=123)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(env="dev", log_level="INFO", cors_origins=[123])  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(env="dev", log_level="INFO", cors_origins=())
    with pytest.raises(ValidationError):
        Settings(database_url=123)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(demo_cookie_name=123)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Settings(static_dir=123)  # type: ignore[arg-type]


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
    monkeypatch.setenv("ZIFANG_STATIC_DIR", str(tmp_path / "dist"))
    assert Settings.from_env(env_file=None).static_dir == tmp_path / "dist"

    assert Settings(static_dir=tmp_path).static_dir == tmp_path
