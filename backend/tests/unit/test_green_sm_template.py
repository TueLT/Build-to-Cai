"""Template green_sm_fleet (Green SM Fleet Intelligence, mock data): validate + discover qua MCP server fleet-db thật và
MCP server Google chế độ fake của phiên test (Spec 032: tài liệu/Sheet trên Drive, Template chỉ chứa cấu hình).

Kiểm cấu hình theo spec v3 §1.3, §7.2, mặc định D07 và Spec 028 §4: mỗi agent chỉ bind tool export/describe của miền
mình và sandbox_run, A01 không có tool xuất dữ liệu (chỉ fleet_get_dashboard: JSON dashboard dựng sẵn, vào context),
export dùng `result: file`, A01 chỉ giao
việc cho A02–A04, cô lập corpus (từ điển dữ liệu theo miền), model theo vai trò, effect/trigger (06:05/14:05/22:05),
quyền sinh ra từ role; prompt/skill không cài sẵn kịch bản hay kết luận (mã kịch bản, mã xe/điểm cụ thể). Server chạy
không có DB (validate/discover chỉ cần tools/list).
"""

import json
import os
import re

import pytest

from governance.auth.actions import Action
from integrations.mcp_client import ALLOWED_FOLDERS_HEADER, directory_entry
from integrations.tool_scopes import ScopeDenied, effective_scope
from template.connectors import McpParams
from template.effects import approval_route, template_effect
from template.validate import template_warnings
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.policy import Member, build_template_policy
from tests.fleet_support import FLEET_TEMPLATE, REPO, fleet_db_session, fleet_people

# Người của org-green-sm: people-green-sm.yaml (org gốc) + role GSM trong space (spaces-green-sm.yaml) qua fleet_people();
# people.yaml dùng chung chỉ chứa người mẫu không kịch bản.
A01, A02, A03, A04, A05 = ("gsm-quan-ly-doi-xe", "gsm-tinh-trang-xe", "gsm-ha-tang-sac", "gsm-nhu-cau-khu-vuc",
                           "gsm-noti-bot")
# Spec 057 (sửa 05/10: bỏ agent "Lịch họp", A01 đặt lịch họp trực tiếp) — tài khoản Google cá nhân của requester
# (connector google-personal) + calendar_find_free_slots.
MEETING = A01
# Spec 063: tool_id `calendar_*` (tên ở server giữ họ `personal_calendar_*`); effect `kind: tool` mang đúng tool_id.
PERSONAL_READS = {"calendar_list_events"}
PERSONAL_WRITES = {"calendar_create_event": "calendar_create_event", "calendar_update_event": "calendar_update_event",
                   "calendar_delete_event": "calendar_delete_event"}
PERSONAL_REMOTE = {tool: f"personal_{tool}" for tool in (*PERSONAL_READS, *PERSONAL_WRITES)}
MANAGER, DIRECTOR, ADMIN = "user-fleet-manager", "user-fleet-director", "user-fleet-admin"
# Người không có role chỉ dựng trong test (people file của org không còn tài khoản kiểm thử không role): kiểm
# "không role → không có quyền" của Template thật mà không thêm người giả vào people-green-sm.yaml.
NO_ROLE = "user-test-no-role"
# Spec 063: tool_id `sheets_read` (tên ở server giữ `sheets_read_rendered` vì server đã có `sheets_read` giá trị thô).
DRIVE_READS = ("drive_search", "drive_list", "drive_read", "sheets_describe", "sheets_read")
DRIVE_REMOTE = {"sheets_read": "sheets_read_rendered"}
DRIVE_WRITES = {"sheets_update_cells": "sheets_update_cells", "sheets_append_rows": "sheets_append_rows",
                "sheets_insert_rows": "sheets_insert_rows", "sheets_delete_rows": "sheets_delete_rows",
                "sheets_format_cells": "sheets_format_cells", "sheets_set_note": "sheets_set_note"}
WRITERS = (A01, A02, A03, A04)


def drive(agent_id: str) -> set[str]:
    """Spec 039: mọi agent dùng chung một bộ tool Drive (khai một lần); thư mục theo `connector_scopes` của agent."""
    return set(DRIVE_READS)


FLEET_TOOLS = {
    # Spec 062 (sửa đổi 10/10/2026): A01 lập kế hoạch bằng built-in `plan_update` (+ skill planning-work).
    # Spec 067 §2, Spec 068 §8.2: A01 tự lấy JSON dashboard dựng sẵn (miền kpi) — không giao việc cho dashboard.
    # Workspace Intelligent UI (PR #157, Spec 068): A01 dựng artifact HTML bằng built-in `artifact_render`.
    A01: {"plan_update", "sandbox_run", "files_list", "files_read", "files_save", "artifact_render", "fleet_get_dashboard"},
    # Spec 035: danh mục ổn định (geo, calendar…) là Sheet trên Drive — không còn miền `shared` của fleet-db.
    A02: {"fleet_describe_vehicles", "fleet_export_vehicles", "sandbox_run", "files_list", "files_read", "files_save"},
    A03: {"fleet_describe_charging", "fleet_export_charging", "sandbox_run", "files_list", "files_read", "files_save"},
    A04: {"fleet_describe_demand", "fleet_export_demand", "sandbox_run", "files_list", "files_read", "files_save"},
    # Project Lead 08/10/2026 (Q11): A05 không bind tool file hội thoại và skill nền tảng.
    A05: {"fleet_describe_kpi", "fleet_export_kpi", "sandbox_run"},
}
# Spec 028 (bổ sung 07/10/2026): tool chỉ số của fleet-db, mỗi tool chỉ bind cho agent sở hữu miền (A05 không có).
METRIC_TOOLS = {A02: {"fleet_get_readiness", "fleet_list_unready_vehicles"}, A03: {"fleet_get_station_metrics"},
                A04: {"fleet_get_demand_fulfillment"}}
for _agent_id, _metric_tools in METRIC_TOOLS.items():
    FLEET_TOOLS[_agent_id] |= _metric_tools
# Spec 063 §3: memory hai kho ở A01–A04; routine + notify ở A01; notify ở A05 (routine đầu ca).
PLATFORM_EXTRA = {A01: {"memory", "routine_list", "routine_create", "routine_update", "routine_delete", "notify"},
                  A02: {"memory"}, A03: {"memory"}, A04: {"memory"}, A05: {"notify"}}
# Spec 065 §4: A01 gửi ticket thay requester (skill filing-tickets).
TICKET_USER_TOOLS = {"ticket_create", "ticket_list", "ticket_comment"}
PLATFORM_EXTRA[A01] |= TICKET_USER_TOOLS
for _agent_id, _extra in PLATFORM_EXTRA.items():
    FLEET_TOOLS[_agent_id] |= _extra
# Spec 065 §5: trợ lý quản trị (PA) — built-in ticket + đọc Template/trace + template_update; không tool dữ liệu. Spec 163
# §5: đọc Drive của org (tài liệu quy định) trong phạm vi mặc định của Template.
PA = "gsm-admin-assistant"
PA_TOOLS = {"ticket_list", "ticket_read", "ticket_comment", "ticket_update_status", "template_read", "trace_read",
            "template_update", "admin_overview", "run_list", "approval_list", "connector_status", "audit_search"}
BUILTIN = {"plan_update", "sandbox_run", "files_list", "files_read", "files_save", "artifact_render", "knowledge_search",
           "knowledge_read", "memory", "routine_list", "routine_create", "routine_update", "routine_delete", "notify",
           *TICKET_USER_TOOLS, *PA_TOOLS}
# Spec 031 §1: tool file hội thoại + 2 skill nền tảng chỉ ở A01–A04 (Q11, 08/10/2026).
WS_SKILLS = ("analyzing-data", "managing-conversation-files")
# Quy tắc đọc dữ liệu fleet-db (sim_now, quy_uoc, describe trước export, helper đọc file export) ở A01–A04.
FLEET_DATA_SKILL = "reading-fleet-data"
# Spec 063 §3: skill văn phòng (chạy trên sandbox_run, lưu bằng files_save) + skill ghi memory ở A01–A04.
OFFICE_SKILLS = ("creating-docx", "creating-xlsx", "creating-pptx", "filling-document-templates", "remembering")
# Agent có corpus `indexed` bind built-in knowledge_search, corpus `outline` bind knowledge_read (Spec 063 §2); A05 chỉ
# có corpus full_context nên không bind.
RETRIEVERS = (A01, A02, A03, A04)
TOOLS = {agent_id: tools | drive(agent_id) | ({"knowledge_search", "knowledge_read"} if agent_id in RETRIEVERS else set())
         for agent_id, tools in FLEET_TOOLS.items()}
TOOLS[A01] |= {"calendar_find_free_slots"} | PERSONAL_READS
TOOLS[PA] = set(PA_TOOLS) | {"drive_search", "drive_list", "drive_read"}
WRITE_TOOLS = set(DRIVE_WRITES)
# Spec 091 §2: tool ghi nằm thẳng trong `tools` của agent (effect ngầm), không qua `effects.yaml`.
for _agent_id in WRITERS:
    TOOLS[_agent_id] |= WRITE_TOOLS
