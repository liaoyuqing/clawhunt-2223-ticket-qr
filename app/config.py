"""运行时配置：所有密钥与开关只从环境变量读取。

模块内不保存任何密钥或连接串默认值：没有 DATABASE_URL 就启动失败，
避免把开发库带进线上，也避免用本地文件库冒充验收环境。
数据库固定为 PostgreSQL 16，任何非 PostgreSQL 连接串都直接拒绝。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

DEFAULT_TTL_SECONDS = 60
MIN_TTL_SECONDS = 5
MAX_TTL_SECONDS = 600
MIN_SECRET_LENGTH = 16
PG_SCHEME = "postgresql"
PG_DRIVER_SCHEME = "postgresql+psycopg"


class ConfigError(RuntimeError):
    """环境变量缺失或取值非法。"""


def normalize_database_url(raw: str) -> str:
    """校验并规范化连接串：只接受 PostgreSQL，绝不回退到本地文件库。"""

    value = (raw or "").strip()
    if not value:
        raise ConfigError(
            "DATABASE_URL 未设置：本服务只支持 PostgreSQL 16 连接串"
            "（postgresql+psycopg://...），没有本地文件库回退"
        )
    if value.startswith(PG_DRIVER_SCHEME + "://"):
        return value
    if value.startswith(PG_SCHEME + "://"):
        return PG_DRIVER_SCHEME + "://" + value[len(PG_SCHEME) + 3 :]
    # postgres:// 是 PostgreSQL 的通用短写法，统一规范到 psycopg 驱动，不当作非法输入。
    if value.startswith("postgres://"):
        return PG_DRIVER_SCHEME + "://" + value[len("postgres://") :]
    scheme = value.split("://", 1)[0] if "://" in value else value.split(":", 1)[0]
    raise ConfigError(
        "DATABASE_URL 必须是 PostgreSQL 连接串（postgresql+psycopg://...），"
        "实际收到 scheme=" + scheme + "；本服务不接受任何非 PostgreSQL 回退"
    )


@dataclass(frozen=True)
class Settings:
    """一次进程启动内不变的有效配置。"""

    database_url: str
    ticket_qr_secret: str
    ticket_qr_secret_prev: str | None = None
    ticket_qr_ttl_seconds: int = DEFAULT_TTL_SECONDS

    @property
    def rotation_in_progress(self) -> bool:
        """轮换窗口内为真：此时同时接受当前密钥与 PREV 密钥签出的码。"""
        return self.ticket_qr_secret_prev is not None


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """从环境变量装载配置；非法时抛 ConfigError 而不是静默降级。"""

    env = os.environ if environ is None else environ

    secret = (env.get("TICKET_QR_SECRET") or "").strip()
    if len(secret) < MIN_SECRET_LENGTH:
        raise ConfigError(
            "TICKET_QR_SECRET 未设置或短于 16 个字符（只从环境变量读取）"
        )

    prev_raw = (env.get("TICKET_QR_SECRET_PREV") or "").strip()
    if prev_raw and len(prev_raw) < MIN_SECRET_LENGTH:
        raise ConfigError("TICKET_QR_SECRET_PREV 已设置但短于 16 个字符")
    prev = prev_raw or None
    if prev is not None and prev == secret:
        raise ConfigError("TICKET_QR_SECRET_PREV 不能与 TICKET_QR_SECRET 相同")

    raw_ttl = (env.get("TICKET_QR_TTL_SECONDS") or "").strip() or str(DEFAULT_TTL_SECONDS)
    try:
        ttl = int(raw_ttl)
    except ValueError as exc:
        raise ConfigError("TICKET_QR_TTL_SECONDS 必须是整数") from exc
    if not MIN_TTL_SECONDS <= ttl <= MAX_TTL_SECONDS:
        raise ConfigError(
            "TICKET_QR_TTL_SECONDS 必须在 " + str(MIN_TTL_SECONDS) + " 到 " + str(MAX_TTL_SECONDS) + " 之间"
        )

    database_url = normalize_database_url(env.get("DATABASE_URL") or "")

    return Settings(
        database_url=database_url,
        ticket_qr_secret=secret,
        ticket_qr_secret_prev=prev,
        ticket_qr_ttl_seconds=ttl,
    )
