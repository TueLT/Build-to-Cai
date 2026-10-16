"""Chat và input wait qua HTTP + worker + PostgreSQL thật; model scripted chỉ cho test."""
import json
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from governance.auth.policy import load_policy
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.coordination.worker import Worker
from harness.runtime.types import FinalOutcome, HumanRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.schema import outbox_events
from task_services.platform import PlatformServices


class ScriptedModel:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.contexts = []

    def decide(self, context):
        self.contexts.append(context)
        return self.outcomes.pop(0)


class NoEffect:
    def apply(self, request):
        raise AssertionError("chat/input không được tạo handoff")


@pytest.fixture
def chat(engine, database_url, tmp_path, monkeypatch):
    org, owner, outsider, agent = [f"{kind}-{uuid.uuid4().hex}" for kind in ("org", "user", "user", "agent")]
    grants = []
    for action, resource in [("conversation.read", "conversation"), ("conversation.write", "conversation"),
                             ("request.read", "request"), ("request.reply", "request")]:
        grants.append(dict(grant_id=action, principal_type="user", principal_id=owner,
                           action=action, resource_type=resource, resource_id=owner))
    grants.append(dict(grant_id="execute", principal_type="user", principal_id=owner,
                       action="agent.execute", resource_type="agent", resource_id=agent))
    document = {"org_id": org, "grants": grants, "approval_rules": []}
    (tmp_path / f"{org}.json").write_text(json.dumps(document), encoding="utf-8")
    policies = FilePolicyRepository(tmp_path)
    services = PlatformServices(engine, policies=policies)
    for principal, kind in [(owner, "user"), (outsider, "user"), (agent, "agent")]:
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
        def worker(model, answer_stream=None):
            with postgres_checkpointer(database_url) as saver:
                coordinator = Coordinator(coordinator_agent_id=agent,
                    graphs={agent: build_agent_graph(model=model, effect=NoEffect(), checkpointer=saver,
                                                     answer_stream=answer_stream)},
                    runs=PgRunStore(engine), assignments=PgAssignmentStore(engine))
                yield Worker(engine, services=services, policies=policies,
                             coordinator_for_agent=lambda _org, _agent: coordinator, org_id=org)
        def send(text):
            response = client.post(f"/api/v1/conversations/{conv}/messages",
                json={"text": text, "target_agent_id": agent},
                headers=headers | {"Idempotency-Key": uuid.uuid4().hex})
            assert response.status_code == 202, response.text
            return response.json()
        def history():
            response = client.get(f"/api/v1/conversations/{conv}/messages", headers=headers)
            assert response.status_code == 200, response.text
            return response.json()["items"]
        yield SimpleNamespace(**locals())


def test_chat_luu_history_context_khong_lay_request_tuong_lai(chat):
    first = chat.send("Tên dự án là Sao Mai")
    second = chat.send("Nhắc lại tên dự án")  # queued trước khi lượt 1 kết thúc
    chat.send("Tin nhắn tương lai không được nạp vào lượt 2")
    model = ScriptedModel([FinalOutcome(summary="Đã ghi nhận Sao Mai"), FinalOutcome(summary="Sao Mai")])
    with chat.worker(model) as worker:
        one = worker.poll_once()
        two = worker.poll_once()
    assert one.status == two.status == "succeeded"
    assert model.contexts[0].history == []
    assert [m.text for m in model.contexts[1].history] == ["Tên dự án là Sao Mai", "Đã ghi nhận Sao Mai"]
    history = chat.history()
    assert [m["text"] for m in history if m["author_ref"] == chat.agent] == ["Đã ghi nhận Sao Mai", "Sao Mai"]
    assert history[-1]["request_id"] == second["request_id"]
    # Retry ghi kết quả không tạo message/event message thứ hai.
    store = PgRunStore(chat.engine)
    store.update(one.run_id, status="succeeded", output={"summary": "Đã ghi nhận Sao Mai"})
    assert len(chat.history()) == len(history)
    message_id = next(m["message_id"] for m in history if m["run_id"] == one.run_id)
    with chat.engine.connect() as conn:
        events = conn.execute(select(outbox_events).where(outbox_events.c.aggregate_id == message_id)).all()
    assert len(events) == 1