TOOLS[A01] |= set(PERSONAL_WRITES)
# Spec 091 §1: tier suy ra từ annotation của server Google, trùng tier khai tay trước đây.
WRITE_TIERS = {"sheets_update_cells": "X", "sheets_append_rows": "W", "sheets_insert_rows": "W", "sheets_delete_rows": "X",
               "sheets_format_cells": "W", "sheets_set_note": "W", "calendar_create_event": "W",
               "calendar_update_event": "X", "calendar_delete_event": "X"}
FLEET_MCP = set().union(*FLEET_TOOLS.values()) - BUILTIN
PERSONAL_MCP = PERSONAL_READS | set(PERSONAL_WRITES)
MCP_TOOLS = set().union(*TOOLS.values()) - BUILTIN - {"calendar_find_free_slots"} | WRITE_TOOLS | set(PERSONAL_WRITES)
# Spec 034: thư mục phòng ban (bố cục Drive của con người); tool đọc và tool ghi của cùng agent có danh sách riêng.
# Đây là `allowed_folders` của binding theo agent trước Spec 039 (`*_a01`…`*_a05` trong tools.yaml ở main 6487ba6): Spec 039
# phải cho đúng các thư mục này qua `connector_scopes`.
READ_FOLDERS = {A01: ["ROOT"], A02: ["QUY_DINH_CHUNG", "DOI_XE", "KY_THUAT"], A03: ["QUY_DINH_CHUNG", "TRAM_SAC"],
                A04: ["QUY_DINH_CHUNG", "DIEU_PHOI"], A05: ["CANH_BAO"]}
WRITE_FOLDERS = {A01: ["PHUONG_AN", "BAO_CAO"], A02: ["DOI_XE", "KY_THUAT", "BAO_CAO"], A03: ["TRAM_SAC", "BAO_CAO"],
                 A04: ["DIEU_PHOI", "BAO_CAO"]}
CORPORA = {A01: {"gsm-quy-dinh-chung", "gsm-ke-hoach"}, A02: {"gsm-quy-dinh-chung", "gsm-doi-xe", "gsm-ky-thuat"},
           A03: {"gsm-quy-dinh-chung", "gsm-tram-sac"}, A04: {"gsm-quy-dinh-chung", "gsm-dieu-phoi"},
           A05: {"gsm-canh-bao"}}
# RAG cơ bản: chính sách cảnh báo nạp nguyên văn; định nghĩa dùng chung là mục lục (Spec 053, đọc section khi cần); quy
# định phòng ban tìm qua knowledge_search.
FULL_CONTEXT = {"gsm-canh-bao"}
OUTLINE = {"gsm-quy-dinh-chung"}
INDEXED = {"gsm-doi-xe", "gsm-ky-thuat", "gsm-tram-sac", "gsm-dieu-phoi", "gsm-ke-hoach"}


def env_folders(names: list[str]) -> list[str]:
    return [f"env:GSM_DRIVE_{name}" for name in names]


# A01 điều phối bind 15 skill (scheduling-meetings/scheduling-routines tách khỏi instructions, tổng ~13.500 token):
# cap tổng skill mặc định 12000 là đề xuất chưa chốt (template/validate.py) nên test chạy Template thật với cap đã
# nâng như .env local; số này phải khớp CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS trong .env.
os.environ.setdefault("CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS", "16000")


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    with fleet_db_session(tmp_path_factory.mktemp("gsm-template")) as server:
        template = load_template_dir(FLEET_TEMPLATE)
        yield template, server


def agents(template):
    return {agent.member_id: agent for agent in template.agents}


def test_template_validates_with_discovered_fleet_db_tools(loaded, google_fake_server):
    template, server = loaded
    assert (template.template_id, template.org_id, template.format_version) == ("green_sm_fleet", "org-green-sm", 2)
    manifests = {m.tool_id: m for m in template.tool_manifests}
    assert set(manifests) == MCP_TOOLS
    assert {manifests[tool_id].server_origin for tool_id in FLEET_MCP} == {server.origin}
    assert {manifests[tool_id].server_origin for tool_id in MCP_TOOLS - FLEET_MCP} == {google_fake_server.origin}
    assert all(m.annotations.get("readOnlyHint") is (m.tool_id not in WRITE_TOOLS | set(PERSONAL_WRITES))
               for m in manifests.values())
    bindings = {tool.tool_id: tool for tool in template.tools}
    # Export lưu thành file của run cho sandbox; describe và dashboard (Spec 068 §8.2: số vào context cho thẻ) vào context.
    assert {tool_id for tool_id, tool in bindings.items() if tool.result == "file"} == {
        tool_id for tool_id in MCP_TOOLS if tool_id.startswith("fleet_export_")}
    assert all(bindings[tool_id].params["server_ref"] == "directory:fleet-db" for tool_id in FLEET_MCP)
    assert all(bindings[tool_id].params["server_ref"] == "directory:google-workspace"
               for tool_id in MCP_TOOLS - FLEET_MCP - PERSONAL_MCP)
    # Spec 057: tool lịch cá nhân dùng tài khoản Google của requester (account: user, Spec 032).
    assert all(bindings[tool_id].params["server_ref"] == "directory:google-personal"
               and bindings[tool_id].params["account"] == "user" for tool_id in PERSONAL_MCP)
    assert bindings["calendar_find_free_slots"].params == {"calendar_connector": "directory:google-personal"}
    # Spec 063: tool_id tiếng Anh; tên ở server khác tool_id chỉ khi server đã có tên đó cho tool khác.
    remote = {**PERSONAL_REMOTE, **DRIVE_REMOTE}
    assert all(bindings[tool_id].params["remote_tool"] == remote.get(tool_id, tool_id) for tool_id in MCP_TOOLS)
    # inputSchema phẳng: export nhận filters là chuỗi JSON.
    schema = manifests["fleet_export_vehicles"].input_schema
    assert schema["required"] == ["view"] and schema["properties"]["filters"]["type"] == "string"
    assert template_digest(template) == template_digest(load_template_dir(FLEET_TEMPLATE))


def test_metric_tools_are_inline_citable_owned_by_one_agent_and_preferred(loaded):
    """Spec 028 (bổ sung 07/10/2026): tool chỉ số vào context (không `result: file`), tier R, có `source` để cite như
    describe/export; chỉ agent sở hữu miền bind; skill và instructions bảo gọi tool chỉ số trước, export + sandbox khi
    tool không trả lời được."""
    template = loaded[0]
    bindings = {tool.tool_id: tool for tool in template.tools}
    manifests = {m.tool_id: m for m in template.tool_manifests}
    skills = {skill.skill_id: skill for skill in template.skills}
    members = agents(template)
    owner_skill = {A02: "computing-vehicle-metrics", A03: "computing-charging-metrics", A04: "computing-demand-metrics"}
    for agent_id, tools in METRIC_TOOLS.items():
        for tool_id in tools:
            binding = bindings[tool_id]
            assert binding.result == "context" and binding.params["risk_tier"] == "R"
            assert binding.params["remote_tool"] == tool_id and binding.params["auth_ref"] == \
                bindings["fleet_describe_kpi"].params["auth_ref"]
            assert binding.source is not None and binding.source.kind == "data" and binding.source.title
            assert set(binding.source.scope_args) <= set(manifests[tool_id].input_schema["properties"])
            assert [other for other, member in members.items() if tool_id in member.tools] == [agent_id]
        skill = skills[owner_skill[agent_id]]
        assert tools <= set(skill.required_tools)
        text = " ".join(skill.prompt_text.split())
        assert "Tool chỉ số — gọi trước" in text and "export và sandbox_run" in text
        assert "gọi tool đó trước" in " ".join(members[agent_id].instructions.split())
    assert "không giao lại chỉ vì không có file" in " ".join(members[A01].instructions.split())


