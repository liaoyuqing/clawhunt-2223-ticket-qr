"""演示与测试共用的虚构数据。

全部姓名、企业、手机号、邮箱均为虚构样例，不含任何真实个人信息。
seed_demo 只 add+flush，不 commit，由调用方决定事务边界。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from .models import MiniEvent, MiniMember, MiniSession, MiniSignup, MiniTicket
from .security import issue_session_token

ORG_ID = UUID("11111111-1111-4111-8111-111111111111")
SITE_ID = UUID("22222222-2222-4222-8222-222222222222")
DEFAULT_TTL_SECONDS = 60


@dataclass
class DemoDataset:
    """种子数据索引：按语义键取 id 与登录态明文，便于脚本与测试直接引用。"""

    members: dict[str, str] = field(default_factory=dict)
    sessions: dict[str, str] = field(default_factory=dict)
    events: dict[str, str] = field(default_factory=dict)
    signups: dict[str, str] = field(default_factory=dict)
    tickets: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, dict[str, str]]:
        return {
            "members": self.members,
            "sessions": self.sessions,
            "events": self.events,
            "signups": self.signups,
            "tickets": self.tickets,
        }


def _aware(base: datetime, offset_seconds: int) -> datetime:
    return base + timedelta(seconds=offset_seconds)


def seed_demo(
    session: Session,
    *,
    now: int,
    session_ttl_seconds: int = 3600,
) -> DemoDataset:
    """写入三会员、三活动、六条报名及其票据，覆盖四种 status。"""

    base_time = datetime.fromtimestamp(now, tz=timezone.utc)
    dataset = DemoDataset()

    def add_member(key: str, name: str, company: str, phone: str, email: str) -> MiniMember:
        member = MiniMember(
            org_id=ORG_ID,
            site_id=SITE_ID,
            name=name,
            company=company,
            phone=phone,
            email=email,
        )
        session.add(member)
        session.flush()
        dataset.members[key] = str(member.id)
        return member

    def add_event(
        key: str, title: str, start_offset: int, duration: int, venue: str
    ) -> MiniEvent:
        event = MiniEvent(
            org_id=ORG_ID,
            site_id=SITE_ID,
            title=title,
            start_at=_aware(base_time, start_offset),
            end_at=_aware(base_time, start_offset + duration),
            venue_name=venue,
        )
        session.add(event)
        session.flush()
        dataset.events[key] = str(event.id)
        return event

    def add_signup(
        key: str,
        *,
        member: MiniMember,
        event: MiniEvent,
        ticket_no: str,
        snapshot: dict[str, str],
        token_version: int = 1,
        used_at: datetime | None = None,
        revoked_at: datetime | None = None,
        revoked_reason: str | None = None,
        deleted: bool = False,
    ) -> MiniSignup:
        signup = MiniSignup(
            org_id=ORG_ID,
            site_id=SITE_ID,
            event_id=event.id,
            member_id=member.id,
            ticket_no=ticket_no,
            status="confirmed",
            form_snapshot=snapshot,
            deleted_at=_aware(base_time, -3600) if deleted else None,
        )
        session.add(signup)
        session.flush()
        ticket = MiniTicket(
            org_id=ORG_ID,
            site_id=SITE_ID,
            signup_id=signup.id,
            token_version=token_version,
            used_at=used_at,
            revoked_at=revoked_at,
            revoked_reason=revoked_reason,
        )
        session.add(ticket)
        session.flush()
        dataset.signups[key] = str(signup.id)
        dataset.tickets[key] = str(ticket.id)
        return signup

    def add_session(member: MiniMember) -> str:
        token, token_hash = issue_session_token()
        session.add(
            MiniSession(
                member_id=member.id,
                token_hash=token_hash,
                expires_at=now + session_ttl_seconds,
            )
        )
        session.flush()
        return token

    lin = add_member("lin", "林晚晴", "晨屿科技", "13800000000", "lin@example.com")
    su = add_member("su", "苏航", "北麓设计", "13800000001", "su@example.com")
    zhou = add_member("zhou", "周棠", "青禾咨询", "13800000002", "zhou@example.com")

    summit = add_event(
        "summit", "2026 冬季产业资源对接会", 7 * 86400, 4 * 3600, "云栖会客厅 A 厅"
    )
    salon = add_event("salon", "会员企业闭门沙龙", -3 * 86400, 3 * 3600, "湖畔厅")
    forum = add_event(
        "forum", "年度会员大会", 30 * 86400, 6 * 3600, "星港会展中心 2 号厅"
    )

    snapshot_lin = {
        "name": "林晚晴",
        "company": "晨屿科技",
        "title": "运营总监",
        "phone": "13800000000",
        "email": "lin@example.com",
        "remark": "对产业对接专场感兴趣",
    }
    snapshot_su = {
        "name": "苏航",
        "company": "北麓设计",
        "title": "合伙人",
        "phone": "13800000001",
        "email": "su@example.com",
    }

    add_signup(
        "valid", member=lin, event=summit, ticket_no="TKT-2026-000101", snapshot=snapshot_lin
    )
    add_signup(
        "used",
        member=lin,
        event=forum,
        ticket_no="TKT-2026-000102",
        snapshot=snapshot_lin,
        used_at=_aware(base_time, -1800),
    )
    add_signup(
        "revoked",
        member=lin,
        event=summit,
        ticket_no="TKT-2026-000103",
        snapshot=snapshot_lin,
        revoked_at=_aware(base_time, -86400),
        revoked_reason="重复报名合并",
    )
    add_signup(
        "expired",
        member=lin,
        event=salon,
        ticket_no="TKT-2026-000104",
        snapshot=snapshot_lin,
    )
    add_signup(
        "other_member",
        member=su,
        event=summit,
        ticket_no="TKT-2026-000105",
        snapshot=snapshot_su,
    )
    add_signup(
        "deleted",
        member=lin,
        event=summit,
        ticket_no="TKT-2026-000106",
        snapshot=snapshot_lin,
        deleted=True,
    )
    add_signup(
        "rotated",
        member=zhou,
        event=summit,
        ticket_no="TKT-2026-000107",
        snapshot={
            "name": "周棠",
            "company": "青禾咨询",
            "phone": "13800000002",
            "email": "zhou@example.com",
        },
        token_version=3,
    )

    dataset.sessions["lin"] = add_session(lin)
    dataset.sessions["su"] = add_session(su)
    dataset.sessions["zhou"] = add_session(zhou)
    return dataset
