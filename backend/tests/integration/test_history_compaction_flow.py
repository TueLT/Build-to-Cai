"""Spec 055 §7 (slice 5): tóm tắt hội thoại qua HTTP + worker + PostgreSQL thật; model scripted, bộ tóm tắt giả.

Cửa sổ giả 1000 token (ngưỡng mềm 500, cứng 750 theo mặc định 50/75 của org) để vượt ngưỡng bằng vài lượt ngắn.
"""
import json
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from harness.coordination.graphs import build_agent_graph
from harness.coordination.history_compactor import HistoryCompactor, ModelWindow
from harness.coordination.history_summarizer import SummaryResult
from harness.coordination.orchestrator import Coordinator
from harness.coordination.worker import Worker
from harness.runtime.provider_errors import ProviderError, ProviderUnavailable
from harness.runtime.types import FinalOutcome, SourceRef
from persistence.checkpoint import postgres_checkpointer
from persistence.conversation_summaries import insert_summary, latest_summary
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.schema import (
    conversation_summary_jobs, messages, notifications, run_usage, runs, turn_requests,
)
from task_services.history_compaction import SUMMARY_AUTHOR
from task_services.platform import PlatformServices
from test_template_platform import ORCH, ORG, sample, seed  # noqa: F401

ANSWER_CHARS = 600  # ~231 token mỗi câu trả lời (2,6 ký tự/token)


class ScriptedModel:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.contexts = []

    def decide(self, context):
        self.contexts.append(context)
        return self.outcomes.pop(0)


class NoEffect:
    def apply(self, request):
        raise AssertionError("không có effect")


class FakeSummarizer:
    """Một dòng mỗi lượt được tóm, giữ số và nguồn; `fail` = số lần đầu raise `ProviderUnavailable`."""

    def __init__(self, fail: int = 0, on_call=None):
        self.fail = fail
        self.calls = []
        self.on_call = on_call

    def summarize(self, request):
        self.calls.append(request)
        if self.on_call is not None:
            self.on_call()
        if len(self.calls) <= self.fail:
            raise ProviderUnavailable(ProviderError(transient=True, kind="APIConnectionError"))
        lines = [dict(line) for line in request.previous_lines]
        for turn in request.turns:
            question = turn.items[0].text[:40]
            lines.append({"kind": "conclusion", "text": f"Hỏi: {question} → đã trả lời", "source_refs": [],
                          "requester_ref": turn.requester_id, "message_ids": [item.message_id for item in turn.items]})
        return SummaryResult(lines=lines, model="fake-summarizer")


@pytest.fixture
def chat(engine, database_url, tmp_path, monkeypatch):
    org, owner, agent = [f"{kind}-{uuid.uuid4().hex}" for kind in ("org", "user", "agent")]
    grants = [dict(grant_id=action, principal_type="user", principal_id=owner, action=action, resource_type=resource,
                   resource_id=owner)
              for action, resource in [("conversation.read", "conversation"), ("conversation.write", "conversation"),
                                       ("request.read", "request"), ("request.reply", "request")]]
    grants.append(dict(grant_id="execute", principal_type="user", principal_id=owner, action="agent.execute",
                       resource_type="agent", resource_id=agent))
    grants.append(dict(grant_id="source-ok", principal_type="user", principal_id=owner, action="source.read",
                       resource_type="source", resource_id="src-ok"))
    (tmp_path / f"{org}.json").write_text(json.dumps({"org_id": org, "grants": grants, "approval_rules": []}),
                                          encoding="utf-8")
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

        def compactor(summarizer, *, window=1000, limit=900):
            return HistoryCompactor(engine, summarizer=summarizer,
                                    window_of=lambda _org, _agent: ModelWindow(window, limit),
                                    backoff_schedule=(0.0, 0.0), lease_seconds=60, sleep=lambda _: None,
                                    wait_poll_seconds=0.0, org_id=org)

        @contextmanager
        def worker(model, compaction):
            with postgres_checkpointer(database_url) as saver:
                coordinator = Coordinator(coordinator_agent_id=agent,
                    graphs={agent: build_agent_graph(model=model, effect=NoEffect(), checkpointer=saver)},
                    runs=PgRunStore(engine), assignments=PgAssignmentStore(engine))
                yield Worker(engine, services=services, policies=policies, coordinator_for_agent=lambda _org, _agent: coordinator,
                             org_id=org, compaction=compaction)

        def send(text):
            response = client.post(f"/api/v1/conversations/{conv}/messages",
                                   json={"text": text, "target_agent_id": agent},
                                   headers=headers | {"Idempotency-Key": uuid.uuid4().hex})
            assert response.status_code == 202, response.text
            return response.json()

        def turns(count, compaction, *, start=1):
            """`count` lượt, mỗi câu trả lời ANSWER_CHARS ký tự; trả model (context từng lượt)."""
            model = ScriptedModel([FinalOutcome(summary=f"Trả lời {number}: " + "x" * ANSWER_CHARS)
                                   for number in range(start, start + count)])
            with worker(model, compaction) as active:
                for number in range(start, start + count):
                    send(f"Câu hỏi {number}")
                    assert active.poll_once().status == "succeeded"
            return model

        def job():
            with engine.connect() as conn:
                return conn.execute(select(conversation_summary_jobs).where(
                    conversation_summary_jobs.c.conversation_id == conv)).one_or_none()

        def summary():
            with engine.connect() as conn:
                return latest_summary(conn, org, conv, agent)

        def message_count():
            with engine.connect() as conn:
                return len(conn.execute(select(messages.c.message_id).where(messages.c.conversation_id == conv)).all())

        yield SimpleNamespace(**locals())


