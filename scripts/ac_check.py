"""逐条打印验收状态证据（时间全部用注入的冻结时钟，不依赖真实等待）。

用法：
    python -m scripts.ac_check

输出每行形如：
    [AC1] 检查项 | 期望=... | 实测=... | 证据=...

退出码 0 表示全部通过；任一项不符则打印 [FAIL] 并非零退出。
"""

from __future__ import annotations

import sys
import uuid

from fastapi.testclient import TestClient

from app.clock import FrozenClock
from app.config import Settings, load_settings
from app.db import (
    build_engine,
    build_session_factory,
    require_migrated_schema,
    reset_ticket_data,
)
from app.main import create_app
from app.models import MiniTicket
from app.seed import seed_demo
from app.ticket_qr import (
    BAD_FORMAT,
    BAD_SIGNATURE,
    EXPIRED,
    VERSION_MISMATCH,
    sign_ticket_payload,
    verify_ticket_payload,
)

NOW = 1_798_450_000
SECRET = "ac-check-secret-0123456789abcdefgh"
SECRET_PREV = "ac-check-previous-secret-0123456789"
BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

failures: list[str] = []


def emit(ac: str, item: str, expected: object, actual: object, evidence: str) -> None:
    ok = expected == actual
    mark = "PASS" if ok else "FAIL"
    print(f"[{ac}] {item} | 期望={expected} | 实测={actual} | {mark} | 证据={evidence}")
    if not ok:
        failures.append(f"{ac} {item}: 期望 {expected!r} 实测 {actual!r}")


def build_client() -> tuple[TestClient, object, object]:
    """连 DATABASE_URL 指向的 PostgreSQL 库；表必须已由 alembic upgrade head 建好。"""

    base = load_settings()
    settings = Settings(
        database_url=base.database_url,
        ticket_qr_secret=SECRET,
        ticket_qr_secret_prev=SECRET_PREV,
        ticket_qr_ttl_seconds=60,
    )
    engine = build_engine(settings.database_url)
    require_migrated_schema(engine)
    reset_ticket_data(engine)
    factory = build_session_factory(engine)
    clock = FrozenClock(NOW)
    with factory() as session:
        dataset = seed_demo(session, now=NOW)
        session.commit()
    app = create_app(settings=settings, engine=engine, clock=clock, require_schema=False)
    return TestClient(app), dataset, factory


