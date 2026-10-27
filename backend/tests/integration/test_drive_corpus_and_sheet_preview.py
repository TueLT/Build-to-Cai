"""Spec 032 trên PostgreSQL + HTTP + runner thật + MCP server Google chế độ fake (acceptance 1, 2, 4).

Template ví dụ = `_sample_b` + corpus `tai-lieu-xe` (nguồn `workspace_drive`, thư mục từ env) + tool Google đọc/ghi có
`allowed_folders` + effect ghi Sheet (`kind: tool`) cho kb-researcher. Model scripted; dữ liệu tổng hợp của fake
backend; không gọi Google/OpenAI.

1. Corpus: org chưa kết nối Google → seed được, corpus `pending`, run chạy được và context ghi rõ chưa nạp; kết nối →
   làm mới nạp nội dung, run ghim snapshot; sửa file trên Drive → làm mới → run mới thấy bản mới, run cũ giữ bản cũ
   (snapshot ghim + source viewer theo hash).
2. Giới hạn thư mục qua gateway: tool đọc file ở thư mục anh em bị từ chối `folder_not_allowed`.
3. Effect ghi Sheet: thẻ duyệt có diff trước → sau (bản xem trước lúc đề xuất); ô công thức bị chặn khi chưa cho phép
   (không ghi); cho phép → ghi đúng một lần, kết quả có dữ liệu hoàn tác.
4. Spec 039: cùng luồng với phạm vi khai ở agent (`connector_scopes`, binding không khai `allowed_folders`): server nhận
   phạm vi đọc/ghi của agent; agent không có phạm vi ghi → bị từ chối trước khi gọi (`scope_denied`), có audit.
   Spec 047: cùng luồng với phạm vi mặc định của Template (`default_scopes`, agent không khai): agent tạo bằng API dùng
   mặc định; màn cấu hình hiện mặc định, sửa thành mục riêng rồi "Dùng mặc định" trở lại (AB-23).
5. Corpus Drive `indexed` (RAG cơ bản, tài liệu tĩnh): làm mới nạp snapshot rồi ingest vào pgvector (embedder giả);
   lệnh ingest một lần (`npm run google:ingest`) đọc snapshot đã nạp, không gọi lại Drive; corpus không nạp đầu run mà
   chỉ nằm trong danh sách corpus của knowledge_search.
"""

import json
import shutil
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from harness.coordination import runner
from harness.runtime.types import (
    EffectPayload, FinalOutcome, HumanRequestOutcome, KnowledgeQuery, ProposalDraft, ToolCallOutcome,
)
from integrations.source_registry import TemplateSources
from knowledge.drive_corpus import WorkspaceDriveLoader, refresh_corpus
from knowledge.ingest import ingest_corpus
from persistence.checkpoint import postgres_checkpointer
from persistence.run_configs import load_snapshot
from persistence.schema import audit_events, corpus_states, effects, template_current, turn_requests
from template.effects import pinned_template
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.repository import current_pin, load_template
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_HEAD, KB_RESEARCHER, ORG_B, PEOPLE, REPO, api, approve, seed_template, start_chat, worker_for,
)
from test_routine_followup_runner import FakeEmbedder  # pytest thêm integration directory vào import path
from tests.mcp_support import link_fake_account

# Spec 176: dùng corpus làm nguồn; chạy trên đường kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")

ADMIN_B = "user-b-admin"
CORPUS = "tai-lieu-xe"
FOLDER_ENV = "CAI_TEST_DRIVE_FOLDER_XE"
XE_FOLDER = "fake-folder-gsm-tinh-trang-xe"
DOC = "fake-doc-gsm-quy-dinh-khai-thac"
SHEET = "fake-sheet-gsm-ke-hoach"
EFFECT, WRITE_TOOL, READ_TOOL = "sua_ke_hoach", "ke_hoach_ghi_o", "tai_lieu_doc"

