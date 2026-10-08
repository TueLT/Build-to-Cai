"""Dashboard quản trị chỉ đọc trên PostgreSQL + HTTP (Spec 013 acceptance 1–4).

`_sample` + `_sample_b` seed từ people file local (có `user-sample-admin`, `user-b-admin` giữ role
`org-admin`). Flow thật của `_sample` (runner + model scripted) tạo run/request/proposal/decision/audit
của org-sample; `_sample_b` bind tool MCP của fixture server trong repo. Kiểm:

- quyền: admin org mình 200; user thường, user không role 403 (và có audit deny); admin org khác không
  thấy dữ liệu org này;
- sáu nhóm endpoint trả dữ liệu thật, chỉ metadata (không objective, payload, comment, giá trị Template);
- kết nối: server chạy → truy cập được; server tắt → không truy cập được mà trang vẫn 200; drift;
- trace: có `CAI_TRACE_URL_TEMPLATE` → link, không có → không link.

Model scripted, dữ liệu tổng hợp; không gọi model/network thật ngoài fixture MCP server loopback.
"""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select, text

from api.main import create_app
from harness.coordination import runner
from observability.ids import trace_id_for
from persistence.audit import append_audit
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, proposals, runs, turn_requests
from task_services import admin as admin_module
from task_services.platform import PlatformServices
from template.loader import load_template_dir
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from tests.mcp_support import use_directory
from test_effect_routing import ORG_B, REPO, seed_template, start_chat, worker_for
from test_template_platform import CONFIG, MANAGER, NO_ROLE, ORCH, ORG, PEOPLE, TemplateFlowModel
from tests.template_fixtures import FIXTURE_TEMPLATES

ADMIN, ADMIN_B, DESK_HEAD = "user-sample-admin", "user-b-admin", "user-b-desk-head"
V1 = "/api/v1/admin"
ROUTES = ("overview", "runs", "requests", "approvals", "connectors", "audit", "template-versions")
OBJECTIVE = "Phân tích đơn xuất trễ ở kho-a (tổng hợp, admin)."


def headers(user):
    return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}


def reachable_probe(monkeypatch):
    """Probe riêng mỗi test (không dùng cache của test khác)."""
    probe = admin_module.ConnectorProbe()
    monkeypatch.setattr(admin_module, "DEFAULT_PROBE", probe)
    return probe


@pytest.fixture(scope="module")
def dashboard(engine, database_url):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_ENV", "test")
        monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
        monkeypatch.delenv("CAI_TRACE_URL_TEMPLATE", raising=False)
        monkeypatch.setattr(runner, "OpenAIModelPort", TemplateFlowModel)
        TemplateFlowModel.contexts, TemplateFlowModel.instructions = [], []
        seed_template(engine, "_sample", ORG)
        seed_template(engine, "_sample_b", ORG_B)
        app = create_app()
        app.state.services = PlatformServices(engine, policies=policy_repository(engine))
        with TestClient(app) as client, postgres_checkpointer(database_url) as checkpointer:
            start_chat(client, headers, MANAGER, ORCH, OBJECTIVE)
            worker = worker_for(engine, checkpointer, ORG)
            processed = worker.poll_once()
            assert processed.status == "waiting_human", processed
            run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
            # Từ chối (không tạo task cho reviewer): test khác trong phiên giả định chưa có task giao reviewer.
            view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(MANAGER)).json()
            decided = client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(MANAGER), json={
                "proposal_revision": view["revision"], "expected_version": view["version"], "choice": "reject"})
            assert decided.status_code == 202, decided.text
            worker.resume_decided_runs()
            with engine.connect() as conn:
                request_id = conn.execute(select(turn_requests.c.request_id).where(
                    turn_requests.c.run_id == processed.run_id)).scalar_one()
            yield client, {"run_id": processed.run_id, "proposal_id": run["proposal_id"], "request_id": request_id}


def get(client, path, user=ADMIN, **params):
    return client.get(f"{V1}/{path}", params=params, headers=headers(user))


# --- Quyền (acceptance 1) ---


@pytest.mark.parametrize("path", ROUTES)
def test_admin_of_own_org_can_read_every_tab(dashboard, path, monkeypatch):
    client, _ = dashboard
    reachable_probe(monkeypatch)
    for user in (ADMIN, ADMIN_B):
        response = get(client, path, user)
        assert response.status_code == 200, (path, user, response.text[:300])


