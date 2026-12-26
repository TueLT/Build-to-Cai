"""Danh mục connector và quyền dùng tool theo agent (Spec 016 §2, §3, §4).

- Danh mục YAML: validate, origin, thay `CAI_MCP_ALLOWED_SERVERS` làm allowlist, `server_ref: directory:<id>`.
- `connector.manage` trên `org:<org_id>`: chỉ `org-admin` của hai Template mẫu.
- Quyền dùng tool của requester sinh từ `agent.execute` trên agent bind tool (và agent giao việc cho nó);
  `roles.yaml` mẫu không còn grant tool nào phía requester.
"""

import pytest

from governance.auth.actions import ACTION_REGISTRY, Action, ActionKind, ResourceType
from governance.auth.context import ExecutionContext, ExecutionScope, ResourceRef
from governance.auth.decision import Authorization, ReasonCode
from governance.auth.evaluator import PolicyEvaluator
from governance.auth.scopes import derive_scope_entries
from integrations.mcp_client import McpCallError, allowed_origins, check_tool_family, resolve_server
from integrations.mcp_directory import DirectoryError, load_directory, parse_directory
from task_services.connectors import tool_id_for
from template.connectors import McpParams
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.policy import Member, build_template_policy
from tests.mcp_support import use_directory
from tests.unit.test_admin_dashboard import ORG, ORG_B, _evaluator, _only_admin_permissions
from tests.unit.test_template_loader import PEOPLE, TEMPLATES, copy_sample, edit, errors

# --- Danh mục ---


def test_directory_parses_and_is_the_allowlist(monkeypatch, tmp_path):
    use_directory(monkeypatch, tmp_path, {"google-workspace": "https://mcp.example.test:8443/mcp",
                                          "servicedesk": "http://127.0.0.1:8765/mcp"},
                  **{"google-workspace": {"auth_ref": "env:MCP_GOOGLE_TOKEN", "risk_tier": "R"}})
    directory = load_directory()
    entry = directory.get("google-workspace")
    assert (entry.origin, entry.auth_ref, entry.risk_tier) == ("https://mcp.example.test:8443", "env:MCP_GOOGLE_TOKEN", "R")
    assert directory.get("servicedesk").risk_tier == "RX"  # mặc định an toàn hơn
    assert allowed_origins() == {"https://mcp.example.test:8443", "http://127.0.0.1:8765"}
    # Không đặt danh mục = không server nào được phép (fail closed như allowlist cũ).
    monkeypatch.delenv("CAI_MCP_DIRECTORY_FILE")
    assert allowed_origins() == frozenset()


@pytest.mark.parametrize(("text", "message"), [
    ("connectors: [{connector_id: A, name: x, url: 'https://a.test/mcp'}]", "connector_id"),
    ("connectors: [{connector_id: a, name: x, url: 'ftp://a.test'}]", "url phải là URL http"),
    ("connectors: [{connector_id: a, name: x, url: 'https://u:p@a.test/mcp'}]", "userinfo"),
    ("connectors: [{connector_id: a, name: x, url: 'https://a.test/mcp?token=1'}]", "userinfo, query"),
    ("connectors: [{connector_id: a, name: x, url: 'https://a.test/mcp', auth_ref: 'Bearer abc'}]", "auth_ref"),
    ("connectors: [{connector_id: a, name: x, url: 'https://a.test/mcp', risk_tier: W}]", "risk_tier"),
    ("connectors: [{connector_id: a, name: x, url: 'https://a.test/mcp'}, {connector_id: a, name: y, url: 'https://b.test/mcp'}]",
     "khai trùng"),
    ("connectors: [{connector_id: a, name: x, url: 'https://a.test/mcp', secret: 1}]", "Extra inputs"),
])
def test_directory_rejects_bad_entries(text, message):
    with pytest.raises(DirectoryError, match=message):
        parse_directory(text)


