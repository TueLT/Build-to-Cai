"""Lỗi tạm thời của provider model (Spec 051) trên PostgreSQL + HTTP + runner thật.

Template `_sample`: run gốc giao việc cho `stock-analyst`. Model scripted trả tín hiệu "hết retry trong lượt"
(`failure/provider_backoff`, như `OpenAIModelPort` sau 3 lần 429) theo kịch bản; retry trong lượt của port thật có unit
test riêng (`tests/unit/test_transient_model_errors.py`). Dữ liệu tổng hợp của Template; không gọi model/network thật.
"""

import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, func, select, update

from harness.coordination import runner
from harness.runtime.provider_errors import RateHeaders, current_turn
from harness.runtime.rate_limit import CHILD_PRIORITY, ROOT_PRIORITY, Reservation
from harness.runtime.types import (
    PROVIDER_BACKOFF, DelegateOutcome, DelegationRequest, FailureOutcome, FinalOutcome, MetricQuery, Observation,
    Report, ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.model_rate_limits import PgModelRateLimiter
from persistence.schema import assignments, messages, model_rate_buckets, model_rate_waiters, run_usage, runs, turn_requests
from test_template_platform import ANALYST, CONFIG, MANAGER, ORCH, ORG, sample, seed  # noqa: F401
from persistence.tenancy import in_current_scope

GUIDANCE = "Chỉ xét kho-b (dữ liệu tổng hợp)"


def metric_ids(results):
    return sorted({ref.source_id for result in results if result.status == "ok" for ref in result.source_refs})


def unavailable():
    current_turn().retry_after = 2.0  # Retry-After cuối của provider (nhỏ hơn lịch 30 giây)
    return FailureOutcome(code=PROVIDER_BACKOFF, message="RateLimitError (HTTP 429, rate_limit_exceeded)")


class FlakyFlowModel:
    """ORCH giao cho ANALYST; ANALYST gọi `metrics_query` rồi kết thúc. Số lượt lỗi tạm thời theo kịch bản:
    `analyst_failures` (sau khi đã có kết quả tool), `root_first_failures` (lượt đầu của run gốc, chưa có gì),
    `root_synth_failures` (lượt tổng hợp của run gốc, các con đã xong — kiểu S8), `finalize_fails`."""

    contexts: list = []
    analyst_failures = 0
    root_first_failures = 0
    root_synth_failures = 0
    finalize_fails = False

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        cls = type(self)
        cls.contexts.append(c)
        if c.phase == "finalize":
            if cls.finalize_fails:
                return unavailable()
            return FinalOutcome(summary=f"Kết quả tốt nhất từ phần đã có ({c.agent_id})")
        if c.agent_id == ORCH:
            if not c.child_results:
                if cls.root_first_failures:
                    cls.root_first_failures -= 1
                    return unavailable()
                return DelegateOutcome(assignments=[DelegationRequest(
                    delegation_key="metrics", target_agent_id=ANALYST, objective="Đọc số liệu đơn xuất trễ",
                    allowed_scope_ref="ignored")])
            if cls.root_synth_failures:
                cls.root_synth_failures -= 1
                return unavailable()
            (branch,) = c.child_results.values()
            return FinalOutcome(summary="Đã tổng hợp", report=Report(observations=[Observation(
                statement="Đơn xuất trễ theo số liệu tổng hợp.", claim_type="metric", metric_id="don-xuat-tre",
                source_refs=branch.citations)], source_refs=branch.citations))
        if c.agent_id == ANALYST:
            if not c.metrics_results:
                return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                    metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10",
                    dimensions={"kho": ["kho-a"]}))
            if cls.analyst_failures:
                cls.analyst_failures -= 1
                return unavailable()
            sources = metric_ids(c.metrics_results)
            return FinalOutcome(summary="Số liệu kho", report=Report(observations=[Observation(
                statement="Số liệu kho", claim_type="metric", metric_id="don-xuat-tre", source_refs=sources)],
                source_refs=sources))
        return FinalOutcome(summary="Không dùng")


def settings_for():
    return replace(runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100))


def prepare(engine, monkeypatch, **script):
    seed(engine)
    FlakyFlowModel.contexts = []
    FlakyFlowModel.analyst_failures = script.get("analyst_failures", 0)
    FlakyFlowModel.root_first_failures = script.get("root_first_failures", 0)
    FlakyFlowModel.root_synth_failures = script.get("root_synth_failures", 0)
    FlakyFlowModel.finalize_fails = script.get("finalize_fails", False)
    for name in ("CAI_MODEL_TRANSIENT_MAX_ATTEMPTS", "CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS",
                 "CAI_MODEL_BACKOFF_SCHEDULE_SECONDS", "CAI_MODEL_TPM_LIMITS"):
        monkeypatch.delenv(name, raising=False)  # mặc định đã chốt: 3, 60, 30,30,30
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", FlakyFlowModel)


