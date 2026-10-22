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
from tests.template_fixtures import load_template_dir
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
        monkeypatch.setenv("CAI_TRACING_ENABLED", "false")  # không phụ thuộc .env của máy chạy test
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


# --- Trace của run (Spec 062): chỉ cấu trúc, đọc qua LangSmith (giả trong test) ---


def _fake_runs(run_id):
    """Span giả theo dạng của SDK LangSmith: có thể kèm inputs/outputs để chắc chắn route không trả ra."""
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    from observability.ids import run_span_id
    base = datetime(2026, 10, 7, 9, 0, 0, tzinfo=timezone.utc)
    root, model, tool = str(run_span_id(run_id)), str(uuid.uuid4()), str(uuid.uuid4())
    return [
        SimpleNamespace(id=root, parent_run_id=None, name="agent-x", run_type="chain", start_time=base,
                        end_time=base + timedelta(seconds=5), error=None, total_tokens=None, inputs={"q": OBJECTIVE}),
        SimpleNamespace(id=model, parent_run_id=root, name="openai.responses", run_type="llm",
                        start_time=base, end_time=base + timedelta(seconds=2), error=None, total_tokens=1234,
                        outputs={"text": "BÍ MẬT"}),
        SimpleNamespace(id=tool, parent_run_id=root, name="tool:ticket_lookup", run_type="tool",
                        start_time=base + timedelta(seconds=2), end_time=base + timedelta(seconds=5),
                        error="TimeoutError: chờ quá 3000 ms và nội dung dài của model", total_tokens=None),
    ]


def trace_get(client, run_id, user=ADMIN):
    return client.get(f"{V1}/runs/{run_id}/trace", headers=headers(user))


