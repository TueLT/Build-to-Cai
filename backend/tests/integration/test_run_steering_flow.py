"""Điều hướng, Dừng, hàng đợi theo requester, giao thẳng (Spec 055 §4, slice 2) trên PostgreSQL + HTTP + runner thật.

Template `_sample`: run gốc (`sample-orchestrator`) giao việc cho `stock-analyst`; người bấm Điều hướng/Dừng trong lượt
model đầu của run con (lúc đó model đã chọn gọi `metrics_query`). Model scripted, dữ liệu tổng hợp của Template; không gọi
model/network thật.
"""

import uuid
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import select, update

from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, HumanRequestOutcome, JoinTaskOutcome, MetricQuery, Observation,
    Report, ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.queue import TurnQueue
from persistence.schema import assignments, audit_events, messages, runs, turn_requests
from tests.template_fixtures import load_template_dir
from test_template_platform import (  # noqa: F401
    ANALYST, CONFIG, DIRECTOR, MANAGER, NO_ROLE, ORCH, ORG, REPO, sample, seed,
)
from tests.template_fixtures import FIXTURE_TEMPLATES

GUIDANCE = "Đừng dùng sheet; xem bảng dữ liệu kho-b (tổng hợp)"


def metric_ids(results):
    return sorted({ref.source_id for result in results if result.status == "ok" for ref in result.source_refs})


class SteerFlowModel:
    """ORCH giao cho ANALYST; ANALYST gọi `metrics_query` rồi kết thúc. `on_analyst_first_call` chạy trong lượt model đầu
    của ANALYST (người bấm khi model đang chạy). `analyst_asks`: ANALYST hỏi requester trước (run con chờ người)."""

    contexts: list = []
    on_analyst_first_call = None
    analyst_asks = False
    orchestrator_asks = False
    # Spec 062 §5: lượt đầu có running_tasks → gọi task_join với số này.
    join_number: int | None = None

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        cls = type(self)
        cls.contexts.append(c)
        if c.agent_id == ORCH:
            if cls.join_number is not None and c.running_tasks:
                return JoinTaskOutcome(task_number=cls.join_number)
            if cls.orchestrator_asks and not c.history:
                return HumanRequestOutcome(wait_reason="input", question="Kho nào? (tổng hợp)")
            if not c.child_results:
                return DelegateOutcome(assignments=[DelegationRequest(
                    delegation_key="metrics", target_agent_id=ANALYST, objective="Đọc số liệu đơn xuất trễ",
                    allowed_scope_ref="ignored")])
            (branch,) = c.child_results.values()
            if branch.partial is not None:
                return FinalOutcome(summary="Tổng hợp một phần: phần đọc số liệu đã bị dừng (tổng hợp).")
            return FinalOutcome(summary="Đã tổng hợp", report=Report(observations=[Observation(
                statement="Đơn xuất trễ theo số liệu tổng hợp.", claim_type="metric", metric_id="don-xuat-tre",
                source_refs=branch.citations)], source_refs=branch.citations))
        if c.agent_id == ANALYST:
            if cls.on_analyst_first_call is not None:
                hook, cls.on_analyst_first_call = cls.on_analyst_first_call, None
                hook()
            if cls.analyst_asks and not c.history:
                return HumanRequestOutcome(wait_reason="input", question="Kho nào? (tổng hợp)")
            if not c.metrics_results:
                return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                    metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10",
                    dimensions={"kho": ["kho-a"]}))
            sources = metric_ids(c.metrics_results)
            return FinalOutcome(summary="Số liệu kho", report=Report(observations=[Observation(
                statement="Số liệu kho", claim_type="metric", metric_id="don-xuat-tre", source_refs=sources)],
                source_refs=sources))
        return FinalOutcome(summary="Không dùng")


def settings_for():
    return replace(runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100))


def prepare(engine, monkeypatch):
    seed(engine)
    SteerFlowModel.contexts = []
    SteerFlowModel.on_analyst_first_call = None
    SteerFlowModel.analyst_asks = False
    SteerFlowModel.orchestrator_asks = False
    SteerFlowModel.join_number = None
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", SteerFlowModel)


