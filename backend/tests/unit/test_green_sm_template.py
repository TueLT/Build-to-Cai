"""Template green_sm_fleet (Green SM Fleet Intelligence, mock data): validate + discover qua MCP server fleet-db thật.

Kiểm cấu hình theo spec v3 §1.3, §7.2, mặc định D07 và Spec 028 §4: mỗi agent chỉ bind tool export/describe của miền
mình (+ dùng chung cho A02–A04) và code_sandbox, A01 không có tool xuất dữ liệu, export dùng `result: file`, A01 chỉ giao
việc cho A02–A04, cô lập corpus (từ điển dữ liệu theo miền), model theo vai trò, effect/trigger (06:05/14:05/22:05),
quyền sinh ra từ role; prompt/skill không cài sẵn kịch bản hay kết luận (mã kịch bản, mã xe/điểm cụ thể). Server chạy
không có DB (validate/discover chỉ cần tools/list).
"""

import json
import re

import pytest

from governance.auth.actions import Action
from template.loader import load_template_dir, template_digest
from template.people import bind_people, load_people_file
from template.policy import Member, build_template_policy
from tests.fleet_support import FLEET_TEMPLATE, REPO, fleet_db_session

PEOPLE = REPO / "configs" / "environments" / "local" / "people.yaml"
A01, A02, A03, A04, A05 = ("gsm-quan-ly-doi-xe", "gsm-tinh-trang-xe", "gsm-ha-tang-sac", "gsm-nhu-cau-khu-vuc",
                           "gsm-noti-bot")
MANAGER, DIRECTOR, ADMIN, NO_ROLE = "user-fleet-manager", "user-fleet-director", "user-fleet-admin", "user-fleet-no-role"
SHARED = {"describe_shared", "export_shared"}
TOOLS = {
    A01: {"code_sandbox"},
    A02: {"describe_tinh_trang_xe", "export_tinh_trang_xe", "code_sandbox"} | SHARED,
    A03: {"describe_ha_tang_sac", "export_ha_tang_sac", "code_sandbox"} | SHARED,
    A04: {"describe_nhu_cau_khu_vuc", "export_nhu_cau_khu_vuc", "code_sandbox"} | SHARED,
    A05: {"export_kpi", "code_sandbox"},
}
MCP_TOOLS = set().union(*TOOLS.values()) - {"code_sandbox"}


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    with fleet_db_session(tmp_path_factory.mktemp("gsm-template")) as server:
        template = load_template_dir(FLEET_TEMPLATE)
        yield template, server


def agents(template):
    return {agent.member_id: agent for agent in template.agents}


def test_template_validates_with_discovered_fleet_db_tools(loaded):
    template, server = loaded
    assert (template.template_id, template.org_id, template.format_version) == ("green_sm_fleet", "org-green-sm", 2)
    manifests = {m.tool_id: m for m in template.tool_manifests}
    assert set(manifests) == MCP_TOOLS
    assert {m.server_origin for m in manifests.values()} == {server.origin}
    assert all(m.annotations.get("readOnlyHint") is True for m in manifests.values())
    bindings = {tool.tool_id: tool for tool in template.tools}
    # Export lưu thành file của run cho sandbox; describe vào context.
    assert {tool_id for tool_id, tool in bindings.items() if tool.result == "file"} == {
        tool_id for tool_id in MCP_TOOLS if tool_id.startswith("export_")}
    assert all(bindings[tool_id].params["server_ref"] == "directory:fleet-db" for tool_id in MCP_TOOLS)
    # inputSchema phẳng: export nhận filters là chuỗi JSON.
    schema = manifests["export_tinh_trang_xe"].input_schema
    assert schema["required"] == ["view"] and schema["properties"]["filters"]["type"] == "string"
    assert template_digest(template) == template_digest(load_template_dir(FLEET_TEMPLATE))


def test_each_agent_binds_only_its_own_tools_and_a01_delegates_only_to_specialists(loaded):
    members = agents(loaded[0])
    assert {agent_id: set(agent.tools) for agent_id, agent in members.items()} == TOOLS
    assert set(members[A01].delegates) == {A02, A03, A04}
    assert all(not members[agent_id].delegates for agent_id in (A02, A03, A04, A05))
    assert members[A05].reports_to is None  # không có cạnh A05 → A01
    assert {members[agent_id].reports_to for agent_id in (A02, A03, A04)} == {A01}


def test_corpus_isolation_follows_folder_ownership(loaded):
    members = agents(loaded[0])
    shared = {"dinh-nghia-trang-thai-xe", "dinh-nghia-kpi"}
    assert set(members[A01].corpora) == shared | {"tham-so-mo-phong"}
    assert set(members[A02].corpora) == shared | {"quy-tac-phap-ly", "quy-dinh-khai-thac", "tu-dien-tinh-trang-xe",
                                                  "tu-dien-dung-chung"}
    assert set(members[A03].corpora) == shared | {"quy-dinh-tram-sac", "tu-dien-ha-tang-sac", "tu-dien-dung-chung"}
    assert set(members[A04].corpora) == shared | {"tu-dien-nhu-cau-khu-vuc", "tu-dien-dung-chung"}
    assert members[A05].corpora == ("tu-dien-kpi",)
    specialist = {"quy-tac-phap-ly", "quy-dinh-khai-thac", "quy-dinh-tram-sac", "tu-dien-tinh-trang-xe",
                  "tu-dien-ha-tang-sac", "tu-dien-nhu-cau-khu-vuc", "tu-dien-kpi"}
    assert not specialist & set(members[A01].corpora)


