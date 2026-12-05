"""一键重跑全部证据，把原始输出写进 docs/checks/。

串行执行：pytest → 逐条 AC → 反向对照 → Alembic 三条 → 起临时服务跑 curl 取证。
任一步非 0 退出即整体失败，所以 docs/checks 里的绿色只能由绿色运行产生。

用法（需要一个可写的 DATABASE_URL；不传则用系统临时目录里的 SQLite）：
    python -m scripts.collect_evidence
"""

from __future__ import annotations

import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECKS = ROOT / "docs" / "checks"
SECRET = "collect-evidence-secret-0123456789"
SECRET_PREV = "collect-evidence-prev-0123456789"
# 本脚本只在自己机器上起一个临时服务跑 curl 取证，必须绑回环地址；接口路由、
# 部署配置与交付正文里都不出现任何主机地址。
LOOPBACK_HOST = "127.0.0.1"
results: list[tuple[str, int, float]] = []


def stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def log_text(name: str, header: str, body: str, code: int, elapsed: float) -> None:
    text = (
        f"# {header}\n"
        f"# started {stamp()}  elapsed {elapsed:.2f}s  exit={code}\n"
        f"{body.rstrip()}\n"
        f"# exit={code} elapsed={elapsed:.2f}s\n"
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
    body = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr.strip() else "")
    log_text(name, header, body, proc.returncode, elapsed)
    results.append((name, proc.returncode, elapsed))
    print(f"[{'ok' if proc.returncode == 0 else 'FAIL'}] {name} exit={proc.returncode} {elapsed:.2f}s")
    return proc.returncode


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind((LOOPBACK_HOST, 0))
        return int(sock.getsockname()[1])


def wait_port(port: int, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((LOOPBACK_HOST, port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main() -> int:
    CHECKS.mkdir(parents=True, exist_ok=True)
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="clawhunt-2223-"))
    db_path = workdir / "evidence.sqlite3"
    env = os.environ.copy()
    env.setdefault("DATABASE_URL", f"sqlite+pysqlite:///{db_path.as_posix()}")
    env["TICKET_QR_SECRET"] = SECRET
    env["TICKET_QR_SECRET_PREV"] = SECRET_PREV
    env["PYTHONIOENCODING"] = "utf-8"

    run("pytest.log", [sys.executable, "-m", "pytest", "-q", "--durations=5"], "python -m pytest -q --durations=5", env)
    run("ac-states.log", [sys.executable, "-m", "scripts.ac_check"], "python -m scripts.ac_check", env)
    run(
        "negative-control.log",
        [sys.executable, "-m", "scripts.negative_control"],
        "python -m scripts.negative_control",
        env,
    )

    alembic_argv = [
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        [sys.executable, "-m", "alembic", "current"],
        [sys.executable, "-m", "alembic", "check"],
    ]
    alembic_body: list[str] = []
    alembic_code = 0
    started = time.perf_counter()
    for argv in alembic_argv:
        proc = subprocess.run(
            argv, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env
        )
        alembic_body.append(f"$ {' '.join(argv[1:])}\n{proc.stdout}{proc.stderr}exit={proc.returncode}")
        alembic_code = alembic_code or proc.returncode
    elapsed = time.perf_counter() - started
    log_text("alembic.log", "alembic upgrade head / current / check", "\n".join(alembic_body), alembic_code, elapsed)
    results.append(("alembic.log", alembic_code, elapsed))
    print(f"[{'ok' if alembic_code == 0 else 'FAIL'}] alembic.log exit={alembic_code} {elapsed:.2f}s")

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
    print(f"[{'ok' if seed.returncode == 0 else 'FAIL'}] seed_demo exit={seed.returncode}")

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
            print("[FAIL] 临时服务 30 秒内未监听端口")
            return 1
        code = run(
            "curl-evidence.log",
            [
                sys.executable,
                "-m",
                "scripts.curl_evidence",
                "--base-url",
                f"http://{LOOPBACK_HOST}:{port}",
                "--dataset",
                str(dataset),
            ],
            'python -m scripts.curl_evidence --base-url "$BASE_URL" --dataset <dataset.json>',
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
    summary += [f"{name},{rc},{elapsed:.2f}" for name, rc, elapsed in results]
    summary.append(f"steps={len(results)} failed=[{', '.join(failed)}] RESULT={'PASS' if not failed else 'FAIL'}")
    (CHECKS / "summary.log").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary[-1:]))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