def start(client, headers, text="Phân tích đơn xuất trễ (tổng hợp)."):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers())
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(),
                         json={"target_agent_id": ORCH, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id, posted.json()["request_id"]


def request_version(engine, request_id):
    with engine.connect() as conn:
        return conn.execute(select(turn_requests.c.version).where(turn_requests.c.request_id == request_id)).scalar_one()


def child_run(engine, root_run_id):
    with engine.connect() as conn:
        return conn.execute(select(runs).where(runs.c.parent_run_id == root_run_id)).one()


def running_analyst(engine):
    with engine.connect() as conn:
        return conn.execute(select(runs.c.run_id).where(
            runs.c.org_id == ORG, runs.c.agent_id == ANALYST, runs.c.status == "running")
            .order_by(runs.c.created_seq.desc())).scalars().first()


def guide(client, headers, run_id, version, text=GUIDANCE, user=MANAGER, **extra):
    return client.post(f"/api/v1/runs/{run_id}/guidance", headers=headers(user),
                       json={"text": text, "expected_version": version, **extra})


def stop(client, headers, run_id, user=MANAGER):
    return client.post(f"/api/v1/runs/{run_id}/stop", headers=headers(user))


def test_guidance_reaches_only_the_steered_child_and_only_the_requester_may_send(
        sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch)
    conversation_id, request_id = start(client, headers)
    responses, steered = [], []

    def hook():
        run_id = running_analyst(engine)
        steered.append(run_id)
        version = request_version(engine, request_id)
        responses.append(guide(client, headers, run_id, version, user=NO_ROLE))  # không phải requester: 403
        responses.append(guide(client, headers, run_id, version + 1))  # version khác: 409
        responses.append(guide(client, headers, run_id, version))
    SteerFlowModel.on_analyst_first_call = hook

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
    assert [r.status_code for r in responses] == [403, 409, 202], [r.text for r in responses]
    assert processed.status == "succeeded", processed
    (analyst_id,) = steered
    receipt = responses[2].json()
    assert receipt["run_id"] == analyst_id and receipt["message_id"] == f"msg:{analyst_id}:guidance:1"

    # Lượt model đang chạy không bị ngắt (tool vẫn chạy); lượt kế tiếp của A02 có chỉ dẫn; A01 không nhận.
    analyst_calls = [c for c in SteerFlowModel.contexts if c.agent_id == ANALYST]
    assert [c.phase for c in analyst_calls] == ["act", "act"]
    assert GUIDANCE in analyst_calls[1].history[-1].text and analyst_calls[1].metrics_results
    assert all(GUIDANCE not in item.text for c in SteerFlowModel.contexts if c.agent_id == ORCH for item in c.history)
    with engine.connect() as conn:
        message = conn.execute(select(messages).where(messages.c.message_id == receipt["message_id"])).one()
        assignment_id = conn.execute(select(assignments.c.assignment_id).where(
            assignments.c.child_run_id == analyst_id)).scalar_one()
        audits = conn.execute(select(audit_events.c.event, audit_events.c.reason_code).where(
            audit_events.c.org_id == ORG, audit_events.c.resource_id == analyst_id)).all()
    assert (message.author_ref, message.run_id, message.thread_id, message.addressed_to, message.text) == (
        MANAGER, analyst_id, assignment_id, [f"agent:{ANALYST}"], GUIDANCE)
    assert ("run.guidance_sent", None) in audits
    assert ("authorization:membership", "request_not_owner") in audits  # 403 có audit
    # Tin chỉ dẫn hiện trong hội thoại cho requester; history của model không lấy tin có `thread_id`.
    history = services.history_for_request(MANAGER, request_id=request_id)
    assert all(GUIDANCE not in item["text"] for item in history)
    # Request đã xong: điều hướng → 409.
    assert guide(client, headers, analyst_id, request_version(engine, request_id)).status_code == 409


def test_stop_child_ends_partial_and_parent_finishes(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch)
    conversation_id, request_id = start(client, headers)
    responses, stopped = [], []

    def hook():
        run_id = running_analyst(engine)
        stopped.append(run_id)
        responses.append(stop(client, headers, run_id, user=NO_ROLE))
        responses.append(stop(client, headers, run_id))
        responses.append(stop(client, headers, run_id))  # lặp lại: như cũ
    SteerFlowModel.on_analyst_first_call = hook

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
    assert [r.status_code for r in responses] == [403, 200, 200], [r.text for r in responses]
    assert responses[1].json()["stop_requested"] is True
    (analyst_id,) = stopped
    # Tool đã chọn không chạy, không gọi thêm lượt model; run gốc tổng hợp tiếp với kết quả một phần của con.
    assert [c.phase for c in SteerFlowModel.contexts if c.agent_id == ANALYST] == ["act"]
    view = client.get(f"/api/v1/runs/{analyst_id}", headers=headers()).json()
    assert (view["status"], view["partial"]["reason"]) == ("succeeded", "stopped_by_user")
    assert processed.status == "succeeded"
    synthesize = [c for c in SteerFlowModel.contexts if c.agent_id == ORCH][-1]
    (branch,) = synthesize.child_results.values()
    assert branch.partial.reason == "stopped_by_user" and not branch.metrics_results
    with engine.connect() as conn:
        request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
        audits = conn.execute(select(audit_events.c.event).where(
            audit_events.c.org_id == ORG, audit_events.c.resource_id == analyst_id,
            audit_events.c.event == "run.stop_requested")).scalars().all()
    assert request.status == "finished" and audits == ["run.stop_requested"]
    assert stop(client, headers, analyst_id).status_code == 409  # run đã kết thúc


def test_stop_child_waiting_for_requester_is_closed_by_worker_and_root_stop_cancels_waiting_request(
        sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch)
    SteerFlowModel.analyst_asks = True
    conversation_id, request_id = start(client, headers)
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        assert processed.status == "waiting_children", processed
        analyst = child_run(engine, processed.run_id)
        assert (analyst.status, analyst.wait_reason) == ("waiting_human", "input")
        assert worker.stop_waiting_runs() == []  # chưa ai bấm Dừng
        stopped = stop(client, headers, analyst.run_id)
        assert stopped.status_code == 200, stopped.text
        results = worker.stop_waiting_runs()
        assert [(item.run_id, item.status) for item in results] == [(analyst.run_id, "succeeded")]
    with engine.connect() as conn:
        root = conn.execute(select(runs).where(runs.c.run_id == processed.run_id)).one()
        request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
        analyst = conn.execute(select(runs).where(runs.c.run_id == analyst.run_id)).one()
    assert analyst.output["partial"]["reason"] == "stopped_by_user"
    assert root.status == "succeeded" and request.status == "finished"

    # Run gốc đang chờ người: Dừng = hủy request đang chờ (Spec 030 B1).
    prepare(engine, monkeypatch)
    SteerFlowModel.orchestrator_asks = True
    conversation_id, request_id = start(client, headers)
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed
        assert stop(client, headers, processed.run_id, user=NO_ROLE).status_code == 403
        ended = stop(client, headers, processed.run_id)
        assert ended.status_code == 200, ended.text
        assert ended.json()["status"] == "cancelled"
    with engine.connect() as conn:
        request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
    assert request.status == "cancelled"


def post_more(client, headers, conversation_id, text, user=MANAGER):
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user),
                         json={"target_agent_id": ORCH, "text": text})
    assert posted.status_code == 202, posted.text
    return posted.json()["request_id"]


