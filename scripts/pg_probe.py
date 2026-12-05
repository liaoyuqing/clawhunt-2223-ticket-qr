"""建一个一次性验收库（不存在才建），并打印服务端版本行。

用法::

    python -m scripts.pg_probe --database ticket2223_check
    python -m scripts.pg_probe --database ticket2223_check --drop

连接参数与 DATABASE_URL 一致，只是把库名换成 postgres 去执行 CREATE/DROP DATABASE。
"""

from __future__ import annotations

import argparse
import os

import psycopg
from sqlalchemy.engine import make_url

from app.config import normalize_database_url


def admin_dsn(url: str) -> str:
    parsed = make_url(url.replace("postgresql+psycopg://", "postgresql://", 1))
    if not parsed.host:
        raise SystemExit("DATABASE_URL 必须带主机名，脚本不做任何默认主机猜测")
    parts = [
        "host=" + parsed.host,
        "port=" + str(parsed.port or 5432),
        "user=" + (parsed.username or "postgres"),
        "dbname=postgres",
    ]
    if parsed.password:
        parts.append("password=" + parsed.password)
    return " ".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", required=True, help="要建/删的库名")
    parser.add_argument("--drop", action="store_true", help="改为删除这个库")
    args = parser.parse_args()

    # 只关心连接串，不碰密钥，所以直接用 normalize_database_url 而不是 load_settings。
    url = normalize_database_url(os.environ.get("DATABASE_URL") or "")
    with psycopg.connect(admin_dsn(url), autocommit=True, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            if args.drop:
                cur.execute("select 1 from pg_database where datname = %s", (args.database,))
                if cur.fetchone():
                    cur.execute("drop database " + args.database + " with (force)")
                    print("database_dropped " + args.database)
                else:
                    print("database_absent " + args.database)
            else:
                cur.execute("select 1 from pg_database where datname = %s", (args.database,))
                exists = cur.fetchone() is not None
                if exists:
                    print("database_exists " + args.database)
                else:
                    cur.execute("create database " + args.database)
                    print("database_created " + args.database)
            cur.execute("select version()")
            print("server_version " + cur.fetchone()[0].split(" on ")[0])

    # 订单统一技术约定是 PostgreSQL 16 + pgvector；库建好后把扩展装上，供后续功能复用。
    if not args.drop:
        target = admin_dsn(url).replace("dbname=postgres", "dbname=" + args.database)
        with psycopg.connect(target, autocommit=True, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute("create extension if not exists vector")
                cur.execute("select extversion from pg_extension where extname = %s", ("vector",))
                row = cur.fetchone()
                print("pgvector " + (row[0] if row else "missing"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
