"""会员小程序票据接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from .config import Settings
from .deps import get_clock, get_db, get_settings, require_member
from .models import MiniMember
from .schemas import ErrorResponse, TicketResponse
from .service import fetch_ticket_view

router = APIRouter(prefix="/api/mini/tickets", tags=["mini-tickets"])


@router.get(
    "/{signup_id}",
    response_model=TicketResponse,
    response_model_exclude_none=True,
    summary="查询本人的电子票并下发动态二维码令牌",
    responses={
        401: {"model": ErrorResponse, "description": "登录态缺失或失效"},
        404: {"model": ErrorResponse, "description": "报名不存在或不属于当前会员"},
    },
)
def get_ticket(
    signup_id: str,
    response: Response,
    member: MiniMember = Depends(require_member),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    clock=Depends(get_clock),
) -> TicketResponse:
    """"他人 signup_id"与"不存在的 signup_id"返回完全一致的 404，避免枚举。"""

    view = fetch_ticket_view(
        session,
        signup_id=signup_id,
        member_id=member.id,
        now=clock(),
        settings=settings,
    )
    if view is None:
        raise HTTPException(status_code=404, detail="not_found")

    # 动态令牌不能进任何中间缓存或小程序本地缓存。
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return view