def close_conversation(engine, conversation_id):
    """Đóng việc còn dở của hội thoại để worker của test sau (cùng org mẫu) không nhận/resume nó."""
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.conversation_id == conversation_id,
                                        runs.c.status.not_in(["succeeded", "failed", "cancelled"]))
                     .values(status="cancelled"))
        conn.execute(update(turn_requests).where(turn_requests.c.conversation_id == conversation_id,
                                                 turn_requests.c.status.in_(["active", "queued"]))
                     .values(status="cancelled", lease_expires_at=None))


def test_join_task_turns_a_new_message_into_the_answer_of_a_running_task(sample, engine, database_url, monkeypatch):
    """Spec 062 §5 (AC 9): việc #1 của QL đang hỏi QL; QL gửi tin mới cho cùng agent → lượt đầu thấy running_tasks, gọi
    task_join(1) → tin thành câu trả lời đúng wait/revision của #1 (qua service reply, có audit), request mới kết thúc
    không câu trả lời riêng, có dòng "→ Đã gửi vào #1 …"."""
    client, services, headers = sample
    prepare(engine, monkeypatch)
    monkeypatch.setenv("CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER", "3")  # việc #2 chạy song song với #1
    SteerFlowModel.orchestrator_asks = True
    conversation_id, first_request = start(client, headers)
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        waiting = worker.poll_once()
        assert waiting.status == "waiting_human", waiting
        SteerFlowModel.join_number = 1
        second_request = post_more(client, headers, conversation_id, "@sample-orchestrator kho-a (tổng hợp)")
        joined = worker.poll_once()
    assert joined.status == "succeeded", joined
    first_context = [c for c in SteerFlowModel.contexts if c.agent_id == ORCH][-1]
    assert first_context.can_join_task and len(first_context.running_tasks) == 1
    assert first_context.running_tasks[0].startswith("#1 · ") and "Kho nào?" in first_context.running_tasks[0]
    with engine.connect() as conn:
        requests_ = {row.request_id: row for row in conn.execute(select(turn_requests).where(
            turn_requests.c.conversation_id == conversation_id))}
        line = conn.execute(select(messages).where(messages.c.message_id == f"msg:{joined.run_id}:joined")).one()
        final = conn.execute(select(messages.c.message_id).where(
            messages.c.message_id == f"msg:{joined.run_id}:final")).first()
        reply = conn.execute(select(messages).where(messages.c.run_id == waiting.run_id,
                                                    messages.c.author_ref == MANAGER)).one()
        audits = conn.execute(select(audit_events.c.event).where(
            audit_events.c.org_id == ORG, audit_events.c.actor_id == MANAGER,
            audit_events.c.event.like("authorization:%"))).scalars().all()
    assert (requests_[first_request].task_number, requests_[second_request].task_number) == (1, 2)
    assert requests_[second_request].status == "finished" and requests_[first_request].status == "active"
    assert line.text.startswith("→ Đã gửi vào #1") and final is None
    assert reply.text == "kho-a (tổng hợp)"  # bỏ @nhắc đầu tin
    assert audits  # quyết định quyền của đường trả lời đi qua authorize (có audit)
    view = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers()).json()["items"]
    assert any(item["kind"] == "joined" for item in view)
    requests_view = client.get(f"/api/v1/conversations/{conversation_id}/requests", headers=headers()).json()["items"]
    assert {item["request_id"]: item["task_number"] for item in requests_view}[first_request] == 1
    close_conversation(engine, conversation_id)


