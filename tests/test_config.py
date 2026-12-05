"""环境变量装载测试：缺密钥必须启动失败，不能静默降级。"""

from __future__ import annotations

import pytest

from app.config import ConfigError, DEFAULT_TTL_SECONDS, load_settings
from tests.support import TEST_SECRET, TEST_SECRET_PREV


def test_defaults() -> None:
    settings = load_settings({"TICKET_QR_SECRET": TEST_SECRET})
    assert settings.ticket_qr_ttl_seconds == DEFAULT_TTL_SECONDS == 60
    assert settings.ticket_qr_secret_prev is None
    assert settings.rotation_in_progress is False
    assert settings.database_url.startswith("sqlite")


def test_missing_secret_raises() -> None:
    with pytest.raises(ConfigError, match="TICKET_QR_SECRET"):
        load_settings({})


def test_short_secret_raises() -> None:
    with pytest.raises(ConfigError):
        load_settings({"TICKET_QR_SECRET": "too-short"})


def test_short_prev_secret_raises() -> None:
    with pytest.raises(ConfigError, match="TICKET_QR_SECRET_PREV"):
        load_settings({"TICKET_QR_SECRET": TEST_SECRET, "TICKET_QR_SECRET_PREV": "short"})


def test_prev_equal_current_raises() -> None:
    with pytest.raises(ConfigError, match="不能与"):
        load_settings(
            {"TICKET_QR_SECRET": TEST_SECRET, "TICKET_QR_SECRET_PREV": TEST_SECRET}
        )


@pytest.mark.parametrize("value", ["abc", "0", "4", "601", "-60"])
def test_invalid_ttl_raises(value: str) -> None:
    with pytest.raises(ConfigError):
        load_settings({"TICKET_QR_SECRET": TEST_SECRET, "TICKET_QR_TTL_SECONDS": value})


def test_rotation_window_flag() -> None:
    settings = load_settings(
        {"TICKET_QR_SECRET": TEST_SECRET, "TICKET_QR_SECRET_PREV": TEST_SECRET_PREV}
    )
    assert settings.rotation_in_progress is True
    assert settings.ticket_qr_secret_prev == TEST_SECRET_PREV


def test_database_url_override() -> None:
    settings = load_settings(
        {
            "TICKET_QR_SECRET": TEST_SECRET,
            "DATABASE_URL": "postgresql+psycopg://user:pw@db:5432/tickets",
        }
    )
    assert settings.database_url.startswith("postgresql+psycopg://")
