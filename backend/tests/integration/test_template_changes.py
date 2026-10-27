"""Yêu cầu sửa Template gửi admin duyệt trên PostgreSQL + HTTP (Spec 058).

`_sample` seed từ people file local: `user-sample-director` (area-director) có `admin.view` + `template.propose` nhưng
không có quyền ghi; `user-sample-admin` (org-admin) có `role.manage`/`agent.configure`. Kiểm:

- gửi yêu cầu → proposal `template.change` chờ duyệt trên run nền tảng; admin thấy `can_decide`, người gửi thì không;
- duyệt qua route decision chung → worker áp bằng quyền admin → Template version mới, audit;
- từ chối, tự duyệt, thiếu quyền, admin gửi yêu cầu (409), Template đổi sau lúc gửi (`template_changed`);
- idempotency khi gửi và khi áp; cấu hình agent qua yêu cầu.

Dữ liệu tổng hợp; không gọi model/network thật.
"""

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api.main import create_app
from persistence import org_settings as org_settings_store
from persistence.schema import audit_events, proposals, template_versions
from runtime_config import use_org_settings
from task_services.platform import PlatformServices
from task_services.template_changes import TemplateChangeServices
from template.repository import policy_repository
from test_effect_routing import seed_template
from test_template_platform import CONFIG, MANAGER, NO_ROLE, ORCH, ORG

ADMIN, DIRECTOR = "user-sample-admin", "user-sample-director"
V1 = "/api/v1"


def headers(user, key=None):
    return {"X-Dev-User": user, "Idempotency-Key": key or uuid.uuid4().hex}


@pytest.fixture(scope="module")
def env(engine, database_url):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_ENV", "test")
        monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
        seed_template(engine, "_sample", ORG)
        app = create_app()
        services = PlatformServices(engine, policies=policy_repository(engine))
        app.state.services = services
        with TestClient(app) as client:
            yield client, services, engine


def roles_view(client, user=ADMIN):
    response = client.get(f"{V1}/admin/roles", headers=headers(user))
    assert response.status_code == 200, response.text[:300]
    return response.json()


def role_of(view, role_id):
    return next(role for role in view["roles"] if role["role_id"] == role_id)


def submit_role_update(client, title, *, user=DIRECTOR, key=None, version=None, summary="Đổi tên cho rõ"):
    view = roles_view(client)
    reviewer = role_of(view, "reviewer")
    body = {"title": title, "responsibilities": reviewer["responsibilities"], "reports_to": reviewer["reports_to"],
            "permissions": reviewer["permissions"], "expected_template_version": version or view["template_version"]}
    return client.post(f"{V1}/template-changes", headers=headers(user, key),
                       json={"operation": "role.update", "target": "reviewer", "body": body, "summary": summary})


def changes(client, user=ADMIN, **params):
    response = client.get(f"{V1}/template-changes", headers=headers(user), params=params)
    assert response.status_code == 200, response.text[:300]
    return response.json()


def item(client, proposal_id, user=ADMIN):
    return next(entry for entry in changes(client, user)["items"] if entry["proposal_id"] == proposal_id)


def decide(client, entry, choice, *, user=ADMIN, comment=None):
    return client.post(f"{V1}/approvals/{entry['proposal_id']}/decisions", headers=headers(user), json={
        "proposal_revision": entry["revision"], "expected_version": entry["expected_version"], "choice": choice,
        "comment": comment})


def apply(services):
    return TemplateChangeServices(services).apply_decided(ORG)


def versions(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(template_versions)
                            .where(template_versions.c.org_id == ORG)).scalar_one()


# --- Gửi và duyệt ---


def test_director_can_propose_but_not_manage(env):
    client, _, _ = env
    view = roles_view(client, DIRECTOR)
    assert view["can_manage"] is False and view["can_propose"] is True
    assert roles_view(client, ADMIN)["can_propose"] is False  # admin lưu trực tiếp
    assert changes(client, DIRECTOR)["can_propose"] is True