CORPUS_YAML = f"""
  - corpus_id: {CORPUS}
    description: Tài liệu miền tình trạng xe trên Drive (tổng hợp)
    source:
      connector: workspace_drive
      params: {{server_ref: "directory:google-workspace", folder_id: "env:{FOLDER_ENV}"}}
    strategy: full_context
    max_tokens: 4000
    readers: [desk-manager, ops-lead, org-admin]
"""
TOOLS_YAML = f"""
  - tool_id: {READ_TOOL}
    description: Đọc file Drive trong thư mục tình trạng xe
    connector: mcp
    params: {{server_ref: "directory:google-workspace", remote_tool: drive_read, auth_ref: "env:CAI_GOOGLE_MCP_SHARED_TOKEN",
             risk_tier: RX, allowed_folders: ["env:{FOLDER_ENV}"]}}
  - tool_id: {WRITE_TOOL}
    description: Ghi đè ô Sheet kế hoạch (tool ghi; chỉ qua effect đã duyệt)
    connector: mcp
    params: {{server_ref: "directory:google-workspace", remote_tool: sheets_update_cells,
             auth_ref: "env:CAI_GOOGLE_MCP_SHARED_TOKEN", risk_tier: X, allowed_folders: ["env:{FOLDER_ENV}"]}}
"""
EFFECT_YAML = f"""
  - effect_type: {EFFECT}
    kind: tool
    tool: {WRITE_TOOL}
    requires_approval: true
    description: Sửa ô Sheet kế hoạch bảo dưỡng sau khi người duyệt đồng ý
"""


def agent_scopes_yaml(write: bool) -> str:
    """Spec 039: phạm vi ở agent thay cho `allowed_folders` của binding."""
    lines = ["connector_scopes:", "  google-workspace:", f'    read: ["env:{FOLDER_ENV}"]']
    if write:
        lines.append(f'    write: ["env:{FOLDER_ENV}"]')
    return "\n".join(lines) + "\n"


DEFAULT_SCOPES_YAML = f"""
# Spec 047: agent không tự khai phạm vi Drive dùng phạm vi này.
default_scopes:
  google-workspace:
    read: ["env:{FOLDER_ENV}"]
    write: ["env:{FOLDER_ENV}"]
"""


def drive_template(tmp_path, *, agent_scopes: bool = False, write_scope: bool = True, indexed: bool = False,
                   default_scopes: bool = False):
    directory = tmp_path / "_sample_b_drive"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_b", directory)
    unbound = agent_scopes or default_scopes
    tools_yaml = TOOLS_YAML.replace(f', allowed_folders: ["env:{FOLDER_ENV}"]', "") if unbound else TOOLS_YAML
    if default_scopes:
        with open(directory / "template.yaml", "a", encoding="utf-8") as handle:
            handle.write(DEFAULT_SCOPES_YAML)
    corpus_yaml = (CORPUS_YAML.replace("strategy: full_context\n    max_tokens: 4000",
                                       "strategy: indexed\n    top_k: 3\n    min_similarity: 0.1")
                   if indexed else CORPUS_YAML)
    for name, extra in (("corpora.yaml", corpus_yaml), ("tools.yaml", tools_yaml), ("effects.yaml", EFFECT_YAML)):
        with open(directory / name, "a", encoding="utf-8") as handle:
            handle.write(extra)
    agent = directory / "agents" / "kb-researcher.yaml"
    text = agent.read_text(encoding="utf-8")
    for old, new in (("tools: [knowledge_search, ticket_lookup]", f"tools: [knowledge_search, ticket_lookup, {READ_TOOL}]"),
                     ("corpora: [service-handbook, service-glossary]", f"corpora: [service-handbook, service-glossary, {CORPUS}]"),
                     ("effects: [update_ticket_status]", f"effects: [update_ticket_status, {EFFECT}]")):
        assert old in text
        text = text.replace(old, new)
    if agent_scopes:
        text = text.rstrip() + "\n" + agent_scopes_yaml(write_scope)
    agent.write_text(text, encoding="utf-8")
    return load_template_dir(directory)


class DriveModel:
    """Theo `plan` của test: `final` (chỉ ghi context), `read:<file_id>` (gọi tool đọc), `propose:<json fields>`."""

    contexts: list = []
    plan = "final"

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        plan = type(self).plan
        if plan.startswith("read:") and not c.tool_results:
            return ToolCallOutcome(tool_id=READ_TOOL, args={"file_id": plan.removeprefix("read:")})
        if plan.startswith("propose:") and not c.tool_results:
            return HumanRequestOutcome(wait_reason="approval", proposal=ProposalDraft(
                action=EFFECT, recipient_ref=f"tool:{WRITE_TOOL}", payload=EffectPayload(
                    title="Sửa kế hoạch bảo dưỡng (tổng hợp)", summary="Cập nhật số xe bảo dưỡng D05 (tổng hợp).",
                    fields=json.loads(plan.removeprefix("propose:")))))
        if c.tool_results:
            result = c.tool_results[-1]
            return FinalOutcome(summary=f"{result.status}: {result.error.message if result.error else 'ok'}")
        return FinalOutcome(summary="xong (test)")


