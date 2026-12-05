"""uvicorn 入口：uvicorn app.asgi:app。

单独成文件是为了让 app.main 只暴露工厂，测试导入时不会因为缺环境变量或
顺手建库而失败。
"""

from __future__ import annotations

from .main import create_app

app = create_app()