@pytest.fixture
def tracing_on(monkeypatch):
    monkeypatch.setenv("CAI_TRACING_ENABLED", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_pt_khong-co-that")


def test_run_trace_off_when_tracing_disabled(dashboard, monkeypatch):
    client, ids = dashboard
    monkeypatch.setattr(admin_module, "fetch_trace_runs", lambda *_: pytest.fail("không được gọi LangSmith khi tắt"))
    body = trace_get(client, ids["run_id"]).json()
    assert body["state"] == "tracing_off" and body["spans"] == [] and body["trace_id"] == trace_id_for(ids["run_id"])


def test_run_trace_returns_structure_only(dashboard, monkeypatch, tracing_on):
    client, ids = dashboard
    monkeypatch.setattr(admin_module, "fetch_trace_runs", lambda settings, trace_id: _fake_runs(ids["run_id"]))
    response = trace_get(client, ids["run_id"])
    body = response.json()
    assert response.status_code == 200 and body["state"] == "ok" and body["total_ms"] == 5000
    assert [(s["depth"], s["kind"], s["status"]) for s in body["spans"]] == [
        (0, "agent", "ok"), (1, "model", "ok"), (1, "tool", "error")]
    assert body["total_tokens"] == 1234 and body["spans"][1]["tokens"] == 1234
    assert body["spans"][2]["error_code"] == "TimeoutError"  # chỉ phần đầu, không mang chữ dài của message
    assert OBJECTIVE not in response.text and "BÍ MẬT" not in response.text and "inputs" not in response.text


def test_run_trace_not_found_and_unavailable_states(dashboard, monkeypatch, tracing_on):
    client, ids = dashboard
    monkeypatch.setattr(admin_module, "fetch_trace_runs", lambda *_: [])
    assert trace_get(client, ids["run_id"]).json()["state"] == "not_found"

    def boom(*_):
        raise RuntimeError("401 lsv2_pt_khong-co-that https://api.smith.langchain.com")
    monkeypatch.setattr(admin_module, "fetch_trace_runs", boom)
    response = trace_get(client, ids["run_id"])
    assert response.status_code == 200 and response.json()["state"] == "unavailable"
    assert response.json()["error_type"] == "RuntimeError"  # chỉ tên loại lỗi, để chẩn đoán
    assert "lsv2_pt" not in response.text and "smith.langchain" not in response.text


def test_run_trace_requires_admin_and_same_org(dashboard, monkeypatch, tracing_on):
    client, ids = dashboard
    monkeypatch.setattr(admin_module, "fetch_trace_runs", lambda *_: pytest.fail("không được gọi LangSmith"))
    assert trace_get(client, ids["run_id"], MANAGER).status_code == 403
    assert trace_get(client, ids["run_id"], ADMIN_B).status_code == 404  # run của org khác
    assert trace_get(client, "run_khong-co", ADMIN).status_code == 404


# --- Số liệu 24 giờ theo agent (Spec 062) ---


def test_agent_stats_counts_only_numbers_for_own_org(dashboard):
    client, ids = dashboard
    body = get(client, "agent-stats").json()
    assert body["agents"] and all(len(item["hourly"]) == 24 for item in body["agents"])
    orch = next(item for item in body["agents"] if item["agent_id"] == ORCH)
    assert orch["runs"] >= 1 and sum(orch["hourly"]) == orch["runs"]
    assert orch["succeeded"] + orch["failed"] <= orch["runs"]
    assert OBJECTIVE not in json.dumps(body)
    assert len(body["hourly"]) == 24 and len(body["hourly_failed"]) == 24
    assert sum(body["hourly"]) == sum(item["runs"] for item in body["agents"])
    assert sum(body["hourly_failed"]) == sum(item["failed"] for item in body["agents"])
    other = get(client, "agent-stats", ADMIN_B).json()
    assert ORCH not in {item["agent_id"] for item in other["agents"]}


@pytest.mark.parametrize("user", [MANAGER, NO_ROLE, DESK_HEAD])
def test_agent_stats_forbidden_without_admin_view(dashboard, user):
    client, _ = dashboard
    assert get(client, "agent-stats", user).status_code == 403


def test_runs_root_only_filter_drops_child_runs(dashboard):
    client, _ = dashboard
    everything = get(client, "runs", limit=100).json()["items"]
    roots = get(client, "runs", root_only="true", limit=100).json()["items"]
    assert roots and all(item["parent_run_id"] is None for item in roots)
    assert {item["run_id"] for item in roots} == {item["run_id"] for item in everything if item["parent_run_id"] is None}


# --- Số liệu theo thời gian của tab Trace (Spec 062) ---


@pytest.mark.parametrize("range_,buckets", [("24h", 24), ("7d", 28), ("14d", 28)])
def test_run_metrics_shape_per_range(dashboard, range_, buckets):
    client, _ = dashboard
    body = get(client, "run-metrics", range=range_).json()
    assert len(body["buckets"]) == buckets and body["range"] == range_
    series = body["series"][0]
    for field in ("runs", "success", "error", "p50_ms", "p99_ms", "tool_calls", "tool_errors"):
        assert len(series[field]) == buckets
    assert all(series["success"][i] + series["error"][i] <= series["runs"][i] for i in range(buckets))
    assert OBJECTIVE not in json.dumps(body)


def test_run_metrics_group_by_agent_and_org_scope(dashboard):
    client, _ = dashboard
    grouped = get(client, "run-metrics", group_by="agent").json()
    assert ORCH in {item["key"] for item in grouped["series"]} and "all" not in {item["key"] for item in grouped["series"]}
    flat = get(client, "run-metrics").json()
    assert sum(flat["series"][0]["runs"]) == sum(sum(item["runs"]) for item in grouped["series"])
    other = get(client, "run-metrics", ADMIN_B, group_by="agent").json()
    assert ORCH not in {item["key"] for item in other["series"]}


def test_run_metrics_validates_params_and_permission(dashboard):
    client, _ = dashboard
    assert get(client, "run-metrics", range="1y").status_code == 422
    assert get(client, "run-metrics", group_by="user").status_code == 422
    assert get(client, "run-metrics", MANAGER).status_code == 403


# --- Lời gọi LLM, token, chi phí và điểm phản hồi (đọc LangSmith, giả trong test) (Spec 062) ---


def _fake_llm(since):
    from datetime import timedelta
    from types import SimpleNamespace
    start = since + timedelta(hours=3, minutes=5)
    return [SimpleNamespace(start_time=start, end_time=start + timedelta(seconds=2), error=None, prompt_tokens=120, completion_tokens=30,
                            total_cost=0.0123, extra={"metadata": {"ls_model_name": "gpt-test"}, "inputs": OBJECTIVE})]


@pytest.fixture
def fresh_langsmith_cache(monkeypatch):
    admin_module.LANGSMITH_METRICS_CACHE.clear()
    admin_module.LANGSMITH_REFRESHING.clear()
    monkeypatch.setattr(admin_module, "spawn_background", lambda work: work())  # làm mới ở nền chạy đồng bộ trong test
    yield
    admin_module.LANGSMITH_METRICS_CACHE.clear()
    admin_module.LANGSMITH_REFRESHING.clear()


def test_llm_metrics_off_when_tracing_disabled(dashboard, monkeypatch, fresh_langsmith_cache):
    client, _ = dashboard
    monkeypatch.setattr(admin_module, "fetch_llm_runs", lambda *_: pytest.fail("không được gọi LangSmith khi tắt"))
    body = get(client, "llm-metrics").json()
    assert body["state"] == "tracing_off" and len(body["buckets"]) == 28


def test_llm_metrics_totals_group_by_model_and_no_content(dashboard, monkeypatch, tracing_on, fresh_langsmith_cache):
    client, _ = dashboard
    monkeypatch.setattr(admin_module, "fetch_llm_runs", lambda settings, since, until: admin_module.TraceRead(_fake_llm(since), False))
    response = get(client, "llm-metrics", group_by="model")
    body = response.json()
    assert body["state"] == "ok" and [item["key"] for item in body["series"]] == ["gpt-test"]
    series = body["series"][0]
    assert sum(series["calls"]) == 1 and sum(series["prompt_tokens"]) == 120 and abs(sum(series["cost_usd"]) - 0.0123) < 1e-9
    assert OBJECTIVE not in response.text and "inputs" not in response.text


def test_llm_metrics_unavailable_hides_message_and_is_cached(dashboard, monkeypatch, tracing_on, fresh_langsmith_cache):
    client, _ = dashboard
    calls = []

    def boom(*_):
        calls.append(1)
        raise RuntimeError("401 lsv2_pt_khong-co-that https://api.smith.langchain.com")
    monkeypatch.setattr(admin_module, "fetch_llm_runs", boom)
    response = get(client, "llm-metrics")
    assert response.json()["state"] == "unavailable" and response.json()["error_type"] == "RuntimeError"
    assert "lsv2_pt" not in response.text and "smith.langchain" not in response.text
    # Lỗi không được cache: gọi lại thì thử lại.
    get(client, "llm-metrics")
    assert len(calls) == 2
    monkeypatch.setattr(admin_module, "fetch_llm_runs", lambda settings, since, until: admin_module.TraceRead(_fake_llm(since), False))
    get(client, "llm-metrics")
    monkeypatch.setattr(admin_module, "fetch_llm_runs", lambda *_: pytest.fail("phải dùng cache"))
    assert get(client, "llm-metrics").json()["state"] == "ok"


def test_feedback_metrics_reads_scores_and_requires_admin(dashboard, monkeypatch, tracing_on, fresh_langsmith_cache):
    from datetime import timedelta
    from types import SimpleNamespace
    client, _ = dashboard
    monkeypatch.setattr(admin_module, "fetch_feedback_runs", lambda settings, since, until: admin_module.TraceRead([SimpleNamespace(
        start_time=since + timedelta(hours=1), feedback_stats={"correct": {"n": 2, "avg": 0.5}})], False))
    body = get(client, "feedback-metrics").json()
    assert body["state"] == "ok" and body["series"][0]["key"] == "correct" and sum(body["series"][0]["count"]) == 2
    assert get(client, "feedback-metrics", MANAGER).status_code == 403
    assert get(client, "llm-metrics", MANAGER).status_code == 403


def test_langsmith_metrics_stale_while_revalidate_and_warm_on_trace_tab(dashboard, monkeypatch, tracing_on, fresh_langsmith_cache):
    client, _ = dashboard
    calls = []

    def fetch(settings, since, until):
        calls.append(1)
        return admin_module.TraceRead(_fake_llm(since), False)
    monkeypatch.setattr(admin_module, "fetch_llm_runs", fetch)
    monkeypatch.setattr(admin_module, "fetch_feedback_runs", lambda settings, since, until: admin_module.TraceRead([], False))
    # Mở tab Trace (route số liệu từ DB) làm nóng bản mặc định ở nền: lúc bấm sang Lời gọi LLM đã có sẵn.
    assert get(client, "run-metrics").status_code == 200
    assert len(calls) == 1
    assert get(client, "llm-metrics").json()["state"] == "ok" and len(calls) == 1
    # Bản cũ (quá hạn tươi, chưa quá hạn cũ) vẫn được trả ngay và được làm mới ở nền.
    key = next(iter(admin_module.LANGSMITH_METRICS_CACHE))
    stamp, view = admin_module.LANGSMITH_METRICS_CACHE[key]
    admin_module.LANGSMITH_METRICS_CACHE[key] = (stamp - admin_module.LANGSMITH_CACHE_SECONDS - 5, view)
    assert get(client, "llm-metrics").json()["state"] == "ok"
    assert len(calls) == 2



def test_traces_list_all_from_langsmith_with_db_enrichment_and_no_content(dashboard, monkeypatch, tracing_on, fresh_langsmith_cache):
    import uuid
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    client, info = dashboard
    own = uuid.UUID(hex=info["run_id"].removeprefix("run_"))
    stranger = uuid.uuid4()
    calls = []

    def fetch(settings, since, until):
        calls.append((since, until))
        start = datetime.now(timezone.utc) - timedelta(minutes=5)
        return admin_module.TraceRead([
            SimpleNamespace(id=own, name="orchestrator", start_time=start, end_time=start + timedelta(seconds=3), error=None,
                            total_tokens=150, total_cost=0.0123, inputs={"q": OBJECTIVE}),
            # Trace không thuộc run nào của org: vẫn hiện (lấy hết từ LangSmith) nhưng không có agent/run để mở chi tiết.
            SimpleNamespace(id=stranger, name="other", start_time=start, end_time=None, error="boom", total_tokens=9, total_cost=None)], False)
    monkeypatch.setattr(admin_module, "fetch_root_traces", fetch)
    response = get(client, "traces")
    body = response.json()
    assert body["state"] == "ok" and body["total"] == 2 and body["matched"] == 1 and len(calls) == 1
    by_id = {row["trace_id"]: row for row in body["traces"]}
    mine, other = by_id[str(own)], by_id[str(stranger)]
    assert mine["run_id"] == info["run_id"] and mine["agent_id"] and mine["state"] == "ok" and mine["duration_ms"] == 3000
    assert mine["total_tokens"] == 150 and abs(mine["total_cost_usd"] - 0.0123) < 1e-9
    assert other["run_id"] is None and other["agent_id"] is None and other["state"] == "error"
    assert OBJECTIVE not in response.text and "inputs" not in response.text
    assert get(client, "traces", MANAGER).status_code == 403


def test_traces_list_off_and_unavailable(dashboard, monkeypatch, fresh_langsmith_cache):
    client, _ = dashboard
    monkeypatch.setattr(admin_module, "fetch_root_traces", lambda *_: pytest.fail("không được gọi LangSmith khi tắt"))
    assert get(client, "traces").json()["state"] == "tracing_off"


def test_cost_metrics_come_from_the_usage_ledger_not_langsmith(dashboard, engine, monkeypatch, tracing_on):
    """Spec 122 §7: tab Chi phí đọc sổ usage của cAI (mọi lời gọi provider có usage), không gọi LangSmith."""
    from harness.runtime.metering import MeterScope, UsageEvent
    from harness.runtime.pricing import UsageCounts, load_prices
    from persistence.tenancy import tenant_scope
    from persistence.usage_ledger import UsageLedger

    client, _ = dashboard
    monkeypatch.setattr(admin_module, "fetch_cost_runs", lambda *_: pytest.fail("chi phí không lấy từ LangSmith"))
    monkeypatch.setattr(admin_module, "fetch_llm_runs", lambda *_: pytest.fail("chi phí không lấy từ LangSmith"))

    def totals():
        body = get(client, "cost-metrics").json()
        assert body["state"] == "ok" and body["group_by"] == "none" and len(body["series"]) == 1
        series = body["series"][0]
        return (sum(series["calls"]), sum(series["prompt_tokens"]), sum(series["completion_tokens"]),
                round(sum(series["cost_usd"]), 6))

    before = totals()
    ledger = UsageLedger(engine, load_prices(str(CONFIG)), cache_seconds=0)
    with tenant_scope(ORG):
        for purpose in ("agent", "approval"):  # lời gọi phụ (duyệt tự động) cũng tính
            ledger.record(UsageEvent(provider="openai", model="gpt-5.6-luna", billing="platform",
                                     scope=MeterScope(org_id=ORG, run_id=None, agent_id=None, purpose=purpose),
                                     usage=UsageCounts(input_tokens=1_000, output_tokens=100)))
    calls, prompt, completion, cost = totals()
    # gpt-5.6-luna: 1 000 × $0,20 + 100 × $1,20 / MTok = $0,00032 mỗi lời gọi.
    assert (calls - before[0], prompt - before[1], completion - before[2]) == (2, 2_000, 200)
    assert cost - before[3] == pytest.approx(0.00064, abs=1e-9)
    assert get(client, "cost-metrics", MANAGER).status_code == 403


def test_audit_scope_significant_hides_routine_views_but_keeps_denials_and_explicit_action(dashboard):
    client, _ = dashboard
    get(client, "overview", MANAGER)  # lượt xem admin.view bị từ chối: vẫn phải hiện
    get(client, "overview")           # lượt xem admin.view được phép: là nhiễu
    everything = get(client, "audit", limit=100).json()["items"]
    assert any(item["event"] == "authorization:admin.view" and item["decision"] == "allow" for item in everything)

    significant = get(client, "audit", scope="significant", limit=100).json()["items"]
    routine = [item for item in significant if item["decision"] == "allow"
               and item["event"].startswith("authorization:") and item["event"].endswith((".read", ".view"))]
    assert routine == []
    assert any(item["event"] == "authorization:admin.view" and item["decision"] == "deny" for item in significant)
    # Lọc theo action cụ thể thì scope không áp dụng: người dùng đang tìm đúng loại sự kiện đó.
    searched = get(client, "audit", scope="significant", action="admin.view", decision="allow").json()["items"]
    assert searched and all(item["event"] == "authorization:admin.view" for item in searched)
    assert get(client, "audit", scope="nonsense").status_code == 422
