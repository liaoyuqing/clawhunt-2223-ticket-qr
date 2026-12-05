"""签名 / 验签纯函数单测。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid

import pytest

from app import ticket_qr
from app.ticket_qr import (
    BAD_FORMAT,
    BAD_SIGNATURE,
    EXPIRED,
    VERSION_MISMATCH,
    QrFormatError,
    base62_to_ticket_id,
    compute_signature,
    recent_token_versions,
    sign_ticket_payload,
    ticket_id_to_base62,
    verify_ticket_payload,
)

NOW = 1_798_450_000
SECRET = "unit-test-secret-0123456789abcdef"
TICKET_ID = uuid.UUID("a3f1c9d2-7b64-4e21-9f0a-5d8c1b2e3f40")
NONCE = "Ab3dE9xZ"

SIGNED = sign_ticket_payload(
    TICKET_ID, 1, SECRET, now=NOW, ttl_seconds=60, nonce=NONCE
)
PAYLOAD = SIGNED.payload


def test_payload_has_five_segments_and_t1_prefix() -> None:
    segments = PAYLOAD.split(".")
    assert len(segments) == 5
    assert segments[0] == "T1"
    assert segments[1] == ticket_id_to_base62(TICKET_ID)
    assert segments[2] == str(NOW + 60)
    assert segments[3] == NONCE
    assert len(segments[4]) == 22


def test_signature_matches_independent_hmac_computation() -> None:
    # 独立复算：HMAC-SHA256 取前 16 字节，base64url 去填充。
    message = f"T1.{ticket_id_to_base62(TICKET_ID)}.{NOW + 60}.{NONCE}.1".encode()
    expected = base64.urlsafe_b64encode(
        hmac.new(SECRET.encode(), message, hashlib.sha256).digest()[:16]
    ).decode().rstrip("=")
    assert PAYLOAD.rsplit(".", 1)[1] == expected
    assert compute_signature(SECRET, message) == expected


def test_signature_decodes_to_16_bytes() -> None:
    signature = SIGNED.signature
    raw = base64.urlsafe_b64decode(signature + "==")
    assert len(raw) == 16
    assert signature == signature.rstrip("=")  # 无填充


def test_roundtrip_returns_ticket_id() -> None:
    result = verify_ticket_payload(
        PAYLOAD, token_version=1, secret=SECRET, now=NOW
    )
    assert result.ok is True
    assert result.ticket_id == str(TICKET_ID)
    assert result.reason is None


def test_expires_at_equals_now_plus_ttl_and_payload_segment() -> None:
    assert SIGNED.expires_at == NOW + 60
    assert int(PAYLOAD.split(".")[2]) == SIGNED.expires_at


def test_ttl_is_configurable() -> None:
    signed = sign_ticket_payload(
        TICKET_ID, 1, SECRET, now=NOW, ttl_seconds=120, nonce=NONCE
    )
    assert signed.expires_at == NOW + 120
    assert verify_ticket_payload(
        signed.payload, token_version=1, secret=SECRET, now=NOW + 119
    ).ok


def test_nonce_is_eight_alnum_chars_and_random() -> None:
    first = sign_ticket_payload(TICKET_ID, 1, SECRET, now=NOW)
    second = sign_ticket_payload(TICKET_ID, 1, SECRET, now=NOW)
    assert len(first.nonce) == 8 and first.nonce.isalnum()
    assert first.nonce != second.nonce
    assert first.payload != second.payload


def test_valid_one_second_before_expiry() -> None:
    result = verify_ticket_payload(
        PAYLOAD, token_version=1, secret=SECRET, now=NOW + 59
    )
    assert result.ok is True


def test_expired_exactly_at_ttl_boundary() -> None:
    # 有效期是 [now, now+60)：第 60 秒整开始视为过期。
    result = verify_ticket_payload(
        PAYLOAD, token_version=1, secret=SECRET, now=NOW + 60
    )
    assert result.reason == EXPIRED
    assert result.ticket_id is None


def test_expired_after_ttl() -> None:
    assert verify_ticket_payload(
        PAYLOAD, token_version=1, secret=SECRET, now=NOW + 61
    ).reason == EXPIRED


TAMPER_POSITIONS = [index for index, char in enumerate(PAYLOAD) if char != "."]


@pytest.mark.parametrize("index", TAMPER_POSITIONS)
def test_tampering_any_payload_char_yields_bad_signature(index: int) -> None:
    original = PAYLOAD[index]
    replacement = "Z" if original != "Z" else "Y"
    tampered = PAYLOAD[:index] + replacement + PAYLOAD[index + 1 :]
    assert tampered != PAYLOAD
    result = verify_ticket_payload(
        tampered, token_version=1, secret=SECRET, now=NOW
    )
    assert result.reason == BAD_SIGNATURE, (index, original, replacement)
    assert result.ticket_id is None


@pytest.mark.parametrize("index", [i for i, char in enumerate(PAYLOAD) if char == "."])
def test_tampering_a_separator_is_a_structural_error(index: int) -> None:
    # 点号是结构分隔符；改掉它就变成 4 段，属于 bad_format 而不是签名错误。
    tampered = PAYLOAD[:index] + "Z" + PAYLOAD[index + 1 :]
    assert verify_ticket_payload(
        tampered, token_version=1, secret=SECRET, now=NOW
    ).reason == BAD_FORMAT


def test_wrong_secret_is_bad_signature() -> None:
    result = verify_ticket_payload(
        PAYLOAD, token_version=1, secret="another-secret-0123456789", now=NOW
    )
    assert result.reason == BAD_SIGNATURE


def test_version_increment_yields_version_mismatch() -> None:
    result = verify_ticket_payload(
        PAYLOAD,
        token_version=2,
        secret=SECRET,
        now=NOW,
        stale_versions=recent_token_versions(2),
    )
    assert result.reason == VERSION_MISMATCH
    assert result.ticket_id is None


def test_stale_version_without_history_is_only_bad_signature() -> None:
    # 不传历史版本时无法把"旧版本"与"被篡改"区分开，只能保守报 bad_signature。
    result = verify_ticket_payload(PAYLOAD, token_version=2, secret=SECRET, now=NOW)
    assert result.reason == BAD_SIGNATURE


def test_current_version_after_rotation_still_verifies() -> None:
    rotated = sign_ticket_payload(
        TICKET_ID, 2, SECRET, now=NOW, nonce=NONCE
    )
    result = verify_ticket_payload(
        rotated.payload,
        token_version=2,
        secret=SECRET,
        now=NOW,
        stale_versions=recent_token_versions(2),
    )
    assert result.ok is True


@pytest.mark.parametrize(
    "payload",
    ["", "T1", "T1.abc.123.abcdefgh", "T1.abc.123.abcdefgh.sig.extra", "x" * 300],
)
def test_structurally_invalid_payloads_are_bad_format(payload: str) -> None:
    result = verify_ticket_payload(
        payload, token_version=1, secret=SECRET, now=NOW
    )
    assert result.reason == BAD_FORMAT


def test_verify_uses_constant_time_compare(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    original = ticket_qr.hmac.compare_digest

    def spy(left, right):  # type: ignore[no-untyped-def]
        calls.append(1)
        return original(left, right)

    monkeypatch.setattr(ticket_qr.hmac, "compare_digest", spy)
    assert verify_ticket_payload(
        PAYLOAD, token_version=1, secret=SECRET, now=NOW
    ).ok
    assert calls, "验签必须走 hmac.compare_digest"


def test_base62_roundtrip_for_random_uuids() -> None:
    for _ in range(200):
        value = uuid.uuid4()
        encoded = ticket_id_to_base62(value)
        assert encoded and len(encoded) <= 24
        assert set(encoded) <= set(ticket_qr.BASE62_ALPHABET)
        assert base62_to_ticket_id(encoded) == value


def test_base62_of_zero_and_one() -> None:
    assert ticket_id_to_base62(uuid.UUID(int=0)) == "0"
    assert ticket_id_to_base62(uuid.UUID(int=1)) == "1"


def test_base62_decode_rejects_illegal_input() -> None:
    with pytest.raises(QrFormatError):
        base62_to_ticket_id("ab.cd")
    with pytest.raises(QrFormatError):
        base62_to_ticket_id("Z" * 25)


def test_payload_carries_no_personal_information() -> None:
    # 令牌只允许出现 base62 段、点号与 base64url 签名，没有姓名/手机号的落脚处。
    assert set(PAYLOAD) <= set(
        ticket_qr.BASE62_ALPHABET + ".-_"
    )
    assert "13800000000" not in PAYLOAD


def test_sign_rejects_bad_arguments() -> None:
    with pytest.raises(ValueError):
        sign_ticket_payload(TICKET_ID, 1, SECRET, now=NOW, ttl_seconds=0)
    with pytest.raises(ValueError):
        sign_ticket_payload(TICKET_ID, 1, SECRET, now=NOW, ttl_seconds=7200)
    with pytest.raises(ValueError):
        sign_ticket_payload(TICKET_ID, 1, SECRET, now=NOW, nonce="short")
    with pytest.raises(ValueError):
        sign_ticket_payload(TICKET_ID, 1, "short-secret", now=NOW)
    with pytest.raises(ValueError):
        sign_ticket_payload(TICKET_ID, -1, SECRET, now=NOW)