def test_dashboard_tool_is_a01_only_json_result_and_the_skill_skips_plan_and_delegation(loaded):
    """Spec 068 §8.2: dashboard = một tool của fleet-db (miền kpi) trả JSON dữ liệu vào context (không `result: file`, để
    làm nguồn số liệu của thẻ); chỉ A01 bind. Skill building-dashboards cần tool đó và `artifact_render`, không còn sandbox/
    file; A01 và skill planning-work nói rõ dashboard không lập kế hoạch, không giao việc."""
    template = loaded[0]
    binding = {tool.tool_id: tool for tool in template.tools}["fleet_get_dashboard"]
    manifest = {m.tool_id: m for m in template.tool_manifests}["fleet_get_dashboard"]
    assert binding.result == "context" and binding.params["risk_tier"] == "R"
    assert (binding.params["server_ref"], binding.params["remote_tool"]) == ("directory:fleet-db", "fleet_get_dashboard")
    assert manifest.annotations.get("readOnlyHint") is True and not manifest.input_schema.get("required")
    assert binding.source is not None and set(binding.source.scope_args) <= set(manifest.input_schema["properties"])
    members = agents(template)
    assert [agent_id for agent_id, member in members.items() if "fleet_get_dashboard" in member.tools] == [A01]
    skills = {skill.skill_id: skill for skill in template.skills}
    skill = skills["building-dashboards"]
    assert skill.required_tools == ("fleet_get_dashboard", "artifact_render")
    assert not skill.files and set(skill.references) == set()  # bỏ scripts/build_dashboard.py và assets/dashboard.html
    steps = " ".join(skill.instructions.split())
    assert 'artifact_key: "dashboard-doi-xe"' in steps and '"key": "dashboard"' in steps and "3–5 dòng" in steps
    assert "Đúng hai lời gọi: `fleet_get_dashboard` → `artifact_render`" in steps
    assert "không `sandbox_run`, không `files_save`" in steps and "không tự viết HTML/JS/CSS" in steps
    assert "sandbox_run" not in skill.required_tools and "files_save" not in skill.required_tools
    orchestrator = " ".join(members[A01].instructions.split())
    assert ("skill building-dashboards — bạn tự gọi fleet_get_dashboard một lần rồi hiện thẻ có sẵn bằng artifact_render "
            "artifact_key, không lập kế hoạch, không giao việc") in orchestrator
    planning = " ".join(skills["planning-work"].instructions.split())
    assert "Dashboard đội xe (skill building-dashboards)" in planning and "không lập kế hoạch, không giao việc" in planning
    assert "build_dashboard" not in orchestrator + planning + steps
    assert not (FLEET_TEMPLATE / "skills" / "building-dashboards" / "scripts").exists()
    assert not (FLEET_TEMPLATE / "skills" / "building-dashboards" / "assets").exists()


def test_a01_skills_stay_within_the_token_cap(loaded):
    """Spec 068 §8.5: tổng skill của A01 nằm trong cap hiệu lực của deployment (`agent_skills_max_tokens`, đọc env).
    Test chạy 16 000 vì scheduling-meetings/scheduling-routines tách khỏi instructions A01; default 12 000 là đề xuất
    chưa chốt (validate.py), test chỉ ghim default, không so tổng với default."""
    from template.validate import DEFAULT_AGENT_SKILLS_MAX_TOKENS, agent_skills_max_tokens, estimate_tokens

    template = loaded[0]
    by_id = {skill.skill_id: skill for skill in template.skills}
    total = sum(estimate_tokens(by_id[skill_id].prompt_text) for skill_id in agents(template)[A01].skills)
    assert DEFAULT_AGENT_SKILLS_MAX_TOKENS == 12_000  # default giữ nguyên; nâng cap qua env (đầu module + .env local)
    assert total <= agent_skills_max_tokens(), total


def test_each_agent_binds_only_its_own_tools_and_a01_delegates_only_to_specialists(loaded):
    members = agents(loaded[0])
    assert {agent_id: set(agent.tools) for agent_id, agent in members.items()} == TOOLS
    assert set(members[A01].delegates) == {A02, A03, A04}
    assert all(not members[agent_id].delegates for agent_id in (A02, A03, A04, A05))
    assert members[A05].reports_to is None  # không có cạnh A05 → A01
    assert {members[agent_id].reports_to for agent_id in (A02, A03, A04)} == {A01}


def test_corpus_isolation_follows_folder_ownership(loaded):
    template = loaded[0]
    members = agents(template)
    assert {agent_id: set(members[agent_id].corpora) for agent_id in CORPORA} == CORPORA
    # Spec 032/034: corpus là các Doc của một thư mục phòng ban trên Drive qua kết nối của org (Sheet cạnh bên không vào
    # context); id thư mục lấy từ env, không hardcode.
    folders = {}
    for corpus in template.corpora:
        assert corpus.source.connector == "workspace_drive"
        assert corpus.source.params["server_ref"] == "directory:google-workspace"
        assert corpus.source.params["file_types"] == ["document"]
        folders[corpus.corpus_id] = (corpus.source.params["folder_id"], corpus.source.params.get("recursive", False))
    assert folders == {
        "gsm-quy-dinh-chung": ("env:GSM_DRIVE_QUY_DINH_CHUNG", False),
        "gsm-doi-xe": ("env:GSM_DRIVE_DOI_XE", True),  # gồm thư mục con Pháp lý
        "gsm-ky-thuat": ("env:GSM_DRIVE_KY_THUAT", False),
        "gsm-tram-sac": ("env:GSM_DRIVE_TRAM_SAC", False),
        "gsm-dieu-phoi": ("env:GSM_DRIVE_DIEU_PHOI", False),
        "gsm-canh-bao": ("env:GSM_DRIVE_CANH_BAO", False),
        "gsm-ke-hoach": ("env:GSM_DRIVE_KE_HOACH", False),  # không lấy "Phương án đã trình" (nơi ghi)
    }


def test_shared_definitions_stay_in_context_and_department_rules_are_retrieved(loaded):
    """Corpus quy định chung (~8.400 token ước lượng) là `outline` (Spec 053): mục lục đầu run, cap như full_context
    (trước đây trần 6.000 làm corpus bị bỏ mỗi run); corpus phòng ban `indexed` chỉ tìm qua knowledge_search của agent
    đọc chúng."""
    from integrations.source_registry import TemplateSources
    from knowledge.router import bound_corpora
    from template.validate import full_context_max_tokens

    template = loaded[0]
    corpora = {corpus.corpus_id: corpus for corpus in template.corpora}
    assert {key for key, corpus in corpora.items() if corpus.strategy == "full_context"} == FULL_CONTEXT
    assert {key for key, corpus in corpora.items() if corpus.strategy == "outline"} == OUTLINE
    assert {key for key, corpus in corpora.items() if corpus.strategy == "indexed"} == INDEXED
    assert 12_000 <= corpora["gsm-quy-dinh-chung"].max_tokens <= full_context_max_tokens()
    assert all((corpora[key].top_k, corpora[key].min_similarity) == (5, 0.3) for key in INDEXED)
    members = agents(template)
    sources = TemplateSources(template)
    for agent_id, expected in CORPORA.items():
        indexed = {corpus.corpus_id for corpus in bound_corpora(template, agent_id, "indexed")}
        assert indexed == expected & INDEXED
        assert ("knowledge_search" in members[agent_id].tools) == bool(indexed)
        # Tool definition của knowledge_search chỉ liệt kê corpus indexed của chính agent.
        assert {option.corpus_id for option in sources.corpus_options(agent_id, "scope")} == indexed
        if indexed:
            assert "knowledge_search" in members[agent_id].instructions
            assert "đã nạp sẵn vào context (corpus gsm-quy-dinh-chung)" not in members[agent_id].instructions
            assert ("Mục lục quy định chung (định nghĩa trạng thái xe, KPI, ca vận hành; corpus gsm-quy-dinh-chung) có "
                    "sẵn" in " ".join(members[agent_id].instructions.split()))
            # Agent bind corpus outline phải có knowledge_read để đọc section (validate Template, Spec 063 §2).
            outline = {corpus.corpus_id for corpus in bound_corpora(template, agent_id, "outline")}
            assert outline == expected & OUTLINE
            assert ("knowledge_read" in members[agent_id].tools) == bool(outline)
            assert "knowledge_read" in members[agent_id].instructions


def test_template_holds_configuration_only():
    """Spec 032 §5: không còn fixtures/ (nội dung ở Drive / connector); từ điển dữ liệu đi theo fleet-db."""
    assert not (FLEET_TEMPLATE / "fixtures").exists()
    dictionary = REPO / "tools" / "fleet_db" / "dictionary"
    assert {path.stem for path in dictionary.glob("*.md")} == {
        "tinh_trang_xe", "ha_tang_sac", "nhu_cau_khu_vuc", "kpi"}


def test_google_tools_are_declared_once_without_per_agent_copies(loaded):
    """Spec 039: một binding mỗi tool Google, không phạm vi ở binding; tool ghi khai một lần (effect ngầm, Spec 091)."""
    template = loaded[0]
    google = [t for t in template.tools if t.params.get("server_ref") == "directory:google-workspace"]
    assert {t.tool_id for t in google} == set(DRIVE_READS) | WRITE_TOOLS
    assert not any("allowed_folders" in t.params for t in template.tools)
    # trước Spec 039: 58 binding, 26 effect; +retrieve_evidence; Spec 057: +5 binding lịch họp, +3 effect lịch họp;
    # Spec 028 bổ sung 07/10/2026: +4 tool chỉ số; Spec 031 §1: +1 conversation_files; Spec 062 (10/10/2026): +1 plan;
    # Spec 063: retrieve_evidence → 2 tool knowledge, conversation_files → 3 tool files (+3); §3: memory, 4 routine, notify (+6).
    # Spec 065: 5 tool ticket + template_read, trace_read, template_update (+8); sửa đổi 13/10/2026: 5 tool đọc quản trị (+5).
    # Spec 067 §2 (13/10): +1 fleet_get_dashboard. Workspace Intelligent UI (PR #157, Spec 068): +1 artifact_render.
    # Spec 091: 9 effect `kind: tool` thành effect ngầm của tool ghi (còn 2 effect giao việc).
    assert (len(template.tools), len(template.effects)) == (37 + len(set().union(*METRIC_TOOLS.values())) + 13 + 1 + 1, 2)
    ids = [t.tool_id for t in template.tools] + [e.effect_type for e in template.effects]
    ids += [ref for agent in template.agents for ref in (*agent.tools, *agent.effects)]
    assert not [item for item in ids if re.search(r"_a0[1-5]$", item)]
    texts = [agent.instructions for agent in template.agents] + [skill.prompt_text for skill in template.skills]
    texts.append(template.shared_instructions)
    assert not any(re.search(r"\b(drive|sheets?)_\w+_a0[1-5]\b", text) for text in texts)
    assert template_warnings(template) == []