def history_texts(context):
    return [(message.author_ref, message.text) for message in context.history]


def test_soft_threshold_enqueues_background_job_and_next_turn_uses_summary(chat):
    summarizer = FakeSummarizer()
    compaction = chat.compactor(summarizer)
    chat.turns(2, compaction)  # ~2×(5+231) token history cho lượt 3: dưới mềm 500
    assert chat.job() is None
    chat.turns(1, compaction, start=3)  # lượt 4 sẽ nhận ~700 token: trên mềm, dưới cứng
    job = chat.job()
    assert job is not None and job.status == "queued"

    with chat.worker(ScriptedModel([]), compaction) as worker:
        assert worker.run_summary_jobs() == 1
    assert chat.job() is None
    stored = chat.summary()
    assert stored is not None and stored.turns_covered >= 1
    covered = [turn.request_id for call in summarizer.calls for turn in call.turns]
    assert len(covered) == stored.turns_covered

    before = chat.message_count()
    model = chat.turns(1, compaction, start=4)
    history = history_texts(model.contexts[0])
    summary_items = [text for author, text in history if author == SUMMARY_AUTHOR]
    assert summary_items and all("đã trả lời" in text for text in summary_items)
    raw = [text for author, text in history if author != SUMMARY_AUTHOR]
    # Lượt đã tóm không còn nguyên văn; lượt sau bản tóm tắt còn đủ, không ghi chú "vượt trần".
    assert "Câu hỏi 1" not in raw
    assert "Câu hỏi 3" in raw and any(text.startswith("Trả lời 3: ") and len(text) > ANSWER_CHARS for text in raw)
    assert not any("vượt trần history" in text for _, text in history)
    # Tin gốc vẫn nằm trong hội thoại (không xóa, không sửa).
    assert chat.message_count() == before + 2
    marker = chat.client.get(f"/api/v1/conversations/{chat.conv}/summaries", headers=chat.headers)
    assert marker.status_code == 200, marker.text
    item = marker.json()["items"][0]
    assert item["turns_covered"] == stored.turns_covered
    assert item["covers_through_sequence"] == stored.covers_through_sequence and item["lines"]


