"""Alert/citation là durable output, không fixture hiển thị sẵn trên frontend.

Trigger → alert tổng quát: routine sinh từ `triggers.yaml` của `_sample` chạy qua runner thật,
nội dung lấy qua tool binding bình thường (Spec 009 §6), không có lớp giả model riêng cho routine.
"""
import uuid
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api.main import create_app
from harness.coordination import runner
from harness.coordination.orchestrator import RunRecord
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, MetricQuery, Observation, Report, SourceRef, ToolRequestOutcome,
)
from persistence import harness_stores
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgRunStore
from persistence.schema import messages, notifications, outbox_events, routine_occurrences
from task_services.platform import PlatformServices
from template.repository import policy_repository
from template.store import routine_id_for
from test_routine_followup_runner import CONFIG, seed  # pytest thêm integration directory vào import path
from test_routines import routine_env  # noqa: F401 — fixture dùng chung


def prepare_run(e):
    routine = e["service"].create(e["owner"], e["body"], "create")
    receipt = e["service"].trigger(e["owner"], routine.routine_id, "run")
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    store = PgRunStore(e["engine"])
    run = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"],
        agent_id=e["agent"], objective=e["body"].task_content, scope_ref=scope,
        conversation_id=routine.conversation_id, request_id=receipt.request_id))
    return store, run


def count(e, table):
    with e["engine"].connect() as conn:
        return conn.execute(select(func.count()).select_from(table).where(table.c.org_id == e["org"])).scalar_one()


def synthetic_source() -> SourceRef:
    return SourceRef(source_id="metrics_query", connection_ref="fixture_file", provider="fixture",
                     locator="fixture://metrics_query", source_version="test-1", content_hash="hash-test",
                     citation_ref="metrics_query", synthetic=True, access_ref="metrics_query")


def test_successful_routine_publishes_result_without_notification(routine_env):
    """Spec 063 §3 (C5): routine chạy xong có tin kết quả (một lần) nhưng không tự thông báo; agent gọi `notify` khi cần."""
    e = routine_env
    store, run = prepare_run(e)
    store.update(run.run_id, status="running")
    output = {"summary": "Kết quả routine (tổng hợp)", "source_refs": [synthetic_source().model_dump(mode="json")]}
    store.update(run.run_id, status="succeeded", output=output)
    store.update(run.run_id, status="succeeded", output=output)
    assert count(e, notifications) == 0
    assert count(e, messages) == 2  # routine command + kết quả của agent
    with e["engine"].connect() as conn:
        alert = conn.execute(select(messages).where(messages.c.run_id == run.run_id)).mappings().one()
    assert alert["source_refs"][0]["synthetic"] is True


def test_failed_routine_notifies_creator_exactly_once(routine_env):
    """Spec 063 §3 (C5): routine chạy lỗi vẫn tự thông báo người tạo (`routine.failed`), không trùng."""
    e = routine_env
    store, run = prepare_run(e)
    store.update(run.run_id, status="failed", failure={"code": "denied", "message": "Access denied"})
    store.update(run.run_id, status="failed", failure={"code": "denied", "message": "Access denied"})
    assert count(e, notifications) == 1 and count(e, messages) == 1
    with e["engine"].connect() as conn:
        notification = conn.execute(select(notifications).where(notifications.c.org_id == e["org"])).mappings().one()
        event_count = conn.execute(select(func.count()).select_from(outbox_events).where(
            outbox_events.c.org_id == e["org"], outbox_events.c.event_type == "notification.created")).scalar_one()
    assert notification["recipient_id"] == e["owner"] and notification["kind"] == "routine.failed"
    assert notification["target_ref"] == run.conversation_id and event_count == 1


def test_notification_failure_rolls_back_message_and_run(routine_env, monkeypatch):
    e = routine_env
    store, run = prepare_run(e)
    original = harness_stores.append_event
    def broken(conn, **kwargs):
        if kwargs["event_type"] == "notification.created":
            raise RuntimeError("simulated outbox failure")
        return original(conn, **kwargs)
    monkeypatch.setattr(harness_stores, "append_event", broken)
    with pytest.raises(RuntimeError):
        store.update(run.run_id, status="failed", failure={"code": "denied", "message": "Access denied"})
    assert store.get(run.run_id).status == "running"
    assert count(e, notifications) == 0 and count(e, messages) == 1


