"""GET /api/v1/tasks: membership + cursor lọc trong SQL, policy/source.read thẩm định từng trang.

F03 + ADR 007 ("cần tối ưu query khi tăng dữ liệu"): số dòng phải thẩm định tỷ lệ với trang,
không phải toàn tổ chức; row bị deny không xuất hiện trong kết quả lẫn giá trị cursor.
Database test dùng chung nên module tự tạo org/principal riêng.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from persistence.schema import tasks
from task_services.platform import PlatformServices

SUFFIX = uuid.uuid4().hex[:8]
ORG = f"org-tasklist-{SUFFIX}"
OPS = f"user-tasklist-ops-{SUFFIX}"
HR = f"user-tasklist-hr-{SUFFIX}"
OTHER = f"user-tasklist-other-{SUFFIX}"
AGENT = f"agent-tasklist-{SUFFIX}"

T1, T2, T3 = f"t1-{SUFFIX}", f"t2-{SUFFIX}", f"t3-{SUFFIX}"
T4, T5, T6, T7 = f"t4-{SUFFIX}", f"t5-{SUFFIX}", f"t6-{SUFFIX}", f"t7-{SUFFIX}"


def grant(grant_id, principal_id, action, resource_type, resource_id):
    return {
        "grant_id": grant_id,
        "principal_type": "user",
        "principal_id": principal_id,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
    }


def policy_document():
    return {
        "org_id": ORG,
        "grants": [
            grant("g-ops-read-hr", OPS, "task.read", "task", HR),
            grant("g-ops-read-ops", OPS, "task.read", "task", OPS),
            grant("g-hr-read-hr", HR, "task.read", "task", HR),
            # Cả hai được đọc src-ok; src-denied không ai được đọc.
            grant("g-ops-src-ok", OPS, "source.read", "source", "src-ok"),
            grant("g-hr-src-ok", HR, "source.read", "source", "src-ok"),
        ],
        "approval_rules": [],
    }


def handoff_payload(*source_ids):
    return {"effect_payload": {"source_refs": list(source_ids), "observations": []}}


@pytest.fixture(scope="module")
def seeded(engine, tmp_path_factory):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_ENV", "test")
        directory = tmp_path_factory.mktemp("tasklist-policies")
        (directory / f"{ORG}.json").write_text(json.dumps(policy_document()), encoding="utf-8")
        services = PlatformServices(engine, policies=FilePolicyRepository(directory))
        for principal, kind in ((OPS, "user"), (HR, "user"), (OTHER, "user"), (AGENT, "agent")):
            services.identities.ensure_principal(org_id=ORG, principal_id=principal, kind=kind, display_name=principal)

        base = datetime.now(UTC)

        def task_row(task_id, requester, assignee, payload=None, minutes=0):
            return {
                "task_id": task_id,
                "org_id": ORG,
                "requester_id": requester,
                "assignee_ref": assignee,
                "objective": f"Mục tiêu {task_id}",
                "status": "open",
                "result_payload": payload,
                "created_at": base + timedelta(minutes=minutes),
            }

        rows = [
            task_row(T1, OPS, HR, minutes=1),
            task_row(T2, OPS, HR, minutes=2),
            task_row(T3, OPS, HR, minutes=3),
            task_row(T4, OPS, OPS, minutes=4),
            # OPS không phải member: requester OTHER, assignee HR.
            task_row(T5, OTHER, HR, minutes=5),
            # OPS là member nhưng thiếu source.read trên src-denied → deny toàn row.
            task_row(T6, OPS, HR, payload=handoff_payload("src-denied"), minutes=6),
            task_row(T7, OPS, HR, payload=handoff_payload("src-ok"), minutes=7),
        ]
        with engine.begin() as conn:
            for row in rows:
                conn.execute(insert(tasks).values(**row))

        app = create_app()
        app.state.services = services
        with TestClient(app) as client:
            yield client


def list_page(client, user, *, cursor=None, limit=None):
    params = {}
    if cursor is not None:
        params["cursor"] = cursor
    if limit is not None:
        params["limit"] = limit
    return client.get("/api/v1/tasks", params=params, headers={"X-Dev-User": user})


def test_walk_cursor_dung_thu_tu_va_khong_lo_task_deny(seeded):
    seen, cursor, pages = [], None, 0
    while True:
        response = list_page(seeded, OPS, cursor=cursor, limit=2)
        assert response.status_code == 200, response.text
        body = response.json()
        seen += [item["task_id"] for item in body["items"]]
        pages += 1
        cursor = body["next_cursor"]
        if not cursor:
            break
        assert pages < 10  # phòng cursor lặp vô hạn
    # T5 (không member) và T6 (thiếu source.read) không bao giờ xuất hiện.
    assert seen == [T7, T4, T3, T2, T1]
    assert pages == 3


def test_moi_viewer_mot_ket_qua_theo_quyen_hien_hanh(seeded):
    # HR là assignee của T1–T3, T5, T6, T7 (đủ policy task.read trên 'HR'); T4 không phải member.
    # T6 bị deny vì thiếu source.read trên src-denied; T7 thấy được nhờ grant src-ok.
    response = list_page(seeded, HR)
    assert response.status_code == 200, response.text
    assert [item["task_id"] for item in response.json()["items"]] == [T7, T5, T3, T2, T1]


def test_limit_vuot_max_va_cursor_sai_tra_loi_dung(seeded):
    assert list_page(seeded, OPS, limit=101).status_code == 422
    # Cursor hỏng là lỗi schema request (422), không phải deny (errors.py: invalid_cursor).
    assert list_page(seeded, OPS, cursor="cursor-bia-dat").status_code == 422


def test_newest_first_follows_insert_order_not_db_clock(engine, tmp_path, monkeypatch):
    """Task tạo sau mang `created_at` sớm hơn (đồng hồ DB lùi giữa hai connection) vẫn đứng trước;
    cursor theo `created_seq` (migration 0016) không bỏ sót/lặp dòng. Org riêng, không đụng `seeded`."""
    org, user = f"org-taskorder-{uuid.uuid4().hex[:8]}", f"user-taskorder-{uuid.uuid4().hex[:8]}"
    document = {"org_id": org, "approval_rules": [], "grants": [grant("g-read-self", user, "task.read", "task", user)]}
    (tmp_path / f"{org}.json").write_text(json.dumps(document), encoding="utf-8")
    services = PlatformServices(engine, policies=FilePolicyRepository(tmp_path))
    services.identities.ensure_principal(org_id=org, principal_id=user, kind="user", display_name=user)
    base = datetime.now(UTC)
    ids = [f"order-{index}-{uuid.uuid4().hex[:6]}" for index in range(3)]
    with engine.begin() as conn:
        for index, task_id in enumerate(ids):  # insert tuần tự, timestamp lùi dần
            conn.execute(insert(tasks).values(task_id=task_id, org_id=org, requester_id=user, assignee_ref=user,
                                              objective="Mục tiêu tổng hợp", status="open",
                                              created_at=base - timedelta(seconds=index)))
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    app = create_app()
    app.state.services = services
    seen, cursor = [], None
    with TestClient(app) as client:
        for _ in range(5):
            body = list_page(client, user, cursor=cursor, limit=1).json()
            seen += [item["task_id"] for item in body["items"]]
            cursor = body["next_cursor"]
            if not cursor:
                break
    assert seen == list(reversed(ids))