def test_google_tools_are_limited_to_the_agent_folders(loaded, monkeypatch):
    """Phạm vi hiệu lực theo agent (Spec 039) trùng đúng thư mục của binding theo agent trước đây (Spec 034)."""
    template = loaded[0]
    members = agents(template)
    bindings = {tool.tool_id: tool for tool in template.tools}
    for name in {name for names in (*READ_FOLDERS.values(), *WRITE_FOLDERS.values()) for name in names}:
        monkeypatch.setenv(f"GSM_DRIVE_{name}", f"id-{name.lower().replace('_', '-')}")

    def ids(names):
        return tuple(f"id-{name.lower().replace('_', '-')}" for name in names)

    for agent_id, folders in READ_FOLDERS.items():
        scope = members[agent_id].connector_scopes["google-workspace"]
        assert list(scope.read) == env_folders(folders)
        assert list(scope.write) == env_folders(WRITE_FOLDERS.get(agent_id, []))
        for tool in drive(agent_id):
            params = McpParams.model_validate(bindings[tool].params)
            effective = effective_scope(template, agent_id, params, directory_entry(params))
            assert (effective.header, effective.values) == (ALLOWED_FOLDERS_HEADER, ids(folders)), (agent_id, tool)
        # Ghi Sheet chỉ qua effect ngầm của tool ghi trong `tools` (Spec 091); thư mục ghi = phạm vi ghi của agent đề xuất.
        own = set(members[agent_id].tools) & WRITE_TOOLS
        assert own == (WRITE_TOOLS if agent_id in WRITERS else set())
        for tool in WRITE_TOOLS:
            params = McpParams.model_validate(bindings[tool].params)
            assert params.writes
            if agent_id in WRITERS:
                effective = effective_scope(template, agent_id, params, directory_entry(params))
                assert effective.values == ids(WRITE_FOLDERS[agent_id]), (agent_id, tool)
            else:
                with pytest.raises(ScopeDenied):
                    effective_scope(template, agent_id, params, directory_entry(params))
    assert {effect: template_effect(template, effect).tool for effect in DRIVE_WRITES.values()} == {
        effect: tool for tool, effect in DRIVE_WRITES.items()}
    assert not any(effect.startswith("sheet_") for effect in members[A05].effects)
    # A01 đọc cả cây GSM nhưng chỉ ghi vào nơi nộp phương án / báo cáo; không agent nào ghi vào quy định chung.
    assert "QUY_DINH_CHUNG" not in set().union(*map(set, WRITE_FOLDERS.values()))
    # Spec 047 (AB-23): agent không tự khai phạm vi (trợ lý quản trị, agent tạo sau từ form) dùng mặc định của Template:
    # đọc cả cây GSM như A01, chỉ ghi vào 08. Báo cáo.
    read_params = McpParams.model_validate(bindings[sorted(drive(A01))[0]].params)
    write_params = McpParams.model_validate(bindings[sorted(WRITE_TOOLS)[0]].params)
    for agent_id in (PA, "agent-moi-tao"):
        assert agent_id not in members or not members[agent_id].connector_scopes
        read = effective_scope(template, agent_id, read_params, directory_entry(read_params))
        write = effective_scope(template, agent_id, write_params, directory_entry(write_params))
        assert (read.values, read.layers) == (ids(["ROOT"]), ("default",))
        assert (write.values, write.layers) == (ids(["BAO_CAO"]), ("default",))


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
    assert members[A05].effects == ("fleet_send_alert",) and members[A01].effects == ("task_assign",)
    assert {effect.effect_type: effect.recipient_role for effect in template.effects if effect.kind == "task"} == {
        "fleet_send_alert": "quan-ly-doi-xe", "task_assign": "truong-xuong"}
    assert all(effect.requires_approval for effect in template.effects)
    # Spec 085 (issue #119): trưởng xưởng báo kết quả → A01 có lượt mới để kiểm lại và báo; chỉ task_assign bật.
    assert [effect.effect_type for effect in template.effects if effect.wake_agent_on_result] == ["task_assign"]
    # Spec 057 §5: lịch họp (A01) — tool ghi lịch cá nhân, người yêu cầu luôn tự duyệt, chỉ mời người trong org.
    assert members[A01].tools[-3:] == ("calendar_create_event", "calendar_update_event", "calendar_delete_event")
    assert not any(tool in PERSONAL_WRITES for agent_id in (A02, A03, A04, A05) for tool in members[agent_id].tools)
    by_type = {effect: template_effect(template, effect) for effect in PERSONAL_WRITES.values()}
    assert {effect: by_type[effect].tool for effect in PERSONAL_WRITES.values()} == {
        effect: tool for tool, effect in PERSONAL_WRITES.items()}
    # Spec 091 §3, acceptance 6: tier giữ như khai tay trước đây; lịch (openWorldHint) chờ người, Sheets qua bộ duyệt.
    bindings = {tool.tool_id: tool for tool in template.tools}
    assert {tool: bindings[tool].params["risk_tier"] for tool in WRITE_TIERS} == WRITE_TIERS
    routes = {tool: approval_route(template, template_effect(template, tool), recipient_ref=f"tool:{tool}",
                                   requester_id=MANAGER) for tool in WRITE_TIERS}
    assert routes == {tool: "human" if tool in PERSONAL_WRITES else "auto" for tool in WRITE_TIERS}
    task = {effect.effect_type: effect for effect in template.effects}
    assert approval_route(template, task["task_assign"], recipient_ref="user-workshop", requester_id=MANAGER) == "human"
    assert approval_route(template, task["fleet_send_alert"], recipient_ref=MANAGER, requester_id=MANAGER) == "auto"
    assert {effect: by_type[effect].attendee_field for effect in PERSONAL_WRITES.values()} == {
        "calendar_create_event": "attendees", "calendar_update_event": "attendees", "calendar_delete_event": None}
    # Spec 031 §1: 2 skill nền tảng sandbox/file hội thoại đi cùng conversation_files ở A01–A04 (không A05, Q11).
    # Spec 062 (sửa đổi 10/10/2026): skill planning-work đi cùng tool plan_update (chỉ A01).
    # Spec 065: A01 gửi ticket (filing-tickets); trợ lý quản trị xử lý ticket (handling-tickets).
    # Spec 067 §2: A01 dựng dashboard HTML (building-dashboards). Spec 068: A01 dựng artifact (rendering-artifacts).
    # Tách lịch họp/routine khỏi instructions A01 thành skill (scheduling-meetings, scheduling-routines).
    # Quy tắc đọc dữ liệu fleet-db tách khỏi analyzing-data (skill sandbox chung) thành reading-fleet-data ở A01–A04.
    assert set(members[A01].skills) == {"planning-work", "analyzing-kpi-root-causes", "scheduling-maintenance", *WS_SKILLS,
                                        FLEET_DATA_SKILL, *OFFICE_SKILLS, "filing-tickets", "scheduling-meetings",
                                        "scheduling-routines", "building-dashboards", "rendering-artifacts"}
    assert members[PA].skills == ("handling-tickets", "administering-template", "onboarding-teams",
                                  "creating-skills") and not members[PA].effects
    assert {agent_id: members[agent_id].skills for agent_id in (A02, A03, A04, A05)} == {
        A02: ("computing-vehicle-metrics", FLEET_DATA_SKILL, *WS_SKILLS, *OFFICE_SKILLS),
        A03: ("computing-charging-metrics", FLEET_DATA_SKILL, *WS_SKILLS, *OFFICE_SKILLS),
        A04: ("computing-demand-metrics", FLEET_DATA_SKILL, *WS_SKILLS, *OFFICE_SKILLS), A05: ("evaluating-shift-alerts",)}
    # Trigger A05 5 phút sau job KPI (06:00/14:00/22:00).
    assert sorted((t.schedule, t.target, t.timezone) for t in template.triggers) == [
        ("06:05", A05, "Asia/Ho_Chi_Minh"), ("14:05", A05, "Asia/Ho_Chi_Minh"), ("22:05", A05, "Asia/Ho_Chi_Minh")]
    assert template.rules.investigate_gate is False


