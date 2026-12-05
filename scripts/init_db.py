"""按模型建表（演示与本地联调用；生产由主仓 Alembic 管理）。

用法::

    python -m scripts.init_db
"""

from __future__ import annotations

from app.config import load_settings
from app.db import build_engine, init_schema


def main() -> None:
    settings = load_settings()
    engine = build_engine(settings.database_url)
    init_schema(engine)
    print("schema_ready")


if __name__ == "__main__":
    main()
