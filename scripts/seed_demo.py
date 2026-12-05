"""建表并写入虚构演示数据，打印（或写出）登录态与各条报名 id。

用法::

    python -m scripts.seed_demo
    python -m scripts.seed_demo --out dataset.json
"""

from __future__ import annotations

import argparse
import json
import pathlib

from app.clock import system_clock
from app.config import load_settings
from app.db import (
    build_engine,
    build_session_factory,
    require_migrated_schema,
    reset_ticket_data,
)
from app.seed import seed_demo


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", help="把数据集写进这个 UTF-8 JSON 文件")
    args = parser.parse_args()

    settings = load_settings()
    engine = build_engine(settings.database_url)
    require_migrated_schema(engine)
    reset_ticket_data(engine)
    now = system_clock()
    factory = build_session_factory(engine)
    with factory() as session:
        dataset = seed_demo(session, now=now)
        session.commit()

    text = json.dumps(dataset.as_dict(), ensure_ascii=False, indent=2)
    if args.out:
        pathlib.Path(args.out).write_text(text, encoding="utf-8")
        print(f"dataset_written {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