def test_input_reply_resume_checkpoint_sau_worker_restart(chat):
    receipt = chat.send("Lập báo cáo")
    model = ScriptedModel([HumanRequestOutcome(wait_reason="input", question="Báo cáo khu vực nào?"),
                           FinalOutcome(summary="Đã chọn Hà Nội")])
    with chat.worker(model) as worker:
        processed = worker.poll_once()
    run = chat.client.get(f"/api/v1/runs/{processed.run_id}", headers=chat.headers).json()
    assert run["wait_reason"] == "input" and run["wait_id"] and run["wait_revision"] == 1
    assert chat.history()[-1]["text"] == "Báo cáo khu vực nào?"
    body = {"wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": "Hà Nội"}
    response = chat.client.post(f"/api/v1/runs/{processed.run_id}/replies", json=body,
                               headers=chat.headers | {"Idempotency-Key": "reply-once"})
    assert response.status_code == 202, response.text
    # Restart worker + checkpointer connection, giữ cùng run/thread.
    with chat.worker(model) as worker:
        results = worker.resume_replied_runs()
        assert len(results) == 1 and results[0].run_id == processed.run_id
        assert results[0].status == "succeeded"
        assert worker.resume_replied_runs() == []
    replay = chat.client.post(f"/api/v1/runs/{processed.run_id}/replies", json=body,
        headers=chat.headers | {"Idempotency-Key": "reply-once"})
    assert replay.status_code == 202 and replay.json()["message_id"] == response.json()["message_id"]
    assert len(model.contexts) == 2
    assert [m.text for m in model.contexts[1].history] == ["Báo cáo khu vực nào?", "Hà Nội"]
    assert chat.history()[-1]["text"] == "Đã chọn Hà Nội"
    requests = chat.client.get(f"/api/v1/conversations/{chat.conv}/requests", headers=chat.headers).json()["items"]
    assert len(requests) == 1 and requests[0]["status"] == "finished"
    assert requests[0]["request_id"] == receipt["request_id"]


def test_input_lan_hai_khong_nhan_reply_cua_lan_truoc(chat):
    chat.send("Báo cáo")
    model = ScriptedModel([HumanRequestOutcome(wait_reason="input", question="Khu vực?"),
        HumanRequestOutcome(wait_reason="input", question="Ngày nào?"), FinalOutcome(summary="Xong")])
    with chat.worker(model) as worker:
        processed = worker.poll_once()
        first = chat.client.get(f"/api/v1/runs/{processed.run_id}", headers=chat.headers).json()
        body = {"wait_id": first["wait_id"], "wait_revision": first["wait_revision"], "text": "Hà Nội"}
        assert chat.client.post(f"/api/v1/runs/{processed.run_id}/replies", json=body,
            headers=chat.headers | {"Idempotency-Key": "first"}).status_code == 202
        assert worker.resume_replied_runs()[0].status == "waiting_human"
        assert worker.resume_replied_runs() == []
        second = chat.client.get(f"/api/v1/runs/{processed.run_id}", headers=chat.headers).json()
        assert second["wait_revision"] == 2 and first["wait_id"] != second["wait_id"]
        assert chat.client.post(f"/api/v1/runs/{processed.run_id}/replies", json=body,
            headers=chat.headers | {"Idempotency-Key": "stale"}).status_code == 409
        body.update(wait_id=second["wait_id"], wait_revision=2, text="Hôm nay")
        assert chat.client.post(f"/api/v1/runs/{processed.run_id}/replies", json=body,
            headers=chat.headers | {"Idempotency-Key": "second"}).status_code == 202
        assert worker.resume_replied_runs()[0].status == "succeeded"


def test_khong_doc_history_nguoi_khac_va_thu_hoi_quyen(chat):
    chat.send("Riêng tư")
    model = ScriptedModel([FinalOutcome(summary="Kết quả riêng tư")])
    with chat.worker(model) as worker:
        processed = worker.poll_once()
    for path in [f"conversations/{chat.conv}/messages", f"conversations/{chat.conv}/requests", f"runs/{processed.run_id}"]:
        assert chat.client.get(f"/api/v1/{path}", headers={"X-Dev-User": chat.outsider}).status_code == 403
    chat.document["grants"] = [g for g in chat.document["grants"] if g["action"] not in
                               {"conversation.write", "conversation.read", "request.read"}]
    chat.policies._cache[chat.org] = load_policy(chat.document)
    for path in [f"conversations/{chat.conv}/messages", f"conversations/{chat.conv}/requests", f"runs/{processed.run_id}"]:
        assert chat.client.get(f"/api/v1/{path}", headers=chat.headers).status_code == 403
    assert chat.client.post(f"/api/v1/conversations/{chat.conv}/messages", json={"text": "x", "target_agent_id": chat.agent},
                           headers=chat.headers | {"Idempotency-Key": "deny"}).status_code == 403


def test_thu_hoi_quyen_sau_reply_khong_goi_model(chat):
    chat.send("Báo cáo")
    model = ScriptedModel([HumanRequestOutcome(wait_reason="input", question="Ngày nào?")])
    with chat.worker(model) as worker:
        run_id = worker.poll_once().run_id
        run = chat.client.get(f"/api/v1/runs/{run_id}", headers=chat.headers).json()
        assert chat.client.post(f"/api/v1/runs/{run_id}/replies",
            json={"wait_id": run["wait_id"], "wait_revision": 1, "text": "Hôm nay"},
            headers=chat.headers | {"Idempotency-Key": "reply"}).status_code == 202
        chat.document["grants"] = [g for g in chat.document["grants"] if g["action"] != "agent.execute"]
        chat.policies._cache[chat.org] = load_policy(chat.document)
        assert worker.resume_replied_runs() == []
    assert len(model.contexts) == 1


