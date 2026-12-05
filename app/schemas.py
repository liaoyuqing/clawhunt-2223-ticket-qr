"""接口出入参模型。响应里只有票据展示需要的字段，不出现任何联系方式。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class EventSummary(BaseModel):
    """活动摘要：标题、开始时间、场地。"""

    title: str
    start_at: datetime
    venue_name: str


class HolderSummary(BaseModel):
    """持票人：只给姓名与企业，手机号与邮箱一律不出响应。"""

    name: str
    company: str


class TicketResponse(BaseModel):
    """GET /api/mini/tickets/{signup_id} 的响应。

    status 非 valid 时 qr_payload 与 qr_expires_at 都不下发（字段整体缺失）。
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "ticket_no": "TKT-2026-000101",
                "event": {
                    "title": "2026 冬季产业资源对接会",
                    "start_at": "2026-12-12T02:00:00Z",
                    "venue_name": "云栖会客厅 A 厅",
                },
                "holder": {"name": "林晚晴", "company": "晨屿科技"},
                "status": "valid",
                "qr_payload": "T1.3k...snip...AbC",
                "qr_expires_at": 1798451460,
                "server_time": 1798451400,
            }
        }
    )

    ticket_no: str
    event: EventSummary
    holder: HolderSummary
    status: str
    qr_payload: str | None = None
    qr_expires_at: int | None = None
    server_time: int


class ErrorResponse(BaseModel):
    detail: str
