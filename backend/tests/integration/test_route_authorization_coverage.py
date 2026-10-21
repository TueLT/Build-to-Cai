"""Route-coverage (scope §5 bước 5): gọi MỌI route bằng member không role/grant, mong đợi 403.

Org `org-sample` được seed từ Template `_sample` + people file local, rồi chạy flow thật (runner +
model scripted) để có resource của người khác: conversation/request/run/proposal/effect của
`user-sample-manager`, task + notification `task.assigned` của reviewer, routine sinh từ trigger.
`user-sample-no-role` (member active, không giữ role nào) gọi từng route theo bảng
`tests/route_authorization.py`; mã khác 403 phải được ghi lý do trong bảng. Bảng phải phủ đúng tập
route của app (kiểm ở đây và ở unit test cùng tên), nên thêm route mà chưa review sẽ làm test fail.

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api.main import create_app
from harness.coordination import runner
from harness.runtime.types import artifact_document
from persistence.checkpoint import postgres_checkpointer
from persistence.sandbox import PgRunConversationFiles
from persistence.schema import (
    assignments, messages, notifications, turn_requests, user_sessions, workspace_layouts, artifact_states,
)
from task_services.platform import PlatformServices
from template.repository import policy_repository
from tests.route_authorization import PUBLIC_ROUTES, PUBLIC_STATUS, ROUTES, app_routes, fill
from test_effect_routing import approve, start_chat, worker_for
from test_template_platform import CONFIG, MANAGER, NO_ROLE, ORCH, ORG, REVIEWER, ROUTINE, TemplateFlowModel, seed

STREAM_SETTINGS = {
    "CAI_STREAM_HEARTBEAT_SECONDS": "1", "CAI_STREAM_POLL_SECONDS": "0.05",
    "CAI_STREAM_MAX_DURATION_SECONDS": "0.3", "CAI_STREAM_RETENTION_SECONDS": "3600",
    "CAI_STREAM_BATCH_LIMIT": "50",
}


def headers(user):
    return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}


@pytest.fixture(scope="module")
def seeded(engine, database_url):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
        for name, value in STREAM_SETTINGS.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(runner, "OpenAIModelPort", TemplateFlowModel)
        TemplateFlowModel.contexts, TemplateFlowModel.instructions = [], []
        seed(engine)
        app = create_app()
        app.state.services = PlatformServices(engine, policies=policy_repository(engine))
        with TestClient(app) as client, postgres_checkpointer(database_url) as checkpointer:
            start_chat(client, headers, MANAGER, ORCH, "Phân tích đơn xuất trễ ở kho-a (tổng hợp).")
            worker = worker_for(engine, checkpointer, ORG)
            processed = worker.poll_once()
            assert processed.status == "waiting_human", processed
            run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
            proposal = approve(client, headers, MANAGER, run["proposal_id"])
            assert worker.resume_decided_runs()[0].status == "succeeded"
            effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect",
                                params={"revision": proposal["revision"]}, headers=headers(MANAGER)).json()
            assert effect["status"] == "succeeded" and effect["task_ref"], effect
            with engine.connect() as conn:
                request_id, conversation_id = conn.execute(select(
                    turn_requests.c.request_id, turn_requests.c.conversation_id).where(
                    turn_requests.c.run_id == processed.run_id)).one()
                notification_id = conn.execute(select(notifications.c.notification_id).where(
                    notifications.c.org_id == ORG, notifications.c.recipient_id == MANAGER)).scalars().first()
                # Spec 037: trao đổi giữa agent = assignment giao agent của run gốc.
                thread_id = conn.execute(select(assignments.c.assignment_id).where(
                    assignments.c.parent_run_id == processed.run_id)).scalars().first()
                # Spec 055: tin của người khác (chia sẻ tin "xem riêng" chỉ dành cho requester).
                message_id = conn.execute(select(messages.c.message_id).where(
                    messages.c.conversation_id == conversation_id)).scalars().first()
            # Spec 026: một file tổng hợp của người khác trong hội thoại đó.
            uploaded = client.post(f"/api/v1/conversations/{conversation_id}/files", headers=headers(MANAGER),
                                   files={"file": ("ton-kho.csv", b"kho,so_luong\nkho-a,10\n", "text/csv")})
            assert uploaded.status_code == 201, uploaded.text
            # Spec 068: một artifact của người khác (agent lưu file `.artifact.html`, người đó ghim vào workspace); member
            # không role bắt đầu từ workspace chưa lưu (PUT bố cục với expected_version 0).
            card = PgRunConversationFiles(engine, max_file_bytes=100_000, max_saved_per_run=5).save(
                run_id=processed.run_id, agent_id=ORCH, name="tong-quan.artifact.html",
                content=artifact_document("Tổng quan", '<div class="k-stat">42</div>').encode(), sources=[])
            pinned = client.post("/api/v1/me/artifacts", headers=headers(MANAGER),
                                 json={"file_id": card["file_id"]})
            assert pinned.status_code == 201, pinned.text
            with engine.begin() as conn:
                for table in (workspace_layouts, artifact_states):
                    conn.execute(table.delete().where(table.c.principal_id == NO_ROLE))
                # Spec 112 §3: một phiên đăng nhập còn hiệu lực của người khác (thu hồi được chỉ bởi chính người đó).
                manager_session = f"ses_{uuid.uuid4().hex}"
                conn.execute(user_sessions.insert().values(
                    session_id=manager_session, token_hash=uuid.uuid4().hex, org_id=ORG, principal_id=MANAGER,
                    auth_method="google", expires_at=func.now() + timedelta(days=1)))
            ids = {
                "conversation_id": conversation_id, "request_id": request_id, "run_id": processed.run_id,
                "proposal_id": run["proposal_id"], "task_id": effect["task_ref"], "notification_id": notification_id,
                "routine_id": ROUTINE, "agent_id": ORCH, "member_id": MANAGER, "source_id": "metrics_query",
                "model_ref": "model-coordinator", "file_id": uploaded.json()["file_id"], "thread_id": thread_id,
                # `_sample` không khai phòng: mở một phòng bất kỳ → 404 như phòng mình không giữ role.
                "room_id": "phong-kiem-thu", "message_id": message_id,
                # Spec 056: role có thật của `_sample` (403 là do quyền, không phải dữ liệu).
                "role_id": "org-admin",
                "artifact_id": pinned.json()["artifact"]["artifact_id"], "artifact_ref": pinned.json()["artifact"]["ref"],
                "session_id": manager_session,
            }
            assert all(ids.values()), ids
            # Tiền đề: resource tồn tại và chủ của nó truy cập được (403 bên dưới là do quyền, không phải dữ liệu).
            assert client.get(f"/api/v1/tasks/{ids['task_id']}", headers=headers(REVIEWER)).status_code == 200
            assert client.get(f"/api/v1/routines/{ROUTINE}", headers=headers(MANAGER)).status_code == 200
            assert client.get(f"/api/v1/conversations/{conversation_id}/threads/{thread_id}",
                              headers=headers(MANAGER)).status_code == 200
            assert client.get(f"/api/v1/me/artifacts/{ids['artifact_ref']}/content",
                              headers=headers(MANAGER)).status_code == 200
            yield client, ids


def test_table_matches_every_route_of_the_app(seeded):
    client, _ = seeded
    routes = app_routes(client.app)
    assert routes == ROUTES.keys() | PUBLIC_ROUTES.keys()


@pytest.mark.parametrize(("method", "template"), sorted(ROUTES))
def test_member_without_roles_is_denied(seeded, method, template):
    client, ids = seeded
    expectation = ROUTES[(method, template)]
    response = client.request(method, fill(expectation.url, ids), params=expectation.params,
                              json=fill(expectation.body, ids), headers=headers(NO_ROLE))
    assert response.status_code == expectation.status, (method, template, response.text[:300])
    if expectation.status == 403:
        assert response.json()["code"] in {"forbidden", "approval_required"}
    if expectation.status == 200 and response.headers["content-type"].startswith("application/json"):
        body = response.json()
        # Danh sách "của chính mình": member không role chưa có item nào; không thấy item của người khác.
        if "items" in body and expectation.reason.startswith("200: owner rule"):
            assert body["items"] == [], body


@pytest.mark.parametrize(("method", "template"), sorted(ROUTES))
def test_unauthenticated_call_is_401(seeded, method, template):
    client, ids = seeded
    expectation = ROUTES[(method, template)]
    response = client.request(method, fill(expectation.url, ids), params=expectation.params,
                              json=fill(expectation.body, ids), headers={"Idempotency-Key": uuid.uuid4().hex})
    assert response.status_code == 401, (method, template, response.text[:300])


@pytest.mark.parametrize(("method", "path"), sorted(PUBLIC_ROUTES))
def test_public_routes_need_no_identity(seeded, method, path):
    client, _ = seeded
    assert client.request(method, path, follow_redirects=False).status_code == PUBLIC_STATUS.get((method, path), 200)