def start(client, headers, text="Phân tích đơn xuất trễ (tổng hợp)."):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers())
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(),
                         json={"target_agent_id": ORCH, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id, posted.json()["request_id"]


def request_view(client, headers, conversation_id, request_id):
    items = client.get(f"/api/v1/conversations/{conversation_id}/requests", headers=headers()).json()["items"]
    return next(item for item in items if item["request_id"] == request_id)


def tree(engine, root_id):
    with engine.connect() as conn:
        rows = conn.execute(select(runs).where(runs.c.org_id == ORG)).all()
    return {row.agent_id: row for row in rows if row.run_id == root_id or row.parent_run_id == root_id}


def due(engine, run_id):
    """Tua nhanh tới `resume_after` (thay cho chờ 30 giây)."""
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == run_id).values(
            resume_after=func.now() - timedelta(seconds=1)))


def steps_of(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(run_usage.c.model_steps, run_usage.c.model_retries, run_usage.c.provider_wait_ms)
                            .where(run_usage.c.run_id == run_id)).one()


def test_child_waits_for_provider_then_worker_resumes_the_same_run(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch, analyst_failures=1)
    conversation_id, request_id = start(client, headers)

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        assert processed.status == "waiting_children", processed
        runs_now = tree(engine, processed.run_id)
        analyst = runs_now[ANALYST]
        assert (analyst.status, analyst.wait_reason, analyst.wait_id, analyst.wait_revision) == (
            "waiting_human", "provider_backoff", f"{analyst.run_id}:provider_backoff:1", 1)
        assert analyst.resume_after >= analyst.updated_at + timedelta(seconds=29)  # lịch 30 giây (+ jitter)
        assert runs_now[ORCH].status == "waiting_children"
        with engine.connect() as conn:
            request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
            assignment_count = conn.execute(select(func.count()).select_from(assignments).where(
                assignments.c.parent_run_id == processed.run_id)).scalar_one()
        assert request.status == "active" and request.lease_expires_at is None  # cây ổn định, lease nhả, giữ slot
        run_view = client.get(f"/api/v1/runs/{analyst.run_id}", headers=headers()).json()
        assert run_view["wait_reason"] == "provider_backoff" and run_view["resume_after"] is not None
        view = request_view(client, headers, conversation_id, request_id)
        assert view["status"] == "active" and view["pause_state"] is None
        # Tin nhắn sau xếp hàng: request phía trước hiện "đang chạy", không phải "chờ người".
        posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(),
                             json={"target_agent_id": ORCH, "text": "Tin sau (tổng hợp)"})
        queued = request_view(client, headers, conversation_id, posted.json()["request_id"])
        assert queued["queue"]["ahead_status"] == "running" and queued["queue"]["wait_reason"] is None
        # Hủy tin xếp hàng để test khác trong phiên không nhận nó (worker claim theo FIFO).
        assert client.post(f"/api/v1/requests/{queued['request_id']}/cancel", headers=headers(),
                           json={"expected_version": queued["version"]}).status_code == 200
        steps_before = steps_of(engine, analyst.run_id)
        assert steps_before.model_steps == 1  # lượt lỗi đã được hoàn

        assert worker.resume_backoff_runs() == []  # chưa tới `resume_after`
        due(engine, analyst.run_id)
        results = worker.resume_backoff_runs()
        assert [(item.run_id, item.status, item.reason) for item in results] == [
            (analyst.run_id, "succeeded", "resume_provider_backoff")]

    runs_after = tree(engine, processed.run_id)
    assert runs_after[ANALYST].run_id == analyst.run_id and runs_after[ANALYST].status == "succeeded"
    assert runs_after[ANALYST].resume_after is None
    assert runs_after[ORCH].run_id == processed.run_id and runs_after[ORCH].status == "succeeded"
    analyst_calls = [c for c in FlakyFlowModel.contexts if c.agent_id == ANALYST]
    assert [c.phase for c in analyst_calls] == ["act", "act", "act"]
    # Lời gọi tool trước lỗi không chạy lại; không có assignment mới; lượt cây không tính đôi.
    assert [len(c.metrics_results) for c in analyst_calls] == [0, 1, 1]
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(assignments).where(
            assignments.c.parent_run_id == processed.run_id)).scalar_one() == assignment_count == 1
    usage = steps_of(engine, analyst.run_id)
    assert usage.model_steps == 2 and usage.provider_wait_ms > 0


