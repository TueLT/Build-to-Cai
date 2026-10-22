"""Mốc đã đọc và cờ `unread` của danh sách hội thoại (Spec 140 §6, AC-3) trên PostgreSQL + HTTP thật.

Template `_sample` (org-sample). Tin nhắn ghi thẳng vào DB (không xếp request: DB test dùng chung, request queued làm
lệch test khác). Dữ liệu tổng hợp.
"""
import uuid

from sqlalchemy import insert
from test_template_platform import MANAGER, ORCH, REVIEWER, sample  # noqa: F401

from persistence.schema import messages

ORG = "org-sample"


def _message(engine, conversation_id: str, sequence: int, author: str, *, thread_id: str | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(insert(messages).values(message_id=f"msg_{uuid.uuid4().hex}", org_id=ORG,
                                             conversation_id=conversation_id, sequence=sequence, author_ref=author,
                                             text=f"Tin {sequence}", thread_id=thread_id))


def _unread(client, headers, conversation_id: str) -> bool:
    items = client.get("/api/v1/conversations", headers=headers(MANAGER)).json()["items"]
    return next(item for item in items if item["conversation_id"] == conversation_id)["unread"]


def test_tin_cua_agent_sau_moc_doc_la_chua_doc_moc_chi_tang(sample, engine):
    client, _, headers = sample
    created = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers(MANAGER))
    assert created.status_code == 201, created.text
    conversation_id = created.json()["conversation_id"]
    assert _unread(client, headers, conversation_id) is False

    # Tin của chính mình không làm "chưa đọc"; tin của agent thì có.
    _message(engine, conversation_id, 1, MANAGER)
    assert _unread(client, headers, conversation_id) is False
    _message(engine, conversation_id, 2, ORCH)
    assert _unread(client, headers, conversation_id) is True

    read = client.post(f"/api/v1/conversations/{conversation_id}/read", json={"through_sequence": 2},
                       headers=headers(MANAGER))
    assert read.status_code == 200, read.text
    assert read.json()["conversation_id"] == conversation_id and read.json()["last_read_sequence"] == 2
    assert _unread(client, headers, conversation_id) is False

    # Mốc không lùi (tab cũ gửi muộn) và không vượt tin cuối.
    behind = client.post(f"/api/v1/conversations/{conversation_id}/read", json={"through_sequence": 1},
                         headers=headers(MANAGER))
    assert behind.json()["last_read_sequence"] == 2
    ahead = client.post(f"/api/v1/conversations/{conversation_id}/read", json={"through_sequence": 99},
                        headers=headers(MANAGER))
    assert ahead.json()["last_read_sequence"] == 2

    # Tin chỉ hiện trong trao đổi giữa agent (thread) không tính; tin mới ở luồng chính thì có.
    _message(engine, conversation_id, 3, ORCH, thread_id="asg_thu")
    assert _unread(client, headers, conversation_id) is False
    _message(engine, conversation_id, 4, ORCH)
    assert _unread(client, headers, conversation_id) is True
    client.post(f"/api/v1/conversations/{conversation_id}/read", json={"through_sequence": 4}, headers=headers(MANAGER))
    assert _unread(client, headers, conversation_id) is False


def test_nguoi_ngoai_khong_danh_dau_duoc_va_can_idempotency_key(sample):
    client, _, headers = sample
    conversation_id = client.post("/api/v1/conversations", json={"target_agent_id": ORCH},
                                  headers=headers(MANAGER)).json()["conversation_id"]
    denied = client.post(f"/api/v1/conversations/{conversation_id}/read", json={"through_sequence": 0},
                         headers=headers(REVIEWER))
    assert denied.status_code == 403, denied.text
    missing_key = client.post(f"/api/v1/conversations/{conversation_id}/read", json={"through_sequence": 0},
                              headers={"X-Dev-User": MANAGER})
    assert missing_key.status_code == 422, missing_key.text
    negative = client.post(f"/api/v1/conversations/{conversation_id}/read", json={"through_sequence": -1},
                           headers=headers(MANAGER))
    assert negative.status_code == 422, negative.text
