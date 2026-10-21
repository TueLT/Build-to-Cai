"""Dòng hoạt động của run (Spec 025) trên PostgreSQL + HTTP + runner thật, Template `_sample` biến thể K1.

Cây giống K1: điều phối giao việc cho `stock-analyst` (gọi `metrics_query` rồi giao tiếp cho `policy-reader`), tổng hợp,
trả lời. Model giả (không gọi OpenAI) phát tóm tắt suy nghĩ giả qua capture của graph. Kiểm: dòng `run_steps` theo
thứ tự, event outbox đã phát ngay (không đợi vòng worker), GET activity, replay theo `Last-Event-ID`, delta tạm
`run.reasoning_delta`, và người không đọc được run không nhận gì. Dữ liệu tổng hợp của Template.
"""

import threading
import time

import pytest
from sqlalchemy import func, select

from harness.coordination import runner
from harness.runtime.activity import current_reasoning_sink
from persistence.outbox import OutboxDispatcher
from persistence.run_activity import PgRunActivity
from persistence.schema import outbox_events, run_steps
from task_services.stream import encode_cursor
from test_stream import STREAM_ENV, open_stream
from test_template_platform import ANALYST, MANAGER, NO_ROLE, ORCH, ORG, READER, sample  # noqa: F401
from test_unified_graph_flow import UnifiedFlowModel, analyst_delegates_template, settings_for, tree
from test_effect_routing import start_chat
from test_template_platform import seed
from persistence.tenancy import in_current_scope

THOUGHT = "FIXTURE tóm tắt suy nghĩ: cần số liệu kho-a trước, giao cho chuyên viên phân tích."
ACTIVITY_EVENTS = {"run.step_started", "run.step_finished", "tool.call_started", "tool.call_finished",
                   "sandbox.exec", "assignment.dispatched"}


class ThinkingModel(UnifiedFlowModel):
    """Như `UnifiedFlowModel`; lượt đầu của điều phối có tóm tắt suy nghĩ giả."""

    def decide(self, c):
        sink = current_reasoning_sink()
        if sink is not None and c.agent_id == ORCH and not c.child_results:
            for word in THOUGHT.split(" "):
                sink.emit(word + " ")
            sink.complete(THOUGHT)
        return super().decide(c)


@pytest.fixture(autouse=True)
def stream_env(monkeypatch):
    for name, value in STREAM_ENV.items():
        monkeypatch.setenv(name, value)


def run_k1(client, headers, engine, database_url, monkeypatch, **settings):
    from persistence.checkpoint import postgres_checkpointer

    seed(engine, analyst_delegates_template())
    UnifiedFlowModel.contexts = []
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", ThinkingModel)
    start_chat(client, lambda user: headers(user), MANAGER, ORCH, "Phân tích đơn xuất trễ ở kho-a (Spec 025).")
    with postgres_checkpointer(database_url) as cp:
        processed = runner.build_worker(engine, cp, settings_for(**settings)).poll_once()
    assert processed.status == "succeeded", processed
    return processed


def activity(client, headers, run_id, user=MANAGER):
    return client.get(f"/api/v1/runs/{run_id}/activity", headers=headers(user))


