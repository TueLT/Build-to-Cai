"""Corpus `outline` (Spec 053) trên PostgreSQL + HTTP + runner thật: thẻ mục lục nạp đầu run, đọc section qua
`knowledge_read(section_refs)` (Spec 063) với kiểm quyền của platform (requester ∩ agent), cite section đã đọc.

Template là bản sao `_sample` (tổng hợp) đổi sang org riêng, corpus quy định kho là `outline`, agent đọc quy định bind
`knowledge_read`. Model giả lập; không gọi model/network thật.
"""

import shutil
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.types import (
    FinalOutcome, KnowledgeQuery, ModelContext, Observation, Report, ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import corpora, messages, notifications
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from test_effect_routing import api, start_chat, worker_for  # noqa: F401
from tests.template_fixtures import FIXTURE_TEMPLATES

# Spec 176: dùng corpus làm nguồn; chạy trên đường kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")

REPO = Path(__file__).resolve().parents[3]
ORG = "org-outline-test"
MANAGER = "user-outline-manager"
# Principal (người và agent) là danh tính toàn cục: đổi tên agent để không trùng org-sample của test khác.
AGENT_IDS = {"policy-reader": "outline-reader", "stock-analyst": "outline-analyst",
             "sample-orchestrator": "outline-orchestrator"}
READER, CORPUS = AGENT_IDS["policy-reader"], "stock-policy"
LATE_SECTION = "2. Đơn xuất trễ"


def outline_template(tmp_path: Path, *, readers: list[str]) -> Path:
    """`_sample` → org và agent riêng (không đụng org-sample của test khác), corpus `outline`, agent đọc quy định có
    knowledge_read."""
    directory = tmp_path / "outline"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    for path in directory.rglob("*.yaml"):
        text = path.read_text(encoding="utf-8").replace("org-sample", ORG)
        for old, new in AGENT_IDS.items():
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8")
    for old, new in AGENT_IDS.items():
        (directory / "agents" / f"{old}.yaml").rename(directory / "agents" / f"{new}.yaml")

    def edit(path: Path, change) -> None:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    edit(directory / "corpora.yaml", lambda data: data["corpora"][0].update(strategy="outline", readers=readers))
    edit(directory / "tools.yaml", lambda data: data["tools"].append(
        {"tool_id": "knowledge_read", "description": "Đọc section quy định kho theo mục lục"}))
    edit(directory / "agents" / f"{READER}.yaml", lambda data: data.update(tools=["knowledge_read"]))
    people = tmp_path / "people.yaml"
    people.write_text(yaml.safe_dump({"people": [
        {"principal_id": MANAGER, "display_name": "Trưởng vận hành (test outline)", "org_id": ORG,
         "role_ids": ["ops-manager"], "reports_to": None, "availability": "available"},
        {"principal_id": "user-outline-reviewer", "display_name": "Rà soát (test outline)", "org_id": ORG,
         "role_ids": ["reviewer"], "reports_to": MANAGER, "availability": "available"},
    ]}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return directory


def seed(engine, tmp_path: Path, *, readers: list[str]) -> None:
    directory = outline_template(tmp_path, readers=readers)
    template = load_template_dir(directory, org_id=ORG)
    profiles = bind_people(load_people_file(tmp_path / "people.yaml"), template)
    TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=True)


class OutlineModel:
    contexts: list[ModelContext] = []

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c: ModelContext):
        type(self).contexts.append(c)
        read = [r for r in c.knowledge_results if r.strategy == "outline" and not r.preloaded]
        if not read:
            cards = [r for r in c.knowledge_results if r.preloaded]
            # Không có thẻ (không được phép) thì model đoán ref: platform vẫn kiểm quyền và từ chối.
            ref = next((e.section_ref for r in cards for e in r.outline or [] if e.path == LATE_SECTION),
                       f"{CORPUS}#3")
            return ToolRequestOutcome(tool="knowledge_read",
                                      knowledge_query=KnowledgeQuery(query="", section_refs=[ref]))
        # Câu không có chữ số: câu có số mà không cite nguồn số liệu bị coi là claim metric (luật evidence của _sample).
        observation = Observation(statement="Đơn xuất trễ là đơn chưa rời kho đúng hạn kể từ lúc xác nhận.",
                                  claim_type="observation", source_refs=[CORPUS])
        return FinalOutcome(summary="Theo quy định kho, đơn xuất trễ tính từ lúc xác nhận.",
                            report=Report(observations=[observation], source_refs=[CORPUS]))


@pytest.fixture
def outline_api(api, monkeypatch):  # noqa: F811
    OutlineModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", OutlineModel)
    return api


def test_reader_sees_outline_card_reads_section_and_cites_it(outline_api, engine, database_url, tmp_path):
    client, headers = outline_api
    seed(engine, tmp_path, readers=["ops-manager", "reviewer", "org-admin"])
    with engine.connect() as conn:  # migration 0039: registry corpus nhận strategy outline
        assert conn.execute(select(corpora.c.strategy).where(
            corpora.c.org_id == ORG, corpora.c.corpus_id == CORPUS)).scalars().all()[-1] == "outline"
    start_chat(client, headers, MANAGER, READER, "Đơn xuất trễ tính thế nào?")
    with postgres_checkpointer(database_url) as cp:
        processed = worker_for(engine, cp, ORG).poll_once()
    assert processed.status == "succeeded", processed

    first, second = OutlineModel.contexts
    (card,) = first.knowledge_results
    assert card.strategy == "outline" and card.evidence == [] and card.preloaded
    assert LATE_SECTION in [entry.path for entry in card.outline]
    section = second.knowledge_results[1]
    assert (section.status, section.corpus_refs) == ("ok", [CORPUS])
    (evidence,) = section.evidence
    assert evidence.passage_locator.endswith(LATE_SECTION) and "24 giờ" in evidence.excerpt
    assert "Tồn kho khả dụng là" not in evidence.excerpt  # chỉ đúng section được hỏi
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
    assert run["status"] == "succeeded", run


def test_requester_without_corpus_access_gets_no_card_and_section_read_waits_for_access(
        outline_api, engine, database_url, tmp_path):
    client, headers = outline_api
    seed(engine, tmp_path, readers=["reviewer", "org-admin"])  # trưởng vận hành không đọc được corpus
    start_chat(client, headers, MANAGER, READER, "Đơn xuất trễ tính thế nào?")
    with postgres_checkpointer(database_url) as cp:
        processed = worker_for(engine, cp, ORG).poll_once()
    (context,) = OutlineModel.contexts
    assert context.knowledge_results == []  # không có thẻ, không lộ tên section
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
    assert run["wait_reason"] == "access", run

    # Review UX 04/10 (#4, U-03): câu chờ quyền nêu tên tài liệu (không ID) và role cấp được (role có connector.manage
    # trong Template); trả lời khi quyền chưa đổi → run chờ lại nhưng không có tin/thông báo chờ quyền thứ hai.
    def access_waits():
        with engine.connect() as conn:
            texts = conn.execute(select(messages.c.text).where(
                messages.c.org_id == ORG, messages.c.run_id == processed.run_id,
                messages.c.message_id.contains(":access:"))).scalars().all()
            alerts = conn.execute(select(notifications.c.notification_id).where(
                notifications.c.org_id == ORG, notifications.c.recipient_id == MANAGER,
                notifications.c.kind == "access.requested")).scalars().all()
        return texts, alerts

    (text,), alerts = access_waits()
    assert "tài liệu “Quy định kho và ngưỡng cảnh báo”" in text and "Người giữ vai trò Quản trị org" in text
    assert CORPUS not in text and "org-admin" not in text and len(alerts) == 1
    replied = client.post(f"/api/v1/runs/{processed.run_id}/replies", headers=headers(MANAGER), json={
        "wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": "Đã nhờ cấp quyền, thử lại"})
    assert replied.status_code == 202, replied.text
    with postgres_checkpointer(database_url) as cp:
        worker_for(engine, cp, ORG).resume_replied_runs()
    again = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
    assert again["wait_reason"] == "access" and again["wait_revision"] == run["wait_revision"] + 1, again
    assert access_waits() == ([text], alerts)
