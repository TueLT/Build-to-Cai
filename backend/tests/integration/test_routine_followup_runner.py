"""Acceptance 3 (Spec 009): runner thật + PostgreSQL + HTTP, chạy cùng bộ kiểm với cả hai Template mẫu.

Trigger (`_sample`: routine từ triggers.yaml) hoặc chat (`_sample_b`) → orchestrator → specialist
(song song ở `_sample`, lồng 2 cấp ở `_sample_b`) → nguồn qua source registry của Template →
proposal có ứng viên người nhận → con người duyệt → effect tới role → task + notification →
lượt sau còn report trong history. Ở `_sample_b`, kb-researcher truy xuất thật từ corpus `indexed`
đã ingest (pgvector) và nhận corpus `full_context` đầu run.

Model scripted và embedder giả (bag-of-words tất định, không gọi OpenAI); dữ liệu tổng hợp.
`_sample_b` bật cổng "có điều tra không?": requester xác nhận trước khi orchestrator giao việc; corpus
sổ tay `requires_approval` nên kb-researcher dừng chờ requester duyệt trước khi truy xuất (Phase H).
Human task của `_sample_b` kiểm ở `test_human_task.py`.
"""

import hashlib
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, EffectPayload, FinalOutcome, HumanRequestOutcome, Hypothesis, KnowledgeQuery,
    MetricQuery, Observation, ProposalDraft, Report, ToolRequestOutcome,
)
from knowledge.embedding import EmbeddingConfig
from knowledge.ingest import ingest_corpus
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import messages, template_current
from task_services.platform import PlatformServices
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore, routine_id_for
from tests.db_support import org_plan_first
from tests.template_fixtures import FIXTURE_PEOPLE, FIXTURE_TEMPLATES

# Spec 176: dùng corpus làm nguồn; chạy trên đường kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")

REPO = Path(__file__).resolve().parents[3]
CONFIG = REPO / "configs"
PEOPLE = FIXTURE_PEOPLE


@pytest.fixture(autouse=True)
def _legacy_plan_first(engine):
    """Test của luồng trước Spec 054 (cổng "có điều tra không?", kế hoạch chờ duyệt): org chạy `plan_first`."""
    with org_plan_first(engine, "org-sample-b"):
        yield


class FakeEmbedder:
    """Bag-of-words băm vào 1536 chiều (khớp vector(1536)); tất định, chỉ dùng cho test."""

    config = EmbeddingConfig(model="fake-bow", dimension=1536, version="test-bow-1")

    def embed(self, texts):
        vectors = []
        for text in texts:
            vector = [0.0] * self.config.dimension
            for token in re.findall(r"\w+", text.lower()):
                vector[int(hashlib.sha256(token.encode("utf-8")).hexdigest(), 16) % self.config.dimension] += 1.0
            norm = math.sqrt(sum(v * v for v in vector)) or 1.0
            vectors.append([v / norm for v in vector])
        return vectors


def seed(engine, name: str) -> str:
    template = load_template_dir(FIXTURE_TEMPLATES / name)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(
            template_current.c.org_id == template.org_id)).scalar_one_or_none()
    profiles = bind_people(load_people_file(PEOPLE), template)
    TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=seeded is not None)
    return template.org_id


def delegate(*targets: tuple[str, str]) -> DelegateOutcome:
    return DelegateOutcome(assignments=[DelegationRequest(delegation_key=key, target_agent_id=agent,
                                                          objective="Phân tích tổng hợp cho test", allowed_scope_ref="ignored")
                                        for agent, key in targets])


def cited(context, strategy: str | None = None) -> list[str]:
    """Source ID trả về trong run từ kết quả con (không bịa nguồn)."""
    ids = []
    for child in context.child_results.values():
        ids += [ref.source_id for metric in child.metrics_results for ref in metric.source_refs]
        ids += [e.source_ref.source_id for k in child.knowledge_results if strategy in (None, k.strategy) for e in k.evidence]
        # Spec 050 §7: nguồn con chưa cite (kết quả tool, truy xuất indexed) chỉ còn trong `uncited_sources` của view.
        if strategy in (None, "indexed"):
            ids += [ref.source_id for ref in child.uncited_sources]
    return sorted(set(ids))


