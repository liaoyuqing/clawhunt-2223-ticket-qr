"""GET /api/mini/tickets/{signup_id} 接口测试。"""

from __future__ import annotations

import json
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app
from app.models import MiniSession, MiniTicket
from app.seed import DemoDataset
from app.ticket_qr import (
    EXPIRED,
    recent_token_versions,
    ticket_id_to_base62,
    verify_ticket_payload,
)
from tests.support import FROZEN_NOW, TEST_SECRET, TEST_SECRET_PREV, session_headers


def fetch_ticket(
    client: TestClient, dataset: DemoDataset, member_key: str, signup_key: str
):
    return client.get(
        f"/api/mini/tickets/{dataset.signups[signup_key]}",
        headers=session_headers(dataset, member_key),
    )


def test_valid_ticket_returns_full_view(
    client: TestClient, dataset: DemoDataset
) -> None:
    response = fetch_ticket(client, dataset, "lin", "valid")
    assert response.status_code == 200
    body = response.json()

    assert set(body) == {
        "ticket_no",
        "event",
        "holder",
        "status",
        "qr_payload",
        "qr_expires_at",
        "server_time",
    }
    assert body["ticket_no"] == "TKT-2026-000101"
    assert body["status"] == "valid"
    assert body["event"]["title"] == "2026 冬季产业资源对接会"
    assert body["event"]["venue_name"] == "云栖会客厅 A 厅"
    assert body["holder"] == {"name": "林晚晴", "company": "晨屿科技"}
    assert body["server_time"] == FROZEN_NOW
    assert body["qr_expires_at"] == FROZEN_NOW + 60
    assert response.headers["Cache-Control"] == "no-store"


def test_event_start_at_is_iso8601_utc(
    client: TestClient, dataset: DemoDataset
) -> None:
    body = fetch_ticket(client, dataset, "lin", "valid").json()
    parsed = datetime.fromisoformat(body["event"]["start_at"].replace("Z", "+00:00"))
    assert parsed.tzinfo is not None
    assert int(parsed.timestamp()) == FROZEN_NOW + 7 * 86400


def test_holder_comes_from_form_snapshot_without_contacts(
    client: TestClient, dataset: DemoDataset
) -> None:
    body = fetch_ticket(client, dataset, "lin", "valid").json()
    text = json.dumps(body, ensure_ascii=False)
    assert body["holder"]["name"] == "林晚晴"
    assert body["holder"]["company"] == "晨屿科技"
    # 表单里的联系方式、职位、备注一个字都不能漏出去。
    for leaked in ("13800000000", "lin@example.com", "运营总监", "产业对接专场"):
        assert leaked not in text
    assert "phone" not in text and "email" not in text


def test_qr_payload_binds_ticket_and_verifies(
    client: TestClient, dataset: DemoDataset
) -> None:
    body = fetch_ticket(client, dataset, "lin", "valid").json()
    payload = body["qr_payload"]
    assert payload.startswith("T1.")
    assert payload.split(".")[1] == ticket_id_to_base62(dataset.tickets["valid"])

    result = verify_ticket_payload(
        payload,
        token_version=1,
        secret=TEST_SECRET,
        secret_prev=TEST_SECRET_PREV,
        stale_versions=recent_token_versions(1),
        now=body["server_time"],
    )
    assert result.ok is True
    assert result.ticket_id == dataset.tickets["valid"]


def test_qr_payload_expires_after_sixty_seconds(
    client: TestClient, dataset: DemoDataset
) -> None:
    body = fetch_ticket(client, dataset, "lin", "valid").json()
    assert verify_ticket_payload(
        body["qr_payload"], token_version=1, secret=TEST_SECRET,
        now=body["server_time"] + 60,
    ).reason == EXPIRED


def test_payload_is_regenerated_on_every_request(
    client: TestClient, dataset: DemoDataset
) -> None:
    first = fetch_ticket(client, dataset, "lin", "valid").json()["qr_payload"]
    second = fetch_ticket(client, dataset, "lin", "valid").json()["qr_payload"]
    assert first != second  # nonce 随机，防止被截图复用
    for payload in (first, second):
        assert verify_ticket_payload(
            payload, token_version=1, secret=TEST_SECRET, now=FROZEN_NOW
        ).ok