class TriggerModel:
    """Routine của `_sample`: orchestrator giao stock-analyst đọc số liệu qua binding, trả báo cáo (không đề xuất)."""

    def __init__(self):
        self.contexts = []

    def decide(self, c):
        self.contexts.append(c)
        if c.agent_id == "sample-orchestrator" and c.phase == "act":
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key="metrics", target_agent_id="stock-analyst", objective=c.objective, allowed_scope_ref="x")])
        if c.agent_id == "stock-analyst":
            if c.metrics_results:
                return FinalOutcome(summary="Đã đọc số liệu")
            return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                metric_id="ton-kho-kha-dung", window_start="2026-09-10", window_end="2026-09-10", dimensions={}))
        sources = sorted({ref.source_id for child in c.child_results.values()
                          for metric in child.metrics_results for ref in metric.source_refs})
        observation = Observation(statement="Tồn kho khả dụng ngày 2026-09-10 (tổng hợp).", source_refs=sources,
                                  metric_id="ton-kho-kha-dung")
        return FinalOutcome(summary="Rà soát tồn kho hằng ngày (tổng hợp)",
                            report=Report(observations=[observation], source_refs=sources))


def test_template_trigger_publishes_alert_with_sources_from_tool_binding(engine, database_url, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    org = seed(engine, "_sample")
    creator, outsider = "user-sample-manager", "user-sample-director"
    model = TriggerModel()
    monkeypatch.setattr(runner, "OpenAIModelPort", lambda *args, **kwargs: model)
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    routine_id = routine_id_for(org, "daily-stock-review")
    settings = runner.RunnerSettings(CONFIG, org, .1, 10, 1000, timedelta(hours=1), 100)

    def headers(user=creator):
        return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}

    with postgres_checkpointer(database_url) as cp, TestClient(app) as client:
        worker = runner.build_worker(engine, cp, settings)
        routine = client.get(f"/api/v1/routines/{routine_id}", headers=headers()).json()
        before = {n["notification_id"] for n in client.get("/api/v1/notifications", headers=headers()).json()["items"]}
        assert client.post(f"/api/v1/routines/{routine_id}/trigger", headers=headers(outsider)).status_code in {403, 404}
        triggered = client.post(f"/api/v1/routines/{routine_id}/trigger", headers=headers())
        assert triggered.status_code == 202, triggered.text
        processed = worker.poll_once()
        assert processed.status == "succeeded", processed
        # Nội dung trigger lấy từ task_content của triggers.yaml.
        assert model.contexts[0].objective.startswith("Rà soát tồn kho khả dụng")
        assert client.get(f"/api/v1/routines/{routine_id}", headers=headers()).json()["last_occurrence_status"] == "succeeded"
        alerts = [n for n in client.get("/api/v1/notifications", headers=headers()).json()["items"]
                  if n["notification_id"] not in before]
        # Spec 063 §3 (C5): routine thành công không tự thông báo (agent không gọi notify).
        assert alerts == []
        with engine.connect() as conn:
            # Spec 054: lượt gọi tool của agent gốc có thêm câu tiến độ; alert là tin kết quả cuối.
            alert = conn.execute(select(messages).where(
                messages.c.message_id == f"msg:{processed.run_id}:final")).mappings().one()
            occurrence = conn.execute(select(routine_occurrences.c.trigger_kind).where(
                routine_occurrences.c.request_id == processed.request_id)).scalar_one()
        assert occurrence == "manual"
        # Sửa đổi Spec 050: kèm nút "báo cáo của agent con" (stock-analyst) đứng trên nguồn số liệu.
        from domain.sources import evidence_refs
        (report_ref,) = [ref for ref in alert["source_refs"] if ref["source_kind"] == "agent_report"]
        assert report_ref["derived_from"] == ["metrics_query"]
        (source,) = [ref for ref in alert["source_refs"] if ref["source_kind"] != "agent_report"]
        assert source["source_kind"] == "data" and evidence_refs([source])[0].keys() <= source.keys()
        assert (source["source_id"], source["synthetic"], source["locator"]) == ("metrics_query", True, "fixture://metrics_query")
        # Citation của alert mở được đúng phiên bản qua source registry.
        viewer = client.get("/api/v1/sources/metrics_query", params={"expected_hash": source["content_hash"]},
                            headers=headers())
        # Message mang thêm phần hiển thị (sửa đổi Spec 050); SourceRef của viewer khớp phần nguồn.
        assert viewer.status_code == 200 and evidence_refs([viewer.json()["source_ref"]]) == evidence_refs([source])
