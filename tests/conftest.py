"""测试夹具：真 PostgreSQL 16 库 + 冻结时钟 + 演示数据 + TestClient。

连接串只从环境变量 DATABASE_URL 取：缺变量或不是 PostgreSQL 连接串时直接终止
整个测试会话（返回码 2），绝不回退到本地文件库。

表结构不在这里建：用例与生产共用同一条 Alembic 迁移链，跑 pytest 之前必须先在
同一个库上执行过 alembic upgrade head；缺表会带着「先跑迁移」的提示失败。
每条用例前 TRUNCATE 业务表再灌种子，用例之间不共享行状态。
"""

from __future__ import annotations

import os
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.clock import FrozenClock
from app.config import ConfigError, Settings, normalize_database_url
from app.db import build_session_factory, require_migrated_schema, reset_ticket_data
from app.main import create_app
from app.seed import DemoDataset, seed_demo
from tests.support import FROZEN_NOW, TEST_SECRET, TEST_SECRET_PREV


def pytest_report_header(config: pytest.Config) -> list[str]:
    """把数据库身份写进 pytest 头部：日志里必须能直接看到服务端版本。"""

    raw = os.environ.get("DATABASE_URL")
    if not raw:
        return ["database: DATABASE_URL 未设置（PostgreSQL 16 专用）"]
    try:
        import psycopg

        dsn = normalize_database_url(raw).replace("postgresql+psycopg://", "postgresql://", 1)
        with psycopg.connect(dsn, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute("select version(), current_database(), current_user")
                version, dbname, user = cur.fetchone()
                cur.execute("select extversion from pg_extension where extname = %s", ("vector",))
                vector = cur.fetchone()
        return [
            "database: " + version.split(" on ")[0] + " (db=" + dbname + " user=" + user + ")",
            "pgvector: " + (vector[0] if vector else "not-installed"),
            "driver: psycopg " + psycopg.__version__,
        ]
    except Exception as exc:  # noqa: BLE001 - 连不上就让下面的用例去报具体错误
        return ["database: 连接失败 " + type(exc).__name__ + ": " + str(exc)[:120]]


def _database_url() -> str:
    """只接受 PostgreSQL 连接串；缺失或类型不对一律终止会话。"""

    raw = (os.environ.get("DATABASE_URL") or "").strip()
    if not raw:
        pytest.exit(
            "DATABASE_URL 未设置：用例只跑在 PostgreSQL 16 上，没有本地文件库回退",
            returncode=2,
        )
    try:
        return normalize_database_url(raw)
    except ConfigError as exc:
        pytest.exit("DATABASE_URL 不是 PostgreSQL 连接串：" + str(exc), returncode=2)
        raise  # pragma: no cover - pytest.exit 已终止


@pytest.fixture(scope="session")
def database_url() -> str:
    url = _database_url()
    os.environ["DATABASE_URL"] = url
    return url


@pytest.fixture(scope="session")
def migrated_revision(database_url: str) -> str:
    """核对迁移链确实在这个库上跑过，并把版本号带进证据。"""

    engine = create_engine(database_url, future=True)
    try:
        return require_migrated_schema(engine)
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def engine(database_url: str, migrated_revision: str) -> Iterator[Engine]:
    engine = create_engine(database_url, future=True, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture()
def clock() -> FrozenClock:
    return FrozenClock(FROZEN_NOW)


@pytest.fixture()
def settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        ticket_qr_secret=TEST_SECRET,
        ticket_qr_secret_prev=TEST_SECRET_PREV,
        ticket_qr_ttl_seconds=60,
    )


@pytest.fixture()
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return build_session_factory(engine)


@pytest.fixture()
def dataset(
    engine: Engine, session_factory: sessionmaker[Session], clock: FrozenClock
) -> DemoDataset:
    """每条用例前清空业务表再灌种子。"""

    reset_ticket_data(engine)
    with session_factory() as session:
        data = seed_demo(session, now=clock())
        session.commit()
    return data


@pytest.fixture()
def client(
    settings: Settings, engine: Engine, clock: FrozenClock
) -> Iterator[TestClient]:
    app = create_app(settings=settings, engine=engine, clock=clock, require_schema=False)
    with TestClient(app) as test_client:
        yield test_client
