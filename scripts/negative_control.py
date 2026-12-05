"""反向对照：把实现因子拨动一格，断言结论必须跟着变。

正向用例只能说明「当前配置下返回了期望值」；如果断言本身是空的（比如永远
expired、永远 bad_signature），正向用例也可能全绿。这里对每个关键因子做一次
单变量反向验证，确认期望值确实是因子决定的。

用法：
    python -m scripts.negative_control
"""

from __future__ import annotations

import sys

from app.ticket_qr import (
    BAD_SIGNATURE,
    EXPIRED,
    VERSION_MISMATCH,
    recent_token_versions,
    sign_ticket_payload,
    verify_ticket_payload,
)

NOW = 1_798_450_000
SECRET = "negative-control-secret-0123456789"
SECRET_NEXT = "negative-control-secret-next-0123456789"
TICKET_ID = "6f1f0f4e-1b7f-4b6f-9d2a-2b1f0f4e1b7f"

failures: list[str] = []


def expect(name: str, predicted: object, actual: object) -> None:
    ok = predicted == actual
    print(f"[{'PASS' if ok else 'FAIL'}] {name} | 预测={predicted} 实测={actual}")
    if not ok:
        failures.append(name)


def main() -> int:
    baseline = sign_ticket_payload(TICKET_ID, 1, SECRET, now=NOW, ttl_seconds=60)

    # 1. 基线：60 秒整点必须过期。若把 TTL 拨到 61，同一时刻应当仍可用，
    #    说明 expired 是 TTL 决定的，不是无条件过期。
    expect(
        "TTL=60 在 t0+60 过期",
        EXPIRED,
        verify_ticket_payload(baseline.payload, token_version=1, secret=SECRET, now=NOW + 60).reason,
    )
    drifted = sign_ticket_payload(TICKET_ID, 1, SECRET, now=NOW, ttl_seconds=61)
    expect(
        "TTL 拨到 61 后 t0+60 不再过期",
        "ok",
        "ok"
        if verify_ticket_payload(drifted.payload, token_version=1, secret=SECRET, now=NOW + 60).ok
        else "not-ok",
    )

    # 2. 版本因子：保持版本 1 时旧码可用；把当前版本切到 2 并带上历史版本，
    #    同一枚码立刻变成 version_mismatch。
    expect(
        "版本不变时旧码可用",
        "ok",
        "ok"
        if verify_ticket_payload(baseline.payload, token_version=1, secret=SECRET, now=NOW).ok
        else "not-ok",
    )
    expect(
        "当前版本切到 2 后旧码 version_mismatch",
        VERSION_MISMATCH,
        verify_ticket_payload(
            baseline.payload,
            token_version=2,
            secret=SECRET,
            now=NOW,
            stale_versions=recent_token_versions(2),
        ).reason,
    )

    # 3. 密钥因子：同一枚码只在密钥没换时可用。
    expect(
        "密钥换掉后同一枚码 bad_signature",
        BAD_SIGNATURE,
        verify_ticket_payload(baseline.payload, token_version=1, secret=SECRET_NEXT, now=NOW).reason,
    )

    # 4. 篡改因子：只改一个字符，结论必须从 ok 变成 bad_signature。
    index = payload_tamper_index(baseline.payload)
    mutated = baseline.payload[:index] + mutate_char(baseline.payload[index]) + baseline.payload[index + 1 :]
    expect(
        "改一个字符后 bad_signature",
        BAD_SIGNATURE,
        verify_ticket_payload(mutated, token_version=1, secret=SECRET, now=NOW).reason,
    )

    if failures:
        print("[FAIL] 反向对照未按预期翻转：" + ", ".join(failures))
        return 1
    print("[OK] 四个因子各自翻转后结论都随之改变，正向断言不是空断言")
    return 0


def payload_tamper_index(payload: str) -> int:
    """挑签名段最后一个字符，保证改动只破坏签名、不动结构。"""

    return len(payload) - 1


def mutate_char(char: str) -> str:
    return "A" if char != "A" else "B"


if __name__ == "__main__":
    sys.exit(main())
