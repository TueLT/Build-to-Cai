"""Tạo org mới từ Template khởi đầu bằng `npm run org:create` (Spec 089) trên PostgreSQL + HTTP thật.

Org vừa tạo chỉ có admin đầu tiên (role `org-admin`) và trợ lý quản trị; admin đăng nhập được ngay (email Google đã liên
kết), thấy trợ lý trong danh bạ và tự thêm agent mới bằng tool của trợ lý (không escalation). Spec 163: trợ lý có sẵn Drive
(`drive_*`, `unrestricted`). Spec 175: mục Google của danh mục test có hai chế độ; org mới theo mặc định Của từng người (Drive
của chính admin), org chọn Dùng chung thì dùng tài khoản Google của org. Không gọi model/network thật.

Từ Spec 087 giai đoạn 2, principals có khóa `(principal_id, org_id)`: nhiều org tạo từ Template khởi đầu cùng có agent
`admin-assistant`.
"""

import json

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.types import FinalOutcome, ToolCallOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, google_identities, principals, template_current
from template import cli
from tests.mcp_support import GOOGLE_TWO_MODES, link_fake_account, use_directory
from test_effect_routing import api, seed_template, worker_for  # noqa: F401  (fixture `api`)

ORG = "org-starter-flow"
ADMIN = "user-starter-admin"
EMAIL = "starter-admin@example.test"
ASSISTANT = "admin-assistant"


@pytest.fixture
def org_cli(engine, database_url, monkeypatch, tmp_path, google_fake_server):
    use_directory(monkeypatch, tmp_path, {"google-workspace": google_fake_server.url},
                  **{"google-workspace": GOOGLE_TWO_MODES})
    monkeypatch.setenv("CAI_DATABASE_URL", database_url)

    def run(*args: str) -> int:
        return cli.main(["create-org", *args])

    return run