@pytest.fixture
def flow(request, api, engine, database_url, monkeypatch, tmp_path, google_fake_server):
    """`request.param` (tùy chọn, `indirect`): tham số của `drive_template` (Spec 039: `agent_scopes`, `write_scope`;
    Spec 047: `default_scopes`; `indexed`)."""
    from api.corpora import router as corpora_router

    client, headers = api
    client.app.include_router(corpora_router)  # Spec 176: route kho tri thức không gắn vào app, test legacy tự gắn
    fake = google_fake_server.workspace
    fake.data.reset()
    fake.manager.disconnect(ORG_B)
    monkeypatch.setenv(FOLDER_ENV, XE_FOLDER)
    template = drive_template(tmp_path, **getattr(request, "param", {}))
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG_B)).first()
        before = conn.execute(select(func.coalesce(func.max(turn_requests.c.created_seq), 0))).scalar_one()
    with engine.begin() as conn:  # trạng thái corpus của lần chạy trước (cùng database phiên test)
        conn.execute(corpus_states.delete().where(corpus_states.c.org_id == ORG_B))
    TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                               force_new_version=seeded is not None)
    DriveModel.contexts, DriveModel.plan = [], "final"
    monkeypatch.setattr(runner, "OpenAIModelPort", DriveModel)
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B), fake
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.created_seq > before,
                                                 turn_requests.c.status == "failed").values(status="cancelled"))
    fake.data.reset()
    fake.manager.disconnect(ORG_B)
    seed_template(engine, "_sample_b", ORG_B)


def corpora(client, headers):
    listing = client.get("/api/v1/corpora", headers=headers(ADMIN_B))
    assert listing.status_code == 200, listing.text
    return {item["corpus_id"]: item for item in listing.json()["corpora"]}


def refresh(client, headers):
    response = client.post(f"/api/v1/corpora/{CORPUS}/refresh", headers=headers(ADMIN_B))
    assert response.status_code == 200, response.text
    return response.json()


def chat(client, headers, worker, text="Quy định mức pin khi vào ca là bao nhiêu?"):
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, text)
    processed = worker.poll_once()
    assert processed is not None and processed.status in {"succeeded", "waiting_human"}, processed
    return processed.run_id, DriveModel.contexts[-1]


def drive_result(context):
    return next(result for result in context.knowledge_results if result.corpus_refs == [CORPUS])


