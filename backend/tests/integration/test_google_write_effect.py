"""Tool ghi Google qua effect trên PostgreSQL + HTTP + runner thật + MCP server Google chế độ fake (Spec 023).

Template ví dụ = `_sample_b` + binding `sheet_log_append` (tier W, `directory:google-workspace`, remote
`sheets_append_values`) + effect `log_ticket_action` (`kind: tool`) cho kb-researcher (`GOOGLE_WRITE_*` bên dưới, cùng
hình dạng ví dụ trong docs/guides/template-guide.md). Luồng: requester chat với kb-researcher → agent đề xuất thêm một
dòng vào Sheets tổng hợp → người duyệt thấy connector/tool/đối số → platform gọi tool đúng một lần (idempotency key =
effect_key) → receipt → agent nhận kết quả. Kết nối Google chỉ có scope đọc → effect thất bại có cấu trúc
(`insufficient_scope`), không ghi; trang Kết nối báo cần kết nối lại để ghi. Model scripted; dữ liệu tổng hợp; không
gọi Google.
"""

import json
import shutil

import pytest
from sqlalchemy import func, select, update

from harness.coordination import runner
from harness.runtime.types import EffectPayload, FinalOutcome, HumanRequestOutcome, ProposalDraft
from integrations.mcp_client import IDEMPOTENCY_META_KEY, McpSettings, call_tool, resolve_server, result_text
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import effects, template_current, turn_requests
from template.connectors import McpParams
from template.loader import load_template_dir
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_HEAD, KB_RESEARCHER, ORG_B, PEOPLE, REPO, api, approve, seed_template, start_chat, worker_for,
)
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server

EFFECT, TOOL, SHEET = "log_ticket_action", "sheet_log_append", "fake-sheet-nhat-ky-xu-ly"
ROW = [["TCK-1002", "dong_ticket", "Đã đóng sau khi duyệt (tổng hợp)"]]
ADMIN_B = "user-b-admin"
backend_module = load_google_server().sys.modules["google_backend"]

# Ví dụ khai báo tool ghi Google trong Template (thêm vào `_sample_b` cho test; không đổi file của `_sample_b`).
GOOGLE_WRITE_TOOL = """
  - tool_id: sheet_log_append
    description: Thêm dòng vào bảng nhật ký xử lý ticket trên Google Sheets (tool ghi; chỉ chạy qua effect đã duyệt)
    connector: mcp
    params:
      server_ref: directory:google-workspace
      auth_ref: env:CAI_GOOGLE_MCP_SHARED_TOKEN
      remote_tool: sheets_append_values
      risk_tier: W
"""
GOOGLE_WRITE_EFFECT = """
  - effect_type: log_ticket_action
    kind: tool
    tool: sheet_log_append
    requires_approval: true
    description: Ghi một dòng vào nhật ký xử lý ticket trên Google Sheets sau khi người duyệt đồng ý
"""


def google_write_template(tmp_path):
    directory = tmp_path / "_sample_b_google_write"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_b", directory)
    with open(directory / "tools.yaml", "a", encoding="utf-8") as tools:
        tools.write(GOOGLE_WRITE_TOOL)
    with open(directory / "effects.yaml", "a", encoding="utf-8") as effects_file:
        effects_file.write(GOOGLE_WRITE_EFFECT)
    agent = directory / "agents" / "kb-researcher.yaml"
    text = agent.read_text(encoding="utf-8")
    assert "effects: [update_ticket_status]" in text
    agent.write_text(text.replace("effects: [update_ticket_status]", f"effects: [update_ticket_status, {EFFECT}]"),
                     encoding="utf-8")
    return load_template_dir(directory)