@pytest.mark.parametrize("user", [MANAGER, NO_ROLE, DESK_HEAD, "user-b-no-role"])
@pytest.mark.parametrize("path", ROUTES)
def test_normal_and_no_role_users_are_forbidden(dashboard, path, user):
    client, _ = dashboard
    response = get(client, path, user)
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "forbidden"


def test_diff_route_checks_permission_before_version_lookup(dashboard):
    client, _ = dashboard
    assert get(client, "template-versions/diff", MANAGER, from_version=1, to_version=999).status_code == 403
    assert get(client, "template-versions/diff", ADMIN, from_version=1, to_version=999).status_code == 404


def test_denied_admin_view_is_audited(dashboard, engine):
    client, _ = dashboard
    assert get(client, "overview", MANAGER).status_code == 403
    with engine.connect() as conn:
        row = conn.execute(select(audit_events).where(
            audit_events.c.org_id == ORG, audit_events.c.actor_id == MANAGER,
            audit_events.c.event == "authorization:admin.view").order_by(audit_events.c.created_seq.desc())).first()
    assert (row.decision, row.resource_type, row.resource_id) == ("deny", "admin", ORG)


def test_admin_of_other_org_sees_no_data_of_this_org(dashboard):
    client, ids = dashboard
    runs_b = get(client, "runs", ADMIN_B, limit=100).json()["items"]
    assert ids["run_id"] not in {item["run_id"] for item in runs_b}
    requests_b = get(client, "requests", ADMIN_B, limit=100).json()["items"]
    assert ids["request_id"] not in {item["request_id"] for item in requests_b}
    approvals_b = get(client, "approvals", ADMIN_B, limit=100).json()["items"]
    assert ids["proposal_id"] not in {item["proposal_id"] for item in approvals_b}
    audit_b = get(client, "audit", ADMIN_B, actor_id=MANAGER).json()["items"]
    assert audit_b == []
    assert get(client, "overview", ADMIN_B).json()["org_id"] == ORG_B


# --- Sáu tab (acceptance 2), chỉ metadata ---


def test_overview_counts_last_24_hours(dashboard):
    client, _ = dashboard
    body = get(client, "overview").json()
    assert body["org_id"] == ORG
    assert body["runs_running"] >= 0 and body["runs_failed"] >= 0 and body["dead_letters"] >= 0
    assert body["tracing_enabled"] is False and body["trace_links_enabled"] is False


OVERVIEW_COUNTS = ("runs_running", "runs_waiting", "runs_failed", "approvals_pending", "approvals_expired",
                   "dead_letters", "tool_call_errors")


def test_overview_current_status_ignores_age_events_use_24h_window(dashboard, engine):
    """Đang chạy/chờ/phê duyệt đang chờ đếm theo trạng thái hiện tại dù tạo từ lâu; run lỗi và phê duyệt
    hết hạn chỉ đếm khi sự kiện rơi vào 24 giờ gần nhất (quyết định Project Lead, platform-core §15)."""
    client, ids = dashboard
    tag = uuid.uuid4().hex[:8]
    with engine.connect() as conn:
        scope_ref = conn.execute(select(runs.c.execution_scope_ref).where(runs.c.run_id == ids["run_id"])).scalar_one()
    old, recent = text("now() - interval '3 days'"), text("now() - interval '1 hour'")

    def run_row(suffix, status, updated_at):
        return {"run_id": f"run-overview-{tag}-{suffix}", "org_id": ORG, "initiator_id": MANAGER, "agent_id": ORCH,
                "execution_scope_ref": scope_ref, "objective": "tổng hợp", "status": status,
                "created_at": old, "updated_at": updated_at}

    new_runs = [
        run_row("running", "running", old), run_row("queued", "queued", old),
        run_row("waiting", "waiting_human", old), run_row("children", "waiting_children", old),
        run_row("failed-old", "failed", old), run_row("failed-recent", "failed", recent),
    ]
    anchor = new_runs[0]["run_id"]

    def proposal_row(suffix, expires_at):
        return {"proposal_id": f"prop-overview-{tag}-{suffix}", "revision": 1, "org_id": ORG, "run_id": anchor,
                "action": "step.approval", "recipient_ref": MANAGER, "approver_ref": MANAGER,
                "payload_ref": f"payload-overview-{tag}-{suffix}", "payload": {}, "content_digest": "sha256:0",
                "status": "pending", "expires_at": expires_at, "created_at": old}

    new_proposals = [
        proposal_row("pending", text("now() + interval '1 day'")),
        proposal_row("expired-recent", recent), proposal_row("expired-old", text("now() - interval '2 days'")),
    ]
    before = get(client, "overview").json()
    try:
        with engine.begin() as conn:
            conn.execute(insert(runs).values(new_runs))
            conn.execute(insert(proposals).values(new_proposals))
        after = get(client, "overview").json()
    finally:
        with engine.begin() as conn:
            conn.execute(delete(proposals).where(proposals.c.proposal_id.in_([row["proposal_id"] for row in new_proposals])))
            conn.execute(delete(runs).where(runs.c.run_id.in_([row["run_id"] for row in new_runs])))
    delta = {key: after[key] - before[key] for key in OVERVIEW_COUNTS}
    assert delta == {"runs_running": 1, "runs_waiting": 3, "runs_failed": 1, "approvals_pending": 1,
                     "approvals_expired": 1, "dead_letters": 0, "tool_call_errors": 0}


