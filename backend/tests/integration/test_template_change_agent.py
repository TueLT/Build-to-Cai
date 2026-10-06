"""Agent gửi yêu cầu sửa Template thay requester (Spec 058 §8) trên PostgreSQL + HTTP + runner thật.

`_sample`: `sample-orchestrator` bind built-in `template_change`; `user-sample-director` (area-director) có
`agent.execute` trên agent đó + `template.propose`, không có quyền ghi. Kiểm:

- requester nhờ agent trong chat → agent gọi `template_change` với phần thay đổi → yêu cầu `template.change` chờ admin
  duyệt (ghép vào bản hiện hành: quyền thêm/gỡ), có nguồn "qua agent"; agent trả lời, run xong, hội thoại không bị khóa;
- admin duyệt qua route chung → worker áp bằng quyền admin;
- requester thiếu `template.propose` (manager) → tool lỗi `not_allowed`, không có yêu cầu;
- requester có quyền ghi (admin) → tool lỗi `not_allowed` (sửa trực tiếp), không có yêu cầu;
- `template.propose` của agent không lan sang người chạy agent (manager vẫn không có).

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import json
import pytest
from sqlalchemy import func, select

from governance.auth.actions import Action, ResourceType
from harness.coordination import runner
from harness.runtime.types import FinalOutcome, PermissionChange, TemplateChangeQuery, ToolRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import proposals
from task_services.platform import Denied
from task_services.template_changes import TemplateChangeServices
from test_effect_routing import api, seed_template, start_chat, worker_for  # noqa: F401  (fixture `api`)
from test_template_platform import MANAGER, ORCH, ORG

ADMIN, DIRECTOR = "user-sample-admin", "user-sample-director"
NEW_PERMISSION = PermissionChange(action="agent.read", resource="agent:stock-analyst")


class TemplateChangeModel:
    """Lượt 1: gọi `template_change` (sửa role reviewer: đổi chức danh + thêm quyền); lượt 2: báo kết quả tool."""

    query = TemplateChangeQuery(operation="role.update", target="reviewer", title="Chuyên viên rà soát (qua agent)",
                                add_permissions=[NEW_PERMISSION], summary="Người dùng nhờ đổi chức danh reviewer")
    results: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        mine = [r for r in c.tool_results if r.tool_id == "template_change"]
        if not mine:
            return ToolRequestOutcome(tool="template_change", template_change_query=type(self).query)
        result = mine[-1]
        type(self).results.append(result)
        detail = result.error.code if result.error else json.loads(result.limitations[0])["proposal_id"]
        return FinalOutcome(summary=f"template_change: {result.status} ({detail})")


@pytest.fixture
def flow(api, engine, database_url, monkeypatch):  # noqa: F811
    client, headers = api
    monkeypatch.setenv("CAI_APPROVAL_TTL_HOURS", "24")
    seed_template(engine, "_sample", ORG)
    TemplateChangeModel.results = []
    monkeypatch.setattr(runner, "OpenAIModelPort", TemplateChangeModel)
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG)
    seed_template(engine, "_sample", ORG)


def ticket_count(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(proposals).where(
            proposals.c.org_id == ORG, proposals.c.action == "template.change")).scalar_one()


def role_view(client, headers, role_id):
    roles = client.get("/api/v1/admin/roles", headers=headers(ADMIN)).json()["roles"]
    return next(role for role in roles if role["role_id"] == role_id)


def test_agent_submits_request_admin_approves(flow, engine):
    client, headers, worker = flow
    before = role_view(client, headers, "reviewer")
    start_chat(client, headers, DIRECTOR, ORCH, "Đổi chức danh reviewer và cho họ xem agent phân tích.")
    processed = worker.poll_once()
    assert processed.status == "succeeded", processed
    (result,) = TemplateChangeModel.results
    assert result.status == "ok", result
    payload = json.loads(result.limitations[0])
    assert payload["status"] == "pending" and payload["operation"] == "role.update"

    # Admin thấy yêu cầu "qua agent" với nội dung đã ghép vào role hiện hành (giữ quyền cũ + thêm quyền mới).
    services = TemplateChangeServices(client.app.state.services)
    (item,) = [entry for entry in services.listing(ADMIN)["items"] if entry["proposal_id"] == payload["proposal_id"]]
    assert item["requester_id"] == DIRECTOR and item["via_agent_id"] == ORCH and item["can_decide"] is True
    assert item["body"]["title"] == "Chuyên viên rà soát (qua agent)"
    assert item["body"]["permissions"] == [*before["permissions"], NEW_PERMISSION.model_dump()]
    assert role_view(client, headers, "reviewer")["title"] == before["title"]  # chưa áp trước khi duyệt

    decided = client.post(f"/api/v1/approvals/{item['proposal_id']}/decisions", headers=headers(ADMIN), json={
        "proposal_revision": item["revision"], "expected_version": item["expected_version"], "choice": "approve"})
    assert decided.status_code == 202, decided.text
    assert [entry.status for entry in worker.apply_template_changes()] == ["succeeded"]
    after = role_view(client, headers, "reviewer")
    assert after["title"] == "Chuyên viên rà soát (qua agent)"
    assert NEW_PERMISSION.model_dump() in after["permissions"]


@pytest.mark.parametrize(("user", "reason"), [(MANAGER, "template.propose"), (ADMIN, "sửa trực tiếp")])
def test_agent_cannot_submit_without_propose_or_for_admin(flow, engine, user, reason):
    client, headers, worker = flow
    count = ticket_count(engine)
    start_chat(client, headers, user, ORCH, "Đổi chức danh reviewer giúp tôi.")
    assert worker.poll_once().status == "succeeded"
    (result,) = TemplateChangeModel.results
    assert (result.status, result.error.code) == ("error", "not_allowed") and reason in result.error.message
    assert ticket_count(engine) == count


def test_agent_propose_grant_does_not_leak_to_requesters(flow):
    client, *_ = flow
    services = client.app.state.services
    # Manager chạy được agent điều phối (agent.execute) nhưng grant `template.propose` của agent không lan sang người.
    with pytest.raises(Denied):
        services.authorize(services.viewer(MANAGER), Action.TEMPLATE_PROPOSE, ResourceType.TEMPLATE, ORG,
                           payload_digest="probe")
