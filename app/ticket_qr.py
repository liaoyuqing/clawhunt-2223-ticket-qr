"""电子票动态二维码令牌：签名 / 验签纯函数。

本模块不读环境变量、不访问数据库、不取系统时间：密钥、token_version 与
"当前时间" 全部由调用方显式传入。因此同一组输入永远得到同一结果，测试可以
把时间冻结在任意一刻，不需要真实等待 60 秒。

payload 结构（点号分隔的五段）::

    T1.<base62(ticket_id)>.<exp 秒>.<8 位 nonce>.<sig>

签名消息是"前四段 + token_version"，同样用点号连成第五段::

    T1.<base62>.<exp>.<nonce>.<token_version>

sig = base64url_nopad(HMAC-SHA256(secret, 签名消息)[:16])，固定 22 个字符。
token_version 只参与签名、不出现在二维码内容里，所以换版本后旧码会验签失败，
由调用方把历史的版本号作为 stale_versions 传入，即可把这类失败归因为
version_mismatch，而不是笼统的 bad_signature。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets as _secrets
from dataclasses import dataclass
from typing import Iterable, Sequence
from uuid import UUID

BASE62_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_BASE62_INDEX = {char: index for index, char in enumerate(BASE62_ALPHABET)}

PAYLOAD_PREFIX = "T1"
SEGMENT_COUNT = 5
NONCE_LENGTH = 8
SIGNATURE_LENGTH = 22
MAX_PAYLOAD_LENGTH = 256
MAX_TICKET_ID_SEGMENT = 24
MIN_SECRET_LENGTH = 16
DEFAULT_TTL_SECONDS = 60

BAD_FORMAT = "bad_format"
BAD_SIGNATURE = "bad_signature"
EXPIRED = "expired"
VERSION_MISMATCH = "version_mismatch"
FAILURE_REASONS = (BAD_FORMAT, BAD_SIGNATURE, EXPIRED, VERSION_MISMATCH)

_SIGNATURE_ALPHABET = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
)


class QrFormatError(ValueError):
    """payload 结构不合法。验证入口内部会把它翻译成 bad_format。"""


@dataclass(frozen=True)
class TicketPayload:
    """签好的二维码令牌。expires_at 是 unix 秒，与 payload 第三段同值。"""

    payload: str
    expires_at: int
    nonce: str
    signature: str


@dataclass(frozen=True)
class VerifyResult:
    """验签结果：ok 时给 ticket_id，失败时给四类原因之一。"""

    ticket_id: str | None
    reason: str | None

    @property
    def ok(self) -> bool:
        return self.reason is None

    @classmethod
    def success(cls, ticket_id: str) -> "VerifyResult":
        return cls(ticket_id=ticket_id, reason=None)

    @classmethod
    def failure(cls, reason: str) -> "VerifyResult":
        if reason not in FAILURE_REASONS:
            raise ValueError(f"未知失败原因: {reason}")
        return cls(ticket_id=None, reason=reason)


def _encode_int(value: int) -> str:
    if value < 0:
        raise ValueError("base62 只编码非负整数")
    if value == 0:
        return BASE62_ALPHABET[0]
    digits: list[str] = []
    while value:
        value, remainder = divmod(value, 62)
        digits.append(BASE62_ALPHABET[remainder])
    return "".join(reversed(digits))


def _decode_int(text: str) -> int:
    if not text:
        raise QrFormatError("base62 段为空")
    value = 0
    for char in text:
        digit = _BASE62_INDEX.get(char)
        if digit is None:
            raise QrFormatError("base62 段含非法字符")
        value = value * 62 + digit
    return value


def ticket_id_to_base62(ticket_id: UUID | str) -> str:
    """UUID 转 base62：把 128 位整数按 62 进制写出来，长度不超过 22。"""

    try:
        uuid_value = ticket_id if isinstance(ticket_id, UUID) else UUID(str(ticket_id))
    except (ValueError, AttributeError, TypeError) as exc:
        raise QrFormatError("ticket_id 不是合法 UUID") from exc
    return _encode_int(int.from_bytes(uuid_value.bytes, "big"))


def base62_to_ticket_id(text: str) -> UUID:
    """base62 还原 UUID；长度或数值越界一律按格式错误处理。"""

    if not text or len(text) > MAX_TICKET_ID_SEGMENT:
        raise QrFormatError("base62 段长度不合法")
    value = _decode_int(text)
    if value >= 1 << 128:
        raise QrFormatError("base62 段超出 UUID 取值范围")
    return UUID(int=value)


def build_signing_message(segments: Sequence[str], token_version: int) -> bytes:
    """签名消息 = 前四段用点号连接，再接一段 token_version。"""

    if len(segments) != SEGMENT_COUNT - 1:
        raise ValueError("签名消息需要 4 段")
    if not isinstance(token_version, int) or isinstance(token_version, bool):
        raise ValueError("token_version 必须是整数")
    if token_version < 0:
        raise ValueError("token_version 不能为负")
    return (".".join(segments) + "." + str(token_version)).encode("utf-8")


def compute_signature(secret: str, message: bytes) -> str:
    """HMAC-SHA256 取前 16 字节，再 base64url 无填充编码。"""

    if not isinstance(secret, str) or len(secret) < MIN_SECRET_LENGTH:
        raise ValueError(f"密钥至少 {MIN_SECRET_LENGTH} 个字符")
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:16]).decode("ascii").rstrip("=")


def sign_ticket_payload(
    ticket_id: UUID | str,
    token_version: int,
    secret: str,
    *,
    now: int,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    nonce: str | None = None,
) -> TicketPayload:
    """签发一个 T1 令牌。

    now 必须显式传入（时间冻结靠它）；nonce 只在测试里固定，生产走随机 8 位。
    """

    if not isinstance(now, int) or isinstance(now, bool):
        raise ValueError("now 必须是 unix 秒整数")
    if not isinstance(ttl_seconds, int) or isinstance(ttl_seconds, bool):
        raise ValueError("ttl_seconds 必须是整数")
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds 必须为正")
    if ttl_seconds > 3600:
        raise ValueError("ttl_seconds 不得超过 3600")

    encoded_id = ticket_id_to_base62(ticket_id)
    expires_at = now + ttl_seconds

    if nonce is None:
        nonce = "".join(_secrets.choice(BASE62_ALPHABET) for _ in range(NONCE_LENGTH))
    else:
        if len(nonce) != NONCE_LENGTH or not nonce.isascii() or not nonce.isalnum():
            raise ValueError("nonce 必须是 8 位 ASCII 字母数字")

    segments = (PAYLOAD_PREFIX, encoded_id, str(expires_at), nonce)
    signature = compute_signature(secret, build_signing_message(segments, token_version))
    payload = ".".join(segments + (signature,))
    if len(payload) > MAX_PAYLOAD_LENGTH:
        raise ValueError("payload 超长")
    return TicketPayload(
        payload=payload, expires_at=expires_at, nonce=nonce, signature=signature
    )


def recent_token_versions(current: int, window: int = 5) -> tuple[int, ...]:
    """返回当前版本之前最近 window 个版本，供验签区分 version_mismatch。"""

    if current <= 0:
        return ()
    start = max(0, current - window)
    return tuple(range(current - 1, start - 1, -1))


def _signature_matches(
    segments: Sequence[str],
    signature: str,
    keys: Sequence[str],
    versions: Sequence[int],
) -> tuple[bool, int | None]:
    """在候选版本与候选密钥里找命中的组合，返回 (是否命中, 命中的版本)。"""

    for version in versions:
        message = build_signing_message(segments, version)
        for key in keys:
            if hmac.compare_digest(compute_signature(key, message), signature):
                return True, version
    return False, None


def verify_ticket_payload(
    payload: str,
    *,
    token_version: int,
    secret: str,
    now: int,
    secret_prev: str | None = None,
    stale_versions: Iterable[int] = (),
) -> VerifyResult:
    """校验 T1 令牌，返回 ticket_id 或失败原因。

    判定顺序（先结构、再签名、再版本、最后时效）：

    1. 结构不合法 -> bad_format（不是五段、签名段长度或字符集不对等）
    2. 当前密钥与 PREV 密钥、当前版本与 stale_versions 都验不过 -> bad_signature
    3. 签名成立但版本是历史版本 -> version_mismatch
    4. 签名与版本都成立但 now >= exp -> expired
    5. 否则成功，返回 ticket_id(UUID 字符串)

    签名比较一律走 hmac.compare_digest（常量时间），不会因为前缀匹配长度
    不同而泄漏时序信息。
    """

    if not isinstance(payload, str):
        return VerifyResult.failure(BAD_FORMAT)
    text = payload.strip()
    if not text or len(text) > MAX_PAYLOAD_LENGTH:
        return VerifyResult.failure(BAD_FORMAT)

    segments = text.split(".")
    if len(segments) != SEGMENT_COUNT:
        return VerifyResult.failure(BAD_FORMAT)

    signature = segments[4]
    if len(signature) != SIGNATURE_LENGTH or any(
        char not in _SIGNATURE_ALPHABET for char in signature
    ):
        return VerifyResult.failure(BAD_FORMAT)

    keys = [secret]
    if secret_prev:
        keys.append(secret_prev)

    versions: list[int] = [token_version]
    for version in stale_versions:
        if isinstance(version, int) and version not in versions and version >= 0:
            versions.append(version)

    matched, matched_version = _signature_matches(
        segments[:4], signature, keys, versions
    )
    if not matched:
        return VerifyResult.failure(BAD_SIGNATURE)
    if matched_version != token_version:
        return VerifyResult.failure(VERSION_MISMATCH)

    prefix, encoded_id, raw_exp, nonce = segments[:4]
    if prefix != PAYLOAD_PREFIX:
        return VerifyResult.failure(BAD_FORMAT)
    try:
        ticket_id = base62_to_ticket_id(encoded_id)
    except QrFormatError:
        return VerifyResult.failure(BAD_FORMAT)
    if not raw_exp.isdigit() or len(raw_exp) > 12:
        return VerifyResult.failure(BAD_FORMAT)
    expires_at = int(raw_exp)
    if len(nonce) != NONCE_LENGTH or not nonce.isascii() or not nonce.isalnum():
        return VerifyResult.failure(BAD_FORMAT)

    if not isinstance(now, int) or isinstance(now, bool):
        raise ValueError("now 必须是 unix 秒整数")
    if now >= expires_at:
        return VerifyResult.failure(EXPIRED)

    return VerifyResult.success(str(ticket_id))