def test_join_task_on_a_running_task_becomes_guidance(sample, engine, database_url, monkeypatch):
    """Spec 062 §5: việc #1 đang làm (chờ việc con, không hỏi requester) → tin thành điều hướng của run gốc #1."""
    client, services, headers = sample
    prepare(engine, monkeypatch)
    monkeypatch.setenv("CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER", "3")  # việc #2 chạy song song với #1
    SteerFlowModel.analyst_asks = True
    conversation_id, first_request = start(client, headers)
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        root = worker.poll_once()
        assert root.status == "waiting_children", root
        SteerFlowModel.join_number = 1
        post_more(client, headers, conversation_id, "ưu tiên kho-a (tổng hợp)")
        joined = worker.poll_once()
    assert joined.status == "succeeded", joined
    with engine.connect() as conn:
        guidance = conn.execute(select(messages).where(messages.c.message_id == f"msg:{root.run_id}:guidance:1")).one()
    assert (guidance.author_ref, guidance.text) == (MANAGER, "ưu tiên kho-a (tổng hợp)")
    close_conversation(engine, conversation_id)


def test_requester_queue_runs_other_requesters_in_parallel(engine):
    org = f"org-s2-queue-{uuid.uuid4().hex[:8]}"
    queue = TurnQueue(engine, max_active=1)  # trần 1 = hàng chờ theo requester của Spec 055 §4 (Spec 062 §4: env = 1)
    conversation_id = queue.create_conversation(org_id=org, created_by=MANAGER, target_agent_id=ORCH)

    def enqueue(requester):
        return queue.enqueue(org_id=org, conversation_id=conversation_id, requester_id=requester,
                             idempotency_key=uuid.uuid4().hex, payload_digest="digest", text_body="Tổng hợp",
                             target_agent_id=ORCH, correlation_id=uuid.uuid4().hex).request_id

    first, second, other = enqueue(MANAGER), enqueue(MANAGER), enqueue(DIRECTOR)
    claimed = queue.claim_next(org_id=org)
    assert claimed.request_id == first
    # Tin thứ hai của cùng requester xếp hàng; requester khác trong cùng hội thoại chạy song song.
    parallel = queue.claim_next(org_id=org)
    assert parallel.request_id == other
    assert queue.claim_next(org_id=org) is None
    assert queue.finish(org_id=org, request_id=first, expected_version=claimed.version,
                        fencing_token=claimed.fencing_token)
    assert queue.claim_next(org_id=org).request_id == second


