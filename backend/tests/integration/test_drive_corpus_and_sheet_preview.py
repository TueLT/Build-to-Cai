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
"""

import json
import shutil

import pytest
from sqlalchemy import func, select, update

from harness.coordination import runner
from harness.runtime.types import EffectPayload, FinalOutcome, HumanRequestOutcome, ProposalDraft, ToolCallOutcome
from integrations.source_registry import TemplateSources
from persistence.checkpoint import postgres_checkpointer
from persistence.run_configs import load_snapshot
from persistence.schema import audit_events, corpus_states, effects, template_current, turn_requests
from template.effects import pinned_template
from template.loader import load_template_dir
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_HEAD, KB_RESEARCHER, ORG_B, PEOPLE, REPO, api, approve, seed_template, start_chat, worker_for,
)
from tests.mcp_support import link_fake_account, load_google_server

ADMIN_B = "user-b-admin"
CORPUS = "tai-lieu-xe"
FOLDER_ENV = "CAI_TEST_DRIVE_FOLDER_XE"
XE_FOLDER = "fake-folder-gsm-tinh-trang-xe"
DOC = "fake-doc-gsm-quy-dinh-khai-thac"
SHEET = "fake-sheet-gsm-ke-hoach"
EFFECT, WRITE_TOOL, READ_TOOL = "sua_ke_hoach", "ke_hoach_ghi_o", "tai_lieu_doc"
backend_module = load_google_server().sys.modules["google_backend"]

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
    params: {{server_ref: "directory:google-workspace", remote_tool: sheets_update_values,
             auth_ref: "env:CAI_GOOGLE_MCP_SHARED_TOKEN", risk_tier: X, allowed_folders: ["env:{FOLDER_ENV}"]}}
"""
EFFECT_YAML = f"""
  - effect_type: {EFFECT}
    kind: tool
    tool: {WRITE_TOOL}
    requires_approval: true
    description: Sửa ô Sheet kế hoạch bảo dưỡng sau khi người duyệt đồng ý
"""


def drive_template(tmp_path):
    directory = tmp_path / "_sample_b_drive"
    shutil.copytree(REPO / "templates" / "_sample_b", directory)
    for name, extra in (("corpora.yaml", CORPUS_YAML), ("tools.yaml", TOOLS_YAML), ("effects.yaml", EFFECT_YAML)):
        with open(directory / name, "a", encoding="utf-8") as handle:
            handle.write(extra)
    agent = directory / "agents" / "kb-researcher.yaml"
    text = agent.read_text(encoding="utf-8")
    for old, new in (("tools: [retrieve_evidence, ticket_lookup]", f"tools: [retrieve_evidence, ticket_lookup, {READ_TOOL}]"),
                     ("corpora: [service-handbook, service-glossary]", f"corpora: [service-handbook, service-glossary, {CORPUS}]"),
                     ("effects: [update_ticket_status]", f"effects: [update_ticket_status, {EFFECT}]")):
        assert old in text
        text = text.replace(old, new)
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
def flow(api, engine, database_url, monkeypatch, tmp_path, google_fake_server):
    client, headers = api
    fake = google_fake_server.workspace
    fake.data.reset()
    fake.fake_client.granted_scopes = (*backend_module.SCOPES, *backend_module.WRITE_SCOPES)
    fake.accounts.disconnect(ORG_B)
    monkeypatch.setenv(FOLDER_ENV, XE_FOLDER)
    template = drive_template(tmp_path)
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
    fake.accounts.disconnect(ORG_B)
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
