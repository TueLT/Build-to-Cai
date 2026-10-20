"""Spec 094: agent thiếu tool/nguồn trả lời bằng `report_missing_tool` — run `succeeded`, tin trả lời mang limitation và
`report.missing_capability`, không có wait `access` hay thông báo `access.requested`. PostgreSQL thật, model scripted."""
import json
from uuid import uuid4

from sqlalchemy import select

from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.coordination.worker import Worker
from harness.runtime import native_protocol as native
from harness.runtime.types import OUTCOME_ADAPTER, DelegateOutcome, DelegationRequest, FinalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.schema import messages, notifications
from test_basic_chat import chat, NoEffect  # noqa: F401 (fixture)

MISSING = "đọc thư mục Drive"
GAP_ANSWER = "FIXTURE đã tổng hợp phần có sẵn; chưa đọc được thư mục Drive vì agent chưa có tool đó."


def missing_tool(context):
    """Lời gọi `report_missing_tool` qua parser native (như model thật)."""
    call = native.FunctionCall(name="report_missing_tool", call_id="c1",
                               arguments=json.dumps({"missing": MISSING, "summary": GAP_ANSWER}, ensure_ascii=False))
    return OUTCOME_ADAPTER.validate_python(native.build_catalog(context, set()).parse([call], context))


class Model:
    def __init__(self, leaf=None):
        self.leaf = leaf

    def decide(self, context):
        if self.leaf is None or context.agent_id == self.leaf:
            return missing_tool(context)
        if context.phase == "act":
            return DelegateOutcome(assignments=[DelegationRequest(delegation_key="drive", target_agent_id=self.leaf,
                objective="FIXTURE đọc Drive", input_refs=[], allowed_scope_ref=context.scope_ref)])
        return FinalOutcome(summary="FIXTURE tổng hợp: agent con chưa đọc được Drive.")


def access_alerts(chat):
    with chat.engine.connect() as conn:
        return conn.execute(select(notifications.c.notification_id).where(
            notifications.c.org_id == chat.org, notifications.c.kind == "access.requested")).all()


def test_root_answer_carries_the_missing_capability_without_an_access_wait(chat):
    chat.send("Đọc thư mục Drive dự án")
    with chat.worker(Model()) as worker:
        run = worker.poll_once()
    stored = PgRunStore(chat.engine).get(run.run_id)
    assert stored.status == "succeeded" and stored.wait_reason is None
    answer = chat.history()[-1]
    assert answer["author_ref"] == chat.agent and answer["text"] == GAP_ANSWER
    assert answer["report"]["missing_capability"] == MISSING
    assert answer["report"]["limitations"] == [f"Agent chưa có: {MISSING}"]
    assert access_alerts(chat) == []


def test_child_result_carries_the_field_and_the_root_answer_only_its_own(chat):
    leaf = f"agent-leaf-{uuid4().hex}"
    chat.services.identities.ensure_principal(org_id=chat.org, principal_id=leaf, kind="agent", display_name=leaf)
    chat.document["grants"].append(dict(grant_id="execute-leaf", principal_type="user", principal_id=chat.owner,
                                        action="agent.execute", resource_type="agent", resource_id=leaf))
    (chat.tmp_path / f"{chat.org}.json").write_text(json.dumps(chat.document), encoding="utf-8")
    model = Model(leaf)

    class Scopes:
        def narrow(self, parent, *, target_agent_id):
            return parent.scope_ref

    chat.send("Nhờ agent con đọc thư mục Drive")
    with postgres_checkpointer(chat.database_url) as saver:
        coordinator = Coordinator(coordinator_agent_id=chat.agent,
            graphs={chat.agent: build_agent_graph(model=model, effect=NoEffect(), checkpointer=saver),
                    leaf: build_agent_graph(model=model, checkpointer=saver)},
            runs=PgRunStore(chat.engine), assignments=PgAssignmentStore(chat.engine), child_scopes=Scopes())
        worker = Worker(chat.engine, services=chat.services, policies=chat.policies, org_id=chat.org,
                        coordinator_for_agent=lambda _org, _agent: coordinator)
        root = worker.poll_once()
        for _ in range(5):
            if PgRunStore(chat.engine).get(root.run_id).status == "succeeded":
                break
            worker.poll_once()
    assert PgRunStore(chat.engine).get(root.run_id).status == "succeeded"
    (child,) = PgAssignmentStore(chat.engine).list_for_parent(root.run_id)
    with chat.engine.connect() as conn:
        reports = dict(conn.execute(select(messages.c.run_id, messages.c.report).where(
            messages.c.org_id == chat.org, messages.c.run_id.in_([root.run_id, child.child_run_id]))).all())
    assert reports[child.child_run_id]["missing_capability"] == MISSING
    assert "missing_capability" not in (reports.get(root.run_id) or {})
    assert access_alerts(chat) == []
