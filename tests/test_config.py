"""环境变量装载测试：缺密钥、缺连接串、非 PostgreSQL 连接串都必须启动失败。

这里只测配置解析，不建连接；真实连接串来自用例夹具注入的 DATABASE_URL。
"""

from __future__ import annotations

import pytest

from app.config import ConfigError, DEFAULT_TTL_SECONDS, load_settings
from tests.support import TEST_DATABASE_URL, TEST_SECRET, TEST_SECRET_PREV


def base_env(**overrides: str) -> dict[str, str]:
    env = {"TICKET_QR_SECRET": TEST_SECRET, "DATABASE_URL": TEST_DATABASE_URL}
    env.update(overrides)
    return env


def test_defaults() -> None:
    settings = load_settings(base_env())
    assert settings.ticket_qr_ttl_seconds == DEFAULT_TTL_SECONDS == 60
    assert settings.ticket_qr_secret_prev is None
    assert settings.rotation_in_progress is False
    assert settings.database_url.startswith("postgresql+psycopg://")


def test_missing_database_url_raises() -> None:
    """没有连接串就必须启动失败，不能悄悄落到本地文件库。"""

    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_settings({"TICKET_QR_SECRET": TEST_SECRET})


@pytest.mark.parametrize(
    "value", ["sqlite+pysqlite:///./tickets.db", "sqlite://", "mysql+pymysql://u:p@db/t"],
)
def test_non_postgresql_url_raises(value: str) -> None:
    with pytest.raises(ConfigError, match="PostgreSQL"):
        load_settings(base_env(DATABASE_URL=value))


@pytest.mark.parametrize(
    "value",
    [
        "postgres://user:pw@db:5432/tickets",
        "postgresql://user:pw@db:5432/tickets",
        "postgresql+psycopg://user:pw@db:5432/tickets",
    ],
)
def test_postgresql_variants_are_normalized(value: str) -> None:
    settings = load_settings(base_env(DATABASE_URL=value))
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.database_url.endswith("@db:5432/tickets")


def test_missing_secret_raises() -> None:
    with pytest.raises(ConfigError, match="TICKET_QR_SECRET"):
        load_settings({"DATABASE_URL": TEST_DATABASE_URL})


def test_short_secret_raises() -> None:
    with pytest.raises(ConfigError):
        load_settings(base_env(TICKET_QR_SECRET="too-short"))


def test_short_prev_secret_raises() -> None:
    with pytest.raises(ConfigError, match="TICKET_QR_SECRET_PREV"):
        load_settings(base_env(TICKET_QR_SECRET_PREV="short"))


def test_prev_equal_current_raises() -> None:
    with pytest.raises(ConfigError, match="不能与"):
        load_settings(base_env(TICKET_QR_SECRET_PREV=TEST_SECRET))


@pytest.mark.parametrize("value", ["abc", "0", "4", "601", "-60"])
def test_invalid_ttl_raises(value: str) -> None:
    with pytest.raises(ConfigError):
        load_settings(base_env(TICKET_QR_TTL_SECONDS=value))


def test_rotation_window_flag() -> None:
    settings = load_settings(base_env(TICKET_QR_SECRET_PREV=TEST_SECRET_PREV))
    assert settings.rotation_in_progress is True
    assert settings.ticket_qr_secret_prev == TEST_SECRET_PREV


def test_database_url_override() -> None:
    settings = load_settings(
        base_env(DATABASE_URL="postgresql+psycopg://user:pw@db:5432/tickets")
    )
    assert settings.database_url == "postgresql+psycopg://user:pw@db:5432/tickets"