def test_tool_prefixes_split_one_server_into_entries(monkeypatch, tmp_path):
    """Spec 132 §1: server Meta phục vụ hai mục; mỗi mục chỉ bind/gọi được tool cùng họ tiền tố."""
    url = "http://127.0.0.1:8770/mcp"
    use_directory(monkeypatch, tmp_path, {"meta-pages": url, "meta-ads": url},
                  **{"meta-pages": {"tool_prefixes": ["facebook_", "instagram_", "meta_pages_"]},
                     "meta-ads": {"tool_prefixes": ["meta_ads_"]}})
    directory = load_directory()
    assert directory.get("meta-pages").tool_prefixes == ("facebook_", "instagram_", "meta_pages_")
    assert directory.get("meta-ads").origin == directory.get("meta-pages").origin
    pages = McpParams(server_ref="directory:meta-pages", remote_tool="facebook_list_pages", risk_tier="RX")
    check_tool_family(pages)
    check_tool_family(McpParams(server_ref="directory:meta-ads", remote_tool="meta_ads_insights", risk_tier="RX"))
    with pytest.raises(McpCallError) as error:
        check_tool_family(pages.model_copy(update={"remote_tool": "meta_ads_create_campaign"}))
    assert (error.value.code, error.value.field) == ("not_allowed", "remote_tool")
    # Pin manifest (seed/validate Template) từ chối trước khi gọi server.
    from template.discovery import discover_manifest
    with pytest.raises(McpCallError, match="không thuộc connector 'meta-pages'"):
        discover_manifest("ads_campaign", pages.model_copy(update={"remote_tool": "meta_ads_create_campaign"}))
    # Mục không khai tiền tố: mọi tool của server.
    check_tool_family(McpParams(server_ref="env:SOME_URL", remote_tool="anything", risk_tier="R"))
    for bad in ("['Facebook_']", "['']", "[" + ", ".join(f"p{i}_" for i in range(11)) + "]"):
        with pytest.raises(DirectoryError, match="tool_prefixes"):
            parse_directory(f"connectors: [{{connector_id: a, name: x, url: 'https://a.test/mcp', tool_prefixes: {bad}}}]")


def test_directory_ref_resolves_url_from_directory_only(monkeypatch, tmp_path):
    use_directory(monkeypatch, tmp_path, {"google-workspace": "http://127.0.0.1:8766/mcp"})
    params = McpParams(server_ref="directory:google-workspace", remote_tool="drive_search", risk_tier="RX")
    target = resolve_server(params, environment="test")
    assert (target.url, target.origin) == ("http://127.0.0.1:8766/mcp", "http://127.0.0.1:8766")
    with pytest.raises(McpCallError) as missing:
        resolve_server(params.model_copy(update={"server_ref": "directory:khong-co"}), environment="test")
    assert missing.value.code == "not_allowed"
    # Ngoài local/test: http bị chặn như mọi server (egress guard Spec 012 giữ nguyên).
    with pytest.raises(McpCallError, match="HTTPS"):
        resolve_server(params, environment="demo")
    with pytest.raises(ValueError):
        McpParams(server_ref="directory:Khong_Hop_Le", remote_tool="x", risk_tier="R")