class StarterModel:
    """Trợ lý tìm tài liệu trên Drive của admin (chưa liên kết Google) rồi trả lời; ghi lại context model nhận."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if not c.tool_results:
            return ToolCallOutcome(tool_id="drive_search", args={"query": "quy trình", "max_results": 3})
        codes = [result.error.message for result in c.tool_results if result.error]
        return FinalOutcome(summary=f"Chưa đọc được Drive ({', '.join(codes)}).")


def current_version(engine, org_id):
    with engine.connect() as conn:
        return conn.execute(select(template_current.c.version).where(template_current.c.org_id == org_id)).scalar_one_or_none()


def test_new_org_admin_has_the_assistant_and_can_build_from_scratch(api, engine, database_url, org_cli, capsys,  # noqa: F811
                                                                  monkeypatch):
    client, headers = api
    seed_template(engine, "_sample", "org-sample")
    assert org_cli("--org", ORG, "--name", "Tổ chức thử", "--admin", ADMIN, "--admin-name", "Quản trị thử",
                   "--admin-email", EMAIL.upper()) == 0
    assert f"Đã tạo org {ORG}" in capsys.readouterr().out
    assert current_version(engine, ORG) == 1
    with engine.connect() as conn:
        linked = conn.execute(select(google_identities).where(google_identities.c.email == EMAIL)).mappings().one()
        audit = conn.execute(select(audit_events).where(audit_events.c.org_id == ORG,
                                                        audit_events.c.event == "identity.google_linked")).mappings().one()
    assert (linked["org_id"], linked["principal_id"]) == (ORG, ADMIN)
    assert (audit["resource_id"], audit["actor_id"], audit["decision"]) == (ADMIN, "org-cli", "allow")

    me = client.get("/api/v1/auth/me", headers=headers(ADMIN))
    assert me.status_code == 200 and me.json()["org_id"] == ORG
    template = client.get("/api/v1/templates/current", headers=headers(ADMIN)).json()
    assert (template["template_id"], template["name"]) == ("starter-flow", "Tổ chức thử")
    agents = client.get("/api/v1/agents", headers=headers(ADMIN)).json()["items"]
    assert [(a["agent_id"], a["administers_template"], a["can_execute"]) for a in agents] == [(ASSISTANT, True, True)]
    assert client.get("/api/v1/admin/overview", headers=headers(ADMIN)).status_code == 200
    # Người org khác không thấy (không chạy được) trợ lý của org mới.
    other = client.get("/api/v1/agents", headers=headers("user-sample-admin")).json()["items"]
    assert ASSISTANT not in {a["agent_id"] for a in other}

    # Admin chat với trợ lý: org mới ở chế độ Của từng người (Spec 175) nên `drive_*` dùng tài khoản Google của chính admin;
    # admin chưa cho trợ lý dùng tài khoản riêng (Spec 164) thì tool không gọi server, trả user_consent_required (không
    # fallback tài khoản org) và run vẫn xong.
    StarterModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", StarterModel)
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ASSISTANT}, headers=headers(ADMIN))
    assert conversation.status_code == 201, conversation.text
    posted = client.post(f"/api/v1/conversations/{conversation.json()['conversation_id']}/messages", headers=headers(ADMIN),
                         json={"target_agent_id": ASSISTANT, "text": "Tổ chức của tôi vừa được tạo. Giúp tôi dựng Template."})
    assert posted.status_code == 202, posted.text
    with postgres_checkpointer(database_url) as cp:
        processed = worker_for(engine, cp, ORG).poll_once()
    assert processed.status == "succeeded", processed
    first, last = StarterModel.contexts[0], StarterModel.contexts[-1]
    # `tools` của context là tool connector (built-in quản trị đi theo protocol; `administers_template` ở trên đã kiểm).
    # Spec 163/175: một họ tool đọc Drive (tool ghi drive_create_file là effect, không nằm trong `tools`).
    assert {tool.tool_id for tool in first.tools} == {"drive_search", "drive_list", "drive_read", "drive_export_text"}
    (failed,) = [result for result in last.tool_results if result.error]
    assert failed.error.code == "user_consent_required"
    assert (failed.connection_needed.reason, failed.connection_needed.agent_id) == ("consent", ASSISTANT)

    # Chạy lại: không bao giờ seed đè Template admin đã dựng; `--skip-existing` (dev:all) thoát 0.
    assert org_cli("--org", ORG, "--admin", ADMIN, "--admin-name", "Quản trị thử") == 1
    assert "đã có Template" in capsys.readouterr().err
    assert org_cli("--org", ORG, "--admin", ADMIN, "--admin-name", "Quản trị thử", "--skip-existing") == 0
    assert current_version(engine, ORG) == 1

    # Admin tự thêm agent đầu tiên của org bằng tool trợ lý đang giữ (cùng kiểm không tăng quyền mà `template_update` dùng).
    created = client.post("/api/v1/agents", headers=headers(ADMIN), json={
        "expected_template_version": 1, "member_id": "starter-flow-sales", "display_name": "Trợ lý bán hàng",
        "position": "Trả lời câu hỏi về sản phẩm", "responsibilities": "", "supervisor_role": "org-admin",
        "instructions": "Đọc tài liệu sản phẩm trên Drive của người hỏi rồi trả lời ngắn.",
        "tools": ["drive_search", "drive_read", "files_read"], "delegates": [], "effects": [],
        "reports_to": None})
    assert created.status_code == 201, created.text
    agents = client.get("/api/v1/agents", headers=headers(ADMIN)).json()["items"]
    assert {a["agent_id"]: a["administers_template"] for a in agents} == {ASSISTANT: True, "starter-flow-sales": False}

    # Spec 090: trợ lý tạo agent bằng file agent trong một đề xuất (người giám sát = admin), một version.
    from task_services.template_update import apply_update, read_file

    services = client.app.state.services
    assert "- agents/starter-flow-sales.yaml" in read_file(services, ADMIN, None)
    fields = {"edits": json.dumps([{"path": "agents/starter-flow-support.yaml", "create": (
        "member_id: starter-flow-support\ndisplay_name: Trợ lý hỗ trợ\nposition: Hỗ trợ khách\n"
        "supervisor_role: org-admin\ninstructions: Trả lời ngắn.\ntools: [files_read]\n")}]), "note": "Thêm trợ lý hỗ trợ"}
    receipt = apply_update(services, ADMIN, fields, idempotency_key="starter-flow-support", base_version=2)
    assert receipt["agents_created"] == ["starter-flow-support"] and current_version(engine, ORG) == 3
    assert "principal_id: " + ADMIN in read_file(services, ADMIN, "people.yaml")


class OrgDriveModel:
    """Trợ lý tìm trên Drive của tổ chức (`drive_search`) rồi trả lời; ghi lại context model nhận."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if not c.tool_results:
            return ToolCallOutcome(tool_id="drive_search", args={"query": "máy in", "max_results": 3})
        return FinalOutcome(summary="Đã tìm trên Drive của tổ chức.")


DRIVE_ORG, DRIVE_ADMIN = "org-starter-drive", "user-starter-drive-admin"


def ask_assistant(client, headers, engine, database_url, text):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ASSISTANT}, headers=headers(DRIVE_ADMIN))
    assert conversation.status_code == 201, conversation.text
    posted = client.post(f"/api/v1/conversations/{conversation.json()['conversation_id']}/messages",
                         headers=headers(DRIVE_ADMIN), json={"target_agent_id": ASSISTANT, "text": text})
    assert posted.status_code == 202, posted.text
    with postgres_checkpointer(database_url) as cp:
        processed = worker_for(engine, cp, DRIVE_ORG).poll_once()
    assert processed.status == "succeeded", processed
    return OrgDriveModel.contexts[-1].tool_results[-1]


