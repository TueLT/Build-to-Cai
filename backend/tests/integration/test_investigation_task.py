"""Task điều tra sinh khi agent top-level trả outcome `delegate` (P01.2, P01.6).

Chạy qua HTTP + worker + PostgreSQL thật, model scripted chỉ cho test: chat thường
không tạo task trên board; lượt giao việc tạo đúng một task điều tra gắn root run,
trạng thái đi theo lifecycle P03.9 và chỉ hiện cho người có grant `task.read`.
"""
import json
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api.main import create_app
from governance.auth.policy import load_policy
from governance.auth.repository import FilePolicyRepository
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.coordination.worker import Worker
from harness.runtime.types import DelegateOutcome, DelegationRequest, FinalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.schema import outbox_events, runs, tasks
from persistence.tasks import PgInvestigationTaskSink
from task_services.platform import PlatformServices


class ScriptedModel:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)

    def decide(self, context):
        return self.outcomes.pop(0)


class NoEffect:
    def apply(self, request):
        raise AssertionError("task điều tra không tạo handoff HR")


@pytest.fixture
def work(engine, database_url, tmp_path, monkeypatch):
    org, owner, agent = (f"org-{uuid.uuid4().hex}", f"user-{uuid.uuid4().hex}", f"agent-{uuid.uuid4().hex}")

    def grant(gid, action, resource_type, resource_id):
        return dict(grant_id=gid, principal_type="user", principal_id=owner,
                    action=action, resource_type=resource_type, resource_id=resource_id)

    document = {"org_id": org, "grants": [
        grant("conv-read", "conversation.read", "conversation", owner),
        grant("conv-write", "conversation.write", "conversation", owner),
        grant("request-read", "request.read", "request", owner),
        grant("execute", "agent.execute", "agent", agent),
        grant("task-read", "task.read", "task", agent),
    ], "approval_rules": []}
    (tmp_path / f"{org}.json").write_text(json.dumps(document), encoding="utf-8")
    policies = FilePolicyRepository(tmp_path)
    services = PlatformServices(engine, policies=policies)
    for principal, kind in [(owner, "user"), (agent, "agent")]:
        services.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        headers = {"X-Dev-User": owner}
        conv = client.post("/api/v1/conversations", json={"target_agent_id": agent},
                           headers=headers | {"Idempotency-Key": uuid.uuid4().hex}).json()["conversation_id"]

        @contextmanager
        def worker(model):
            with postgres_checkpointer(database_url) as saver:
                coordinator = Coordinator(coordinator_agent_id=agent,
                    graphs={agent: build_agent_graph(model=model, effect=NoEffect(), checkpointer=saver)},
                    runs=PgRunStore(engine), assignments=PgAssignmentStore(engine),
                    task_sink=PgInvestigationTaskSink(engine))
                yield Worker(engine, services=services, policies=policies,
                             coordinator_for_agent=lambda _org, _agent: coordinator, org_id=org)

        def send(text):
            response = client.post(f"/api/v1/conversations/{conv}/messages",
                json={"text": text, "target_agent_id": agent},
                headers=headers | {"Idempotency-Key": uuid.uuid4().hex})
            assert response.status_code == 202, response.text
            return response.json()

        yield SimpleNamespace(**locals())


def delegate_outcome(agent_id):
    return DelegateOutcome(assignments=[DelegationRequest(delegation_key="so-lieu",
        target_agent_id=f"{agent_id}-phu", objective="Lấy số liệu tuần", allowed_scope_ref="scope-con")])


def test_delegate_tao_dung_mot_task_dieu_tra_di_het_lifecycle(work):
    work.send("Số tài xế không hoạt động tuần này thế nào?")
    model = ScriptedModel([delegate_outcome(work.agent), FinalOutcome(summary="Đã tổng hợp")])
    with work.worker(model) as worker:
        processed = worker.poll_once()
        assert processed.status == "succeeded"
    with work.engine.connect() as conn:
        task = conn.execute(select(tasks).where(tasks.c.org_id == work.org)).one()
        run_task_id = conn.execute(select(runs.c.task_id).where(runs.c.run_id == processed.run_id)).scalar_one()
        created = conn.execute(select(outbox_events).where(
            outbox_events.c.org_id == work.org, outbox_events.c.event_type == "task.created")).all()
        changed = conn.execute(select(outbox_events).where(
            outbox_events.c.org_id == work.org, outbox_events.c.event_type == "task.status_changed")
            .order_by(outbox_events.c.aggregate_version)).all()
    assert task.task_id == run_task_id
    assert task.requester_id == work.owner and task.assignee_ref == work.agent
    assert task.objective == "Số tài xế không hoạt động tuần này thế nào?"
    assert task.status == "completed" and task.version == 3
    assert len(created) == 1 and created[0].aggregate_version == 0
    # waiting_children → running → succeeded: waiting → in_progress → completed (P03.9).
    assert [event.aggregate_version for event in changed] == [1, 2, 3]
    assert work.owner in created[0].audience["user_ids"]
    # Idempotent theo run: gọi lại không tạo task thứ hai.
    sink = PgInvestigationTaskSink(work.engine)
    assert sink.ensure_for_run(processed.run_id) == task.task_id
    with work.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(tasks)
                            .where(tasks.c.org_id == work.org)).scalar() == 1
    # Requester có grant task.read trên task:<agent> nên thấy task trong list.
    page = work.client.get("/api/v1/tasks", headers=work.headers)
    assert [item["task_id"] for item in page.json()["items"]] == [task.task_id]
    # Spec 140 §6: task nối với hội thoại của run (mở hội thoại từ việc, không lặp dòng ở "Cần bạn xử lý").
    assert task.conversation_id == work.conv and page.json()["items"][0]["conversation_id"] == work.conv


def test_chat_thuong_khong_tao_task_tren_board(work):
    work.send("Nhắc lại tên dự án")
    model = ScriptedModel([FinalOutcome(summary="Chưa có thông tin")])
    with work.worker(model) as worker:
        processed = worker.poll_once()
        assert processed.status == "succeeded"
    with work.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(tasks)
                            .where(tasks.c.org_id == work.org)).scalar() == 0
        assert conn.execute(select(runs.c.task_id)
                            .where(runs.c.run_id == processed.run_id)).scalar() is None


def test_mat_grant_task_read_thi_task_dieu_tra_an_khoi_board(work):
    work.send("Số tài xế thế nào?")
    model = ScriptedModel([delegate_outcome(work.agent), FinalOutcome(summary="Xong")])
    with work.worker(model) as worker:
        processed = worker.poll_once()
    with work.engine.connect() as conn:
        task_id = conn.execute(select(runs.c.task_id)
                               .where(runs.c.run_id == processed.run_id)).scalar_one()
    assert task_id is not None
    work.document["grants"] = [g for g in work.document["grants"] if g["action"] != "task.read"]
    work.policies._cache[work.org] = load_policy(work.document)
    assert work.client.get("/api/v1/tasks", headers=work.headers).json()["items"] == []
    assert work.client.get(f"/api/v1/tasks/{task_id}", headers=work.headers).status_code == 403