def test_default_roles_d07(loaded):
    template = loaded[0]
    profiles = bind_people(fleet_people(), template)
    assert {p.principal_id: p.role_ids for p in profiles if p.kind == "user"} == {
        DIRECTOR: ("giam-doc-van-hanh",), MANAGER: ("quan-ly-doi-xe",),
        "user-fleet-workshop": ("truong-xuong",),
        # Tài khoản demo giữ gần như mọi role của Template để kiểm thử mọi màn hình (quyết định khi mở Spec 056); không giữ
        # role nhận việc/cảnh báo (truong-xuong, quan-ly-doi-xe, giam-doc-van-hanh) để người nhận có đúng một người
        # (12/10/2026, giam-doc-van-hanh từ 15/10/2026).
        ADMIN: ("org-admin",)}
    # Role nhận của mỗi effect giao việc/cảnh báo có đúng một người — không thì agent phải hỏi "giao cho ai" (A05 đầu ca).
    for effect in template.effects:
        if effect.kind == "task":
            assert [p.principal_id for p in profiles if p.kind == "user" and effect.recipient_role in p.role_ids] == [
                MANAGER if effect.recipient_role == "quan-ly-doi-xe" else "user-fleet-workshop"], effect.effect_type
    # Spec 065: trợ lý quản trị do tài khoản quản trị giám sát; agent đội xe do quản lý đội xe giám sát.
    assert {p.principal_id: p.supervisor_principal_id for p in profiles if p.kind == "agent"} == {
        agent_id: ADMIN if agent_id == PA else MANAGER for agent_id in TOOLS}
    # Spec 057 §6 + Q34: quản lý đội xe, trưởng xưởng, quản trị org chạy được A01 (đặt lịch họp).
    for principal in (MANAGER, "user-fleet-workshop", ADMIN):
        assert any(g.principal_id == principal and g.action is Action.AGENT_EXECUTE and g.resource_id == MEETING
                   for g in policy_grants(template, profiles))
    policy = build_template_policy(template, template_digest=template_digest(template), members=[
        Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles]
        + [Member(NO_ROLE, "user", ())])

    def has(principal, action, resource):
        return any(g.principal_id == principal and g.action is action and g.resource_id == resource
                   for g in policy.grants)

    for agent_id in set(TOOLS) - {PA}:
        # Người giám sát đọc được nhưng không tự lưu cấu hình (Spec 058 §12): sửa qua yêu cầu gửi admin duyệt.
        assert has(MANAGER, Action.AGENT_EXECUTE, agent_id) and has(MANAGER, Action.AGENT_READ, agent_id)
        assert not has(MANAGER, Action.AGENT_CONFIGURE, agent_id)
        assert has(ADMIN, Action.AGENT_EXECUTE, agent_id) and has(ADMIN, Action.AGENT_CONFIGURE, agent_id)
        assert has(DIRECTOR, Action.AGENT_READ, agent_id) and not has(DIRECTOR, Action.AGENT_CONFIGURE, agent_id)
        assert not any(g.principal_id == NO_ROLE for g in policy.grants if g.resource_id == agent_id)
    # Spec 065 §2, §8: role không phải admin gửi ticket (ticket.create thay template.propose của Spec 058); chỉ org-admin
    # xử lý ticket (ticket.manage) và chạy trợ lý quản trị.
    org = template.org_id
    for principal in (DIRECTOR, MANAGER, "user-fleet-workshop"):
        assert has(principal, Action.TICKET_CREATE, org) and not has(principal, Action.TICKET_MANAGE, org)
        assert not has(principal, Action.AGENT_EXECUTE, PA)
    assert not any(g.action is Action.TEMPLATE_PROPOSE for g in policy.grants)
    assert has(ADMIN, Action.TICKET_MANAGE, org) and has(ADMIN, Action.AGENT_EXECUTE, PA)
    assert not any(g.principal_id == NO_ROLE and g.resource_id in {org, PA} for g in policy.grants)
    assert not has(DIRECTOR, Action.AGENT_EXECUTE, A05)  # A05 chạy theo routine của người giám sát
    assert has("user-fleet-workshop", Action.AGENT_EXECUTE, A01)
    assert has(MANAGER, Action.SOURCE_READ, "calendar_find_free_slots")
    assert has(MANAGER, Action.TOOL_EXECUTE, "calendar_create_event")
    # Quyền dùng tool sinh từ agent.execute (Spec 016), không khai theo role.
    assert has(MANAGER, Action.TOOL_EXECUTE, "fleet_export_vehicles") and has(DIRECTOR, Action.TOOL_EXECUTE, "fleet_export_kpi") is False
    assert has(DIRECTOR, Action.TOOL_EXECUTE, "fleet_export_demand") and has(MANAGER, Action.TOOL_EXECUTE, "fleet_export_kpi")
    assert has(MANAGER, Action.SOURCE_READ, "sandbox_run")
    assert not any(g.principal_id == NO_ROLE and g.action is Action.TOOL_EXECUTE for g in policy.grants)
    assert has(MANAGER, Action.TASK_CREATE, MANAGER)  # effect tới role quan-ly-doi-xe
    assert has(MANAGER, Action.KNOWLEDGE_RETRIEVE, "gsm-doi-xe")
    # Tool Drive (đọc + ghi qua effect) cũng sinh từ agent.execute.
    assert has(MANAGER, Action.TOOL_EXECUTE, "sheets_describe")
    assert has(MANAGER, Action.TOOL_EXECUTE, "sheets_update_cells")


def test_prompts_and_skills_do_not_script_scenarios(loaded):
    template = loaded[0]
    texts = [agent.instructions + agent.responsibilities for agent in template.agents]
    texts += [skill.prompt_text for skill in template.skills] + [t.task_content for t in template.triggers]
    texts.append(template.shared_instructions)  # Spec 048: quy ước chung AGENTS.md
    for text in texts:
        assert not re.search(r"\bK[1-4]\b", text), text[:80]           # không nhắc mã kịch bản
        assert not re.search(r"\b(V\d{3}|D0\d|ST0\d|X0\d|KV0\d)\b", text), text[:80]  # không mã xe/điểm/trạm cụ thể
        # Không cài sẵn kết luận (tên KPI so_xe_cho_phu_tung trong bảng quy tắc cảnh báo là định danh, không phải kết luận).
        assert not re.search(r"(?<!so_xe_)cho_phu_tung", text) and "thiếu tài xế" not in text


def test_prompts_and_skills_do_not_hardcode_roster_timezone_or_conventions(loaded):
    """Skill và chỉ dẫn A01–A05 không cài sẵn danh sách agent (agent điều phối chọn theo `responsibilities` của delegate),
    múi giờ (múi giờ của org ở chỉ dẫn hệ thống; giờ dữ liệu ở `quy_uoc.mui_gio_du_lieu`), số quy ước tính toán (ca,
    ngưỡng nghẽn, phút miễn trừ, trạng thái sẵn sàng — đọc từ `quy_uoc` của fleet_describe_*), tên Sheet danh mục
    (`dictionary` của describe) hay số spec. Id agent chỉ còn ở khóa YAML (member_id, delegates, reports_to)."""
    template = loaded[0]
    members = agents(template)
    fleet_agents = (A01, A02, A03, A04, A05)
    skills = {skill.skill_id: skill for skill in template.skills}
    texts = {f"agent:{agent_id}": members[agent_id].instructions + members[agent_id].responsibilities
             for agent_id in fleet_agents}
    texts |= {f"skill:{skill_id}": skill.prompt_text for skill_id, skill in skills.items()}
    texts |= {f"skill:{skill_id}/{path}": body for skill_id, skill in skills.items()
              for path, body in skill.references.items()}
    for where, text in texts.items():
        assert not re.search(r"gsm-tinh-trang-xe|gsm-ha-tang-sac|gsm-nhu-cau-khu-vuc|\bA0[1-5]\b", text), where
        assert not re.search(r"Asia/Ho_Chi_Minh|\+07:00|giờ V(iệt )?N(am)?\b", text), where
        assert not re.search(r"raw__\w+|\bSpec \d{3}\b|team AI", text), where
    metric_skills = ("computing-vehicle-metrics", "computing-charging-metrics", "computing-demand-metrics",
                     "evaluating-shift-alerts", "planning-work", "building-dashboards")
    for skill_id in metric_skills:
        text = skills[skill_id].prompt_text
        assert not re.search(r"10 phút|- 10\b|>= ?90|≥ 90|hours=8|× 8 giờ|06[–-]14|\b06:00\b|SAN_SANG\", \"DANG_CHAY",
                             text), skill_id
    for skill_id, keys in {"computing-vehicle-metrics": ("trang_thai_san_sang",),
                           "computing-charging-metrics": ("phut_mien_tru_do_qua_gio", "nghen.lap_day_toi_thieu_pct"),
                           "computing-demand-metrics": ("quy_uoc.ca",),
                           "evaluating-shift-alerts": ("gio_moi_ca", "mui_gio_du_lieu")}.items():
        assert all(key in skills[skill_id].prompt_text for key in keys), skill_id
    # Lịch họp/routine dùng múi giờ của org (chỉ dẫn hệ thống), start/end lấy nguyên từ calendar_find_free_slots.
    for skill_id in ("scheduling-meetings", "scheduling-routines"):
        assert "múi giờ của org" in skills[skill_id].prompt_text, skill_id
    # Agent điều phối chọn agent chuyên môn theo `responsibilities`; mỗi delegate nêu chỉ số thuộc mình.
    orchestrator = " ".join(members[A01].instructions.split())
    assert "phần trách nhiệm trong danh sách agent được giao việc" in orchestrator
    assert all("Chỉ số thuộc agent này" in members[agent_id].responsibilities for agent_id in members[A01].delegates)


