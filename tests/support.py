"""测试常量与请求辅助。"""

from __future__ import annotations

from app.seed import DemoDataset

TEST_SECRET = "unit-test-secret-0123456789abcdef"
TEST_SECRET_PREV = "unit-test-previous-secret-0123456789"
FROZEN_NOW = 1_798_450_000
# 仅用于配置层断言（不建连接）；真实连接串由用例夹具从 DATABASE_URL 注入。
TEST_DATABASE_URL = "postgresql+psycopg://tester@db.invalid:5432/tickets_test"


def session_headers(dataset: DemoDataset, member_key: str) -> dict[str, str]:
    return {"X-Mini-Session": dataset.sessions[member_key]}