def test_runs_list_metadata_only_with_trace_id(dashboard):
    client, ids = dashboard
    response = get(client, "runs", agent_id=ORCH)
    item = next(item for item in response.json()["items"] if item["run_id"] == ids["run_id"])
    # Spec 038: trace_id = id của run trong hệ tracing (UUID suy từ run_id; run gốc = trace id LangSmith).
    assert item["trace_id"] == trace_id_for(ids["run_id"]) and item["trace_url"] is None
    assert item["initiator_id"] == MANAGER and item["request_id"] == ids["request_id"]
    assert "objective" not in item and OBJECTIVE not in response.text
    assert all(entry["status"] == "failed" for entry in get(client, "runs", status="failed").json()["items"])
    assert get(client, "runs", status="khong-co").status_code == 422


def test_trace_link_only_when_template_configured(dashboard, monkeypatch):
    client, ids = dashboard
    monkeypatch.setenv("CAI_TRACE_URL_TEMPLATE", "https://trace.example.test/runs/{trace_id}?view=tree")
    item = next(item for item in get(client, "runs").json()["items"] if item["run_id"] == ids["run_id"])
    assert item["trace_url"] == f"https://trace.example.test/runs/{trace_id_for(ids['run_id'])}?view=tree"
    assert get(client, "overview").json()["trace_links_enabled"] is True
    monkeypatch.setenv("CAI_TRACE_URL_TEMPLATE", "")
    item = next(item for item in get(client, "runs").json()["items"] if item["run_id"] == ids["run_id"])
    assert item["trace_url"] is None
    monkeypatch.setenv("CAI_TRACE_URL_TEMPLATE", "ftp://khong-hop-le")
    assert get(client, "runs").status_code == 503


def test_runs_pagination_by_sequence(dashboard):
    client, _ = dashboard
    first = get(client, "runs", limit=1).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = get(client, "runs", limit=1, cursor=first["next_cursor"]).json()
    assert second["items"][0]["sequence"] < first["items"][0]["sequence"]
    assert get(client, "audit", limit=1, cursor=first["next_cursor"]).status_code == 422  # cursor khác loại list
    assert get(client, "runs", limit=101).status_code == 422


def test_requests_show_lease_attempts_and_dead_letters(dashboard, engine):
    client, ids = dashboard
    item = next(item for item in get(client, "requests").json()["items"] if item["request_id"] == ids["request_id"])
    assert item["status"] == "finished" and item["attempts"] >= 0 and item["lease_expires_at"] is None
    assert {"next_attempt_at", "failure_code", "enqueue_sequence"} <= item.keys()
    failed = get(client, "requests", status="failed").json()["items"]
    assert all(entry["status"] == "failed" for entry in failed)