@dataclass
class Case:
    template: str
    requester: str
    recipient: str
    root: str
    agents: set[str]
    effect_fields: dict
    via_trigger: bool
    contexts: list = field(default_factory=list)

    def decide(self, c):
        self.contexts.append(c)
        return (sample_script if self.template == "_sample" else sample_b_script)(self, c)


def approval(case: Case, c, report: Report, sources: list[str]) -> HumanRequestOutcome:
    (effect,) = [item for item in c.effects if item.kind != "tool"]
    (candidate,) = effect.candidates  # recipient chọn trong ứng viên platform đưa vào, không chép từ prompt
    return HumanRequestOutcome(wait_reason="approval", report=report, proposal=ProposalDraft(
        action=effect.effect_type, recipient_ref=candidate.principal_id, payload=EffectPayload(
            title="Việc kiểm tra (tổng hợp)", summary="Báo cáo kiểm thử", observations=report.observations,
            hypotheses=report.hypotheses, requested_followup="Kiểm tra thực tế", source_refs=sources,
            fields=case.effect_fields)))


def sample_script(case: Case, c):
    if c.agent_id == "sample-orchestrator" and c.phase == "act":
        return delegate(("stock-analyst", "metrics"), ("policy-reader", "policy"))  # song song
    if c.agent_id == "stock-analyst":
        if c.metrics_results:
            return FinalOutcome(summary="Đã đọc số liệu tổng hợp")
        return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
            metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10", dimensions={"kho": ["kho-a"]}))
    if c.agent_id == "policy-reader":
        return FinalOutcome(summary="Đã đối chiếu quy định kho")
    sources = cited(c)
    observation = Observation(statement="Báo cáo kiểm thử: đơn xuất trễ kho-a tăng (dữ liệu tổng hợp).",
                              source_refs=["metrics_query"], metric_id="don-xuat-tre")
    return approval(case, c, Report(observations=[observation], source_refs=sources), sources)


def sample_b_script(case: Case, c):
    if c.agent_id == "desk-orchestrator" and c.phase == "act":
        return delegate(("triage-lead", "triage"))
    if c.agent_id == "triage-lead":
        return delegate(("kb-researcher", "handbook")) if c.phase == "act" else FinalOutcome(summary="Đã tra sổ tay qua specialist")
    if c.agent_id == "kb-researcher":
        if any(k.strategy == "indexed" for k in c.knowledge_results):
            return FinalOutcome(summary="Đã tìm thấy đoạn sổ tay liên quan")
        # Không chọn corpus_refs = tìm mọi corpus được bind và được phép (ADR 010 §12).
        return ToolRequestOutcome(tool="knowledge_search", knowledge_query=KnowledgeQuery(
            query="Vì sao máy in mạng mất kết nối lặp lại? nguyên nhân"))
    sources = cited(c, "indexed")
    hypothesis = Hypothesis(statement="Báo cáo kiểm thử: máy in đổi địa chỉ IP sau khi khởi động lại bộ định tuyến.",
                            basis="Sổ tay ghi nhận nguyên nhân này", needs_verification="Kiểm tra cấu hình tại chỗ",
                            source_refs=sources)
    return approval(case, c, Report(hypotheses=[hypothesis], source_refs=sources), sources)