def test_k1_like_tree_produces_ordered_durable_timeline(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    root = run_k1(client, headers, engine, database_url, monkeypatch, reasoning_summary="auto",
                  reasoning_summary_max_chars=4000)
    children = tree(engine, root.run_id)
    analyst, reader = children[ANALYST].run_id, children[READER].run_id

    response = activity(client, headers, root.run_id)
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["root_run_id"] == root.run_id
    rows = [(item["run_id"], item["kind"], item["step_no"], item["status"], item["outcome_kind"])
            for item in view["items"]]
    assert rows == [
        (root.run_id, "model_step", 1, "ok", "delegate"),
        (root.run_id, "delegation", None, "ok", None),
        (analyst, "model_step", 1, "ok", "tool_call"),
        (analyst, "tool_call", 1, "ok", None),
        (analyst, "model_step", 2, "ok", "delegate"),
        (analyst, "delegation", None, "ok", None),
        (reader, "model_step", 1, "ok", "final"),
        (analyst, "model_step", 3, "ok", "final"),
        (root.run_id, "model_step", 2, "ok", "final"),
    ]
    items = view["items"]
    # Budget cây theo thứ tự bước, trần mặc định 48; thời lượng có ở mọi bước đã xong.
    assert [item["tree_steps_used"] for item in items if item["kind"] == "model_step"] == [1, 2, 3, 4, 5, 6]
    assert {item["tree_budget"] for item in items if item["kind"] == "model_step"} == {48}
    assert all(item["duration_ms"] is not None and item["finished_at"] for item in items if item["kind"] != "delegation")
    # Tóm tắt suy nghĩ lưu theo bước; bước không có tóm tắt vẫn "Đang suy nghĩ…" (reasoning_requested) nhưng rỗng.
    assert items[0]["reasoning_summary"] == THOUGHT and items[0]["reasoning_requested"] is True
    assert all(item["reasoning_summary"] is None for item in items[1:])
    delegation = items[1]
    assert (delegation["target_agent_ref"], delegation["child_run_id"]) == (ANALYST, analyst)
    assert delegation["objective_preview"] == "Việc test cho stock-analyst"
    tool = items[3]
    assert tool["tool_id"] == "metrics_query" and '"metric_id":"don-xuat-tre"' in tool["args_preview"]
    assert len(tool["args_preview"]) <= 200 and tool["result_chars"] > 0
    # Tóm tắt không vào context của lượt sau (kể cả run con).
    assert all(THOUGHT not in context.model_dump_json() for context in UnifiedFlowModel.contexts)

    # GET trên run con chỉ trả nhánh của run con đó.
    child_view = activity(client, headers, reader).json()
    assert [item["run_id"] for item in child_view["items"]] == [reader]

    # Event outbox cùng transaction, đã được gán delivery_seq ngay khi ghi (không đợi vòng worker).
    with engine.connect() as conn:
        events = conn.execute(select(outbox_events.c.event_type, outbox_events.c.delivery_seq,
                                     outbox_events.c.aggregate_id, outbox_events.c.payload)
                              .where(outbox_events.c.org_id == ORG, outbox_events.c.correlation_id == root.run_id,
                                     outbox_events.c.event_type.in_(ACTIVITY_EVENTS))
                              .order_by(outbox_events.c.created_seq)).all()
        stored = conn.execute(select(run_steps.c.step_id).where(run_steps.c.root_run_id == root.run_id)).scalars().all()
    assert events and all(event.delivery_seq is not None for event in events)
    assert [event.event_type for event in events][:4] == [
        "run.step_started", "run.step_finished", "assignment.dispatched", "run.step_started"]
    assert {event.aggregate_id for event in events} == set(stored)
    # Payload event không mang tóm tắt suy nghĩ hay kết quả tool, chỉ ref.
    finished = next(event.payload for event in events if event.event_type == "run.step_finished")
    assert finished["reasoning_summary_ref"] == finished["step_id"] and "reasoning_summary" not in finished


def test_replay_after_reconnect_and_non_reader_gets_nothing(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    root = run_k1(client, headers, engine, database_url, monkeypatch, reasoning_summary="auto",
                  reasoning_summary_max_chars=4000)

    def activity_frames(user, cursor):
        return [(name, data, event_id) for name, data, event_id in open_stream(client, user, cursor)
                if name in ACTIVITY_EVENTS and data["payload"]["root_run_id"] == root.run_id]

    # DB test dùng chung: bắt đầu ngay trước event đầu của run này để một lần đọc (giới hạn thời lượng) đủ tới.
    with engine.connect() as conn:
        first_seq = conn.execute(select(func.min(outbox_events.c.delivery_seq)).where(
            outbox_events.c.org_id == ORG, outbox_events.c.correlation_id == root.run_id)).scalar_one()
    start = first_seq - 1
    frames = activity_frames(MANAGER, encode_cursor(org_id=ORG, viewer_id=MANAGER, delivery_seq=start))
    names = [name for name, _, _ in frames]
    assert names.count("run.step_started") == 6 and names.count("run.step_finished") == 6
    assert names.count("assignment.dispatched") == 2 and names.count("tool.call_finished") == 1
    assert all(event_id for _, _, event_id in frames)
    # Mất kết nối giữa chừng: reconnect bằng cursor của frame thứ 5 chỉ nhận phần sau, không lặp, không hở.
    middle = frames[4][2]
    again = activity_frames(MANAGER, middle)
    assert [data["event_id"] for _, data, _ in again] == [data["event_id"] for _, data, _ in frames[5:]]

    # Người không đọc được run: GET 403, stream không có event dòng hoạt động nào của run này.
    assert activity(client, headers, root.run_id, NO_ROLE).status_code == 403
    assert activity_frames(NO_ROLE, encode_cursor(org_id=ORG, viewer_id=NO_ROLE, delivery_seq=start)) == []


def test_reasoning_off_keeps_only_the_label(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    root = run_k1(client, headers, engine, database_url, monkeypatch, reasoning_summary="off",
                  reasoning_summary_max_chars=4000)
    items = activity(client, headers, root.run_id).json()["items"]
    steps = [item for item in items if item["kind"] == "model_step"]
    assert steps and all(not item["reasoning_requested"] and item["reasoning_summary"] is None for item in steps)


def test_reasoning_delta_streams_only_to_readers_and_is_not_replayed(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    root = run_k1(client, headers, engine, database_url, monkeypatch, reasoning_summary="auto",
                  reasoning_summary_max_chars=4000)
    monkeypatch.setenv("CAI_ANSWER_STREAMING", "false")
    monkeypatch.setenv("CAI_REASONING_SUMMARY", "auto")  # API mở kênh delta chỉ vì tóm tắt suy nghĩ bật
    monkeypatch.setenv("CAI_STREAM_MAX_DURATION_SECONDS", "2")
    port = PgRunActivity(engine, tree_budget=48, reasoning_max_chars=4000, flush_seconds=0,
                         after_commit=lambda: OutboxDispatcher(engine).dispatch_once(batch_size=50))
    words = ["Đang ", "so ", "sánh ", "kho-a."]

    def think_later():
        time.sleep(0.4)
        capture = port.open_reasoning(run_id=root.run_id, step_no=9)
        for word in words:
            capture.emit(word)
        capture.close()

    results = {}
    outsider = threading.Thread(target=in_current_scope(lambda: results.update(no_role=open_stream(client, NO_ROLE, None))))
    thinker = threading.Thread(target=in_current_scope(think_later))
    outsider.start()
    thinker.start()
    frames = open_stream(client, MANAGER, None)
    thinker.join()
    outsider.join()

    deltas = [data for name, data, event_id in frames if name == "run.reasoning_delta" and event_id is None]
    assert "".join(item["delta"] for item in deltas) == "".join(words)
    assert {(item["run_id"], item["root_run_id"], item["step_no"]) for item in deltas} == {
        (root.run_id, root.run_id, 9)}
    assert deltas[-1]["done"] is True and all("org_id" not in item for item in deltas)
    assert [name for name, _, _ in results["no_role"] if name == "run.reasoning_delta"] == []