def test_local_directory_lists_the_repo_servers(monkeypatch):
    monkeypatch.setenv("CAI_MCP_DIRECTORY_FILE", "configs/environments/local/mcp-directory.yaml")
    directory = load_directory()
    assert [(e.connector_id, e.origin) for e in directory.connectors] == [
        ("servicedesk", "http://127.0.0.1:8765"), ("fleet-db", "http://127.0.0.1:8768"),
        ("google-workspace", "http://127.0.0.1:8766"),
        ("google-personal", "http://127.0.0.1:8766"), ("meta-pages", "http://127.0.0.1:8770"),
        ("meta-ads", "http://127.0.0.1:8770"), ("web", "http://127.0.0.1:8773"),
        ("tiktok-content", "http://127.0.0.1:8771"), ("tiktok-ads", "http://127.0.0.1:8771"),
        ("google-ads", "http://127.0.0.1:8772"), ("google-analytics", "http://127.0.0.1:8772"),
        ("youtube", "http://127.0.0.1:8772"), ("search-console", "http://127.0.0.1:8772")]
    # Spec 018: Google kết nối tài khoản của org qua OAuth, server bắt buộc bearer chia sẻ.
    google = directory.get("google-workspace")
    assert (google.org_oauth, google.auth_ref, google.timeout_seconds) == (True, "env:CAI_GOOGLE_MCP_SHARED_TOKEN", 60)
    # Spec 175: một mục Google hai chế độ (mặc định Của từng người); mục cá nhân cũ ẩn, chỉ cho binding đã ghim.
    assert (google.account_modes, google.default_mode, google.listed) == (("personal", "shared"), "personal", True)
    personal = directory.get("google-personal")
    assert (personal.user_oauth, personal.auth_ref, personal.listed) == (True, "env:CAI_GOOGLE_MCP_SHARED_TOKEN", False)
    assert personal.account_modes == ("personal",)
    assert directory.get("servicedesk").org_oauth is False
    fleet = directory.get("fleet-db")
    assert (fleet.auth_ref, fleet.risk_tier, fleet.timeout_seconds) == (
        "env:CAI_LOCAL_DATA_MCP_SHARED_TOKEN", "R", 60)
    # Spec 132: một server Meta, hai mục tách bằng tool_prefixes; tool ghi luôn qua người duyệt.
    pages, ads = directory.get("meta-pages"), directory.get("meta-ads")
    assert (pages.tool_prefixes, pages.human_approval, pages.org_oauth) == (
        ("facebook_", "instagram_", "meta_pages_"), True, True)
    assert (ads.tool_prefixes, ads.human_approval, ads.preview_tool) == (("meta_ads_",), True, "meta_ads_preview_write")
    # Spec 133: một server TikTok, hai mục; họ content không khớp tool quảng cáo nào (`tiktok_ads_*`).
    content, tiktok_ads = directory.get("tiktok-content"), directory.get("tiktok-ads")
    assert content.human_approval and tiktok_ads.human_approval and content.origin == tiktok_ads.origin
    assert not any("tiktok_ads_create_campaign".startswith(prefix) for prefix in content.tool_prefixes)
    assert "tiktok_publish_video".startswith(content.tool_prefixes) and tiktok_ads.tool_prefixes == ("tiktok_ads_",)
    # Spec 134: một server Google marketing, bốn mục; chỉ Google Ads và YouTube có tool ghi (qua người duyệt).
    marketing = {connector_id: directory.get(connector_id)
                 for connector_id in ("google-ads", "google-analytics", "youtube", "search-console")}
    assert {entry.tool_prefixes for entry in marketing.values()} == {
        ("google_ads_",), ("google_analytics_",), ("youtube_",), ("search_console_",)}
    assert [connector_id for connector_id, entry in marketing.items() if entry.allow_write] == ["google-ads", "youtube"]
    assert all(entry.human_approval for connector_id, entry in marketing.items() if entry.allow_write)


def test_account_modes_follow_the_oauth_flags():
    """Spec 175 §1: cờ tài khoản quyết chế độ hỗ trợ; có cả hai thì bắt buộc khai mặc định, mặc định phải được hỗ trợ."""
    base = "connectors:\n  - {connector_id: g, name: G, url: 'http://127.0.0.1:1/mcp', auth_ref: 'env:T'"
    both = parse_directory(base + ", org_oauth: true, user_oauth: true, default_account_mode: shared}\n").get("g")
    assert (both.account_modes, both.default_mode) == (("personal", "shared"), "shared")
    assert both.mode_for("personal") == "personal" and both.mode_for(None) == "shared"
    org = parse_directory(base + ", org_oauth: true}\n").get("g")
    assert (org.account_modes, org.default_mode, org.mode_for("personal")) == (("shared",), "shared", "shared")
    user = parse_directory(base + ", user_oauth: true}\n").get("g")
    assert (user.account_modes, user.default_mode, user.mode_for("shared")) == (("personal",), "personal", "personal")
    plain = parse_directory("connectors: [{connector_id: s, name: S, url: 'http://127.0.0.1:1/mcp'}]").get("s")
    assert (plain.account_modes, plain.default_mode, plain.listed) == ((), None, True)
    with pytest.raises(DirectoryError, match="default_account_mode"):
        parse_directory(base + ", org_oauth: true, user_oauth: true}\n")
    with pytest.raises(DirectoryError, match="default_account_mode"):
        parse_directory(base + ", org_oauth: true, default_account_mode: personal}\n")
    with pytest.raises(DirectoryError):
        parse_directory(base + ", org_oauth: true, user_oauth: true, default_account_mode: both}\n")


