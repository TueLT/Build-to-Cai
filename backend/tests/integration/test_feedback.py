"""Góp ý trong app (Spec 140 §7, check E6) trên PostgreSQL + HTTP thật.

- `POST /feedback`: ai cũng gửi được dưới tên chính mình (owner rule S2 `feedback.submit`), có audit `feedback.submitted`;
  server ghi user agent rút gọn; Idempotency-Key trả lại góp ý cũ; nội dung trống/quá dài → 422; tối đa 20 góp ý mỗi
  người trong 24 giờ (429 `feedback_rate_limited`).
- `GET /admin/feedback`: chỉ `admin.view`; mới nhất trước, có tên người gửi, phân trang cursor.

Template `_sample` (org-sample), dữ liệu tổng hợp. DB test dùng chung: test xóa góp ý của người mẫu mình dùng trước khi chạy.
"""

import uuid

import pytest
from sqlalchemy import delete, select

from persistence.schema import feedback
from task_services.feedback import DAILY_LIMIT
from test_agent_lifecycle import audits
from test_template_platform import ADMIN, DIRECTOR, MANAGER, NO_ROLE, ORG, REVIEWER, sample  # noqa: F401

URL = "/api/v1/feedback"
ADMIN_URL = "/api/v1/admin/feedback"


@pytest.fixture
def api(sample, engine):
    client, _, headers = sample
    with engine.begin() as conn:
        conn.execute(delete(feedback).where(feedback.c.org_id == ORG,
                                            feedback.c.principal_id.in_([MANAGER, DIRECTOR, REVIEWER])))
    yield client, headers


def send(client, headers, user=MANAGER, key=None, **body):
    payload = {"category": "idea", "message": "Thêm nút xuất Excel"} | body
    return client.post(URL, json=payload, headers=headers(user) | ({"Idempotency-Key": key} if key else {})
                       | {"User-Agent": "Mozilla/5.0 " + "x" * 400})


def test_member_sends_feedback_and_admin_reads_it_newest_first(api, engine):
    client, headers = api
    first = send(client, headers, category="bug", message="  Nút gửi không chạy  ", page_path="/workspace",
                 app_version="abc1234")
    assert first.status_code == 201, first.text
    second = send(client, headers, user=REVIEWER, message="Muốn có lịch chạy hằng tuần")
    assert second.status_code == 201
    with engine.connect() as conn:
        row = conn.execute(select(feedback).where(feedback.c.feedback_id == first.json()["feedback_id"])).mappings().one()
    assert (row["org_id"], row["source_org_id"], row["principal_id"], row["category"], row["message"]) == (
        ORG, None, MANAGER, "bug", "Nút gửi không chạy")
    assert (row["page_path"], row["app_version"], len(row["user_agent"])) == ("/workspace", "abc1234", 300)
    assert [item["resource_id"] for item in audits(engine, "feedback.submitted")][-2:] == [
        first.json()["feedback_id"], second.json()["feedback_id"]]

    # Chỉ người có admin.view đọc được; người gửi không đọc lại danh sách.
    for user in (MANAGER, NO_ROLE):
        assert client.get(ADMIN_URL, headers=headers(user)).status_code == 403
    page = client.get(ADMIN_URL, headers=headers(ADMIN), params={"limit": 1})
    assert page.status_code == 200, page.text
    top = page.json()
    assert [item["feedback_id"] for item in top["items"]] == [second.json()["feedback_id"]]
    assert top["items"][0]["author_id"] == REVIEWER and top["items"][0]["author_name"] != REVIEWER
    nxt = client.get(ADMIN_URL, headers=headers(ADMIN), params={"limit": 1, "cursor": top["next_cursor"]}).json()
    item = nxt["items"][0]
    assert (item["feedback_id"], item["category"], item["message"], item["page_path"], item["space_name"]) == (
        first.json()["feedback_id"], "bug", "Nút gửi không chạy", "/workspace", None)
    assert client.get(ADMIN_URL, headers=headers(ADMIN), params={"cursor": "khong-hop-le"}).status_code == 422


def test_idempotency_validation_and_daily_limit(api, engine):
    client, headers = api
    key = uuid.uuid4().hex
    once = send(client, headers, user=DIRECTOR, key=key)
    again = send(client, headers, user=DIRECTOR, key=key)
    assert once.status_code == again.status_code == 201 and once.json() == again.json()
    assert send(client, headers, user=DIRECTOR, key=key, message="Nội dung khác").status_code == 409
    for body in ({"message": "   "}, {"message": "x" * 4001}, {"category": "praise"}, {"page_path": "/" * 501}):
        assert send(client, headers, user=DIRECTOR, **body).status_code == 422, body

    for _ in range(DAILY_LIMIT - 1):
        assert send(client, headers, user=DIRECTOR).status_code == 201
    limited = send(client, headers, user=DIRECTOR)
    assert limited.status_code == 429 and limited.json()["code"] == "feedback_rate_limited"
    # Người khác không bị ảnh hưởng; replay key cũ vẫn trả kết quả cũ.
    assert send(client, headers, user=MANAGER).status_code == 201
    assert send(client, headers, user=DIRECTOR, key=key).json() == once.json()
    with engine.connect() as conn:
        count = len(conn.execute(select(feedback.c.feedback_id).where(
            feedback.c.org_id == ORG, feedback.c.principal_id == DIRECTOR)).all())
    assert count == DAILY_LIMIT