def test_assistant_reads_the_org_drive_and_keeps_it_when_another_agent_is_scoped(  # noqa: F811
        api, engine, database_url, org_cli, google_fake_server, monkeypatch):
    """Spec 163 §1–§2 ở chế độ Dùng chung (Spec 175, admin chọn): chưa kết nối tài khoản org → lời gọi báo cần kết nối (thẻ
    Kết nối); kết nối xong trợ lý đọc được. Admin giới hạn thư mục cho một agent khác: trợ lý (`unrestricted`) vẫn đọc,
    agent dùng Drive mà không khai bị chặn."""
    client, headers = api
    assert org_cli("--org", DRIVE_ORG, "--name", "Tổ chức Drive", "--admin", DRIVE_ADMIN, "--admin-name", "Quản trị Drive",
                   "--admin-email", "starter-drive-admin@example.test") == 0
    shared = client.put("/api/v1/connectors/google-workspace/account-mode",
                        headers=headers(DRIVE_ADMIN) | {"Idempotency-Key": "starter-drive-shared"},
                        json={"mode": "shared", "expected_version": 0})
    assert shared.status_code == 200, shared.text
    OrgDriveModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", OrgDriveModel)
    first = ask_assistant(client, headers, engine, database_url, "Tìm quy trình máy in trên Drive công ty.")
    assert first.status == "error" and "not_connected" in first.error.message
    assert first.connection_needed is not None and first.connection_needed.account == "org"

    assert link_fake_account(google_fake_server, DRIVE_ORG).status_code == 303
    found = ask_assistant(client, headers, engine, database_url, "Tìm lại quy trình máy in.")
    assert found.status == "ok", found.error
    assert "máy in" in json.dumps([e.model_dump(mode="json") for e in found.evidence], ensure_ascii=False).lower()

    # Admin (qua trợ lý) tạo agent đọc một thư mục và một agent dùng Drive mà quên khai phạm vi.
    from task_services.template_update import apply_update

    agent = ("member_id: {id}\ndisplay_name: {id}\nposition: Đọc tài liệu\nsupervisor_role: org-admin\n"
             "instructions: Trả lời ngắn.\ntools: [drive_search]\n")
    fields = {"edits": json.dumps([
        {"path": "agents/drive-scoped.yaml", "create": agent.format(id="drive-scoped") + (
            "connector_scopes:\n  google-workspace: {read: [fake-folder-gsm]}\n")},
        {"path": "agents/drive-forgot.yaml", "create": agent.format(id="drive-forgot")}]), "note": "Hai agent đọc Drive"}
    receipt = apply_update(client.app.state.services, DRIVE_ADMIN, fields, idempotency_key="drive-agents",
                           base_version=current_version(engine, DRIVE_ORG))
    assert sorted(receipt["agents_created"]) == ["drive-forgot", "drive-scoped"]
    again = ask_assistant(client, headers, engine, database_url, "Tìm quy trình máy in lần nữa.")
    assert again.status == "ok", again.error
    from integrations.mcp_client import directory_entry
    from integrations.tool_scopes import ScopeDenied, effective_scope
    from template.connectors import McpParams
    from template.repository import current_pin, load_template

    with engine.connect() as conn:
        template = load_template(conn, DRIVE_ORG, current_pin(conn, DRIVE_ORG).version)
    params = McpParams.model_validate(next(t for t in template.tools if t.tool_id == "drive_search").params)
    with pytest.raises(ScopeDenied) as denied:
        effective_scope(template, "drive-forgot", params, directory_entry(params))
    assert denied.value.code == "scope_required"
    assert effective_scope(template, ASSISTANT, params, directory_entry(params)).values is None


def test_email_owned_by_someone_else_creates_nothing(engine, org_cli, capsys):
    seed_template(engine, "_sample", "org-sample")
    with engine.begin() as conn:
        conn.execute(google_identities.delete().where(google_identities.c.principal_id == "user-sample-admin"))
        conn.execute(google_identities.insert().values(org_id="org-sample", principal_id="user-sample-admin",
                                                       email="taken@example.test", updated_by="test"))
    assert org_cli("--org", "org-email-taken", "--admin", "user-taken", "--admin-name", "Người thử",
                   "--admin-email", "taken@example.test") == 1
    assert "đã được gán cho user-sample-admin (org org-sample)" in capsys.readouterr().err
    assert current_version(engine, "org-email-taken") is None


def test_people_file_needs_an_org_admin(engine, org_cli, tmp_path, capsys):
    people = tmp_path / "people.yaml"
    people.write_text("people:\n  - principal_id: user-plain\n    display_name: Người thường\n    org_id: org-no-admin\n"
                      "    role_ids: []\n", encoding="utf-8")
    assert org_cli("--org", "org-no-admin", "--people", str(people)) == 1
    assert "không có người nào của org-no-admin giữ role org-admin" in capsys.readouterr().err
    assert current_version(engine, "org-no-admin") is None
    assert org_cli("--org", "org-no-admin") == 1
    assert "Cần --admin và --admin-name" in capsys.readouterr().err


def test_two_orgs_from_the_starter_template_each_have_the_assistant(engine, org_cli):
    """Spec 087 §7: id agent không còn là danh tính toàn cục, nên org thứ hai từ Template khởi đầu không còn bị từ chối."""
    for suffix in ("a", "b"):
        assert org_cli("--org", f"org-starter-two-{suffix}", "--admin", f"user-starter-two-{suffix}",
                       "--admin-name", "Admin thử") == 0
    with engine.connect() as conn:
        orgs = conn.execute(select(principals.c.org_id).where(principals.c.principal_id == ASSISTANT)).scalars().all()
    assert {"org-starter-two-a", "org-starter-two-b"} <= set(orgs)