def test_request_approve_apply_creates_new_version(env):
    client, services, engine = env
    response = submit_role_update(client, "Chuyên viên rà soát (đã duyệt)")
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["status"] == "pending" and receipt["title"] == "Sửa role reviewer"

    pending = item(client, receipt["proposal_id"])
    assert pending["status"] == "pending" and pending["can_decide"] is True
    assert pending["requester_id"] == DIRECTOR and pending["summary"] == "Đổi tên cho rõ"
    assert pending["gate_action"] == "role.manage"
    assert item(client, receipt["proposal_id"], DIRECTOR)["can_decide"] is False

    # Phiếu duyệt chung: người gửi và admin đọc được, member khác thì không.
    approval = client.get(f"{V1}/approvals/{receipt['proposal_id']}", headers=headers(DIRECTOR))
    assert approval.status_code == 200 and approval.json()["kind"] == "template_change"
    assert client.get(f"{V1}/approvals/{receipt['proposal_id']}", headers=headers(ADMIN)).status_code == 200
    assert client.get(f"{V1}/approvals/{receipt['proposal_id']}", headers=headers(MANAGER)).status_code == 403

    before = versions(engine)
    assert decide(client, pending, "approve").status_code == 202
    assert item(client, receipt["proposal_id"])["status"] == "approved"
    (done,) = [result for result in apply(services) if result["proposal_id"] == receipt["proposal_id"]]
    assert done["status"] == "succeeded"
    applied = item(client, receipt["proposal_id"])
    assert applied["status"] == "applied" and applied["decision"]["actor_id"] == ADMIN
    assert applied["result"]["template_version"] == roles_view(client)["template_version"]
    assert role_of(roles_view(client), "reviewer")["title"] == "Chuyên viên rà soát (đã duyệt)"
    assert versions(engine) == before + 1
    # Áp lại không tạo version thứ hai (run đã đóng; service replay theo Idempotency-Key).
    assert apply(services) == [] and versions(engine) == before + 1
    with engine.connect() as conn:
        events = conn.execute(select(audit_events.c.event, audit_events.c.actor_id, audit_events.c.subject_id).where(
            audit_events.c.resource_id == receipt["proposal_id"])).all()
    assert ("template_change.requested", DIRECTOR, None) in events
    assert ("template_change.applied", ADMIN, DIRECTOR) in events


def test_reject_closes_without_new_version(env):
    client, services, engine = env
    receipt = submit_role_update(client, "Không được duyệt").json()
    before = versions(engine)
    assert decide(client, item(client, receipt["proposal_id"]), "reject", comment="Giữ tên cũ").status_code == 202
    apply(services)
    rejected = item(client, receipt["proposal_id"], DIRECTOR)
    assert rejected["status"] == "rejected" and rejected["decision"]["comment"] == "Giữ tên cũ"
    assert versions(engine) == before
    assert role_of(roles_view(client), "reviewer")["title"] != "Không được duyệt"
    assert [entry["proposal_id"] for entry in changes(client, status="rejected")["items"]].count(
        receipt["proposal_id"]) == 1


def test_requester_can_dismiss_and_restore_a_finished_request(env):
    client, services, _ = env
    url = lambda proposal_id: f"{V1}/template-changes/{proposal_id}/dismissal"  # noqa: E731
    receipt = submit_role_update(client, "Ẩn sau khi xử lý").json()
    pid = receipt["proposal_id"]
    # Đang chờ duyệt thì chưa ẩn được.
    assert client.put(url(pid), headers=headers(DIRECTOR)).status_code == 409
    assert decide(client, item(client, pid), "reject", comment="Giữ tên cũ").status_code == 202
    apply(services)

    # Người khác không ẩn được hộ (như không tồn tại); người gửi ẩn được, idempotent.
    assert client.put(url(pid), headers=headers(ADMIN)).status_code in (403, 404)
    assert client.put(url(pid), headers=headers(DIRECTOR)).status_code == 204
    assert client.put(url(pid), headers=headers(DIRECTOR)).status_code == 204
    # Cờ chỉ theo người gửi: admin vẫn thấy yêu cầu và không bị đánh dấu ẩn.
    assert item(client, pid, DIRECTOR)["dismissed"] is True
    assert item(client, pid)["dismissed"] is False
    assert client.delete(url(pid), headers=headers(DIRECTOR)).status_code == 204
    assert item(client, pid, DIRECTOR)["dismissed"] is False


def test_template_changed_after_submit_fails_on_apply(env):
    client, services, _ = env
    receipt = submit_role_update(client, "Bản cũ").json()
    # Admin sửa trực tiếp một role khác → Template version mới, yêu cầu mang version cũ.
    view = roles_view(client)
    director = role_of(view, "area-director")
    direct = client.put(f"{V1}/admin/roles/area-director", headers=headers(ADMIN), json={
        "title": director["title"] + " ", "responsibilities": director["responsibilities"],
        "reports_to": director["reports_to"], "permissions": director["permissions"],
        "expected_template_version": view["template_version"]})
    assert direct.status_code == 200, direct.text
    assert decide(client, item(client, receipt["proposal_id"]), "approve").status_code == 202
    apply(services)
    failed = item(client, receipt["proposal_id"])
    assert failed["status"] == "failed" and failed["result"]["code"] == "template_changed"