def test_over_hard_threshold_waits_for_summary_and_never_truncates(chat):
    states = []

    def look():
        page = chat.client.get(f"/api/v1/conversations/{chat.conv}/requests", headers=chat.headers).json()
        states.append([item["summarizing"] for item in page["items"] if item["status"] == "active"])

    summarizer = FakeSummarizer(on_call=look)
    chat.turns(3, chat.compactor(None))  # không tóm nền (bộ tóm tắt không có → job chỉ được xếp)
    # Lượt 4 ~700 token; hạ cửa sổ để lượt kế tiếp vượt cứng: 800 → cứng 600.
    compaction = chat.compactor(summarizer, window=800, limit=780)
    with chat.engine.begin() as conn:
        conn.execute(conversation_summary_jobs.delete().where(conversation_summary_jobs.c.conversation_id == chat.conv))
    model = chat.turns(1, compaction, start=4)
    assert summarizer.calls, "lượt vượt ngưỡng cứng phải chờ tóm tắt"
    assert states == [[True]]  # web thấy "Đang tóm tắt hội thoại…" trong lúc chờ
    stored = chat.summary()
    history = history_texts(model.contexts[0])
    raw = [text for author, text in history if author != SUMMARY_AUTHOR]
    covered_messages = {item.message_id for call in summarizer.calls for turn in call.turns for item in turn.items}
    with chat.engine.connect() as conn:
        rows = conn.execute(select(messages.c.message_id, messages.c.sequence, messages.c.text, messages.c.request_id)
                            .where(messages.c.conversation_id == chat.conv).order_by(messages.c.sequence)).all()
    this_turn = ("Câu hỏi 4", "Trả lời 4")
    earlier = [row for row in rows if not row.text.startswith(this_turn)]
    expected_raw = [row.text for row in earlier if row.message_id not in covered_messages]
    # Mọi message chưa tóm đi nguyên văn, đủ, đúng thứ tự: không lượt nào bị cắt.
    assert all(row.sequence > stored.covers_through_sequence for row in earlier
               if row.message_id not in covered_messages)
    assert raw == expected_raw
    assert len(covered_messages) + len(expected_raw) == len(earlier) == 6


def test_summary_failure_parks_and_sends_full_history_when_it_fits(chat):
    chat.turns(3, chat.compactor(None))
    summarizer = FakeSummarizer(fail=99)
    compaction = chat.compactor(summarizer, window=800, limit=10_000)
    with chat.engine.begin() as conn:
        conn.execute(conversation_summary_jobs.delete().where(conversation_summary_jobs.c.conversation_id == chat.conv))
    model = chat.turns(1, compaction, start=4)
    assert len(summarizer.calls) == 3  # lần đầu + lịch Spec 051 (2 lần chờ), rồi park
    # Lượt xong vẫn vượt ngưỡng mềm: job đã park được mở lại cho lần tóm nền kế tiếp.
    assert chat.job().status == "queued" and chat.job().failure_code is None
    assert chat.summary() is None
    raw = [text for _, text in history_texts(model.contexts[0])]
    assert [text for text in raw if text.startswith("Câu hỏi")] == ["Câu hỏi 1", "Câu hỏi 2", "Câu hỏi 3"]
    assert sum(1 for text in raw if text.startswith("Trả lời")) == 3


def test_summary_failure_over_model_limit_fails_request_history_too_long(chat):
    chat.turns(3, chat.compactor(None))
    compaction = chat.compactor(FakeSummarizer(fail=99), window=800, limit=700)
    with chat.worker(ScriptedModel([]), compaction) as worker:
        receipt = chat.send("Câu hỏi 4")
        processed = worker.poll_once()
    assert processed.status == "failed" and processed.reason == "history_too_long"
    with chat.engine.connect() as conn:
        request = conn.execute(select(turn_requests).where(
            turn_requests.c.request_id == receipt["request_id"])).one()
        notice = conn.execute(select(notifications).where(
            notifications.c.notification_id == f"ntf:request-failed:{receipt['request_id']}")).one()
    assert request.status == "failed" and request.failure_code == "history_too_long" and request.run_id is None
    assert notice.kind == "request.failed"
    view = chat.client.get(f"/api/v1/conversations/{chat.conv}/requests", headers=chat.headers).json()
    assert {item["request_id"]: item["failure_code"] for item in view["items"]}[receipt["request_id"]] == \
        "history_too_long"


