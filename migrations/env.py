"""Alembic 环境：连接串只取 DATABASE_URL，且必须是 PostgreSQL。

没有 DATABASE_URL 就直接报错退出，不从 alembic.ini 里捡一个本地库的默认值；
这样「迁移到底跑在哪个库上」永远由环境变量说清楚。
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import ConfigError, normalize_database_url
from app.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

DATABASE_URL = normalize_database_url(os.environ.get("DATABASE_URL") or "")
# 不把连接串写进 ini：configparser 会把 % 当插值符，口令里含 %23 之类的转义就会炸。
# 下面的 run_migrations_online 直接用 DATABASE_URL 建引擎，ini 里那份永远是空的。

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(DATABASE_URL, poolclass=pool.NullPool, future=True)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