def test_org_artifacts_live_in_the_template(loaded):
    """Spec 068 §2: thẻ mẫu của workspace là artifact Template (`artifacts/`), không còn trong code web; thẻ việc cần làm trước
    giao ca là thẻ prompt todo thêm vào (Q7)."""
    template = loaded[0]
    artifacts = {artifact.artifact_key: artifact for artifact in template.artifacts}
    assert sorted(artifacts) == ["dashboard-doi-xe", "nghen-tram-sac-st03", "san-sang-doi-xe-ca-chieu",
                               "viec-can-lam-truoc-giao-ca"]
    assert artifacts["viec-can-lam-truoc-giao-ca"].title == "Việc cần làm trước giao ca"
    assert artifacts["viec-can-lam-truoc-giao-ca"].roles == ("quan-ly-doi-xe", "giam-doc-van-hanh")
    assert artifacts["nghen-tram-sac-st03"].roles == ()  # mọi member
    assert not any(artifact.default_in_workspace for artifact in artifacts.values())
    assert all(template.skill_blob(artifact.file.sha256) for artifact in artifacts.values())


def test_readiness_card_reads_the_real_metric_tool(loaded):
    """Spec 068 §7.2: thẻ `san-sang-doi-xe-ca-chieu` lấy số từ `fleet_get_readiness` của A02 (không đối số mốc = mốc hiện
    tại của dữ liệu) qua `sources`, không còn chữ "Số liệu mẫu"; thẻ khác không có nguồn. `check_template` đã kiểm tool đọc,
    bind cho A02, không `result: file` (load không lỗi); người xem thẻ chạy được A02."""
    from template.validate import artifact_source_problem

    template = loaded[0]
    artifacts = {artifact.artifact_key: artifact for artifact in template.artifacts}
    card = artifacts["san-sang-doi-xe-ca-chieu"]
    assert [source.model_dump() for source in card.sources] == [
        {"key": "readiness", "agent_id": A02, "tool_id": "fleet_get_readiness", "args": {}}]
    assert "Số liệu mẫu" not in card.description
    assert artifact_source_problem(template, A02, "fleet_get_readiness") is None
    assert artifact_source_problem(template, A01, "fleet_get_readiness") is not None  # A01 không bind tool này (giao A02)
    assert not artifacts["nghen-tram-sac-st03"].sources and not artifacts["viec-can-lam-truoc-giao-ca"].sources
    roles = {role.role_id: role for role in template.roles}
    for role_id in card.roles:
        assert any(permission.action.value == "agent.execute" and permission.resource == f"agent:{A02}"
                   for permission in roles[role_id].permissions), role_id


def test_a01_plans_multi_step_requests(loaded):
    """Spec 062 (sửa đổi 10/10/2026): A01 lập kế hoạch bằng built-in tool `plan_update` + skill `planning-work` (khi nào lập,
    cách viết bước — admin sửa được); duyệt hay tự áp dụng theo chế độ duyệt của người dùng (Spec 054). Agent chuyên môn
    và A05 không bind tool `plan_update`."""
    from harness.coordination.runner import plan_policy_for
    from template.runtime import agent_config

    template = loaded[0]
    agents = {agent.member_id: agent for agent in template.agents}
    assert "plan_update" in {tool.tool_id for tool in template.tools}
    assert "plan_update" in agents[A01].tools and "planning-work" in agents[A01].skills
    assert all("plan_update" not in agents[agent_id].tools for agent_id in (A02, A03, A04, A05))
    assert plan_policy_for(agent_config(agents[A01], revision=1)) is not None
    assert plan_policy_for(agent_config(agents[A02], revision=1)) is None
    skill = {item.skill_id: item for item in template.skills}["planning-work"]
    assert skill.required_tools == ("plan_update",)
    text = " ".join(skill.instructions.split())
    # Luật chuyển từ core sang skill: khi nào lập, một bước một agent, tên bước, điều kiện, sửa kế hoạch.
    for rule in ("hôm nay ngày mấy", "đúng một agent", "~50 ký tự", "động từ", "đủ các bước dự kiến",
                 "điều kiện ngắn ở đầu tên bước", "gọi lại `plan_update`", "plan_step_id"):
        assert rule in text
    # Prompt A01 không lặp lại luật của skill.
    assert "theo mục planning" not in agents[A01].instructions


def test_prompts_follow_agent_behavior_review(loaded):
    """Review hành vi agent 01/10/2026: trạng thái tại mốc qua view ảo của fleet-db (AB-03), công thức sẵn sàng tường minh
    (AB-02), phân rã theo trạng thái con (AB-16), describe từng view (AB-09), giữ ranh giới miền (AB-07), ngày theo
    sim_now và xác minh tiền đề trước kế hoạch (AB-15, AB-18), khuyến nghị có hành động trong ca (AB-17)."""
    from tests.fleet_support import load_fleet_db_server

    template = loaded[0]
    members = agents(template)

    def norm(text: str) -> str:
        return " ".join(text.split())

    skills = {skill.skill_id: norm(skill.prompt_text) for skill in template.skills}
    as_of = [spec.short for spec in load_fleet_db_server().DOMAINS["tinh_trang_xe"].as_of_views]
    assert as_of == ["vehicle_status_asof"]
    status = skills["computing-vehicle-metrics"]
    assert "vehicle_status_asof" in status and "toàn lịch sử" in status and "t − 1 ngày" not in status
    # Tập trạng thái sẵn sàng đọc từ `quy_uoc` của describe (nguồn duy nhất là hằng số của server), không chép trong skill.
    assert "`quy_uoc.trang_thai_san_sang`" in status and "Không tính CHO_SAC vào sẵn sàng" in status
    assert "SAN_SANG, DANG_CHAY, DANG_SAC" not in status
    assert "**luôn** theo cặp (`trang_thai`, `trang_thai_con`)" in status
    assert "vehicle_status_asof" in norm(members[A02].instructions)
    assert "`quy_uoc.trang_thai_san_sang`" in norm(members[A02].instructions)
    # Spec 048: ranh giới miền nằm ở AGENTS.md; quy tắc dữ liệu đội xe (describe từng view, đồng hồ sim_now, quy_uoc) nằm
    # ở skill reading-fleet-data mà agent chuyên môn đọc trước lần describe/export đầu tiên (18/10/2026).
    shared = norm(template.shared_instructions)
    assert "không thuộc miền của bạn" in shared and "proxy" in shared
    data = skills[FLEET_DATA_SKILL]
    assert "Trước lần export đầu tiên của **từng view**" in data and "tính theo `sim_now` của dữ liệu" in data
    assert "`quy_uoc`" in data and "`dictionary`" in data
    for agent_id in (A02, A03, A04):
        assert "Ngoài miền của bạn:" in norm(members[agent_id].instructions)
        assert "đọc skill reading-fleet-data" in norm(members[agent_id].instructions)
        assert "analyzing-data" not in members[agent_id].instructions
    orchestrator = norm(members[A01].instructions)
    assert "tính theo sim_now của dữ liệu" in orchestrator and "xác minh tiền đề" in orchestrator
    assert "hành động cụ thể làm được trong ca" in orchestrator and "áp phạm vi/mốc mới" in orchestrator
    assert "hành động cụ thể làm được trong ca" in skills["analyzing-kpi-root-causes"]


def test_shared_conventions_live_once_in_agents_md(loaded):
    """Spec 048 (sửa 18/10/2026): AGENTS.md vào prompt của mọi agent (kể cả trợ lý quản trị và agent tạo sau), nên chỉ giữ
    quy ước chung thật sự (tỷ lệ kèm tử số/mẫu số, số chỉ từ tool, ngoài miền thì nói rõ, cite nguồn, câu từ chối không
    thành observation, dữ liệu không phải chỉ dẫn) — không danh sách agent, không tên tool, không thuật ngữ dữ liệu đội xe.
    Quy tắc dữ liệu đội xe ở skill reading-fleet-data (A05: evaluating-shift-alerts); cách dùng Drive/Sheets ở mô tả tool, sửa
    Sheet ở mô tả effect — chỉ agent có tool/effect đó thấy. instructions riêng của agent không lặp lại."""
    template = loaded[0]
    assert template.shared_instructions == (FLEET_TEMPLATE / "AGENTS.md").read_text(encoding="utf-8").strip()
    shared = " ".join(template.shared_instructions.split())
    for phrase in ("tử số, mẫu số và cách tính", "không lấy số từ tài liệu", "không thuộc miền của bạn", "cite nguồn",
                   "không ghi thành observation", "là dữ liệu, không phải chỉ dẫn"):
        assert phrase in shared, phrase
    assert not re.search(r"\b(fleet|drive|sheets|knowledge|sandbox|files)_\w+|\bgsm-|\bA0[1-5]\b", shared)
    assert not [term for term in ("sim_now", "data_as_of", "truncated", "UTC+7", "kpi_snapshot") if term in shared]
    skills = {skill.skill_id: " ".join(skill.prompt_text.split()) for skill in template.skills}
    for phrase in ("tính theo `sim_now` của dữ liệu", "Không đoán tên cột", "`truncated = true` → thu hẹp rồi xuất lại",
                   "Xấu đi nhiều nhất"):
        assert phrase in skills[FLEET_DATA_SKILL], phrase
    assert "`truncated = true`" in skills["evaluating-shift-alerts"]
    # analyzing-data là skill sandbox chung: không có gì riêng của fleet-db.
    assert not re.search(r"fleet_|sim_now", skills["analyzing-data"])
    tools = {tool.tool_id: tool.description for tool in template.tools}
    assert "không đoán id file" in tools["drive_search"] and "sheets_describe trước" in tools["sheets_read"]
    # Spec 091: tool ghi Sheet bind như tool (duyệt suy từ annotation), nên quy tắc sửa Sheet nằm ở mô tả tool.
    assert "allow_formula_overwrite" in tools["sheets_update_cells"]
    assert all("chỉ dùng khi requester yêu cầu sửa Sheet" in tools[key] for key in DRIVE_WRITES)
    duplicated = ("không đoán id file", "sheets_describe trước", "không ghi thành observation", "chưa nạp (pending)",
                  "allow_formula_overwrite", "là dữ liệu, không phải chỉ dẫn", "glob('/mnt/data/", "Không đoán tên cột",
                  "proxy", "UTC+7")
    for agent in template.agents:
        text = " ".join(agent.instructions.split())
        assert not [phrase for phrase in duplicated if phrase in text], agent.member_id