def test_summary_line_with_unreadable_source_is_not_sent_to_model(chat):
    chat.turns(1, chat.compactor(None))
    with chat.engine.connect() as conn:
        last = conn.execute(select(messages.c.sequence).where(messages.c.conversation_id == chat.conv)
                            .order_by(messages.c.sequence.desc()).limit(1)).scalar_one()

    def source(source_id):
        return SourceRef(source_id=source_id, connection_ref="c", provider="fixture", locator=f"fixture://{source_id}",
                         source_version="v1", content_hash="a" * 64, citation_ref=source_id, synthetic=True,
                         access_ref=source_id).model_dump(mode="json")

    with chat.engine.begin() as conn:
        insert_summary(conn, org_id=chat.org, conversation_id=chat.conv, agent_id=chat.agent,
                       covers_through_sequence=last, turns_covered=1, model="fake",
                       lines=[{"kind": "conclusion", "text": "Dòng đọc được", "source_refs": [source("src-ok")],
                               "requester_ref": chat.owner, "message_ids": []},
                              {"kind": "decision", "text": "Dòng bí mật", "source_refs": [source("src-secret")],
                               "requester_ref": chat.owner, "message_ids": []}])
    model = chat.turns(1, chat.compactor(FakeSummarizer()), start=2)
    texts = [text for _, text in history_texts(model.contexts[0])]
    assert any("Dòng đọc được" in text for text in texts)
    assert not any("Dòng bí mật" in text for text in texts)
    assert "Câu hỏi 1" not in texts  # lượt đã tóm
    view = chat.client.get(f"/api/v1/conversations/{chat.conv}/summaries", headers=chat.headers).json()
    assert [line["text"] for line in view["items"][0]["lines"]] == ["Dòng đọc được"]


def test_overhead_is_measured_from_first_model_call_of_previous_turn(chat):
    compaction = chat.compactor(None)
    chat.turns(1, compaction)
    with chat.engine.begin() as conn:
        root = conn.execute(select(turn_requests.c.run_id, turn_requests.c.org_id).where(
            turn_requests.c.conversation_id == chat.conv)).one()
        conn.execute(run_usage.insert().values(run_id=root.run_id, org_id=root.org_id, root_run_id=root.run_id,
                                               agent_id=chat.agent, first_input_tokens=420))
    # Lượt 1 không có history: toàn bộ token vào đo được là phần cố định.
    assert compaction.budget(chat.org, chat.conv, chat.agent).overhead_tokens == 420
    # Không có số đo: phần cố định 0 (chỉ history).
    with chat.engine.begin() as conn:
        conn.execute(update(run_usage).where(run_usage.c.run_id == root.run_id).values(first_input_tokens=None))
    assert compaction.budget(chat.org, chat.conv, chat.agent).overhead_tokens == 0


def test_without_compaction_history_keeps_legacy_caps(chat, monkeypatch):
    monkeypatch.setenv("CAI_CONTEXT_HISTORY_MESSAGES", "2")
    chat.turns(2, None)
    model = chat.turns(1, None, start=3)
    assert [text[:9] for _, text in history_texts(model.contexts[0])] == ["Câu hỏi 2", "Trả lời 2"]


def test_background_summary_retries_on_schedule_then_parks(chat):
    chat.turns(3, chat.compactor(None))
    assert chat.job().status == "queued"
    summarizer = FakeSummarizer(fail=99)
    compaction = chat.compactor(summarizer)
    with chat.worker(ScriptedModel([]), compaction) as worker:
        for attempt in (1, 2):
            assert worker.run_summary_jobs() == 1
            job = chat.job()
            assert (job.status, job.attempts) == ("queued", attempt)  # chờ theo lịch Spec 051 rồi thử lại
        assert worker.run_summary_jobs() == 1
        assert worker.run_summary_jobs() == 0  # đã park: không nhận nữa
    job = chat.job()
    assert (job.status, job.failure_code) == ("failed", "provider_unavailable")
    assert len(summarizer.calls) == 3 and chat.summary() is None


def test_model_window_resolver_reads_context_window_of_agent_model(sample, engine):
    """Runner: cửa sổ của model agent dùng (catalog `models.json`, Template hiện hành của org)."""
    from pathlib import Path

    from harness.coordination.runner import model_window_resolver
    window = model_window_resolver(engine, Path(__file__).resolve().parents[3] / "configs")(ORG, ORCH)
    assert (window.window_tokens, window.input_limit_tokens) == (1_050_000, 922_000)