def test_approvals_show_kind_state_decider_without_payload(dashboard):
    client, ids = dashboard
    response = get(client, "approvals", kind="effect")
    item = next(item for item in response.json()["items"] if item["proposal_id"] == ids["proposal_id"])
    assert (item["kind"], item["status"], item["state"]) == ("effect", "rejected", "rejected")
    assert item["decision"]["actor_id"] == MANAGER and item["decision"]["choice"] == "reject"
    assert item["approver_ref"] == MANAGER and item["revision"] >= 1
    assert "payload" not in item and "comment" not in item["decision"]
    assert ids["proposal_id"] not in {entry["proposal_id"] for entry in get(client, "approvals", kind="step").json()["items"]}
    assert ids["proposal_id"] not in {entry["proposal_id"] for entry in get(client, "approvals", state="pending").json()["items"]}


def test_audit_search_filters_and_pagination(dashboard):
    client, _ = dashboard
    get(client, "overview", MANAGER)  # một deny admin.view để tìm
    denied = get(client, "audit", action="admin.view", decision="deny", actor_id=MANAGER).json()["items"]
    assert denied and all(item["event"] == "authorization:admin.view" and item["decision"] == "deny" for item in denied)
    allowed = get(client, "audit", action="authorization:admin.view", decision="allow").json()["items"]
    assert allowed and all(item["actor_id"] == ADMIN for item in allowed)
    page = get(client, "audit", limit=2).json()
    assert len(page["items"]) == 2 and page["items"][0]["sequence"] > page["items"][1]["sequence"]
    after = get(client, "audit", limit=2, cursor=page["next_cursor"]).json()["items"]
    assert after[0]["sequence"] < page["items"][1]["sequence"]
    assert get(client, "audit", decision="maybe").status_code == 422


def test_template_versions_and_field_diff_without_values(dashboard, engine):
    client, _ = dashboard
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    changed_text = "Chỉ dẫn đã sửa cho diff (tổng hợp)."
    agents = tuple(agent.model_copy(update={"instructions": changed_text}) if agent.member_id == ORCH else agent
                   for agent in template.agents)
    edited = template.model_copy(update={"agents": agents})
    profiles = bind_people(load_people_file(PEOPLE), edited)
    new_version = TemplateStore(engine).seed(edited, profiles, created_by="test-admin", force_new_version=True).version
    try:
        versions = get(client, "template-versions").json()["items"]
        assert versions[0]["version"] == new_version and versions[0]["current"] is True
        assert versions[0]["created_by"] == "test-admin" and versions[0]["digest"]
        assert [item["version"] for item in versions] == sorted((item["version"] for item in versions), reverse=True)
        diff = get(client, "template-versions/diff", from_version=new_version - 1, to_version=new_version)
        assert diff.status_code == 200, diff.text
        files = {item["file"]: item for item in diff.json()["files"]}
        assert files == {f"agents/{ORCH}.yaml": {"file": f"agents/{ORCH}.yaml", "change": "changed",
                                                 "fields": [{"path": "instructions", "change": "changed"}]}}
        assert changed_text not in diff.text
        same = get(client, "template-versions/diff", from_version=new_version, to_version=new_version).json()
        assert same["files"] == []
        # Admin org khác không tra được version của org này (version theo org).
        other = get(client, "template-versions", ADMIN_B).json()["items"]
        assert all(item["template_id"] == "_sample_b" for item in other)
    finally:
        seed_template(engine, "_sample", ORG)


# --- Kết nối (acceptance 3) ---


def test_connectors_reachable_in_sync_with_bound_agents(dashboard, monkeypatch, mcp_fixture_server):
    client, _ = dashboard
    reachable_probe(monkeypatch)
    body = get(client, "connectors", ADMIN_B).json()
    server = next(item for item in body["servers"] if item["server_ref"] == "env:MCP_SERVICEDESK_URL")
    assert server["origin"] == mcp_fixture_server.origin and server["allowlisted"] is True
    assert server["reachability"] == "reachable" and server["error_code"] is None
    assert server["tool_ids"] == ["ticket_lookup"]
    tool = next(item for item in body["tools"] if item["tool_id"] == "ticket_lookup")
    assert tool["drift"] == "in_sync" and tool["remote_tool"] == "lookup_ticket" and tool["risk_tier"] == "R"
    assert tool["bound_agents"] == ["kb-researcher"] and tool["input_schema_digest"]
    # Không URL đầy đủ (path) hay credential trong response.
    assert mcp_fixture_server.url not in json.dumps(body)
    # Lần mở tab thứ hai trong thời gian cache dùng kết quả cache.
    again = get(client, "connectors", ADMIN_B).json()
    assert next(item for item in again["servers"] if item["server_ref"])["cached"] is True


