"""应用工厂。测试与生产都从这里拿到同一个 app 结构。"""

from __future__ import annotations

from fastapi import FastAPI
from sqlalchemy.engine import Engine

from . import __version__
from .clock import Clock, system_clock
from .config import Settings, load_settings
from .db import build_engine, build_session_factory, require_migrated_schema
from .routes_tickets import router as tickets_router


def create_app(
    *,
    settings: Settings | None = None,
    engine: Engine | None = None,
    clock: Clock | None = None,
    require_schema: bool = True,
) -> FastAPI:
    """组装应用。三处可注入：配置、数据库引擎、时钟（测试冻结时间用）。

    require_schema 默认开启：启动时核对 5 张业务表与 alembic 版本，
    库没迁移就直接起不来，避免把「表是 create_all 建的」这种环境当成验收环境。
    """

    settings = settings or load_settings()
    engine = engine or build_engine(settings.database_url)
    if require_schema:
        require_migrated_schema(engine)

    app = FastAPI(
        title="会员空间平台 · 电子票动态二维码令牌",
        description="GET /api/mini/tickets/{signup_id}：本人票据查询 + T1 动态令牌签发",
        version=__version__,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)
    app.state.clock = clock or system_clock

    app.include_router(tickets_router)

    @app.get("/healthz", tags=["ops"], summary="存活探针")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "mini-ticket-qr", "version": __version__}

    return app