def test_schedule_exhausted_child_gives_partial_result_and_parent_continues(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch, analyst_failures=10)
    start(client, headers)

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        analyst_id = tree(engine, processed.run_id)[ANALYST].run_id
        for number in (1, 2, 3):  # tối đa 3 lần chờ
            analyst = tree(engine, processed.run_id)[ANALYST]
            assert (analyst.wait_reason, analyst.wait_revision) == ("provider_backoff", number)
            due(engine, analyst_id)
            assert len(worker.resume_backoff_runs()) == 1

    runs_after = tree(engine, processed.run_id)
    analyst = runs_after[ANALYST]
    assert analyst.run_id == analyst_id and analyst.status == "succeeded"
    assert analyst.output["partial"] == {"reason": "provider_unavailable", "budget": None, "finished_by": "model"}
    assert runs_after[ORCH].status == "succeeded"  # run cha chạy tiếp với kết quả một phần
    assert [c.phase for c in FlakyFlowModel.contexts if c.agent_id == ANALYST][-1] == "finalize"


def test_root_with_nothing_collected_fails_with_platform_message(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch, root_first_failures=10)
    conversation_id, request_id = start(client, headers)

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        assert processed.status == "waiting_human"
        for number in (1, 2, 3):
            root = tree(engine, processed.run_id)[ORCH]
            assert (root.wait_reason, root.wait_revision) == ("provider_backoff", number)
            due(engine, root.run_id)
            worker.resume_backoff_runs()

    root = tree(engine, processed.run_id)[ORCH]
    assert root.status == "failed" and root.failure["code"] == "provider_unavailable"
    assert "finalize" not in [c.phase for c in FlakyFlowModel.contexts]
    with engine.connect() as conn:
        message = conn.execute(select(messages).where(messages.c.message_id == f"msg:{root.run_id}:failure")).one()
        request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
    assert "Hãy gửi lại yêu cầu" in message.text and message.conversation_id == conversation_id
    assert request.status == "finished"


@pytest.mark.parametrize("finalize_fails, finished_by", [(False, "model"), (True, "platform")])
def test_root_synthesis_unavailable_after_children_done_still_answers(
        sample, engine, database_url, monkeypatch, finalize_fails, finished_by):
    """Kiểu S8: các con xong, lượt tổng hợp của run gốc lỗi liên tục → hết lịch → lượt cuối không tool/sandbox (hoặc
    platform tự tổng hợp); request không `failed`."""
    client, services, headers = sample
    prepare(engine, monkeypatch, root_synth_failures=10, finalize_fails=finalize_fails)
    conversation_id, request_id = start(client, headers)

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        assert processed.status == "waiting_human"  # run con xong, run gốc chờ provider
        for _ in range(3):
            due(engine, processed.run_id)
            worker.resume_backoff_runs()

    root = tree(engine, processed.run_id)[ORCH]
    assert root.status == "succeeded"
    assert root.output["partial"] == {"reason": "provider_unavailable", "budget": None, "finished_by": finished_by}
    with engine.connect() as conn:
        final = conn.execute(select(messages).where(messages.c.message_id == f"msg:{root.run_id}:final")).one()
        request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
    # Spec 054 §4: giới hạn nằm trong report của tin ("Chi tiết & nguồn"), không nối vào chữ.
    assert "Dịch vụ model tạm thời không phản hồi — đây là kết quả một phần." in final.report["limitations"]
    if finished_by == "platform":
        assert "Số liệu kho" in final.text  # summary của nhánh con
    assert request.status == "finished"