def test_ticket_with_stale_version_is_signed_with_current_version(
    client: TestClient, dataset: DemoDataset
) -> None:
    # 演示数据里 rotated 票据的 token_version=3。
    body = fetch_ticket(client, dataset, "zhou", "rotated").json()
    result = verify_ticket_payload(
        body["qr_payload"],
        token_version=3,
        secret=TEST_SECRET,
        stale_versions=recent_token_versions(3),
        now=FROZEN_NOW,
    )
    assert result.ok is True
    # 票据再次升版（3 -> 4）后，同一个码必须报版本不符而不是笼统的签名错误。
    assert verify_ticket_payload(
        body["qr_payload"],
        token_version=4,
        secret=TEST_SECRET,
        stale_versions=recent_token_versions(4),
        now=FROZEN_NOW,
    ).reason == "version_mismatch"


@pytest.mark.parametrize(
    ("signup_key", "expected_status"),
    [("used", "used"), ("revoked", "revoked"), ("expired", "expired")],
)
def test_non_valid_status_omits_qr_fields(
    client: TestClient, dataset: DemoDataset, signup_key: str, expected_status: str
) -> None:
    body = fetch_ticket(client, dataset, "lin", signup_key).json()
    assert body["status"] == expected_status
    assert "qr_payload" not in body
    assert "qr_expires_at" not in body


def test_revoked_wins_over_used(
    client: TestClient,
    dataset: DemoDataset,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        ticket = session.get(MiniTicket, UUID(dataset.tickets["used"]))
        assert ticket is not None
        ticket.revoked_at = ticket.used_at
        session.commit()
    body = fetch_ticket(client, dataset, "lin", "used").json()
    assert body["status"] == "revoked"
    assert "qr_payload" not in body


def test_other_members_signup_is_indistinguishable_from_missing(
    client: TestClient, dataset: DemoDataset
) -> None:
    other = fetch_ticket(client, dataset, "lin", "other_member")
    missing = client.get(
        f"/api/mini/tickets/{uuid4()}",
        headers=session_headers(dataset, "lin"),
    )
    assert other.status_code == 404
    assert missing.status_code == 404
    assert other.json() == missing.json() == {"detail": "not_found"}


def test_owner_can_read_only_own_signup(
    client: TestClient, dataset: DemoDataset
) -> None:
    # 反向对照：同一个报名，本人 200、他人 404。
    assert fetch_ticket(client, dataset, "lin", "valid").status_code == 200
    assert fetch_ticket(client, dataset, "su", "valid").status_code == 404


def test_soft_deleted_signup_is_404(
    client: TestClient, dataset: DemoDataset
) -> None:
    assert fetch_ticket(client, dataset, "lin", "deleted").status_code == 404


def test_malformed_signup_id_is_404(client: TestClient, dataset: DemoDataset) -> None:
    response = client.get(
        "/api/mini/tickets/not-a-uuid", headers=session_headers(dataset, "lin")
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "not_found"}


def test_missing_session_is_401(client: TestClient, dataset: DemoDataset) -> None:
    response = client.get(f"/api/mini/tickets/{dataset.signups['valid']}")
    assert response.status_code == 401
    assert response.json() == {"detail": "invalid_session"}


def test_unknown_session_is_401(client: TestClient, dataset: DemoDataset) -> None:
    response = client.get(
        f"/api/mini/tickets/{dataset.signups['valid']}",
        headers={"X-Mini-Session": "not-a-real-token"},
    )
    assert response.status_code == 401


def test_expired_session_is_401(
    client: TestClient,
    dataset: DemoDataset,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        rows = session.scalars(select(MiniSession)).all()
        for row in rows:
            row.expires_at = FROZEN_NOW - 1
        session.commit()
    assert fetch_ticket(client, dataset, "lin", "valid").status_code == 401


def test_ttl_override_flows_into_response(
    engine, dataset: DemoDataset, clock
) -> None:
    settings = Settings(
        database_url=engine.url.render_as_string(hide_password=False),
        ticket_qr_secret=TEST_SECRET,
        ticket_qr_secret_prev=None,
        ticket_qr_ttl_seconds=120,
    )
    app = create_app(settings=settings, engine=engine, clock=clock, require_schema=False)
    with TestClient(app) as custom_client:
        body = fetch_ticket(custom_client, dataset, "lin", "valid").json()
    assert body["qr_expires_at"] == FROZEN_NOW + 120
    assert int(body["qr_payload"].split(".")[2]) == FROZEN_NOW + 120
