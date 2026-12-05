"""票据视图组装：归属校验、状态推导、按状态决定是否签发二维码。"""

from __future__ import annotations

import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .clock import to_utc
from .config import Settings
from .models import MiniEvent, MiniSignup, MiniTicket
from .schemas import EventSummary, HolderSummary, TicketResponse
from .ticket_qr import sign_ticket_payload

STATUS_VALID = "valid"
STATUS_USED = "used"
STATUS_REVOKED = "revoked"
STATUS_EXPIRED = "expired"


def derive_ticket_status(
    *,
    revoked_at: datetime | None,
    used_at: datetime | None,
    event_end_at: datetime,
    now: int,
) -> str:
    """状态优先级：已作废 > 已签到 > 活动已结束 > 有效。

    作废优先于签到，避免一张已经核销过的票在被作废后继续显示"已签到"而掩盖
    风控动作；已签到优先于活动结束，保留核销事实。
    """

    if revoked_at is not None:
        return STATUS_REVOKED
    if used_at is not None:
        return STATUS_USED
    if now >= int(to_utc(event_end_at).timestamp()):
        return STATUS_EXPIRED
    return STATUS_VALID


def fetch_ticket_view(
    session: Session,
    *,
    signup_id: str,
    member_id: UUID,
    now: int,
    settings: Settings,
) -> TicketResponse | None:
    """只返回"这个登录态自己的报名"；不存在、非本人、已软删一律 None（上层 404）。"""

    try:
        signup_uuid = UUID(str(signup_id))
    except (ValueError, AttributeError, TypeError):
        return None

    row = session.execute(
        select(MiniSignup, MiniTicket, MiniEvent)
        .join(MiniTicket, MiniTicket.signup_id == MiniSignup.id)
        .join(MiniEvent, MiniEvent.id == MiniSignup.event_id)
        .where(
            MiniSignup.id == signup_uuid,
            MiniSignup.member_id == member_id,
            MiniSignup.deleted_at.is_(None),
            MiniTicket.deleted_at.is_(None),
            MiniEvent.deleted_at.is_(None),
        )
    ).first()
    if row is None:
        return None

    signup, ticket, event = row
    status = derive_ticket_status(
        revoked_at=ticket.revoked_at,
        used_at=ticket.used_at,
        event_end_at=event.end_at,
        now=now,
    )

    qr_payload: str | None = None
    qr_expires_at: int | None = None
    if status == STATUS_VALID:
        signed = sign_ticket_payload(
            ticket.id,
            ticket.token_version,
            settings.ticket_qr_secret,
            now=now,
            ttl_seconds=settings.ticket_qr_ttl_seconds,
        )
        qr_payload = signed.payload
        qr_expires_at = signed.expires_at

    snapshot = signup.form_snapshot or {}
    return TicketResponse(
        ticket_no=signup.ticket_no,
        event=EventSummary(
            title=event.title,
            start_at=to_utc(event.start_at),
            venue_name=event.venue_name,
        ),
        holder=HolderSummary(
            name=str(snapshot.get("name") or ""),
            company=str(snapshot.get("company") or ""),
        ),
        status=status,
        qr_payload=qr_payload,
        qr_expires_at=qr_expires_at,
        server_time=now,
    )
