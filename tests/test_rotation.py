"""密钥轮换窗口测试：PREV 密钥接受与移除。"""

from __future__ import annotations

import uuid

from app.ticket_qr import (
    BAD_SIGNATURE,
    EXPIRED,
    VERSION_MISMATCH,
    recent_token_versions,
    sign_ticket_payload,
    verify_ticket_payload,
)
from tests.support import TEST_SECRET, TEST_SECRET_PREV

NOW = 1_798_450_000
TICKET_ID = uuid.UUID("a3f1c9d2-7b64-4e21-9f0a-5d8c1b2e3f40")
NONCE = "Ab3dE9xZ"


def test_prev_key_token_verifies_during_rotation_window() -> None:
    signed = sign_ticket_payload(TICKET_ID, 1, TEST_SECRET_PREV, now=NOW, nonce=NONCE)
    result = verify_ticket_payload(
        signed.payload,
        token_version=1,
        secret=TEST_SECRET,
        secret_prev=TEST_SECRET_PREV,
        now=NOW,
    )
    assert result.ok is True
    assert result.ticket_id == str(TICKET_ID)


def test_prev_key_token_fails_once_prev_is_removed() -> None:
    signed = sign_ticket_payload(TICKET_ID, 1, TEST_SECRET_PREV, now=NOW, nonce=NONCE)
    result = verify_ticket_payload(
        signed.payload,
        token_version=1,
        secret=TEST_SECRET,
        secret_prev=None,
        now=NOW,
    )
    assert result.reason == BAD_SIGNATURE
    assert result.ticket_id is None


def test_prev_key_token_still_expires() -> None:
    signed = sign_ticket_payload(TICKET_ID, 1, TEST_SECRET_PREV, now=NOW, nonce=NONCE)
    result = verify_ticket_payload(
        signed.payload,
        token_version=1,
        secret=TEST_SECRET,
        secret_prev=TEST_SECRET_PREV,
        now=NOW + 60,
    )
    assert result.reason == EXPIRED


def test_current_key_token_verifies_while_both_keys_configured() -> None:
    signed = sign_ticket_payload(TICKET_ID, 1, TEST_SECRET, now=NOW, nonce=NONCE)
    assert verify_ticket_payload(
        signed.payload,
        token_version=1,
        secret=TEST_SECRET,
        secret_prev=TEST_SECRET_PREV,
        now=NOW,
    ).ok


def test_unknown_third_key_is_rejected() -> None:
    signed = sign_ticket_payload(
        TICKET_ID, 1, "third-party-secret-0123456789", now=NOW, nonce=NONCE
    )
    assert verify_ticket_payload(
        signed.payload,
        token_version=1,
        secret=TEST_SECRET,
        secret_prev=TEST_SECRET_PREV,
        now=NOW,
    ).reason == BAD_SIGNATURE


def test_prev_key_token_is_version_mismatch_after_bump() -> None:
    signed = sign_ticket_payload(TICKET_ID, 1, TEST_SECRET_PREV, now=NOW, nonce=NONCE)
    result = verify_ticket_payload(
        signed.payload,
        token_version=2,
        secret=TEST_SECRET,
        secret_prev=TEST_SECRET_PREV,
        stale_versions=recent_token_versions(2),
        now=NOW,
    )
    assert result.reason == VERSION_MISMATCH


def test_full_rotation_runbook_behaviour() -> None:
    """按 README 的四步轮换走一遍：旧码在新旧密钥共存期可用，PREV 移除后失效。"""

    old_secret = "rotation-old-secret-0123456789"
    new_secret = "rotation-new-secret-0123456789"

    # 第 1 步：轮换前只有旧密钥。
    old_token = sign_ticket_payload(TICKET_ID, 1, old_secret, now=NOW, nonce=NONCE)
    assert verify_ticket_payload(
        old_token.payload, token_version=1, secret=old_secret, now=NOW
    ).ok

    # 第 2 步：新密钥上线，旧密钥降为 PREV，两把都接受。
    assert verify_ticket_payload(
        old_token.payload,
        token_version=1,
        secret=new_secret,
        secret_prev=old_secret,
        now=NOW,
    ).ok
    new_token = sign_ticket_payload(TICKET_ID, 1, new_secret, now=NOW, nonce=NONCE)
    assert verify_ticket_payload(
        new_token.payload,
        token_version=1,
        secret=new_secret,
        secret_prev=old_secret,
        now=NOW,
    ).ok

    # 第 3 步：PREV 窗口结束，移除 PREV 后旧码立刻失效，新码不受影响。
    assert verify_ticket_payload(
        old_token.payload, token_version=1, secret=new_secret, now=NOW
    ).reason == BAD_SIGNATURE
    assert verify_ticket_payload(
        new_token.payload, token_version=1, secret=new_secret, now=NOW
    ).ok

    # 第 4 步：需要作废历史码时递增 token_version，PREV 窗口里签出的码报版本不符。
    assert verify_ticket_payload(
        old_token.payload,
        token_version=2,
        secret=new_secret,
        secret_prev=old_secret,
        stale_versions=recent_token_versions(2),
        now=NOW,
    ).reason == VERSION_MISMATCH