def test_models_are_separate_per_role_and_switchable_in_catalog(loaded):
    members = agents(loaded[0])
    assert members[A01].model_ref == "model-gsm-orchestrator"
    assert {members[agent_id].model_ref for agent_id in (A02, A03, A04)} == {"model-gsm-specialist"}
    assert members[A05].model_ref == "model-gsm-notify"
    catalog = json.loads((REPO / "configs" / "models.json").read_text(encoding="utf-8"))["models"]
    assert catalog["model-gsm-orchestrator"]["model"] == "gpt-5.6-terra"
    assert catalog["model-gsm-specialist"]["model"] == catalog["model-gsm-notify"]["model"] == "gpt-5.6-luna"


def test_effects_skills_and_shift_start_triggers(loaded):
    template = loaded[0]
    members = agents(template)
    assert members[A05].effects == ("canh_bao_doi_xe",) and members[A01].effects == ("trinh_phuong_an",)
    assert {effect.effect_type: effect.recipient_role for effect in template.effects} == {
        "canh_bao_doi_xe": "quan-ly-doi-xe", "trinh_phuong_an": "quan-ly-doi-xe"}
    assert all(effect.requires_approval for effect in template.effects)
    assert set(members[A01].skills) == {"phan-tich-nguyen-nhan", "lap-lich-bao-duong"}
    assert {agent_id: members[agent_id].skills for agent_id in (A02, A03, A04, A05)} == {
        A02: ("chi-so-tinh-trang-xe",), A03: ("chi-so-ha-tang-sac",), A04: ("chi-so-nhu-cau",),
        A05: ("danh-gia-canh-bao",)}
    # Trigger A05 5 phút sau job KPI (06:00/14:00/22:00).
    assert sorted((t.schedule, t.target, t.timezone) for t in template.triggers) == [
        ("06:05", A05, "Asia/Ho_Chi_Minh"), ("14:05", A05, "Asia/Ho_Chi_Minh"), ("22:05", A05, "Asia/Ho_Chi_Minh")]
    assert template.rules.investigate_gate is False


def test_default_roles_d07(loaded):
    template = loaded[0]
    profiles = bind_people(load_people_file(PEOPLE), template)
    assert {p.principal_id: p.role_ids for p in profiles if p.kind == "user"} == {
        DIRECTOR: ("giam-doc-van-hanh",), MANAGER: ("quan-ly-doi-xe",), ADMIN: ("org-admin",), NO_ROLE: (),
        # Principal hệ thống của Telegram gateway cho org này (Spec 027, một bot một org).
        "user-telegram-gateway-fleet": ("org-admin",)}
    assert {p.principal_id: p.supervisor_principal_id for p in profiles if p.kind == "agent"} == {
        agent_id: MANAGER for agent_id in TOOLS}
    policy = build_template_policy(template, template_digest=template_digest(template), members=[
        Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles])

    def has(principal, action, resource):
        return any(g.principal_id == principal and g.action is action and g.resource_id == resource
                   for g in policy.grants)

    for agent_id in TOOLS:
        assert has(MANAGER, Action.AGENT_EXECUTE, agent_id) and has(MANAGER, Action.AGENT_CONFIGURE, agent_id)
        assert has(ADMIN, Action.AGENT_EXECUTE, agent_id)
        assert has(DIRECTOR, Action.AGENT_READ, agent_id) and not has(DIRECTOR, Action.AGENT_CONFIGURE, agent_id)
        assert not any(g.principal_id == NO_ROLE for g in policy.grants if g.resource_id == agent_id)
    assert not has(DIRECTOR, Action.AGENT_EXECUTE, A05)  # A05 chạy theo routine của người giám sát
    # Quyền dùng tool sinh từ agent.execute (Spec 016), không khai theo role.
    assert has(MANAGER, Action.TOOL_EXECUTE, "export_tinh_trang_xe") and has(DIRECTOR, Action.TOOL_EXECUTE, "export_kpi") is False
    assert has(DIRECTOR, Action.TOOL_EXECUTE, "export_nhu_cau_khu_vuc") and has(MANAGER, Action.TOOL_EXECUTE, "export_kpi")
    assert has(MANAGER, Action.SOURCE_READ, "code_sandbox")
    assert not any(g.principal_id == NO_ROLE and g.action is Action.TOOL_EXECUTE for g in policy.grants)
    assert has(MANAGER, Action.TASK_CREATE, MANAGER)  # effect tới role quan-ly-doi-xe
    assert has(MANAGER, Action.KNOWLEDGE_RETRIEVE, "quy-tac-phap-ly")


def test_prompts_and_skills_do_not_script_scenarios(loaded):
    template = loaded[0]
    texts = [agent.instructions + agent.responsibilities for agent in template.agents]
    texts += [skill.prompt_text for skill in template.skills] + [t.task_content for t in template.triggers]
    for text in texts:
        assert not re.search(r"\bK[1-4]\b", text), text[:80]           # không nhắc mã kịch bản
        assert not re.search(r"\b(V\d{3}|D0\d|ST0\d|X0\d|KV0\d)\b", text), text[:80]  # không mã xe/điểm/trạm cụ thể
        # Không cài sẵn kết luận (tên KPI so_xe_cho_phu_tung trong bảng quy tắc cảnh báo là định danh, không phải kết luận).
        assert not re.search(r"(?<!so_xe_)cho_phu_tung", text) and "thiếu tài xế" not in text