CASES = {
    "_sample": dict(template="_sample", requester="user-sample-manager", recipient="user-sample-reviewer-1",
                    root="sample-orchestrator", agents={"sample-orchestrator", "stock-analyst", "policy-reader"},
                    effect_fields={"due_date": "2026-09-30"}, via_trigger=True),
    "_sample_b": dict(template="_sample_b", requester="user-b-desk-head", recipient="user-b-ops-lead",
                      root="desk-orchestrator", agents={"desk-orchestrator", "triage-lead", "kb-researcher"},
                      effect_fields={"priority": "cao"}, via_trigger=False),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_template_flow_through_actual_runner(name, engine, database_url, monkeypatch):
    case = Case(**CASES[name])
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    org = seed(engine, name)
    embedder = FakeEmbedder()
    template = load_template_dir(FIXTURE_TEMPLATES / name)
    for corpus in template.corpora:
        if corpus.strategy == "indexed":
            summary = ingest_corpus(engine, org_id=org, corpus_id=corpus.corpus_id, embedder=embedder)
            assert summary["chunks"] >= 4 and summary["org_id"] == org
    monkeypatch.setattr(runner, "OpenAIModelPort", lambda *args, **kwargs: case)
    monkeypatch.setattr(runner, "make_embedder", lambda settings, client: (lambda: embedder))
    services = PlatformServices(engine, policies=policy_repository(engine))
    settings = runner.RunnerSettings(CONFIG, org, .1, 10, 1000, timedelta(hours=1), 100)
    app = create_app()
    app.state.services = services

    def headers(user=case.requester):
        return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}

    with postgres_checkpointer(database_url) as cp, TestClient(app) as client:
        worker = runner.build_worker(engine, cp, settings)
        if case.via_trigger:
            routine_id = routine_id_for(org, template.triggers[0].trigger_id)
            routine = client.get(f"/api/v1/routines/{routine_id}", headers=headers())
            assert routine.status_code == 200, routine.text
            cid = routine.json()["conversation_id"]
            triggered = client.post(f"/api/v1/routines/{routine_id}/trigger", headers=headers())
            assert triggered.status_code == 202, triggered.text
        else:
            conversation = client.post("/api/v1/conversations", json={"target_agent_id": case.root}, headers=headers())
            assert conversation.status_code == 201, conversation.text
            cid = conversation.json()["conversation_id"]
            posted = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(),
                                 json={"target_agent_id": case.root, "text": "Điều tra sự cố lặp lại (tổng hợp)."})
            assert posted.status_code == 202, posted.text
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed
        if name == "_sample_b":
            # Cổng điều tra (rules.yaml investigate_gate): hỏi requester trước lần delegate đầu tiên.
            gate = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()
            assert (gate["wait_reason"], gate["wait_id"]) == ("input", f"{processed.run_id}:investigate")
            assert {c.agent_id for c in case.contexts} == {case.root}
            replied = client.post(f"/api/v1/runs/{processed.run_id}/replies", headers=headers(), json={
                "wait_id": gate["wait_id"], "wait_revision": gate["wait_revision"], "text": "Có, điều tra đi"})
            assert replied.status_code == 202, replied.text
            assert worker.resume_replied_runs()[0].status == "waiting_children"
            # Approval rule corpus nhạy cảm (Phase H): model không xin duyệt nhưng truy xuất sổ tay vẫn
            # dừng trước khi chạy; requester nhận notification và duyệt qua endpoint approval hiện có.
            assert not any(k.strategy == "indexed" for c in case.contexts for k in c.knowledge_results)
            (triage_id,) = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()["child_refs"]
            (kb_id,) = client.get(f"/api/v1/runs/{triage_id}", headers=headers()).json()["child_refs"]
            kb_run = client.get(f"/api/v1/runs/{kb_id}", headers=headers()).json()
            assert (kb_run["status"], kb_run["wait_reason"]) == ("waiting_human", "approval")
            step_id = kb_run["proposal_id"]
            inbox = client.get("/api/v1/notifications", headers=headers()).json()["items"]
            assert any(n["kind"] == "approval.requested" and n["target_ref"] == step_id for n in inbox)
            step = client.get(f"/api/v1/approvals/{step_id}", headers=headers()).json()
            assert (step["kind"], step["action"], step["recipient_ref"], step["approver_ref"]) == (
                "step", "step.approval", "kb-researcher", case.requester)
            assert (step["step"]["origin"], step["step"]["corpus_refs"]) == ("approval_rule", ["service-handbook"])
            assert step["step"]["action"]["tool"] == "knowledge_search"
            decided = client.post(f"/api/v1/approvals/{step_id}/decisions", headers=headers(), json={
                "proposal_revision": step["revision"], "expected_version": step["version"], "choice": "approve"})
            assert decided.status_code == 202, decided.text
            assert worker.resume_decided_runs()[0].status == "succeeded"  # kb-researcher xong sau truy xuất
            root = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()
            assert (root["status"], root["wait_reason"]) == ("waiting_human", "approval")
        assert {c.agent_id for c in case.contexts} == case.agents
        run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()
        assert run["proposal_id"], run

        if name == "_sample_b":
            first_kb = next(c for c in case.contexts if c.agent_id == "kb-researcher")
            # Tool definition: chỉ corpus indexed được bind và được phép; glossary đã nạp đầu run.
            assert [o.corpus_id for o in first_kb.corpora] == ["service-handbook"]
            assert [(k.strategy, k.corpus_refs) for k in first_kb.knowledge_results] == [("full_context", ["service-glossary"])]
            retrieved = next(k for c in case.contexts if c.agent_id == "kb-researcher"
                             for k in c.knowledge_results if k.strategy == "indexed")
            assert retrieved.status == "ok" and retrieved.corpus_refs == ["service-handbook"]
            assert retrieved.evidence[0].passage_locator.endswith("1. Máy in mạng mất kết nối lặp lại")
            assert all(e.source_ref.source_id == "service-handbook" for e in retrieved.evidence)
            orchestrator = next(c for c in case.contexts if c.agent_id == "desk-orchestrator")
            assert [k.corpus_refs for k in orchestrator.knowledge_results] == [["service-glossary"]]
        else:
            reader = next(c for c in case.contexts if c.agent_id == "policy-reader")
            assert [(k.strategy, k.corpus_refs) for k in reader.knowledge_results] == [("full_context", ["stock-policy"])]
            assert all(not c.corpora for c in case.contexts)  # _sample không có corpus indexed

        proposal = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers()).json()
        assert (proposal["recipient_ref"], proposal["candidates"]) == (case.recipient, [case.recipient])
        decided = client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(), json={
            "proposal_revision": proposal["revision"], "expected_version": proposal["version"], "choice": "approve"})
        assert decided.status_code == 202, decided.text
        assert worker.resume_decided_runs()[0].status == "succeeded"
        effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect",
                            params={"revision": proposal["revision"]}, headers=headers()).json()
        assert effect["status"] == "succeeded" and effect["task_ref"]
        inbox = client.get("/api/v1/notifications", headers=headers(case.recipient)).json()["items"]
        assert any(n["kind"] == "task.assigned" and n["target_ref"] == effect["task_ref"] for n in inbox)

        # Người nhận xem evidence đúng phiên bản qua source registry.
        detail = client.get(f"/api/v1/tasks/{effect['task_ref']}/detail", headers=headers(case.recipient))
        assert detail.status_code == 200, detail.text
        assert detail.json()["source_refs"]
        for source in detail.json()["source_refs"]:
            viewer = client.get(f"/api/v1/sources/{source['source_id']}", params={"expected_hash": source["content_hash"]},
                                headers=headers(case.recipient))
            assert viewer.status_code == 200, viewer.text
            assert viewer.json()["source_ref"] == source

        if case.via_trigger:
            # Spec 063 §3 (C5): routine thành công không tự thông báo (chỉ khi agent gọi notify; lỗi vẫn báo).
            alerts = client.get("/api/v1/notifications", headers=headers()).json()["items"]
            assert not any(n["kind"] == "routine.alert" and n["target_ref"] == cid for n in alerts)

        # Lượt sau trong cùng conversation còn report của lượt trước.
        new_turn = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(),
                               json={"target_agent_id": case.root, "text": "Nhắc lại kết quả"}).json()
        history = services.history_for_request(case.requester, request_id=new_turn["request_id"])
        assert any("Báo cáo kiểm thử" in h["text"] for h in history)
        with engine.connect() as conn:
            # Run có thể có nhiều message (câu hỏi cổng điều tra rồi mới đến report): lấy message cuối.
            report_message = conn.execute(
                select(messages).where(messages.c.run_id == processed.run_id).order_by(messages.c.sequence.desc())
            ).first()
        assert report_message is not None and report_message.source_refs
        # Kết thúc request cuối mà không gọi model, tránh làm bẩn queue của test khác.
        requests = services.list_requests(case.requester, conversation_id=cid)
        services.queue.cancel(org_id=org, request_id=new_turn["request_id"], expected_version=next(
            r["version"] for r in requests if r["request_id"] == new_turn["request_id"]))