# --- Quyền ---


def test_requester_cannot_approve_own_request(env):
    client, _, _ = env
    receipt = submit_role_update(client, "Tự duyệt").json()
    entry = item(client, receipt["proposal_id"], DIRECTOR)
    response = decide(client, entry, "approve", user=DIRECTOR)
    assert response.status_code == 403 and "template_change_self_approval" in response.json()["message"]
    assert item(client, receipt["proposal_id"])["status"] == "pending"
    # Member không giữ gate cũng không duyệt được.
    assert decide(client, entry, "approve", user=MANAGER).status_code == 403


def test_permission_rules_for_submit_and_list(env):
    client, _, _ = env
    # Manager có template.propose (Spec 058 §12) nhưng sửa role còn cần đọc được màn Role (admin.view) nên vẫn bị từ chối.
    assert submit_role_update(client, "Manager gửi", user=MANAGER).status_code == 403
    admin = submit_role_update(client, "Admin gửi", user=ADMIN)
    assert admin.status_code == 409 and admin.json()["code"] == "template_change_direct_save"
    assert client.get(f"{V1}/template-changes", headers=headers(NO_ROLE)).status_code == 403
    # Có template.propose mà không có admin.view: chỉ thấy yêu cầu của chính mình.
    own = client.get(f"{V1}/template-changes", headers=headers(MANAGER))
    assert own.status_code == 200 and all(entry["requester_id"] == MANAGER for entry in own.json()["items"])
    assert own.json()["can_propose"] is True
    missing = client.post(f"{V1}/template-changes", headers=headers(DIRECTOR), json={
        "operation": "role.update", "target": "khong-ton-tai",
        "body": {"title": "x", "expected_template_version": 1}})
    assert missing.status_code == 404
    invalid = client.post(f"{V1}/template-changes", headers=headers(DIRECTOR), json={
        "operation": "role.update", "target": "reviewer", "body": {"expected_template_version": 1}})
    assert invalid.status_code == 422


def test_submit_is_idempotent(env):
    client, _, _ = env
    key = uuid.uuid4().hex
    first = submit_role_update(client, "Idempotent", key=key)
    second = submit_role_update(client, "Idempotent", key=key)
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["proposal_id"] == second.json()["proposal_id"]
    other = submit_role_update(client, "Nội dung khác", key=key)
    assert other.status_code == 409


# --- Cấu hình agent ---


def test_agent_configuration_through_request(env):
    client, services, _ = env
    view = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(DIRECTOR)).json()
    assert view["can_configure"] is False and view["can_propose"] is True
    assert client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()["can_configure"] is True
    body = {"expected_version": view["version"], "name": view["name"] + " (sửa)", "description": view["description"],
            "role": view["role"], "instructions": view["instructions"], "model_ref": view["model_ref"],
            "skill_ids": view["skill_ids"], "tool_ids": view["tool_ids"],
            "delegate_agent_ids": view["delegate_agent_ids"]}
    response = client.post(f"{V1}/template-changes", headers=headers(DIRECTOR),
                           json={"operation": "agent.configure", "target": ORCH, "body": body})
    assert response.status_code == 201, response.text
    entry = item(client, response.json()["proposal_id"])
    assert entry["gate_action"] == "agent.configure" and entry["can_decide"] is True
    assert decide(client, entry, "approve").status_code == 202
    apply(services)
    assert item(client, entry["proposal_id"])["status"] == "applied"
    assert client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()["name"] == body["name"]


def _agent_body(view, **changes):
    body = {"expected_version": view["version"], "name": view["name"], "description": view["description"],
            "role": view["role"], "instructions": view["instructions"], "model_ref": view["model_ref"],
            "skill_ids": view["skill_ids"], "tool_ids": view["tool_ids"],
            "delegate_agent_ids": view["delegate_agent_ids"]}
    return body | changes


def _request_agent(client, body, summary="Agent chạy quá lâu"):
    response = client.post(f"{V1}/template-changes", headers=headers(DIRECTOR),
                           json={"operation": "agent.configure", "target": ORCH, "body": body, "summary": summary})
    assert response.status_code == 201, response.text
    return item(client, response.json()["proposal_id"])


def _approve_and_apply(client, services, entry):
    assert decide(client, entry, "approve").status_code == 202
    apply(services)
    return item(client, entry["proposal_id"])