def test_direct_mention_targets_the_agent_and_needs_agent_execute(sample, engine):
    client, services, headers = sample
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers())
    conversation_id = conversation.json()["conversation_id"]

    def post(mentions, user=MANAGER):
        return client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user),
                           json={"target_agent_id": ORCH, "text": "@stock-analyst đọc số liệu (tổng hợp)",
                                 "mentions": mentions})

    posted = post([f"agent:{ANALYST}"])
    assert posted.status_code == 202, posted.text
    with engine.connect() as conn:
        request = conn.execute(select(turn_requests).where(
            turn_requests.c.request_id == posted.json()["request_id"])).one()
        message = conn.execute(select(messages).where(messages.c.message_id == posted.json()["message_id"])).one()
    assert request.target_agent_id == ANALYST and message.addressed_to == [f"agent:{ANALYST}"]

    # Sửa đổi 04/10/2026: nhắc nhiều agent → một request cho mỗi agent (theo thứ tự nhắc), cùng một tin.
    two = post([f"agent:{ANALYST}", "agent:policy-reader"])
    assert two.status_code == 202, two.text
    with engine.connect() as conn:
        targets = dict(conn.execute(select(turn_requests.c.request_id, turn_requests.c.target_agent_id).where(
            turn_requests.c.message_id == two.json()["message_id"])).all())
    assert [targets[item] for item in two.json()["request_ids"]] == [ANALYST, "policy-reader"]
    outside = post(["agent:agent-khong-thuoc-hoi-thoai"])
    assert (outside.status_code, outside.json()["code"]) == (422, "invalid_mention")
    member = post([f"user:{MANAGER}"])  # nhắc thành viên: tin thường cho agent của hội thoại riêng
    assert member.status_code == 202 and member.json()["status"] == "queued"
    # Hội thoại riêng vẫn bắt buộc agent đích.
    missing = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(MANAGER),
                          json={"text": "Không chọn agent (tổng hợp)"})
    assert (missing.status_code, missing.json()["code"]) == (422, "target_agent_required")

    # Template biến thể: ops-manager không còn agent.execute trên stock-analyst → giao thẳng bị 403.
    base = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    roles = tuple(role.model_copy(update={"permissions": tuple(
        item for item in role.permissions if not (item.action == "agent.execute" and str(item.resource).endswith(ANALYST)))})
        if role.role_id == "ops-manager" else role for role in base.roles)
    seed(engine, base.model_copy(update={"roles": roles}))
    try:
        denied = post([f"agent:{ANALYST}"])
        assert denied.status_code == 403, denied.text
    finally:
        seed(engine)
        # Không để request queued của org mẫu cho worker của test khác nhận (claim FIFO toàn org).
        with engine.connect() as conn:
            leftovers = conn.execute(select(turn_requests.c.request_id, turn_requests.c.version).where(
                turn_requests.c.conversation_id == conversation_id, turn_requests.c.status == "queued")).all()
        for row in leftovers:
            assert services.queue.cancel(org_id=ORG, request_id=row.request_id, expected_version=row.version)
