"""SQLAlchemy 2.0 模型。

业务表按平台统一约定带 id(UUID)、org_id、site_id、created_at、created_by、
updated_at、deleted_at（软删除）。本子服务只落地电子票查询需要的五张表，
字段命名与主仓一致，合入时可直接换成 Alembic 管理的同名表。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class Base(DeclarativeBase):
    pass


class OrgScopedMixin:
    """平台统一约定：机构、站点归属与审计时间戳。"""

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MiniMember(OrgScopedMixin, Base):
    """会员主体。手机号与邮箱只用于登录与通知，绝不进入票据响应。"""

    __tablename__ = "mini_members"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(128), nullable=True)
    company: Mapped[str | None] = mapped_column(String(128), nullable=True)


class MiniSession(Base):
    """小程序登录态：库里只存 token 的 SHA-256，泄库也无法直接冒用。"""

    __tablename__ = "mini_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("mini_members.id"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MiniEvent(OrgScopedMixin, Base):
    """活动。end_at 决定票据是否进入 expired（活动已结束）。"""

    __tablename__ = "mini_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    venue_name: Mapped[str] = mapped_column(String(200), nullable=False)


class MiniSignup(OrgScopedMixin, Base):
    """报名记录。form_snapshot 是报名时定格的表单值，展示姓名与企业。"""

    __tablename__ = "mini_signups"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("mini_events.id"), nullable=False, index=True
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("mini_members.id"), nullable=False, index=True
    )
    ticket_no: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="confirmed")
    form_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )


class MiniTicket(OrgScopedMixin, Base):
    """票据本体。token_version 是二维码令牌的版本闸门，作废与签到时间也在这里。"""

    __tablename__ = "mini_tickets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    signup_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("mini_signups.id"), nullable=False, unique=True
    )
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