def test_drive_corpus_pending_then_refresh_and_runs_pin_snapshots(flow, engine, google_fake_server):
    client, headers, worker, fake = flow
    listed = corpora(client, headers)
    assert (listed[CORPUS]["status"], listed[CORPUS]["refreshable"]) == ("pending", True)
    assert listed["service-glossary"]["status"] == "static" and not listed["service-glossary"]["refreshable"]
    assert client.get("/api/v1/corpora", headers=headers(DESK_HEAD)).status_code == 403
    assert client.post(f"/api/v1/corpora/{CORPUS}/refresh", headers=headers(DESK_HEAD)).status_code == 403
    assert client.post("/api/v1/corpora/service-glossary/refresh", headers=headers(ADMIN_B)).status_code == 422
    assert client.post("/api/v1/corpora/khong-co/refresh", headers=headers(ADMIN_B)).status_code == 404

    # Chưa kết nối Google: làm mới báo có cấu trúc, trạng thái vẫn pending, run vẫn chạy và biết corpus chưa nạp.
    failed = refresh(client, headers)
    assert (failed["ok"], failed["error_code"]) == (False, "google_not_connected") and "Kết nối" in failed["hint"]
    assert corpora(client, headers)[CORPUS]["last_error"]["code"] == "google_not_connected"
    _, context = chat(client, headers, worker)
    pending = drive_result(context)
    assert pending.status == "error" and "chưa nạp (pending)" in pending.limitations[0]

    # Kết nối → làm mới → snapshot S1; run mới thấy nội dung.
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    first = refresh(client, headers)
    assert (first["ok"], first["created"], first["documents"]) == (True, True, 2)
    item = corpora(client, headers)[CORPUS]
    assert (item["status"], item["documents"], item["snapshot_id"], item["last_error"]) == (
        "ready", 2, first["snapshot_id"], None)
    run_a, context_a = chat(client, headers, worker)
    loaded = drive_result(context_a)
    assert loaded.status == "ok" and any("60%" in evidence.excerpt for evidence in loaded.evidence)
    old_hash = loaded.evidence[0].source_ref.content_hash
    with engine.connect() as conn:
        assert load_snapshot(conn, run_a).corpus_snapshots == {CORPUS: first["snapshot_id"]}

    # Sửa file trên Drive → làm mới → S2; làm mới lần nữa không đổi gì.
    fake.data.edit_content(DOC, "# Quy định khai thác xe (tổng hợp)\n\n## Mức pin khi vào ca\n\nTừ 70% (tổng hợp).\n")
    second = refresh(client, headers)
    assert second["ok"] and second["created"] and second["snapshot_id"] != first["snapshot_id"]
    again = refresh(client, headers)
    assert again["ok"] and not again["created"] and again["snapshot_id"] == second["snapshot_id"]
    run_b, context_b = chat(client, headers, worker)
    newer = drive_result(context_b)
    assert any("70%" in evidence.excerpt for evidence in newer.evidence)
    assert not any("60%" in evidence.excerpt for evidence in newer.evidence)

    # Run cũ giữ bản cũ: snapshot ghim của run A vẫn đọc ra nội dung cũ; source viewer trả đúng bản đã trích.
    with engine.connect() as conn:
        pins_a = load_snapshot(conn, run_a).corpus_snapshots
        assert load_snapshot(conn, run_b).corpus_snapshots == {CORPUS: second["snapshot_id"]}
        template = pinned_template(conn, run_a)
    corpus = next(item for item in template.corpora if item.corpus_id == CORPUS)
    documents = TemplateSources(template, engine=engine, corpus_pins=pins_a).documents_for(corpus)
    assert any("60%" in document.text for document in documents)
    viewed = client.get(f"/api/v1/sources/{CORPUS}", params={"expected_hash": old_hash}, headers=headers(DESK_HEAD))
    assert viewed.status_code == 200, viewed.text
    assert "60%" in viewed.json()["body"] and "70%" not in viewed.json()["body"]
    with engine.connect() as conn:
        refreshed = conn.execute(select(func.count()).where(
            audit_events.c.org_id == ORG_B, audit_events.c.event == "corpus.refreshed")).scalar_one()
    assert refreshed >= 4



@pytest.mark.parametrize("flow", [{"indexed": True}], indirect=True, ids=["indexed"])
def test_indexed_drive_corpus_ingests_once_and_is_retrieved_not_preloaded(flow, engine, google_fake_server):
    client, headers, worker, fake = flow
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    with engine.connect() as conn:
        template = load_template(conn, ORG_B, current_pin(conn, ORG_B).version)
    corpus = next(item for item in template.corpora if item.corpus_id == CORPUS)
    assert corpus.strategy == "indexed"

    # Nạp (seed/Làm mới dùng cùng hàm) → snapshot + ingest vào pgvector.
    loaded = refresh_corpus(engine, template, corpus, actor="test", loader=WorkspaceDriveLoader(), embedder=FakeEmbedder)
    assert loaded["ok"] and loaded["index"]["chunks"] >= 2, loaded
    # Lệnh ingest một lần đọc snapshot đã nạp: ngắt kết nối Google vẫn ingest được, cùng generation (tài liệu tĩnh).
    fake.manager.disconnect(ORG_B)
    again = ingest_corpus(engine, org_id=ORG_B, corpus_id=CORPUS, embedder=FakeEmbedder())
    assert again["index_generation"] == loaded["index"]["index_generation"]
    assert again["chunks"] == loaded["index"]["chunks"]

    # Truy xuất qua router của agent: đoạn trích đúng corpus, có locator tài liệu > mục.
    sources = TemplateSources(template, engine=engine, embedder=FakeEmbedder)
    found = sources.knowledge_port(KB_RESEARCHER).retrieve_evidence(
        KnowledgeQuery(query="Mức pin khi vào ca", corpus_refs=[CORPUS]), scope_ref="test")
    assert found.status == "ok" and found.corpus_refs == [CORPUS]
    assert found.evidence[0].source_ref.source_id == CORPUS and "60%" in found.evidence[0].excerpt
    assert found.evidence[0].passage_locator == "Quy định khai thác xe (tổng hợp) > Mức pin khi vào ca"

    # Run: corpus indexed không nạp đầu run; model thấy nó trong danh sách corpus của knowledge_search.
    _, context = chat(client, headers, worker)
    assert all(result.corpus_refs != [CORPUS] for result in context.knowledge_results)
    assert CORPUS in {option.corpus_id for option in context.corpora}