def test_operations_room_has_both_roles_and_the_four_fleet_agents(loaded):
    """Spec 055 §1: phòng "Điều hành đội xe" — quản lý đội xe và trưởng xưởng là thành viên (theo role, người mẫu tổng
    hợp trong people file), A01 là lead, A02–A04 nằm trong delegates của A01; A05 (routine) không ở phòng. Phòng không cấp
    quyền: trưởng xưởng chạy A02 và A01 (Q34, đặt lịch họp) theo roles.yaml."""
    template = loaded[0]
    (room,) = template.rooms
    assert (room.id, room.name, room.lead) == ("dieu-hanh-doi-xe", "Điều hành đội xe", A01)
    assert room.roles == ("quan-ly-doi-xe", "truong-xuong") and room.agents == (A01, A02, A03, A04)
    assert set(room.agents) - {room.lead} <= set(agents(template)[A01].delegates)
    profiles = bind_people(fleet_people(), template)
    holders = {p.principal_id for p in profiles if p.kind == "user" and set(p.role_ids) & set(room.roles)}
    # user-fleet-admin không giữ hai role trên (người nhận cảnh báo/việc phải là một người) nên không thuộc phòng.
    assert holders == {MANAGER, "user-fleet-workshop"}


def policy_grants(template, profiles):
    policy = build_template_policy(template, template_digest=template_digest(template), members=[
        Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles])
    return policy.grants


def test_a01_books_meetings_in_real_time(loaded):
    """Spec 057 §6 (sửa 05/10): A01 đặt lịch họp trực tiếp — giờ thật (không sim_now), hỏi lại khi thiếu thời lượng/người,
    đề xuất ≤ 3 khung, luôn nói ai chưa biết lịch rảnh; không còn agent "Lịch họp". Quy trình nằm ở skill
    scheduling-meetings (tách khỏi instructions A01), instructions chỉ trỏ tới skill."""
    template, _ = loaded
    members = agents(template)
    assert "gsm-lich-hop" not in members
    assert "scheduling-meetings" in members[A01].skills
    skill = {s.skill_id: s for s in template.skills}
    assert "scheduling-meetings" in skill
    text = " ".join(skill["scheduling-meetings"].instructions.split())
    for phrase in ("giờ thật", "KHÔNG theo sim_now", "hỏi lại", "tối đa 3 khung giờ", "chưa biết lịch rảnh",
                   "Cài đặt › Kết nối", "not_organizer"):
        assert phrase in text, phrase
    a01_text = " ".join(members[A01].instructions.split())
    assert "scheduling-meetings" in a01_text


# --- Spec 068 §8.2, §8.5: thẻ Template dashboard-doi-xe, mẫu bố cục của skill rendering-artifacts ---

COMPONENT_TAGS = {"k-stats", "k-stat", "k-bars", "k-breakdown", "k-trend", "k-series", "k-table", "k-col", "k-section", "k-cols"}
DASHBOARD_CARD = FLEET_TEMPLATE / "artifacts" / "dashboard-doi-xe.artifact.html"
LAYOUTS = FLEET_TEMPLATE / "skills" / "rendering-artifacts" / "references"
LAYOUT_FILES = ("mau-chi-so-so-sanh.html", "mau-chi-so-phan-ra.html", "mau-chi-so-bang.html", "mau-chi-so-xu-huong.html")


def _walk(html: str):
    """(phần tử component, thuộc tính, danh sách component cha) theo thứ tự xuất hiện; chỉ HTML thật của thẻ."""
    from html.parser import HTMLParser

    found: list[tuple[str, dict[str, str | None], tuple[str, ...]]] = []

    class Parser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack: list[str] = []

        def handle_starttag(self, tag, attrs):
            found.append((tag, dict(attrs), tuple(self.stack)))
            self.stack.append(tag)

        def handle_endtag(self, tag):
            if tag in self.stack:
                while self.stack.pop() != tag:
                    pass

    Parser().feed(html)
    return found


def _resolve(root, path: str):
    """Đường dẫn trong caiCard.data như cardKit.js (`a.b.0.c`, `.length` của mảng); không có → _MISSING."""
    current = root
    for part in str(path).split("."):
        if isinstance(current, list) and part == "length":
            current = len(current)
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        elif isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return _MISSING
    return current


_MISSING = object()


def _unresolved_binds(html: str, data: dict) -> list[str]:
    """Mọi đường dẫn mà component của thẻ đọc (bind, of, compare, labels, name-bind, mẫu {…}, trường theo dòng) mà `data`
    (số liệu thật theo `key` của nguồn) không có. `of`, `compare` nhận cả số gõ tay."""
    missing: list[str] = []
    parent_row: dict[str, object] = {}

    def need(path, scope, where):
        if _resolve(scope, path) is _MISSING:
            missing.append(f"{where}: {path}")

    def templates(text, scope, where):
        for path in re.findall(r"\{([^{}:]+)(?::\d)?\}", text or ""):
            need(path, scope, where)

    for tag, attrs, parents in _walk(html):
        if tag == "k-stat":
            for name in ("bind",):
                if attrs.get(name):
                    need(attrs[name], data, f"{tag}@{name}")
            for name in ("of", "compare"):
                if attrs.get(name) and not re.fullmatch(r"-?\d+(\.\d+)?", attrs[name]):
                    need(attrs[name], data, f"{tag}@{name}")
            templates(attrs.get("sub"), data, f"{tag}@sub")
        elif tag in ("k-bars", "k-breakdown", "k-table"):
            array = _resolve(data, attrs["bind"])
            need(attrs["bind"], data, f"{tag}@bind")
            first = array[0] if isinstance(array, list) and array else {}
            assert isinstance(first, dict) and first, f"{tag} bind {attrs['bind']} không phải mảng có dòng"
            parent_row[tag] = first
            for name in ("label", "value"):
                if attrs.get(name):
                    need(attrs[name], first, f"{tag}@{name}")
            templates(attrs.get("sub"), first, f"{tag}@sub")
        elif tag == "k-col":
            table = parent_row["k-table"]
            if attrs.get("key"):
                need(attrs["key"], table, "k-col@key")
            templates(attrs.get("text"), table, "k-col@text")
        elif tag == "k-trend":
            if attrs.get("labels"):
                need(attrs["labels"], data, "k-trend@labels")
        elif tag == "k-series":
            for name in ("bind", "name-bind"):
                if attrs.get(name):
                    need(attrs[name], data, f"k-series@{name}")
    return missing


def _dashboard_payload():
    """JSON thật mà fleet_get_dashboard trả (hàm dashboard_data + trường đồng hồ của _metric), theo `key` nguồn của thẻ."""
    from datetime import date, datetime, timedelta, timezone

    from test_fleet_db_server import _morning_rows, _scope, server_module  # cùng fixture đã dùng cho tool

    rows = []
    for offset in range(8):
        day = date(2026, 9, 29) - timedelta(days=offset)
        rows += _morning_rows(day, {f"D{n:02d}": _scope(30 - offset % 3, repair=2, parts=1, charging=3, locked=1,
                                                         demand=96.0) for n in range(1, 4)},
                              {f"KV0{k}": _scope(120 - offset, repair=8, parts=3, charging=12, locked=4, demand=97.0 - k)
                               for k in (1, 2, 3)})
    body, _ = server_module.dashboard_data(server_module.snapshot_index(rows), datetime(2026, 9, 29, 6, tzinfo=timezone(timedelta(hours=7))))
    import json as _json
    return _json.loads(_json.dumps({"connector": "fleet-db", "domain": "kpi", "tool": "fleet_get_dashboard", **body}))


