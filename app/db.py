"""数据库引擎与会话工厂。数据库固定为 PostgreSQL 16，表结构一律由 Alembic 迁移建出。

这里不提供 create_all 之类的建表捷径：验收与生产的表必须来自 migrations/ 那一条链，
否则模型改了而迁移没改的情况会被悄悄掩盖。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import normalize_database_url

PG_PREFIX = "postgresql"
TICKET_TABLES = (
    "mini_tickets",
    "mini_signups",
    "mini_events",
    "mini_sessions",
    "mini_members",
)
TRUNCATE_ALL_SQL = "TRUNCATE TABLE " + ", ".join(TICKET_TABLES) + " RESTART IDENTITY CASCADE"


class SchemaNotMigratedError(RuntimeError):
    """库里没有迁移链建出的表：先跑 alembic upgrade head。"""


def build_engine(database_url: str) -> Engine:
    """按连接串建引擎；非 PostgreSQL 直接拒绝，不存在 SQLite 分支。"""

    url = normalize_database_url(database_url)
    if not url.startswith(PG_PREFIX):
        raise ValueError("build_engine 只接受 PostgreSQL 连接串")
    kwargs: dict[str, Any] = {"future": True, "pool_pre_ping": True}
    return create_engine(url, **kwargs)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False, future=True
    )


def require_migrated_schema(engine: Engine) -> str:
    """确认 5 张表确实存在并返回当前 alembic 版本；缺表即报错。"""

    with engine.connect() as connection:
        present = set(
            connection.execute(
                text(
                    "select table_name from information_schema.tables "
                    "where table_schema = current_schema()"
                )
            ).scalars()
        )
        missing = [name for name in TICKET_TABLES if name not in present]
        if missing:
            raise SchemaNotMigratedError(
                "数据库缺少表 " + ", ".join(missing)
                + "：请先在本库执行 alembic upgrade head（表结构只由迁移链创建）"
            )
        revision = connection.execute(text("select version_num from alembic_version")).scalar_one()
    return str(revision)


def reset_ticket_data(engine: Engine) -> None:
    """清空业务数据，供演示与用例在同一个库上反复跑。"""

    with engine.begin() as connection:
        connection.execute(text(TRUNCATE_ALL_SQL))