def test_pause_while_waiting_for_provider_then_guidance_and_cancel(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch, analyst_failures=1)
    conversation_id, request_id = start(client, headers)

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        analyst = tree(engine, processed.run_id)[ANALYST]
        assert analyst.wait_reason == "provider_backoff"
        view = request_view(client, headers, conversation_id, request_id)
        paused = client.post(f"/api/v1/requests/{request_id}/pause", headers=headers(),
                             json={"expected_version": view["version"]})
        assert paused.status_code == 200, paused.text
        analyst = tree(engine, processed.run_id)[ANALYST]
        assert (analyst.wait_reason, analyst.wait_id, analyst.wait_revision, analyst.resume_after) == (
            "paused", f"{analyst.run_id}:paused:1", 1, None)
        assert request_view(client, headers, conversation_id, request_id)["pause_state"] == "paused"
        due(engine, analyst.run_id)
        assert worker.resume_backoff_runs() == []  # đang dừng: không tự chạy tiếp
        resumed = client.post(f"/api/v1/requests/{request_id}/resume", headers=headers(),
                              json={"expected_version": view["version"], "text": GUIDANCE})
        assert resumed.status_code == 200, resumed.text
        results = worker.resume_paused_runs()
        assert [(item.run_id, item.status) for item in results] == [(analyst.run_id, "succeeded")]

    last = [c for c in FlakyFlowModel.contexts if c.agent_id == ANALYST][-1]
    assert GUIDANCE in last.history[-1].text and len(last.metrics_results) == 1
    assert tree(engine, processed.run_id)[ORCH].status == "succeeded"

    # Hủy khi cây đang chờ provider → cả cây `cancelled`.
    prepare(engine, monkeypatch, analyst_failures=1)
    conversation_id, request_id = start(client, headers)
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        assert tree(engine, processed.run_id)[ANALYST].wait_reason == "provider_backoff"
        view = request_view(client, headers, conversation_id, request_id)
        cancelled = client.post(f"/api/v1/requests/{request_id}/cancel-waiting", headers=headers(),
                                json={"expected_version": view["version"]})
        assert cancelled.status_code == 200, cancelled.text
        due(engine, tree(engine, processed.run_id)[ANALYST].run_id)
        assert worker.resume_backoff_runs() == []
    statuses = {agent: row.status for agent, row in tree(engine, processed.run_id).items()}
    assert statuses == {ORCH: "cancelled", ANALYST: "cancelled"}


# --- §5 Bộ giới hạn TPM dùng chung trên PostgreSQL ---


def test_shared_bucket_across_threads_and_processes_never_over_grants(engine, database_url):
    with engine.begin() as conn:
        conn.execute(model_rate_waiters.delete())
        conn.execute(model_rate_buckets.delete())
    fixed = datetime(2026, 10, 3, 3, 0, tzinfo=timezone.utc)
    clock = {"now": fixed}
    # Hai "process" = hai engine/pool riêng; mỗi bên nhiều thread đặt chỗ cùng lúc trên một bucket trần 1000.
    engines = [engine, create_engine(database_url, pool_pre_ping=True)]
    limiters = [PgModelRateLimiter(item, key_id="TEST_KEY", limits={"gpt-test": 1000}, clock=lambda: clock["now"])
                for item in engines]
    results: list = []
    lock = threading.Lock()

    def reserve(index):
        outcome = limiters[index % 2].reserve("gpt-test", 150, holder=f"run-{index}", priority=CHILD_PRIORITY)
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=in_current_scope(reserve), args=(index,)) for index in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    granted = [item for item in results if isinstance(item, Reservation)]
    assert sum(item.tokens for item in granted) <= 1000 and len(granted) == 6
    assert all(isinstance(item, float) and item > 0 for item in results if not isinstance(item, Reservation))

    limiter = limiters[0]
    # Header `remaining` thấp hơn sổ cục bộ → sổ hạ theo; chờ đủ thời gian thì bucket đầy lại.
    clock["now"] = fixed + timedelta(seconds=60)
    limiter.observe("gpt-test", RateHeaders(remaining_tokens=100))
    assert limiter.level("gpt-test") == pytest.approx(100)
    # Run gốc đến sau vẫn được cấp trước run con đang chờ.
    with engine.begin() as conn:
        conn.execute(model_rate_waiters.delete())
    assert isinstance(limiter.reserve("gpt-test", 300, holder="child", priority=CHILD_PRIORITY), float)
    assert isinstance(limiter.reserve("gpt-test", 300, holder="root", priority=ROOT_PRIORITY), float)
    clock["now"] = fixed + timedelta(seconds=72)  # +200 token: đủ cho đúng một lời gọi 300
    assert isinstance(limiter.reserve("gpt-test", 300, holder="child", priority=CHILD_PRIORITY), float)
    assert isinstance(limiter.reserve("gpt-test", 300, holder="root", priority=ROOT_PRIORITY), Reservation)
    # Trần env là trần: header báo trần cao hơn không nâng bucket quá env.
    limiter.observe("gpt-test", RateHeaders(limit_tokens=5000))
    clock["now"] = fixed + timedelta(seconds=300)
    assert limiter.level("gpt-test") == pytest.approx(1000)
    clock["now"] = fixed + timedelta(seconds=90)
    assert isinstance(limiter.reserve("gpt-test", 300, holder="child", priority=CHILD_PRIORITY), Reservation)
    engines[1].dispose()