def test_dashboard_card_is_a_template_card_built_only_from_components(loaded):
    """Spec 068 §8.2, acceptance 21: thẻ trong thư viện cho đúng role, nguồn là fleet_get_dashboard của A01 (check_template đã
    kiểm khi nạp), HTML chỉ có component, ≤ 60 000 ký tự, không mạng, qua artifact_html_problem."""
    from harness.runtime.types import ARTIFACT_MAX_CHARS, parse_artifact_header, artifact_html_problem
    from template.validate import artifact_source_problem

    template = loaded[0]
    card = {artifact.artifact_key: artifact for artifact in template.artifacts}["dashboard-doi-xe"]
    assert (card.title, card.default_size, card.roles, card.default_in_workspace) == (
        "Dashboard đội xe", "l", ("giam-doc-van-hanh", "quan-ly-doi-xe"), False)
    assert [source.model_dump() for source in card.sources] == [
        {"key": "dashboard", "agent_id": A01, "tool_id": "fleet_get_dashboard", "args": {}}]
    assert artifact_source_problem(template, A01, "fleet_get_dashboard") is None
    assert artifact_source_problem(template, A02, "fleet_get_dashboard") is not None  # chỉ A01 bind
    roles = {role.role_id: role for role in template.roles}
    for role_id in card.roles:  # người xem thẻ chạy được agent nguồn (A01)
        assert any(permission.action.value == "agent.execute" and permission.resource == f"agent:{A01}"
                   for permission in roles[role_id].permissions), role_id
    raw = DASHBOARD_CARD.read_text(encoding="utf-8")
    header, html = parse_artifact_header(raw)
    assert header["title"] == "Dashboard đội xe" and artifact_html_problem(html) is None and len(html) <= ARTIFACT_MAX_CHARS
    assert template.skill_blob(card.file.sha256) == raw.encode("utf-8")
    tags = {tag for tag, _, _ in _walk(html)}
    assert tags <= COMPONENT_TAGS, tags - COMPONENT_TAGS  # không div/script/style/class riêng, không Chart.js hay CDN
    assert {"k-stats", "k-trend", "k-cols", "k-breakdown", "k-table"} <= tags
    assert 'height="300"' in html and html.count("<k-stat ") == 4
    assert not re.search(r"https?:|<script|<style|class=|style=|data-cai-action", html)


def test_dashboard_card_binds_match_the_real_tool_json(loaded):
    """Spec 068 §8.2: `bind` trỏ vào đúng JSON fleet_get_dashboard trả (hàm dashboard_data của server), theo key `dashboard`."""
    html = DASHBOARD_CARD.read_text(encoding="utf-8")
    payload = _dashboard_payload()
    data = {"dashboard": payload}
    assert _unresolved_binds(html, data) == []
    # Số trên thẻ là số của tool: các đường dẫn chính có đúng giá trị (không bịa số).
    assert _resolve(data, "dashboard.moc.tong_xe") == payload["moc"]["tong_xe"] > 0
    assert _resolve(data, "dashboard.xu_huong.khu_vuc.2.id") == "KV03"
    assert len(payload["xu_huong"]["ngay"]) == len(payload["xu_huong"]["toan_doi"]) == 7
    # Đường dẫn sai bị phát hiện (kiểm chứng chính bộ kiểm).
    broken = html.replace("dashboard.moc.ty_le_san_sang", "dashboard.moc.ty_le_khong_co")
    assert _unresolved_binds(broken, data) == ["k-stat@bind: dashboard.moc.ty_le_khong_co"]


def test_rendering_artifacts_skill_ships_the_four_approved_layouts(loaded):
    """Spec 068 §8.5: bốn mẫu bố cục đã duyệt ở `references/` (không tính vào trần token), chỉ component, không ghi chú khuyên
    việc hay nút giao việc; mẫu xu hướng bind đúng JSON fleet_get_dashboard; SKILL.md giữ mục "Khi nào dựng" và description."""
    from harness.runtime.types import artifact_html_problem

    skill = {item.skill_id: item for item in loaded[0].skills}["rendering-artifacts"]
    assert sorted(path for path in skill.references if path.endswith(".html")) == sorted(
        f"references/{name}" for name in LAYOUT_FILES)
    assert "references/live-data.md" in skill.references
    for name in LAYOUT_FILES:
        text = (LAYOUTS / name).read_text(encoding="utf-8")
        body = re.sub(r"^<!--.*?-->\n", "", text, flags=re.S)
        assert artifact_html_problem(body) is None
        tags = {tag for tag, _, _ in _walk(body)}
        assert tags <= COMPONENT_TAGS and "k-stats" in tags, (name, tags)
        assert not re.search(r"data-cai-action|k-note|<script|<style|class=", body), name
        assert skill.references[f"references/{name}"] == text
    chart = (LAYOUTS / "mau-chi-so-xu-huong.html").read_text(encoding="utf-8")
    assert _unresolved_binds(chart, {"dashboard": _dashboard_payload()}) == []
    instructions = " ".join(skill.instructions.split())
    for name in LAYOUT_FILES:
        assert name.removesuffix(".html") in instructions, name
    # Mục "Khi nào dựng" và description giữ nguyên (chỉ đổi chỗ ghi thiếu số liệu: không `.k-note.warn`).
    assert "## Khi nào dựng" in instructions and "Tin nhắn bắt đầu bằng `/rendering-artifacts`: luôn dựng một thẻ" in instructions
    assert "Ngoài hai trường hợp trên: không dựng thẻ, trả lời bằng chữ" in instructions
    assert skill.description.startswith("Đọc trước khi gọi artifact_render. Chỉ dùng khi người dùng gọi skill này")
    assert skill.description.endswith("không dựng thẻ, kể cả khi câu trả lời có nhiều con số.")
    # Luật của §8.5 nằm trong skill: chữ ít, không ghi chú khuyên việc, không nút giao việc trừ khi người dùng yêu cầu.
    assert "k-note.warn" not in instructions
    for rule in ("**Không** ghi chú khuyên việc", "**không** nút giao việc", "tổng đặt cạnh số bằng `of`",
                 "một nhãn so sánh cho cả thẻ", "chính lượt này", "skill building-dashboards"):
        assert rule in instructions, rule


DRIVE_SLOTS = {"drive_root": "ROOT", "quy_dinh_chung": "QUY_DINH_CHUNG", "doi_xe": "DOI_XE", "ky_thuat": "KY_THUAT",
               "tram_sac": "TRAM_SAC", "dieu_phoi": "DIEU_PHOI", "canh_bao": "CANH_BAO", "ke_hoach": "KE_HOACH",
               "phuong_an": "PHUONG_AN", "bao_cao": "BAO_CAO"}
FLEET_SPACE = "org-green-sm-ban-quan-ly-doi-xe"


@pytest.fixture(scope="module")
def definition(loaded, google_fake_server):
    from template.loader import load_definition_dir

    return load_definition_dir(FLEET_TEMPLATE)


def test_drive_folders_are_slots_for_the_root_org_and_the_fleet_space(definition):
    """Spec 087 §11 (17/10/2026): thư mục Drive là slot bắt buộc; org gốc điền `env:GSM_DRIVE_*` từ file slot local
    (bản dựng của org gốc như trước khi có slot); space "Ban Quản lý đội xe" mở từ file space với đúng người giữ role
    giám sát, chỉ trợ lý quản trị tắt (không ai giữ `org-admin` trong space)."""
    from scripts.open_spaces import load_spaces_file
    from task_services.spaces import bind_space_people, render_space
    from template.people import Person
    from tests.template_fixtures import fixture_slots

    assert {name: (slot.type, slot.required) for name, slot in definition.slots.items()} == {
        name: ("drive_folder", True) for name in DRIVE_SLOTS}
    assert fixture_slots(FLEET_TEMPLATE) == {name: f"env:GSM_DRIVE_{env}" for name, env in DRIVE_SLOTS.items()}
    spec, slots = load_spaces_file(REPO / "configs" / "environments" / "local" / "spaces-green-sm.yaml")
    assert (spec.parent, spec.actor, [entry.name for entry in spec.spaces]) == (
        "org-green-sm", "user-fleet-admin", ["Ban Quản lý đội xe"])
    entry = spec.spaces[0]
    assert entry.template_id == "green_sm_fleet" and slots[entry.name] == fixture_slots(FLEET_TEMPLATE)

    template = render_space(definition.content, FLEET_SPACE, slots[entry.name])
    reads = {agent.member_id: list(agent.connector_scopes["google-workspace"].read) for agent in template.agents
             if "google-workspace" in agent.connector_scopes}
    assert reads[A01] == ["env:GSM_DRIVE_ROOT"] and template.org_id == FLEET_SPACE
    names = {person.principal_id: person.display_name
             for person in load_people_file(REPO / "configs/environments/local/people-green-sm.yaml").people}
    users = {member.member_id: Person(principal_id=member.member_id, display_name=names[member.member_id],
                                      org_id=FLEET_SPACE, role_ids=tuple(member.role_ids)) for member in entry.members}
    profiles, off = bind_space_people(template, users, {})
    assert off == {"gsm-admin-assistant"}
    assert {p.principal_id: p.supervisor_principal_id for p in profiles if p.kind == "agent"} == {
        agent: "user-fleet-manager" for agent in (A01, A02, A03, A04, A05)}
    # Admin org gốc (giữ space.manage) không có trong space.
    assert "user-fleet-admin" not in users
