# 电子票动态二维码令牌服务（工单 2223 / S3-MINI-057）

小程序活动报名场景下的票据查询与动态二维码签发服务。会员在小程序里打开「我的票」，
后端校验登录态与票据归属，返回票面信息，并在票据有效时签发一枚 60 秒有效、
带 HMAC 签名与版本号的二维码令牌，供现场闸机离线验签。

核心能力：

1. `GET /api/mini/tickets/{signup_id}` 票据查询，仅报名本人可读；
2. 纯函数签名 / 验签：`sign_ticket_payload`、`verify_ticket_payload`，不读环境变量、
   不取系统时间、不碰数据库，时间完全由参数注入；
3. `token_version` 版本校验：票据换版本后旧码返回 `version_mismatch`；
4. `TICKET_QR_SECRET_PREV` 轮换窗口：换密钥期间新旧两把密钥都能验签。

## 技术栈与目录

- Python 3.11、FastAPI 0.115、SQLAlchemy 2.0、Alembic 1.14、psycopg 3.2、pytest 8.4；
- 数据库固定为 PostgreSQL 16（pgvector 0.8.7），连接串只从 `DATABASE_URL` 读；
  没有该变量、或它不是 PostgreSQL 连接串，进程起不来、pytest 直接中止（返回码 2），
  不存在本地文件库回退；表结构只由 Alembic 迁移链建出，代码里没有 `create_all`；
- 目录：

```text
app/            业务代码（配置、时钟、模型、签名、路由、服务层、种子数据）
migrations/     Alembic 迁移（0001_initial 建 5 张表）
scripts/        pg_probe / pg_version / seed_demo / ac_check / curl_evidence / collect_evidence
tests/          pytest 用例（138 条）
docs/checks/    验收证据日志（pg-version / alembic / pytest / ac-states / negative-control / curl / summary）
```

## 快速开始

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt

export TICKET_QR_SECRET="dev-only-请替换成 32 字节以上随机串"
export TICKET_QR_SECRET_PREV=""        # 轮换期才填写
export TICKET_QR_TTL_SECONDS=60        # 默认 60，允许 5..600
export DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>:<port>/<dbname>"