def test_connectors_unreachable_server_does_not_break_page(dashboard, monkeypatch, tmp_path, mcp_fixture_server):
    client, _ = dashboard
    reachable_probe(monkeypatch)
    closed = "http://127.0.0.1:9"  # cổng discard: không có server lắng nghe
    monkeypatch.setenv("MCP_SERVICEDESK_URL", f"{closed}/mcp")
    spare = "http://127.0.0.1:10"  # mục danh mục không binding nào dùng
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, "closed": f"{closed}/mcp",
                                          "spare": f"{spare}/mcp"})
    response = get(client, "connectors", ADMIN_B)
    assert response.status_code == 200, response.text
    server = next(item for item in response.json()["servers"] if item["server_ref"] == "env:MCP_SERVICEDESK_URL")
    assert server["reachability"] == "unreachable" and server["error_code"] in {"unavailable", "timeout"}
    tool = next(item for item in response.json()["tools"] if item["tool_id"] == "ticket_lookup")
    assert tool["drift"] == "unknown"
    # Origin còn trong allowlist mà không binding nào dùng: liệt kê, không kiểm tra. (Origin của fixture nay có
    # binding `directory:servicedesk` của tool ghi, Spec 022, nên được kiểm tra.)
    unused = next(item for item in response.json()["servers"] if item["origin"] == spare)
    assert (unused["allowlisted"], unused["reachability"]) == (True, "not_checked")


def test_connectors_server_outside_allowlist_is_blocked(dashboard, monkeypatch, tmp_path):
    client, _ = dashboard
    reachable_probe(monkeypatch)
    use_directory(monkeypatch, tmp_path, {})
    server = next(item for item in get(client, "connectors", ADMIN_B).json()["servers"] if item["server_ref"])
    assert (server["allowlisted"], server["reachability"], server["error_code"]) == (False, "blocked", "not_allowed")


def test_connectors_show_schema_drift(dashboard, monkeypatch, mcp_fixture_server):
    client, _ = dashboard
    from integrations.mcp_client import list_tools

    def drifted(target, settings):
        tools = list_tools(target, settings)
        for tool in tools:
            if tool.name == "lookup_ticket":
                tool.input_schema = {**tool.input_schema, "properties": {"ticket_id": {"type": "integer"}}}
        return tools

    monkeypatch.setattr(admin_module, "DEFAULT_PROBE", admin_module.ConnectorProbe(lister=drifted))
    tool = next(item for item in get(client, "connectors", ADMIN_B).json()["tools"] if item["tool_id"] == "ticket_lookup")
    assert (tool["drift"], tool["drift_reason"]) == ("drift", "schema_changed")


def test_connectors_recent_tool_calls_from_audit(dashboard, engine, monkeypatch):
    client, _ = dashboard
    reachable_probe(monkeypatch)
    call_id = uuid.uuid4().hex
    with engine.begin() as conn:
        append_audit(conn, org_id=ORG_B, actor_id=DESK_HEAD, event="tool_call", resource_type="tool",
                     resource_id="ticket_lookup", decision="allow", run_id="run-admin-test", agent_id="kb-researcher",
                     reason_code="timeout", payload_digest="sha256:args", call_id=call_id, connector="mcp",
                     target_origin="http://127.0.0.1:1", duration_ms=42)
    body = get(client, "connectors", ADMIN_B).json()
    call = next(item for item in body["recent_calls"] if item["call_id"] == call_id)
    assert (call["requester_id"], call["agent_id"], call["result"], call["duration_ms"]) == (
        DESK_HEAD, "kb-researcher", "timeout", 42)
    assert get(client, "overview", ADMIN_B).json()["tool_call_errors"] >= 1
    # Org không bind tool MCP: không có tool, chỉ allowlist (không kiểm tra).
    sample = get(client, "connectors", ADMIN).json()
    assert sample["tools"] == [] and all(item["reachability"] == "not_checked" for item in sample["servers"])
    assert call_id not in json.dumps(sample)


def test_unknown_identity_is_forbidden(dashboard):
    client, _ = dashboard
    assert get(client, "overview", "user-khong-ton-tai").status_code == 403
