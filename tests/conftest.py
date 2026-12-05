"""测试夹具：内存库 + 冻结时钟 + 演示数据 + TestClient。"""

from __future__ import annotations

from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.clock import FrozenClock
from app.config import Settings
from app.db import build_session_factory, init_schema
from app.main import create_app
from app.seed import DemoDataset, seed_demo
from tests.support import FROZEN_NOW, TEST_SECRET, TEST_SECRET_PREV, session_headers


@pytest.fixture()
def clock() -> FrozenClock:
    return FrozenClock(FROZEN_NOW)


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        database_url="sqlite+pysqlite://",
        ticket_qr_secret=TEST_SECRET,
        ticket_qr_secret_prev=TEST_SECRET_PREV,
        ticket_qr_ttl_seconds=60,
    )


@pytest.fixture()
def engine() -> Iterator[Engine]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    init_schema(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return build_session_factory(engine)


@pytest.fixture()
def dataset(session_factory: sessionmaker[Session], clock: FrozenClock) -> DemoDataset:
    with session_factory() as session:
        data = seed_demo(session, now=clock())
        session.commit()
    return data


@pytest.fixture()
def client(
    settings: Settings, engine: Engine, clock: FrozenClock
) -> Iterator[TestClient]:
    app = create_app(settings=settings, engine=engine, clock=clock, auto_create=False)
    with TestClient(app) as test_client:
        yield test_client