python -m alembic upgrade head         # 唯一建表途径；缺表时接口与用例都会报错
python -m scripts.seed_demo            # 清空业务表后灌入虚构演示数据并打印登录态
python -m uvicorn app.asgi:app --host <host> --port <port>
```

配置校验在启动时完成：密钥缺失、短于 16 字符、`PREV` 与当前密钥相同、TTL 不在
5..600 之间，都会抛 `ConfigError` 直接拒绝启动，而不是带着不安全配置跑起来。

## 接口契约

请求头 `X-Mini-Session` 携带小程序登录态（服务端只存 SHA-256 摘要）。

| 状态码 | 场景 | 响应体 |
| --- | --- | --- |
| 200 | 本人查询，票据存在且未删除 | 票面 JSON（见下） |
| 401 | 登录态缺失、过期、已撤销 | `{"detail":"invalid_session"}` |
| 404 | 票据不属于当前会员、不存在、已软删 | `{"detail":"not_found"}` |

有效票据响应示例（`qr_expires_at - server_time == 60`）：

```json
{
  "ticket_no": "TKT-2026-000101",
  "event": {
    "title": "2026 冬季产业资源对接会",
    "start_at": "2026-12-12T01:38:13Z",
    "venue_name": "云栖会客厅 A 厅"
  },
  "holder": { "name": "林晚晴", "company": "晨屿科技" },
  "status": "valid",
  "qr_payload": "T1.lG39HGlASVKe2MiczwVlj.1796434800.JINskCAW.fz9r0kbJwr0FnnWpOXiLlg",
  "qr_expires_at": 1796434800,
  "server_time": 1796434740
}
```

`status` 取值 `valid / used / revoked / expired`，判定优先级 `revoked > used > expired > valid`。
**非 valid 时响应体里根本不存在 `qr_payload` 与 `qr_expires_at` 两个字段**（不是返回 null），
靠 `response_model_exclude_none=True` 实现，避免前端误把 `null` 当成可用二维码。

`holder` 只从 `form_snapshot` 取 `name` 与 `company`，手机号、邮箱、备注等字段一律不出现在响应里。
响应统一带 `Cache-Control: no-store` 与 `Pragma: no-cache`，防止中间层缓存带签名的一次性二维码。

## 二维码令牌格式

```text
T1.<base62(ticket_id)>.<exp unix 秒>.<8 位 nonce>.<sig>
```

- `T1` 是格式版本；
- `base62(ticket_id)` 把 UUID 的 128 位整数按 `0-9A-Za-z` 写出，最长 22 字符；
- `exp` 为过期时刻的 unix 秒，`now >= exp` 判过期（恰好 60 秒整即失效）；
- `nonce` 每次请求重新随机生成，因此同一票据连续请求会得到不同 payload；
- `sig = base64url_nopad(HMAC-SHA256(secret, 签名消息)[:16])`，固定 22 字符。

签名消息是「前四段 + 版本号」：

```text
签名消息 = "T1." + base62 + "." + exp + "." + nonce + "." + token_version
```

`token_version` 参与签名但不写进二维码，所以现场闸机拿到的码只有 5 段；换版本后旧码在
`HMAC` 这一层就验不过，服务端再把「当前版本号」和「历史版本号」都代进 HMAC 重算一遍，
命中历史版本就归因为 `version_mismatch`，而不是笼统的 `bad_signature`。

判定顺序固定为 `bad_format` → `bad_signature` → `version_mismatch` → `expired`，
所有签名比较走 `hmac.compare_digest`，避免通过耗时差异反推签名前缀。

## token_version 语义

- 每张票在 `mini_tickets.token_version` 上带一个整数版本，默认 1；
- 补票、换绑、风控处置等场景把版本 +1，旧码立刻作废；
- 校验方通过 `recent_token_versions(current, window=5)` 生成历史版本集合，
  传给 `verify_ticket_payload(..., stale_versions=...)`；
- 命中历史版本 → `version_mismatch`；版本、时间都对但超过 TTL → `expired`。

## 密钥轮换 runbook

```text
第 1 步  把当前密钥复制到 TICKET_QR_SECRET_PREV，TICKET_QR_SECRET 换成新随机串，重启服务
第 2 步  轮换窗口内：新码用新密钥验，旧码用 PREV 验，两者都放行
第 3 步  窗口至少覆盖「一个 TTL + 一次全量发布」，线上建议 10 分钟
第 4 步  清空 TICKET_QR_SECRET_PREV，重启；此后旧密钥签出的码一律 bad_signature
```

窗口期不能短于二维码 TTL，否则重启瞬间签出的旧码还没到期就已经验不过。
`PREV` 与当前密钥相同会在启动时被拒绝，避免有人用「复制成同一把」假装完成轮换。

## 测试与证据

```bash
python -m pytest -rA --durations=10                   # 138 passed（PostgreSQL 16）
python -m scripts.pg_version                          # 服务端版本 / 库名 / pgvector / 迁移版本
python -m scripts.ac_check                            # 按 AC 逐条打印期望/实测
python -m scripts.seed_demo --out dataset.json        # 起服务前准备登录态
python -m scripts.curl_evidence --base-url "$BASE_URL" --dataset dataset.json
python -m alembic upgrade head && python -m alembic current && python -m alembic check
python -m scripts.collect_evidence                    # 一键重跑上面全部并写 docs/checks
```

证据文件都在 `docs/checks/`：`pg-version.log`（服务端版本行）、`alembic.log`（三条命令的原文，
可见 `Context impl PostgresqlImpl`）、`pytest.log`（头部有 `database: PostgreSQL 16.16`）、
`ac-states.log`、`curl-evidence.log`、`negative-control.log`、`summary.log`。
时间相关的用例全部用注入的 `FrozenClock`（`app/clock.py`），把时间拨到 `t0+59`、`t0+60`、`t0+61`
来断言边界，不靠真实等待 60 秒；但跑在真库上每条用例前会 TRUNCATE 五张表，整套 138 条约 80 秒。

测试夹具只认 `DATABASE_URL`：缺失或非 PostgreSQL 会以返回码 2 中止整个会话；
启动接口时 `create_app` 会核对 5 张表与 `alembic_version`，表不是迁移建的就直接拒绝启动。

## 验收标准对照

| 验收标准 | 实现 | 用例 |
| --- | --- | --- |
| 篡改任一字符 → bad_signature | `verify_ticket_payload` 先结构后签名 | `tests/test_ticket_qr.py`、`scripts/ac_check.py` AC1 |
| 超过 60 秒 → expired | `now >= exp` | AC2、`tests/test_ticket_qr.py` 边界用例 |
| 版本递增后旧码 → version_mismatch（时间冻结） | 历史版本参与 HMAC 重算 | AC2、`tests/test_rotation.py` |
| 轮换期 PREV 码可验，移除 PREV 后失败 | 双密钥验签 | AC3、`tests/test_rotation.py` |
| 他人 signup_id → 404，作废票无 qr_payload | 归属校验 + `exclude_none` | AC4、`tests/test_ticket_api.py` |

## 已知边界

- 令牌里没有 `kid`，验签靠「逐个候选密钥试」，密钥数量应控制在 2 把；
- 服务不做二维码重放检测，同一枚码在 TTL 内可被多次扫描；重放防护属于闸机侧职责，
  如需服务端兜底可在 `mini_tickets.used_at` 上加「首次扫描写入」并配幂等键；
- 未实现按 IP / 会员的限流，生产建议在网关层加；
- 数据库只支持 PostgreSQL 16；测试与演示都在真库上跑，联调环境需要可写库（用例会 TRUNCATE 业务表）。
- 证据脚本里有一处回环常量，仅用于在本机起临时 uvicorn 跑 curl；仓库与正文不含任何主机地址。