AGENT_SCOPES = {"agent_scopes": True}
DEFAULT_SCOPES = {"default_scopes": True}


@pytest.mark.parametrize("flow", [{}, AGENT_SCOPES, DEFAULT_SCOPES], indirect=True,
                         ids=["binding-scope", "agent-scope", "template-default"])
def test_google_read_tool_is_limited_to_binding_folders(flow, google_fake_server):
    client, headers, worker, _ = flow
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    DriveModel.plan = "read:fake-doc-gsm-luu-tru"  # thư mục con của thư mục được phép
    chat(client, headers, worker)
    assert DriveModel.contexts[-1].tool_results[-1].status == "ok"
    DriveModel.plan = "read:fake-doc-gsm-quy-dinh-tram-sac"  # thư mục anh em
    chat(client, headers, worker)
    error = DriveModel.contexts[-1].tool_results[-1].error
    assert error.code == "tool_error" and "folder_not_allowed" in error.message


def effect_row(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(effects).where(effects.c.run_id == run_id)).mappings().one_or_none()


@pytest.mark.parametrize("allow", [False, True])
def test_sheet_write_effect_shows_diff_and_protects_formulas(flow, engine, google_fake_server, allow):
    client, headers, worker, fake = flow
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    fields = {"spreadsheet_id": SHEET, "range": "'Tuần 40'!D4:E4", "values": json.dumps([[4, 16]])}
    if allow:
        fields["allow_formula_overwrite"] = True
    DriveModel.plan = "propose:" + json.dumps(fields)
    run_id, _ = chat(client, headers, worker, "Sửa số xe bảo dưỡng của D05 thành 4.")
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers(DESK_HEAD)).json()
    assert run["wait_reason"] == "approval", run
    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_HEAD)).json()
    preview = view["tool_effect"]["preview"]
    assert preview["status"] == "ok" and preview["sheet"] == "Tuần 40" and fake.data.write_count() == 0
    changes = {change["cell"]: change for change in preview["changes"]}
    assert (changes["D4"]["before"], changes["D4"]["after"]) == ("3", "4")
    assert (changes["E4"]["before"], changes["E4"]["after"], changes["E4"]["before_formula"]) == ("15", "16", "=C4+D4")
    if allow:
        assert preview["blocked"] is None and preview["warnings"]
    else:
        assert preview["blocked"]["code"] == "formula_protected"

    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    row = effect_row(engine, run_id)
    if not allow:
        # Chặn phía server: không ghi gì, agent được báo lỗi có cấu trúc.
        assert (row["status"], row["failure_code"]) == ("failed", "tool_error") and fake.data.write_count() == 0
        assert "formula_protected" in DriveModel.contexts[-1].tool_results[-1].error.message
        return
    assert row["status"] == "succeeded" and fake.data.write_count(SHEET) == 1
    result = DriveModel.contexts[-1].tool_results[-1]
    body = json.loads(result.evidence[0].excerpt)
    assert body["previous_values"] == [[3, "=C4+D4"]] and "restore_hint" in body
    assert fake.data.values(SHEET, "'Tuần 40'!D4:E4") == [["4", "16"]]
    assert worker.resume_decided_runs() == []