def test_hidden_entry_still_resolves_for_pinned_bindings(monkeypatch, tmp_path):
    """Spec 175 §6: mục `listed: false` vẫn trong allowlist (binding cũ gọi được); chỉ bind mới bị từ chối."""
    from template.discovery import discover_manifest

    use_directory(monkeypatch, tmp_path, {"google-personal": "http://127.0.0.1:8766/mcp"},
                  **{"google-personal": {"auth_ref": "env:T", "user_oauth": True, "listed": False}})
    params = McpParams(server_ref="directory:google-personal", remote_tool="personal_drive_search", risk_tier="RX")
    assert resolve_server(params, environment="test").origin == "http://127.0.0.1:8766"
    with pytest.raises(McpCallError) as error:
        discover_manifest("personal_drive_search", params)
    assert (error.value.code, error.value.field) == ("connector_not_listed", "server_ref")


def test_org_oauth_entry_requires_auth_ref_and_org_header_is_sent(monkeypatch, tmp_path):
    with pytest.raises(DirectoryError, match="org_oauth"):
        parse_directory("connectors:\n  - {connector_id: g, name: G, url: 'http://127.0.0.1:1/mcp', org_oauth: true}\n")
    use_directory(monkeypatch, tmp_path, {"google-workspace": "http://127.0.0.1:8766/mcp"})
    params = McpParams(server_ref="directory:google-workspace", remote_tool="drive_search", risk_tier="RX")
    assert resolve_server(params, environment="test", org_id="org-sample-b").headers == {"X-Cai-Org-Id": "org-sample-b"}
    assert resolve_server(params, environment="test").headers == {}


def test_tool_id_for_remote_names():
    assert tool_id_for("drive_search") == "drive_search"
    assert tool_id_for("Search.Files-v2") == "search_files_v2"


# --- connector.manage ---


def test_connector_manage_is_effect_on_connector_resource():
    spec = ACTION_REGISTRY[Action.CONNECTOR_MANAGE]
    assert (spec.resource_type, spec.kind) == (ResourceType.CONNECTOR, ActionKind.EFFECT)


@pytest.mark.parametrize(("name", "org", "admin", "others"), [
    ("_sample", ORG, "user-sample-admin", ["user-sample-manager", "user-sample-director", "user-sample-no-role"]),
    ("_sample_b", ORG_B, "user-b-admin", ["user-b-desk-head", "user-b-ops-lead", "user-b-no-role"]),
])
def test_only_org_admin_gets_connector_manage(tmp_path, name, org, admin, others):
    # org-admin chỉ giữ connector.manage: kiểm quyền này không kéo theo quyền dùng tool.
    evaluator = _evaluator(name, _only_admin_permissions(tmp_path, name, {"connector.manage"}))

    def manage(user, resource_org=org):
        context = ExecutionContext(context_id="ctx", org_id=org, initiator_user_id=user)
        resource = ResourceRef(org_id=org, resource_type=ResourceType.CONNECTOR, resource_id=resource_org)
        return evaluator.authorize(context, Action.CONNECTOR_MANAGE, resource, payload_digest="d").authorization

    assert manage(admin) is Authorization.ALLOW
    assert all(manage(user) is Authorization.DENY for user in others)
    assert manage(admin, "org-khac") is Authorization.DENY
    # connector.manage không cho dùng tool hay đọc kết quả tool.
    context = ExecutionContext(context_id="ctx", org_id=org, initiator_user_id=admin)
    for action, rtype, rid in ((Action.TOOL_EXECUTE, ResourceType.TOOL, "ticket_lookup"),
                               (Action.SOURCE_READ, ResourceType.SOURCE, "metrics_query")):
        resource = ResourceRef(org_id=org, resource_type=rtype, resource_id=rid)
        assert evaluator.authorize(context, action, resource).authorization is Authorization.DENY