class SheetModel:
    """kb-researcher đề xuất ghi nhật ký vào Sheets; có kết quả tool thì trả lời."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.tool_results:
            result = c.tool_results[-1]
            detail = result.error.message if result.error else "ok"
            return FinalOutcome(summary=f"Kết quả ghi nhật ký: {result.status} ({detail}).")
        return HumanRequestOutcome(wait_reason="approval", proposal=ProposalDraft(
            action=EFFECT, recipient_ref=f"tool:{TOOL}", payload=EffectPayload(
                title="Ghi nhật ký đóng ticket TCK-1002", summary="Ghi lại việc đóng ticket (tổng hợp).",
                fields={"spreadsheet_id": SHEET, "range": "Nhật ký!A:C",
                        "values": json.dumps(ROW, ensure_ascii=False)})))


@pytest.fixture
def flow(api, engine, database_url, monkeypatch, tmp_path, google_fake_server):
    client, headers = api
    fake = google_fake_server.workspace
    fake.data.reset()
    fake.fake_client.granted_scopes = (*backend_module.SCOPES, *backend_module.WRITE_SCOPES)
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    template = google_write_template(tmp_path)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG_B)).first()
        before = conn.execute(select(func.coalesce(func.max(turn_requests.c.created_seq), 0))).scalar_one()
    TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                               force_new_version=seeded is not None)
    SheetModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", SheetModel)
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B), fake
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.created_seq > before,
                                                 turn_requests.c.status == "failed").values(status="cancelled"))
    fake.data.reset()
    fake.fake_client.granted_scopes = (*backend_module.SCOPES, *backend_module.WRITE_SCOPES)
    fake.accounts.disconnect(ORG_B)
    seed_template(engine, "_sample_b", ORG_B)


def to_approval(client, headers, worker):
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "Ghi nhật ký đóng ticket TCK-1002 vào Sheets.")
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(DESK_HEAD)).json()
    assert run["wait_reason"] == "approval", run
    return run


def effect_row(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(effects).where(effects.c.run_id == run_id)).mappings().one_or_none()


def sheet_rows(fake):
    return fake.data.values(SHEET, "Nhật ký")


def test_approved_google_append_runs_once_with_receipt(flow, engine, google_fake_server):
    client, headers, worker, fake = flow
    run = to_approval(client, headers, worker)
    first = SheetModel.contexts[0]
    assert TOOL not in [t.tool_id for t in first.tools]  # tool ghi không gọi trực tiếp được
    (option,) = [e for e in first.effects if e.effect_type == EFFECT]
    assert (option.kind, option.tool_id, option.risk_tier) == ("tool", TOOL, "W")
    assert option.payload_schema["required"] == ["spreadsheet_id", "range", "values"]
    assert fake.data.write_count() == 0

    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_HEAD)).json()
    tool = view["tool_effect"]
    assert (tool["connector_id"], tool["remote_tool"], tool["risk_tier"]) == (
        "google-workspace", "sheets_append_values", "W")
    assert tool["server_origin"] == google_fake_server.origin
    assert view["canonical_payload"]["fields"]["values"] == json.dumps(ROW, ensure_ascii=False)

    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done
    row = effect_row(engine, run["run_id"])
    assert row["status"] == "succeeded"
    assert fake.data.write_count(SHEET) == 1 and sheet_rows(fake)[-1] == ROW[0]
    receipt = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect", params={"revision": 1},
                         headers=headers(DESK_HEAD)).json()
    assert (receipt["status"], receipt["tool_ref"], receipt["result_status"]) == ("succeeded", TOOL, "ok")
    last = SheetModel.contexts[-1]
    assert [r.status for r in last.tool_results] == ["ok"]
    assert "Nhật ký!A3:C3" in last.tool_results[0].evidence[0].excerpt

    # Server nhớ effect_key: một lời gọi lặp lại (ví dụ platform gửi lại) trả kết quả cũ, không ghi lần hai.
    target = resolve_server(McpParams(server_ref="directory:google-workspace", remote_tool="sheets_append_values",
                                      risk_tier="W", auth_ref=f"env:{GOOGLE_TOKEN_ENV}"), org_id=ORG_B)
    repeat = call_tool(target, McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000),
                       "sheets_append_values", view["canonical_payload"]["fields"],
                       meta={IDEMPOTENCY_META_KEY: row["effect_key"]})
    assert not repeat.is_error and json.loads(result_text(repeat)[0])["replayed"] is True
    assert fake.data.write_count(SHEET) == 1
    assert worker.resume_decided_runs() == []


def test_read_only_connection_fails_effect_without_writing(flow, engine, google_fake_server):
    """Org kết nối trước Spec 023 (chỉ scope đọc): effect thất bại có cấu trúc, agent được báo, trang Kết nối nhắc kết
    nối lại để ghi; tool đọc vẫn chạy."""
    client, headers, worker, fake = flow
    fake.fake_client.granted_scopes = backend_module.SCOPES
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    google = next(item for item in listing["items"] if item["connector_id"] == "google-workspace")
    assert google["allow_write"] is True and google["enabled"] is True
    assert (google["account"]["status"], google["account"]["write_access"]) == ("connected", False)
    assert [t["risk_tier"] for t in google["tools"]] == ["W"] and google["tools"][0]["bound_effects"] == [EFFECT]

    run = to_approval(client, headers, worker)
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done  # run không chết: agent được báo lỗi
    row = effect_row(engine, run["run_id"])
    assert (row["status"], row["failure_code"]) == ("failed", "tool_error")
    error = SheetModel.contexts[-1].tool_results[-1].error
    assert error.code == "tool_error" and "insufficient_scope" in error.message
    assert fake.data.write_count() == 0
    # Đọc vẫn được với kết nối cũ.
    read = call_tool(resolve_server(McpParams(server_ref="directory:google-workspace", remote_tool="sheets_read",
                                              risk_tier="RX", auth_ref=f"env:{GOOGLE_TOKEN_ENV}"), org_id=ORG_B),
                     McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000),
                     "sheets_read", {"spreadsheet_id": SHEET, "range": "Nhật ký"})
    assert not read.is_error
