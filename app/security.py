"""小程序登录态：不透明 token + SHA-256 落库，请求头 X-Mini-Session 携带。"""

from __future__ import annotations

import hashlib
import secrets

MINI_SESSION_HEADER = "X-Mini-Session"
SESSION_TOKEN_BYTES = 32


def hash_session_token(token: str) -> str:
    """库里只存哈希：即使库被拖走也无法反推可用的登录态。"""

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_session_token() -> tuple[str, str]:
    """生成明文 token 与入库哈希，二者只在签发时同时出现。"""

    token = secrets.token_urlsafe(SESSION_TOKEN_BYTES)
    return token, hash_session_token(token)
