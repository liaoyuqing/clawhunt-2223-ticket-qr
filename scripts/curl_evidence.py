"""对已经跑起来的服务跑真实 curl，打印可复现的命令与响应摘要。

服务地址从 --base-url 传入，日志里一律用 $BASE_URL 占位，避免把内网地址写进
交付材料。登录态取自 scripts.seed_demo 打印的数据集。

用法::

    python -m scripts.seed_demo > dataset.json
    python -m scripts.curl_evidence --base-url http://<host>:<port> --dataset dataset.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import uuid

STATUS_MARKER = "\n<status=%{http_code}>\n"


def run_curl(base_url: str, path: str, token: str | None) -> tuple[int, str]:
    argv = ["curl", "-sS", "-w", STATUS_MARKER]
    if token:
        argv += ["-H", f"X-Mini-Session: {token}"]
    argv.append(base_url + path)
    proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"curl 退出码 {proc.returncode}: {proc.stderr.strip()}")
    body, _, tail = proc.stdout.rpartition("<status=")
    status_text = tail.split(">", 1)[0]
    return int(status_text), body.rstrip("\n")


def describe(path: str, token_var: str | None, status: int, body: str) -> None:
    header = f'-H "X-Mini-Session: ${token_var}" ' if token_var else ""
    print(f'$ curl -sS {header}-w "\\n<status=%{{http_code}}>" "$BASE_URL{path}"')
    print(f"status={status}")
    print(f"body={body}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--dataset", required=True)
    args = parser.parse_args()

    with open(args.dataset, encoding="utf-8") as handle:
        dataset = json.load(handle)

    lin = dataset["sessions"]["lin"]
    su = dataset["sessions"]["su"]
    valid_signup = dataset["signups"]["valid"]
    revoked_signup = dataset["signups"]["revoked"]
    missing_signup = str(uuid.uuid4())
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str) -> None:
        print(f"[{'PASS' if ok else 'FAIL'}] {name} | {detail}")
        if not ok:
            failures.append(name)

    status, body = run_curl(args.base_url, f"/api/mini/tickets/{valid_signup}", lin)
    describe(f"/api/mini/tickets/{valid_signup}", "LIN_TOKEN", status, body)
    payload = json.loads(body)
    check("本人查有效票 200", status == 200, f"status={status}")
    check("响应含 qr_payload", "qr_payload" in payload, f"keys={sorted(payload)}")
    check(
        "二维码 60 秒有效",
        payload.get("qr_expires_at", 0) - payload.get("server_time", 0) == 60,
        "qr_expires_at-server_time="
        + str(payload.get("qr_expires_at", 0) - payload.get("server_time", 0)),
    )

    status2, body2 = run_curl(args.base_url, f"/api/mini/tickets/{valid_signup}", su)
    describe(f"/api/mini/tickets/{valid_signup}", "SU_TOKEN", status2, body2)
    check("他人查本人票 404", status2 == 404, f"status={status2}")
    check("他人查本人票 detail=not_found", json.loads(body2) == {"detail": "not_found"}, body2)

    status3, body3 = run_curl(args.base_url, f"/api/mini/tickets/{missing_signup}", su)
    describe(f"/api/mini/tickets/{missing_signup}", "SU_TOKEN", status3, body3)
    check("不存在票与越权票响应体一致", body3 == body2, f"{body3} vs {body2}")

    status4, body4 = run_curl(args.base_url, f"/api/mini/tickets/{revoked_signup}", lin)
    describe(f"/api/mini/tickets/{revoked_signup}", "LIN_TOKEN", status4, body4)
    revoked = json.loads(body4)
    check(
        "作废票 200 且 status=revoked",
        status4 == 200 and revoked.get("status") == "revoked",
        f"status={status4} body_status={revoked.get('status')}",
    )
    check("作废票无 qr_payload", "qr_payload" not in revoked, f"keys={sorted(revoked)}")

    status5, body5 = run_curl(args.base_url, f"/api/mini/tickets/{valid_signup}", None)
    describe(f"/api/mini/tickets/{valid_signup}", None, status5, body5)
    check(
        "缺登录态 401",
        status5 == 401 and json.loads(body5) == {"detail": "invalid_session"},
        f"status={status5} body={body5}",
    )

    if failures:
        print(f"[FAIL] {len(failures)} 项不符：{failures}")
        return 1
    print("[OK] curl 取证全部符合期望")
    return 0


if __name__ == "__main__":
    sys.exit(main())