def test_connector_manage_only_on_own_org(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    added = []

    def append(data):
        added.append(len(data["roles"][3]["permissions"]))
        data["roles"][3]["permissions"].append({"action": "connector.manage", "resource": "agent:sample-orchestrator"})
    edit(directory / "roles.yaml", append)
    assert (f"roles.yaml: roles[3].permissions[{added[0]}].resource: action connector.manage không áp dụng cho resource agent:"
            in errors(directory))


# --- Quyền dùng tool theo agent (Spec 016 §4) ---


def test_sample_roles_have_no_requester_tool_grants():
    for name in ("_sample", "_sample_b"):
        template = load_template_dir(TEMPLATES / name)
        for role in template.roles:
            assert not any(p.action is Action.TOOL_EXECUTE for p in role.permissions), (name, role.role_id)
            if role.role_id in {"ops-manager", "desk-manager"}:  # requester: không khai tool nào
                assert not any(p.resource.startswith("tool:") for p in role.permissions), (name, role.role_id)


class _Scopes:
    def __init__(self, scope):
        self.scope = scope

    def resolve_scope(self, org_id, scope_ref):
        return self.scope if scope_ref == self.scope.scope_ref else None


def _policy(name):
    template = load_template_dir(TEMPLATES / name)
    profiles = bind_people(load_people_file(PEOPLE), template)
    members = [Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles]
    return build_template_policy(template, template_digest=template_digest(template), members=members)


def _tool_decision(policy, org, requester, agent, action, rtype, rid):
    entries = derive_scope_entries(policy, requester_id=requester, agent_id=agent)
    scope = ExecutionScope(scope_ref="scope-1", org_id=org, initiator_user_id=requester, agent_id=agent,
                           entries=frozenset(entries))
    context = ExecutionContext(context_id="ctx", org_id=org, initiator_user_id=requester, actor_agent_id=agent,
                               run_id="run-1", execution_scope_ref="scope-1")
    return PolicyEvaluator(policy, _Scopes(scope)).authorize(context, action, ResourceRef(
        org_id=org, resource_type=rtype, resource_id=rid))


def test_requester_tool_use_follows_agent_execute():
    policy = _policy("_sample_b")
    allowed = _tool_decision(policy, ORG_B, "user-b-desk-head", "kb-researcher", Action.TOOL_EXECUTE,
                             ResourceType.TOOL, "ticket_lookup")
    assert allowed.authorization is Authorization.ALLOW
    grants = {(g.principal_id, g.action, g.resource_id): g.grant_id for g in policy.grants}
    # Sinh từ agent.execute trên kb-researcher và từ chuỗi delegate (desk-orchestrator → triage-lead → kb-researcher).
    origins = {g.grant_id.split(":")[0] + ":" + g.grant_id.split(":")[1] for g in policy.grants
               if g.principal_id == "user-b-desk-head" and g.resource_id == "ticket_lookup"}
    assert {"agent_tool:kb-researcher", "agent_tool:desk-orchestrator", "agent_tool:triage-lead"} <= origins
    assert ("user-b-desk-head", Action.SOURCE_READ, "ticket_lookup") in grants
    # org-admin mẫu có agent.execute trên mọi agent → dùng được tool.
    admin = _tool_decision(policy, ORG_B, "user-b-admin", "kb-researcher", Action.TOOL_EXECUTE, ResourceType.TOOL,
                           "ticket_lookup")
    assert admin.authorization is Authorization.ALLOW
    # Không có agent.execute trên agent nào có tool → không dùng được (người không role, ops-lead).
    for user in ("user-b-ops-lead", "user-b-no-role"):
        denied = _tool_decision(policy, ORG_B, user, "kb-researcher", Action.TOOL_EXECUTE, ResourceType.TOOL,
                                "ticket_lookup")
        assert (denied.authorization, denied.reason_code) == (Authorization.DENY, ReasonCode.REQUESTER_DENIED)


def test_builtin_read_metrics_also_follows_agent_execute():
    policy = _policy("_sample")
    decision = _tool_decision(policy, ORG, "user-sample-manager", "stock-analyst", Action.SOURCE_READ,
                              ResourceType.SOURCE, "metrics_query")
    assert decision.authorization is Authorization.ALLOW
    # Không có agent.execute trên agent nào bind/delegate metrics_query → không dùng được (Spec 058: area-director nay
    # chạy được sample-orchestrator nên không còn là ví dụ này).
    no_role = _tool_decision(policy, ORG, "user-sample-no-role", "stock-analyst", Action.SOURCE_READ,
                             ResourceType.SOURCE, "metrics_query")
    assert no_role.authorization is Authorization.DENY
    # Corpus giữ readers (ADR 010): agent.execute không tự cấp knowledge.retrieve.
    assert not any(g.principal_id == "user-sample-manager" and g.grant_id.startswith("agent_tool:")
                   and g.action is Action.KNOWLEDGE_RETRIEVE for g in policy.grants)
