"""时钟抽象：令牌有效期一律用 unix 秒整数表达。

验签与签发的"当前时间"由调用方显式传入，服务层通过依赖注入取时钟，
因此测试可以把时间冻结在任意一刻，不需要真实等待 60 秒。
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Protocol


class Clock(Protocol):
    """返回 unix 秒整数。"""

    def __call__(self) -> int:  # pragma: no cover - 协议声明
        ...


def system_clock() -> int:
    """生产时钟：UTC 秒级时间戳。"""

    return int(time.time())


def to_unix(value: datetime) -> int:
    """把带时区的时间转成 unix 秒。"""

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp())


def to_utc(value: datetime) -> datetime:
    """统一转成 UTC 再输出：数据库里是 timestamptz，读回可能是无 tz 的会话时区。"""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class FrozenClock:
    """可拨动的测试时钟：不读系统时间，结果完全可复现。"""

    __slots__ = ("_epoch",)

    def __init__(self, epoch: int) -> None:
        self._epoch = int(epoch)

    def __call__(self) -> int:
        return self._epoch

    def set(self, epoch: int) -> None:
        self._epoch = int(epoch)

    def advance(self, seconds: int) -> int:
        self._epoch += int(seconds)
        return self._epoch