@pytest.mark.parametrize("flow", [AGENT_SCOPES], indirect=True)
def test_agent_write_scope_applies_to_sheet_write_effect(flow, engine, google_fake_server):
    """Spec 039: tool ghi khai một lần; thư mục ghi lấy từ `connector_scopes.write` của agent đề xuất effect."""
    client, headers, worker, fake = flow
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    fields = {"spreadsheet_id": SHEET, "range": "'Tuần 40'!D4", "values": json.dumps([[4]])}
    DriveModel.plan = "propose:" + json.dumps(fields)
    run_id, _ = chat(client, headers, worker, "Sửa số xe bảo dưỡng của D05 thành 4.")
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers(DESK_HEAD)).json()
    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_HEAD)).json()
    assert view["tool_effect"]["preview"]["status"] == "ok"
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    worker.resume_decided_runs()
    assert effect_row(engine, run_id)["status"] == "succeeded" and fake.data.write_count(SHEET) == 1


@pytest.mark.parametrize("flow", [dict(AGENT_SCOPES, write_scope=False)], indirect=True)
def test_write_outside_agent_scope_is_denied_before_call_and_audited(flow, engine, google_fake_server):
    """Agent khai phạm vi đọc nhưng không có phạm vi ghi: xem trước và lời gọi ghi bị từ chối trước khi tới server."""
    client, headers, worker, fake = flow
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    fields = {"spreadsheet_id": SHEET, "range": "'Tuần 40'!D4", "values": json.dumps([[4]])}
    DriveModel.plan = "propose:" + json.dumps(fields)
    run_id, _ = chat(client, headers, worker, "Sửa số xe bảo dưỡng của D05 thành 4.")
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers(DESK_HEAD)).json()
    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_HEAD)).json()
    preview = view["tool_effect"]["preview"]
    assert (preview["status"], preview["code"]) == ("unavailable", "scope_denied")
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    worker.resume_decided_runs()
    row = effect_row(engine, run_id)
    assert (row["status"], row["failure_code"]) == ("failed", "scope_denied") and fake.data.write_count() == 0
    with engine.connect() as conn:
        audited = conn.execute(select(audit_events.c.decision, audit_events.c.reason_code).where(
            audit_events.c.run_id == run_id, audit_events.c.event == "tool_call",
            audit_events.c.resource_id == WRITE_TOOL)).all()
    assert ("deny", "scope_denied") in audited and ("deny", "preview_scope_denied") in audited


@pytest.mark.parametrize("flow", [AGENT_SCOPES], indirect=True)
def test_editor_edits_agent_scopes_within_template_catalog(flow, engine):
    """Spec 039: editor hiện và sửa phạm vi; đọc chỉ chọn trong tham chiếu Template đã khai, ghi chỉ thu hẹp."""
    client, headers, _, _ = flow
    url = f"/api/v1/agents/{KB_RESEARCHER}/configuration"
    response = client.get(url, headers=headers(ADMIN_B))
    assert response.status_code == 200, response.text
    view = response.json()
    # Spec 163 §2: view ghi rõ `unrestricted` (mục có giới hạn thư mục là false).
    scope = {"read": [f"env:{FOLDER_ENV}"], "write": [f"env:{FOLDER_ENV}"], "unrestricted": False}
    assert view["connector_scopes"] == {"google-workspace": scope}
    assert view["scope_options"] == [{"connector_id": "google-workspace", "kind": "folders",
                                      "read_refs": [f"env:{FOLDER_ENV}"], "write_refs": [f"env:{FOLDER_ENV}"],
                                      "default": None, "uses_default": False, "unrestricted": False}]
    fields = ("name", "description", "role", "instructions", "model_ref", "skill_ids", "tool_ids", "delegate_agent_ids")

    def save(scopes, version):
        body = {key: view[key] for key in fields} | {"expected_version": version, "connector_scopes": scopes}
        return client.post(f"{url}-revisions", json=body, headers=headers(ADMIN_B) | {"Idempotency-Key": uuid4().hex})

    widened = save({"google-workspace": {"read": [f"env:{FOLDER_ENV}", "folder-moi"], "write": []}}, view["version"])
    assert widened.status_code == 422 and "folder-moi" in widened.text
    narrowed = save({"google-workspace": {"read": [f"env:{FOLDER_ENV}"], "write": []}}, view["version"])
    assert narrowed.status_code == 201, narrowed.text
    assert narrowed.json()["connector_scopes"] == {"google-workspace": {"read": [f"env:{FOLDER_ENV}"], "write": [],
                                                                        "unrestricted": False}}
    with engine.connect() as conn:
        version = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG_B)).scalar_one()
    after = client.get(url, headers=headers(ADMIN_B)).json()
    assert after["connector_scopes"]["google-workspace"]["write"] == [] and after["template_version"] == version
    # Ghi chỉ thu hẹp: không mở lại phạm vi ghi đã bỏ qua editor.
    reopened = save({"google-workspace": {"read": [f"env:{FOLDER_ENV}"], "write": [f"env:{FOLDER_ENV}"]}},
                    after["version"])
    assert reopened.status_code == 422 and "thu hẹp" in reopened.json()["message"]


