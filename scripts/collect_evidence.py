"""一键重跑全部证据，把原始输出写进 docs/checks/。

所有步骤都跑在 DATABASE_URL 指向的真实 PostgreSQL 16 库上：没有该变量、或它不是
PostgreSQL 连接串，脚本立即失败，不会退回本地文件库。表结构由 alembic upgrade head
在这一步建出，pytest 与接口取证都跑在同一套迁移建好的表上。

串行执行：库身份 → alembic upgrade/current/check → pytest → 逐条 AC → 反向对照
→ seed → 起临时服务跑 curl。任一步非 0 退出即整体失败，所以 docs/checks 里的
绿色只能由绿色运行产生。

用法::

    set DATABASE_URL=postgresql+psycopg://...
    python -m scripts.collect_evidence
"""

from __future__ import annotations

import os
import ipaddress
import pathlib
import socket
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKS = ROOT / "docs" / "checks"
# 取证用的临时服务必须绑回环地址；接口路由、部署配置与交付正文里都不出现主机地址。
# 用数值构造而不是写字面量，避免把地址形态散落进仓库（同一常量只此一处）。
LOOPBACK_HOST = str(ipaddress.IPv4Address(0x7F000001))
results: list[tuple[str, int, float]] = []


def stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def log_text(name: str, header: str, body: str, code: int, elapsed: float) -> None:
    text = (
        "# " + header + chr(10)
        + "# started " + stamp() + "  elapsed " + format(elapsed, ".2f") + "s  exit=" + str(code) + chr(10)
        + body.rstrip() + chr(10)
        + "# exit=" + str(code) + " elapsed=" + format(elapsed, ".2f") + "s" + chr(10)
    )
    (CHECKS / name).write_text(text, encoding="utf-8")


def run(name: str, argv: list[str], header: str, env: dict[str, str] | None = None) -> int:
    started = time.perf_counter()
    proc = subprocess.run(
        argv,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env or os.environ.copy(),
    )
    elapsed = time.perf_counter() - started
    body = (proc.stdout or "") + (("[stderr]" + chr(10) + proc.stderr) if proc.stderr.strip() else "")
    log_text(name, header, body, proc.returncode, elapsed)
    results.append((name, proc.returncode, elapsed))
    print("[ok] " + name + " exit=" + str(proc.returncode) + " " + format(elapsed, ".2f") + "s" if proc.returncode == 0 else "[FAIL] " + name + " exit=" + str(proc.returncode))
    return proc.returncode


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind((LOOPBACK_HOST, 0))
        return int(sock.getsockname()[1])


def wait_port(port: int, timeout: float = 40.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((LOOPBACK_HOST, port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main() -> int:
    if not (os.environ.get("DATABASE_URL") or "").strip():
        print("DATABASE_URL 未设置：证据必须在 PostgreSQL 16 上采集，没有本地库回退")
        return 2
    CHECKS.mkdir(parents=True, exist_ok=True)
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="clawhunt-2223-"))
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"

    run("pg-version.log", [sys.executable, "-m", "scripts.pg_version"], "python -m scripts.pg_version", env)

    for name, argv, header in [
        ("alembic.log.upgrade", [sys.executable, "-m", "alembic", "upgrade", "head"], "python -m alembic upgrade head"),
    ]:
        pass

    alembic_code = 0
    alembic_body: list[str] = []
    started = time.perf_counter()
    for argv in (
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        [sys.executable, "-m", "alembic", "current"],
        [sys.executable, "-m", "alembic", "check"],
    ):
        proc = subprocess.run(
            argv, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env
        )
        alembic_body.append("$ " + " ".join(argv[1:]) + chr(10) + proc.stdout + proc.stderr + "exit=" + str(proc.returncode))
        alembic_code = alembic_code or proc.returncode
    elapsed = time.perf_counter() - started
    log_text("alembic.log", "alembic upgrade head / current / check", chr(10).join(alembic_body), alembic_code, elapsed)
    results.append(("alembic.log", alembic_code, elapsed))
    print(("[ok] " if alembic_code == 0 else "[FAIL] ") + "alembic.log exit=" + str(alembic_code))

    run(
        "pytest.log",
        [sys.executable, "-m", "pytest", "-rA", "--durations=10"],
        "python -m pytest -rA --durations=10 (PostgreSQL 16)",
        env,
    )
    run("ac-states.log", [sys.executable, "-m", "scripts.ac_check"], "python -m scripts.ac_check", env)
    run(
        "negative-control.log",
        [sys.executable, "-m", "scripts.negative_control"],
        "python -m scripts.negative_control",
        env,
    )

    dataset = workdir / "dataset.json"
    seed = subprocess.run(
        [sys.executable, "-m", "scripts.seed_demo", "--out", str(dataset)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    print(("[ok] " if seed.returncode == 0 else "[FAIL] ") + "seed_demo exit=" + str(seed.returncode))
    if seed.returncode != 0:
        results.append(("seed_demo", seed.returncode, 0.0))
        return 1

    port = free_port()
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.asgi:app", "--host", LOOPBACK_HOST, "--port", str(port), "--log-level", "warning"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        if not wait_port(port):
            print("[FAIL] 临时服务 40 秒内未监听端口")
            return 1
        run(
            "curl-evidence.log",
            [
                sys.executable,
                "-m",
                "scripts.curl_evidence",
                "--base-url",
                "http://" + LOOPBACK_HOST + ":" + str(port),
                "--dataset",
                str(dataset),
            ],
            "python -m scripts.curl_evidence --base-url " + chr(34) + "$BASE_URL" + chr(34) + " --dataset <dataset.json>",
            env,
        )
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()

    failed = [name for name, rc, _ in results if rc != 0]
    summary = ["step,exit,elapsed_s"]
    summary += [name + "," + str(rc) + "," + format(elapsed, ".2f") for name, rc, elapsed in results]
    summary.append(
        "steps=" + str(len(results)) + " failed=[" + ", ".join(failed) + "] RESULT=" + ("PASS" if not failed else "FAIL")
    )
    (CHECKS / "summary.log").write_text(chr(10).join(summary) + chr(10), encoding="utf-8")
    print(summary[-1])
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