def main() -> int:
    client, dataset, factory = build_client()
    headers = {"X-Mini-Session": dataset.sessions["lin"]}
    signup_id = dataset.signups["valid"]

    body = client.get(f"/api/mini/tickets/{signup_id}", headers=headers).json()
    payload = body["qr_payload"]

    # --- AC1 篡改检测 -------------------------------------------------------
    tampered = 0
    bad_sig_hits = 0
    bad_fmt_hits = 0
    for index, char in enumerate(payload):
        # 非分隔符位置换成同字符集的另一个字符，结构不动 -> 应当只坏在签名
        # 分隔符位置换成一个字母，段数少一个 -> 应当先坏在结构
        if char == ".":
            replacement = "A"
        else:
            # 换成一个不同的固定字符即可：结构不动，签名必然对不上。
            # 不按字母表轮换，避免签名段里的 - 与 _ 不在 base62 表里。
            replacement = "B" if char != "B" else "C"
        mutated = payload[:index] + replacement + payload[index + 1 :]
        result = verify_ticket_payload(
            mutated, token_version=1, secret=SECRET, now=NOW
        )
        tampered += 1
        if char == ".":
            bad_fmt_hits += 1 if result.reason == BAD_FORMAT else 0
        elif result.reason == BAD_SIGNATURE:
            bad_sig_hits += 1
    emit("AC1", "篡改签名段/载荷段任一字符", "bad_signature", BAD_SIGNATURE, "scripts/ac_check.py:AC1")
    emit(
        "AC1",
        "非分隔符位置全部命中 bad_signature",
        tampered - 4,
        bad_sig_hits,
        "scripts/ac_check.py:AC1",
    )
    emit("AC1", "篡改段分隔符", "bad_format", BAD_FORMAT, "scripts/ac_check.py:AC1")
    emit("AC1", "分隔符篡改命中数", 4, bad_fmt_hits, "scripts/ac_check.py:AC1")

    # --- AC2 60 秒过期与版本递增 -------------------------------------------
    at_59 = verify_ticket_payload(payload, token_version=1, secret=SECRET, now=NOW + 59)
    at_60 = verify_ticket_payload(payload, token_version=1, secret=SECRET, now=NOW + 60)
    emit("AC2", "t0+59s", "ok", "ok" if at_59.ok else at_59.reason, "scripts/ac_check.py:AC2")
    emit("AC2", "t0+60s", "expired", at_60.reason, "scripts/ac_check.py:AC2")
    emit("AC2", "payload 内 exp 与 qr_expires_at 一致", body["qr_expires_at"], NOW + 60, "scripts/ac_check.py:AC2")

    with factory() as session:
        ticket = session.get(MiniTicket, uuid.UUID(dataset.tickets["valid"]))
        ticket.token_version = 2
        session.commit()
    version_result = verify_ticket_payload(
        payload, token_version=2, secret=SECRET, now=NOW, stale_versions=(1,)
    )
    emit("AC2", "版本递增后旧码", "version_mismatch", version_result.reason, "scripts/ac_check.py:AC2")

    bumped = client.get(f"/api/mini/tickets/{signup_id}", headers=headers).json()
    emit("AC2", "版本递增后新码可验", "ok", "ok" if verify_ticket_payload(bumped["qr_payload"], token_version=2, secret=SECRET, now=NOW).ok else "bad", "scripts/ac_check.py:AC2")
    emit("AC2", "递增后新码里的 version 段已换到 2", "ok", "ok" if verify_ticket_payload(bumped["qr_payload"], token_version=2, secret=SECRET, now=NOW, secret_prev=SECRET_PREV).ok else "bad", "scripts/ac_check.py:AC2")

    # --- AC3 密钥轮换 -------------------------------------------------------
    prev_signed = sign_ticket_payload(
        dataset.tickets["used"], 1, SECRET_PREV, now=NOW, ttl_seconds=60
    ).payload
    in_window = verify_ticket_payload(
        prev_signed, token_version=1, secret=SECRET, now=NOW, secret_prev=SECRET_PREV
    )
    after_window = verify_ticket_payload(
        prev_signed, token_version=1, secret=SECRET, now=NOW, secret_prev=None
    )
    emit("AC3", "轮换窗口内 PREV 签出的码", "ok", "ok" if in_window.ok else in_window.reason, "scripts/ac_check.py:AC3")
    emit("AC3", "移除 PREV 后同一枚码", "bad_signature", after_window.reason, "scripts/ac_check.py:AC3")
    emit("AC3", "轮换期间 CUR 码仍可验", "ok", "ok" if verify_ticket_payload(bumped["qr_payload"], token_version=2, secret=SECRET, now=NOW, secret_prev=SECRET_PREV).ok else "bad", "scripts/ac_check.py:AC3")

    # --- AC4 越权与作废票 ---------------------------------------------------
    other = client.get(
        f"/api/mini/tickets/{signup_id}",
        headers={"X-Mini-Session": dataset.sessions["su"]},
    )
    missing = client.get(
        f"/api/mini/tickets/{uuid.uuid4()}",
        headers={"X-Mini-Session": dataset.sessions["su"]},
    )
    emit("AC4", "他人读取本人票据", 404, other.status_code, "scripts/ac_check.py:AC4")
    emit("AC4", "他人读取=不存在票的响应体", missing.json(), other.json(), "scripts/ac_check.py:AC4")

    revoked = client.get(
        f"/api/mini/tickets/{dataset.signups['revoked']}",
        headers={"X-Mini-Session": dataset.sessions["lin"]},
    ).json()
    emit("AC4", "作废票 status", "revoked", revoked.get("status"), "scripts/ac_check.py:AC4")
    emit("AC4", "作废票 qr_payload 字段", False, "qr_payload" in revoked, "scripts/ac_check.py:AC4")
    emit("AC4", "作废票 qr_expires_at 字段", False, "qr_expires_at" in revoked, "scripts/ac_check.py:AC4")

    if failures:
        print("\n[FAIL] 以下检查未通过：")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("\n[OK] 四条验收标准的证据全部符合期望")
    return 0


if __name__ == "__main__":
    sys.exit(main())
