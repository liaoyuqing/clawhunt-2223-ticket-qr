"""测试常量与请求辅助。"""

from __future__ import annotations

from app.seed import DemoDataset

TEST_SECRET = "unit-test-secret-0123456789abcdef"
TEST_SECRET_PREV = "unit-test-previous-secret-0123456789"
FROZEN_NOW = 1_798_450_000


def session_headers(dataset: DemoDataset, member_key: str) -> dict[str, str]:
    return {"X-Mini-Session": dataset.sessions[member_key]}