def test_agent_parameters_request_lists_changes_and_applies_budget_then_clears_it(env):
    """Spec 058 §11: mức suy nghĩ + trần mỗi lần chạy qua yêu cầu; admin thấy trước/sau; null bỏ trần riêng."""
    client, services, _ = env
    view = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(DIRECTOR)).json()
    ceilings = view["budget_ceilings"]
    assert ceilings["max_model_steps"] >= 1 and ceilings["max_tokens"] >= 1
    # Spec 170 §13: trần platform không nhỏ hơn trần mặc định của agent (agent điều phối không có tool máy tính).
    assert ceilings["default_max_model_steps"] <= ceilings["max_model_steps"]
    assert ceilings["default_max_tokens"] <= ceilings["max_tokens"]

    start = view["budget"]
    entry = _request_agent(client, _agent_body(view, reasoning_effort="high",
                                               budget={"max_model_steps": 4, "max_tokens": 50000}))
    assert entry["summary"] == "Agent chạy quá lâu"
    # Chỉ các trường thật sự đổi (người gửi gửi cả cấu hình hiện hành nhưng admin không phải đọc lại các trường giữ nguyên).
    assert {change["field"]: (change["before"], change["after"]) for change in entry["changes"]} == {
        "reasoning_effort": (view["reasoning_effort"], "high"),
        "budget.max_model_steps": ((start or {}).get("max_model_steps"), 4),
        "budget.max_tokens": ((start or {}).get("max_tokens"), 50000)}
    # Chưa duyệt thì agent chưa đổi.
    assert client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()["budget"] == start

    assert _approve_and_apply(client, services, entry)["status"] == "applied"
    applied = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()
    assert applied["reasoning_effort"] == "high" and applied["budget"] == {"max_model_steps": 4, "max_tokens": 50000}

    # null = bỏ trần riêng: trước/sau hiện giá trị cũ → null (FE ghi "Trần chung").
    cleared = _request_agent(client, _agent_body(applied, reasoning_effort="high", budget=None))
    assert {change["field"]: (change["before"], change["after"]) for change in cleared["changes"]} == {
        "budget.max_model_steps": (4, None), "budget.max_tokens": (50000, None)}
    assert _approve_and_apply(client, services, cleared)["status"] == "applied"
    assert client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()["budget"] is None


def test_agent_budget_above_the_deployment_ceiling_fails_on_apply(env):
    client, services, _ = env
    view = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(DIRECTOR)).json()
    too_many = view["budget_ceilings"]["max_model_steps"] + 1000
    entry = _request_agent(client, _agent_body(view, budget={"max_model_steps": too_many}))
    done = _approve_and_apply(client, services, entry)
    assert done["status"] == "failed" and done["result"]["code"] == "invalid_configuration"
    assert client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()["budget"] == view["budget"]


def test_agent_request_without_budget_keeps_the_existing_budget(env):
    """Không gửi `budget` = giữ nguyên (client cũ không xóa trần riêng của agent)."""
    client, services, _ = env
    view = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()
    set_budget = client.post(f"{V1}/agents/{ORCH}/configuration-revisions", headers=headers(ADMIN),
                             json=_agent_body(view, budget={"max_model_steps": 3}))
    assert set_budget.status_code == 201, set_budget.text
    after = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()
    assert after["budget"] == {"max_model_steps": 3, "max_tokens": None}
    renamed = client.post(f"{V1}/agents/{ORCH}/configuration-revisions", headers=headers(ADMIN),
                          json=_agent_body(after, description=after["description"] + " "))
    assert renamed.status_code == 201, renamed.text
    assert client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()["budget"] == {
        "max_model_steps": 3, "max_tokens": None}
    # Dọn: bỏ trần riêng để các test sau thấy cấu hình như cũ.
    final = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()
    assert client.post(f"{V1}/agents/{ORCH}/configuration-revisions", headers=headers(ADMIN),
                       json=_agent_body(final, budget=None)).status_code == 201


def _notifications(client, user, proposal_id):
    response = client.get(f"{V1}/notifications", headers=headers(user))
    assert response.status_code == 200, response.text
    return [entry for entry in response.json()["items"] if entry["target_ref"] == proposal_id]