@pytest.mark.parametrize("flow", [DEFAULT_SCOPES], indirect=True)
def test_template_default_scope_covers_new_agents_and_editor_can_return_to_it(flow, engine, google_fake_server):
    """Spec 047 (AB-23): agent không tự khai dùng phạm vi mặc định của Template, kể cả agent admin tạo sau; editor hiện
    mặc định, sửa thành mục riêng (chỉ trong tham chiếu Template) và "Dùng mặc định" bỏ mục riêng."""
    from integrations.tool_scopes import effective_scope
    from integrations.mcp_directory import load_directory
    from template.connectors import McpParams

    client, headers, _, _ = flow
    scope = {"read": [f"env:{FOLDER_ENV}"], "write": [f"env:{FOLDER_ENV}"], "unrestricted": False}
    url = f"/api/v1/agents/{KB_RESEARCHER}/configuration"
    view = client.get(url, headers=headers(ADMIN_B)).json()
    assert view["connector_scopes"] == {}
    assert view["scope_options"] == [{"connector_id": "google-workspace", "kind": "folders",
                                      "read_refs": scope["read"], "write_refs": scope["write"], "default": scope,
                                      "uses_default": True, "unrestricted": False}]

    # Agent admin tạo sau (form Agents) không khai phạm vi: dùng mặc định, không bị `scope_required`.
    version = view["template_version"]
    created = client.post("/api/v1/agents", headers=headers(ADMIN_B), json={
        "expected_template_version": version, "member_id": "drive-helper", "display_name": "Trợ lý Drive",
        "position": "Đọc tài liệu xe trên Drive", "supervisor_role": "org-admin", "instructions": "Đọc rồi tóm tắt.",
        "tools": [READ_TOOL]})
    assert created.status_code == 201, created.text
    helper = client.get("/api/v1/agents/drive-helper/configuration", headers=headers(ADMIN_B)).json()
    assert helper["scope_options"][0]["uses_default"] is True and helper["connector_scopes"] == {}
    with engine.connect() as conn:
        template = load_template(conn, ORG_B, current_pin(conn, ORG_B).version)
    for tool_id in (READ_TOOL, WRITE_TOOL):
        params = McpParams.model_validate(next(t for t in template.tools if t.tool_id == tool_id).params)
        effective = effective_scope(template, "drive-helper", params, load_directory().get("google-workspace"))
        assert (effective.values, effective.layers) == ((XE_FOLDER,), ("default",))

    fields = ("name", "description", "role", "instructions", "model_ref", "skill_ids", "tool_ids", "delegate_agent_ids")

    def save(scopes, current):
        body = {key: current[key] for key in fields} | {"expected_version": current["version"], "connector_scopes": scopes}
        return client.post(f"{url}-revisions", json=body, headers=headers(ADMIN_B) | {"Idempotency-Key": uuid4().hex})

    view = client.get(url, headers=headers(ADMIN_B)).json()
    widened = save({"google-workspace": {"read": ["folder-moi"], "write": []}}, view)
    assert widened.status_code == 422 and "folder-moi" in widened.text
    own = save({"google-workspace": {"read": scope["read"], "write": []}}, view)
    assert own.status_code == 201, own.text
    view = client.get(url, headers=headers(ADMIN_B)).json()
    assert view["connector_scopes"] == {"google-workspace": {"read": scope["read"], "write": [], "unrestricted": False}}
    assert view["scope_options"][0]["uses_default"] is False and view["scope_options"][0]["default"] == scope
    # Ghi mặc định vẫn chọn lại được (thuộc Template), và "Dùng mặc định" = bỏ mục của connector.
    assert view["scope_options"][0]["write_refs"] == scope["write"]
    back = save({}, view)
    assert back.status_code == 201, back.text
    view = client.get(url, headers=headers(ADMIN_B)).json()
    assert view["connector_scopes"] == {} and view["scope_options"][0]["uses_default"] is True