class StreamingModel(ScriptedModel):
    """Như ScriptedModel nhưng phát chữ vào sink hiện hành (Spec 021) trước khi trả outcome."""

    def decide(self, context):
        from harness.runtime.answer_stream import current_answer_sink

        outcome = super().decide(context)
        sink = current_answer_sink()
        text = getattr(outcome, "summary", None) or getattr(outcome, "question", None) or ""
        if sink is not None and outcome.outcome_kind == "final":
            for word in text.split(" "):
                sink.emit(word + " ")
        return outcome


def test_stream_cau_tra_loi_final_cua_run_goc_qua_notify(chat, database_url):
    import psycopg

    from persistence.answer_stream import ANSWER_DELTA_CHANNEL, PgAnswerStream
    from persistence.db import libpq_url

    chat.send("Lập báo cáo có stream")
    model = StreamingModel([HumanRequestOutcome(wait_reason="input", question="Khu vực nào?"),
                            FinalOutcome(summary="Báo cáo FIXTURE khu vực Hà Nội")])
    with psycopg.connect(libpq_url(database_url), autocommit=True) as listener:
        listener.execute(f"LISTEN {ANSWER_DELTA_CHANNEL}")
        with chat.worker(model, answer_stream=PgAnswerStream(chat.engine, flush_seconds=0)) as worker:
            processed = worker.poll_once()
            # Lượt hỏi requester (không phải final): không có delta nào.
            assert [n for n in listener.notifies(timeout=0.3)] == []
            run = chat.client.get(f"/api/v1/runs/{processed.run_id}", headers=chat.headers).json()
            body = {"wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": "Hà Nội"}
            assert chat.client.post(f"/api/v1/runs/{processed.run_id}/replies", json=body,
                                    headers=chat.headers | {"Idempotency-Key": uuid.uuid4().hex}).status_code == 202
            assert worker.resume_replied_runs()[0].status == "succeeded"
        payloads = [json.loads(n.payload) for n in listener.notifies(timeout=0.5)]
    mine = [p for p in payloads if p["run_id"] == processed.run_id]
    assert mine and {p["conversation_id"] for p in mine} == {chat.conv}
    assert [p["seq"] for p in mine] == list(range(len(mine)))
    assert "".join(p["delta"] for p in mine).strip() == "Báo cáo FIXTURE khu vực Hà Nội"
    assert mine[-1]["done"] is True and mine[-1]["final"] is True
    # Tin nhắn hoàn chỉnh vẫn là nguồn sự thật.
    assert chat.history()[-1]["text"] == "Báo cáo FIXTURE khu vực Hà Nội"


def test_link_cai_toi_doi_tuong_khong_co_trong_org_chi_con_nhan(chat):
    """Spec 083: trước khi lưu tin, link `cai:` tới ticket/hội thoại có trong org được giữ; ticket/hội thoại bịa, loại
    lạ chỉ còn nhãn — cả câu hỏi cho requester lẫn câu trả lời cuối. Link ngoài giữ nguyên."""
    from sqlalchemy import insert

    from persistence.schema import tickets

    with chat.engine.begin() as conn:
        conn.execute(insert(tickets).values(ticket_id=f"tk_{uuid.uuid4().hex}", org_id=chat.org, number=3,
                                            title="FIXTURE xin quyền", type="access", description="FIXTURE",
                                            created_by=chat.owner))
    chat.send("Ticket của tôi đâu?")
    question = "Bạn hỏi [ticket xin quyền](cai:ticket/3) hay [ticket bịa](cai:ticket/998)?"
    summary = (f"Xem [ticket xin quyền](cai:ticket/3), [hội thoại này](cai:conversation/{chat.conv}), "
               "[ticket bịa](cai:ticket/999), [hội thoại lạ](cai:conversation/conv_khong_co), [việc](cai:task/1), "
               "[tab Role & quyền](cai:page/admin/roles) và [tài liệu](https://example.test/doc).")
    model = ScriptedModel([HumanRequestOutcome(wait_reason="input", question=question), FinalOutcome(summary=summary)])
    with chat.worker(model) as worker:
        processed = worker.poll_once()
        assert chat.history()[-1]["text"] == "Bạn hỏi [ticket xin quyền](cai:ticket/3) hay ticket bịa?"
        run = chat.client.get(f"/api/v1/runs/{processed.run_id}", headers=chat.headers).json()
        body = {"wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": "Ticket xin quyền"}
        assert chat.client.post(f"/api/v1/runs/{processed.run_id}/replies", json=body,
                                headers=chat.headers | {"Idempotency-Key": uuid.uuid4().hex}).status_code == 202
        assert worker.resume_replied_runs()[0].status == "succeeded"
    assert chat.history()[-1]["text"] == (
        f"Xem [ticket xin quyền](cai:ticket/3), [hội thoại này](cai:conversation/{chat.conv}), ticket bịa, hội thoại "
        "lạ, việc, [tab Role & quyền](cai:page/admin/roles) và [tài liệu](https://example.test/doc).")