def test_supervisor_sends_ticket_instead_of_saving_and_both_sides_are_notified(env):
    """Spec 058 §12: người giám sát không tự lưu cấu hình agent; yêu cầu nói rõ chuyển cho ai, admin và người gửi đều nhận
    thông báo (chuông), người gửi thấy trạng thái trong danh sách của mình."""
    client, services, _ = env
    view = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(MANAGER)).json()
    assert (view["can_configure"], view["can_propose"]) == (False, True)
    direct = client.post(f"{V1}/agents/{ORCH}/configuration-revisions", headers=headers(MANAGER),
                         json=_agent_body(view, reasoning_effort="high"))
    assert direct.status_code == 403  # người giám sát đọc được nhưng không tự lưu

    receipt = client.post(f"{V1}/template-changes", headers=headers(MANAGER), json={
        "operation": "agent.configure", "target": ORCH, "summary": "Đổi mức suy nghĩ",
        "body": _agent_body(view, reasoning_effort="high")})
    assert receipt.status_code == 201, receipt.text
    receipt = receipt.json()
    # Receipt nói rõ ai duyệt: người giữ agent.configure trên agent (admin), không gồm chính người gửi.
    assert [(a["principal_id"], a["display_name"]) for a in receipt["approvers"]] == [(ADMIN, "Quản trị org mẫu")]

    # Admin nhận thông báo có phiếu chờ duyệt; người gửi chưa có thông báo kết quả.
    (waiting,) = _notifications(client, ADMIN, receipt["proposal_id"])
    assert waiting["kind"] == "template_change.requested" and receipt["title"] in waiting["summary"]
    assert waiting["read_at"] is None
    assert not _notifications(client, MANAGER, receipt["proposal_id"])
    # Người gửi thấy yêu cầu của mình, kèm người đang giữ quyền duyệt.
    mine = item(client, receipt["proposal_id"], user=MANAGER)
    assert mine["status"] == "pending" and mine["can_decide"] is False
    assert [a["principal_id"] for a in mine["approvers"]] == [ADMIN]

    entry = item(client, receipt["proposal_id"])
    assert decide(client, entry, "approve").status_code == 202
    apply(services)
    assert item(client, receipt["proposal_id"], user=MANAGER)["status"] == "applied"
    (done,) = _notifications(client, MANAGER, receipt["proposal_id"])
    assert done["kind"] == "template_change.decided" and "đã được duyệt và áp dụng" in done["summary"]

    # Bị từ chối: thông báo kèm ghi chú của admin.
    view = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(MANAGER)).json()
    second = client.post(f"{V1}/template-changes", headers=headers(MANAGER), json={
        "operation": "agent.configure", "target": ORCH, "body": _agent_body(view, reasoning_effort="low")}).json()
    assert decide(client, item(client, second["proposal_id"]), "reject", comment="Chưa đủ lý do").status_code == 202
    apply(services)
    (refused,) = _notifications(client, MANAGER, second["proposal_id"])
    assert "bị từ chối: Chưa đủ lý do" in refused["summary"]
    rejected = item(client, second["proposal_id"], user=MANAGER)
    assert rejected["status"] == "rejected" and rejected["decision"]["comment"] == "Chưa đủ lý do"
    # Trả cấu hình về như cũ cho test sau.
    final = client.get(f"{V1}/agents/{ORCH}/configuration", headers=headers(ADMIN)).json()
    assert client.post(f"{V1}/agents/{ORCH}/configuration-revisions", headers=headers(ADMIN),
                       json=_agent_body(final, reasoning_effort=None)).status_code == 201


def test_new_requests_take_the_org_approval_window_and_earlier_ones_keep_theirs(env):
    """Spec 177 §3: hạn duyệt tính lúc ghi đề xuất theo Cài đặt › Tổ chức (thay `CAI_APPROVAL_TTL_HOURS`)."""
    client, _, engine = env
    org_settings_store.install(engine)
    url = f"{V1}/settings/organization"
    try:
        first = submit_role_update(client, "Chuyên viên rà soát (hạn mặc định)")
        assert first.status_code == 201, first.text
        version = client.get(url, headers=headers(ADMIN)).json()["version"]
        saved = client.put(url, headers=headers(ADMIN), json={"expected_version": version, "approval_ttl_hours": 2})
        assert saved.status_code == 200, saved.text
        second = submit_role_update(client, "Chuyên viên rà soát (hạn 2 giờ)")
        assert second.status_code == 201, second.text
        with engine.connect() as conn:
            windows = dict(conn.execute(select(proposals.c.proposal_id, proposals.c.expires_at - proposals.c.created_at)
                                        .where(proposals.c.proposal_id.in_([first.json()["proposal_id"],
                                                                            second.json()["proposal_id"]]))).all())
        assert abs(windows[first.json()["proposal_id"]] - timedelta(hours=24)) < timedelta(minutes=1)
        assert abs(windows[second.json()["proposal_id"]] - timedelta(hours=2)) < timedelta(minutes=1)
    finally:
        current = client.get(url, headers=headers(ADMIN)).json()["version"]
        client.put(url, headers=headers(ADMIN), json={"expected_version": current, "approval_ttl_hours": None})
        org_settings_store.forget()
        use_org_settings(None)
