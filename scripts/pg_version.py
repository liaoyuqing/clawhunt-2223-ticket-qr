"""打印数据库身份与版本：服务端版本、库名、schema、pgvector、alembic 版本。

证据里的「跑在 PostgreSQL 16 上」这句话由它产出，而不是靠说明文字。
"""

from __future__ import annotations

import psycopg
from sqlalchemy import create_engine, text

from app.config import load_settings
from app.db import require_migrated_schema


def main() -> int:
    url = load_settings().database_url
    dsn = url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute("select version()")
            print("server_version " + cur.fetchone()[0])
            cur.execute("select current_database(), current_user, current_schema()")
            dbname, user, schema = cur.fetchone()
            print("database " + dbname + " user " + user + " schema " + schema)
            cur.execute("select extversion from pg_extension where extname = %s", ("vector",))
            row = cur.fetchone()
            print("pgvector " + (row[0] if row else "not-installed"))
            cur.execute("show server_encoding")
            print("server_encoding " + cur.fetchone()[0])
    engine = create_engine(url, future=True)
    try:
        print("alembic_revision " + require_migrated_schema(engine))
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
