"""Human reply/access -> checkpoint leaf -> retry tool -> parent hoàn tất, PostgreSQL thật."""
from contextlib import contextmanager
from pathlib import Path
import sys
from uuid import uuid4
import json
import pytest

from datetime import timedelta

from sqlalchemy import func, select, update

from governance.auth.policy import load_policy
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.coordination.worker import Worker
from harness.runtime.types import DelegateOutcome, DelegationRequest, FinalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.schema import notifications, turn_requests
from test_basic_chat import chat, NoEffect
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))
import test_harness_topology as topo


@pytest.mark.parametrize("tool_raises", [False, True])
def test_leaf_access_wait_reply_retry_after_restart_and_current_wait_binding(chat, tool_raises):
    leaf = f"agent-leaf-{uuid4().hex}"
    chat.services.identities.ensure_principal(org_id=chat.org, principal_id=leaf, kind="agent", display_name=leaf)
    chat.document["grants"].append(dict(grant_id="execute-leaf", principal_type="user", principal_id=chat.owner,
        action="agent.execute", resource_type="agent", resource_id=leaf))
    (chat.tmp_path / f"{chat.org}.json").write_text(json.dumps(chat.document), encoding="utf-8")

    class Metrics:
        allowed = False
        broken = False
        calls = 0
        def read_metrics(self, query, *, scope_ref):
            self.calls += 1
            if self.broken:
                raise RuntimeError("SECRET connector exception")
            return topo.FIXTURE_METRICS_RESULT if self.allowed else topo.FIXTURE_METRICS_RESULT.model_copy(
                update={"status": "denied", "limitations": ["SECRET denied metadata"]})
    metrics = Metrics()

    class Model:
        leaf_calls = 0
        def decide(self, context):
            if context.agent_id == leaf:
                self.leaf_calls += 1
                return topo.sharepoint_act(context)
            if context.phase == "act":
                return DelegateOutcome(assignments=[DelegationRequest(delegation_key="metrics", target_agent_id=leaf,
                    objective="FIXTURE metrics", input_refs=[], allowed_scope_ref=context.scope_ref)])
            return FinalOutcome(summary="Đã hoàn tất nhánh được cấp quyền")
    model = Model()

    class Scopes:
        def narrow(self, parent, *, target_agent_id):
            return parent.scope_ref  # cùng scope trống fixture; tool chỉ là scripted test port

    @contextmanager
    def worker():
        with postgres_checkpointer(chat.database_url) as saver:
            coordinator = Coordinator(coordinator_agent_id=chat.agent,
                graphs={chat.agent: build_agent_graph(model=model, effect=NoEffect(), checkpointer=saver),
                        leaf: build_agent_graph(model=model, metrics=metrics, checkpointer=saver)},
                runs=PgRunStore(chat.engine), assignments=PgAssignmentStore(chat.engine), child_scopes=Scopes())
            yield Worker(chat.engine, services=chat.services, policies=chat.policies, org_id=chat.org,
                coordinator_for_agent=lambda agent: coordinator)  # graph hợp nhất: một family đẩy mọi run

    request = chat.send("Đọc số liệu fixture")
    with worker() as instance:
        root = instance.poll_once()
    assert root.status == "waiting_children" and model.leaf_calls == 1
    assignments = PgAssignmentStore(chat.engine).list_for_parent(root.run_id)
    child_id = assignments[0].child_run_id
    store = PgRunStore(chat.engine)
    waiting = store.get(child_id)
    assert waiting.wait_reason == "access" and waiting.wait_revision == 1
    with chat.engine.connect() as conn:
        alerts = conn.execute(select(notifications).where(notifications.c.org_id == chat.org,
            notifications.c.kind == "access.requested")).mappings().all()
    assert len(alerts) == 1 and alerts[0]["recipient_id"] == chat.owner
    assert "SECRET" not in str(alerts)

    def respond(run, key, actor=None):
        return chat.client.post(f"/api/v1/runs/{child_id}/replies",
            json={"wait_id": run.wait_id, "wait_revision": run.wait_revision, "text": "Thử lại sau kiểm tra quyền"},
            headers={"X-Dev-User": actor or chat.owner, "Idempotency-Key": key})

    assert respond(waiting, "outsider", actor=chat.outsider).status_code == 403
    assert respond(waiting, "reply-first").status_code == 202
    with worker() as restarted:
        restarted.resume_replied_runs()
    still_waiting = store.get(child_id)
    assert still_waiting.wait_revision == 2 and still_waiting.wait_reason == "access"
    assert model.leaf_calls == 1 and metrics.calls == 2
    assert respond(waiting, "stale-key").status_code == 409
    assert store.get(root.run_id).status == "waiting_children"
    metrics.allowed = True
    metrics.broken = tool_raises
    assert respond(still_waiting, "reply-second").status_code == 202
    with worker() as restarted:
        if tool_raises:
            # Spec 044 §3 mục 8: lỗi sau reply trong lượt worker không thành `execution_failed`; run con giữ `running`
            # và resume cùng run từ checkpoint sau backoff (C-1). Tool hết lỗi → nhánh hoàn tất như thường.
            (retrying,) = restarted.resume_replied_runs()
            assert (retrying.status, retrying.reason) == ("retrying", "resume_from_checkpoint")
            assert store.get(child_id).status == "running"
            assert PgAssignmentStore(chat.engine).get(assignments[0].assignment_id).result is None
            assert respond(still_waiting, "reply-after-failure").status_code == 409
            metrics.broken = False
            with chat.engine.begin() as conn:
                conn.execute(update(turn_requests).where(turn_requests.c.request_id == request["request_id"])
                             .values(next_attempt_at=func.now() - timedelta(seconds=1)))
            (resumed,) = restarted.resume_interrupted_runs()
            assert resumed.reason == "resume_from_checkpoint"
        else:
            assert restarted.resume_replied_runs()[0].status == "succeeded"
        assert restarted.resume_replied_runs() == []
    assert store.get(child_id).status == "succeeded"
    assert store.get(root.run_id).status == "succeeded"
    # Lời gọi tool lỗi được chạy lại từ checkpoint (tool đọc), model của nhánh không bị gọi thêm.
    assert model.leaf_calls == 2 and metrics.calls == (4 if tool_raises else 3)
    with chat.engine.connect() as conn:
        assert conn.execute(select(turn_requests.c.status).where(
            turn_requests.c.request_id == request["request_id"])).scalar_one() == "finished"
