"""FastAPI 依赖：配置、时钟、数据库会话与当前会员身份。"""

from __future__ import annotations

from typing import Iterator

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .clock import Clock
from .config import Settings
from .models import MiniMember, MiniSession
from .security import MINI_SESSION_HEADER, hash_session_token


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_clock(request: Request) -> Clock:
    return request.app.state.clock


def get_db(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def lookup_session_member(
    session: Session, token: str, now: int
) -> MiniMember | None:
    """按 token 找未过期、未撤销的登录态对应的会员。"""

    if not token:
        return None
    token_hash = hash_session_token(token)
    row = session.scalar(
        select(MiniSession).where(
            MiniSession.token_hash == token_hash,
            MiniSession.revoked_at.is_(None),
        )
    )
    if row is None or row.expires_at <= now:
        return None
    member = session.get(MiniMember, row.member_id)
    if member is None or member.deleted_at is not None:
        return None
    return member


def require_member(
    session: Session = Depends(get_db),
    clock: Clock = Depends(get_clock),
    mini_session_token: str | None = Header(
        default=None, alias=MINI_SESSION_HEADER, description="小程序登录态"
    ),
) -> MiniMember:
    """未登录或登录态失效统一 401；资源归属校验放在各自路由里做。"""

    member = lookup_session_member(session, mini_session_token or "", clock())
    if member is None:
        raise HTTPException(status_code=401, detail="invalid_session")
    return member
