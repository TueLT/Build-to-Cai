"""Quy tắc duyệt trên PostgreSQL + HTTP (Spec 167; north-star AV-2, AV-3, AP-6, AD-6, CV-10).

Luồng `_sample` của `test_approval_classifier_flow`: orchestrator đề xuất effect `assign_task` (model scripted), bộ duyệt
tự động là bản giả ghi lại đầu vào (không gọi model thật). Fixture khai `approval: auto` cho effect; test cần đường gốc
`human` thì bỏ khai báo đó trên effect đã pin (người nhận khác requester → `human`, ADR 017).
"""

import pytest
from sqlalchemy import delete, select

from persistence import auto_approvals
from persistence.schema import approval_rules, audit_events, decisions, org_approval_settings, tasks
from test_approval_classifier_flow import FakeClassifier, _counters, _proposal, flow  # noqa: F401 — fixture
from test_template_platform import ADMIN, MANAGER, ORCH, ORG, REVIEWER, sample  # noqa: F401 — fixture

pytestmark = pytest.mark.goal("H2")

URL = "/api/v1/approval-rules"
TEXT = "Phân tích đơn xuất trễ ở kho-a và giao người rà soát."


@pytest.fixture(autouse=True)
def no_rules(engine):
    def clean():
        with engine.begin() as conn:
            conn.execute(delete(approval_rules).where(approval_rules.c.org_id == ORG))
            conn.execute(delete(org_approval_settings).where(org_approval_settings.c.org_id == ORG))

    clean()
    yield
    clean()


@pytest.fixture
def human_base(monkeypatch):
    """Đường gốc `human` cho `assign_task` (bỏ `approval: auto` của fixture) ở bộ duyệt tự động."""
    original = auto_approvals.pinned_effect

    def without_override(conn, run_id, effect_type):
        pinned = original(conn, run_id, effect_type)
        return None if pinned is None else (pinned[0], pinned[1].model_copy(update={"approval": None}))

    monkeypatch.setattr(auto_approvals, "pinned_effect", without_override)


def add_rule(client, headers, user=MANAGER, **body):
    response = client.post(URL, headers=headers(user), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _approval(client, headers, run_id):
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers()).json()
    return client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers()).json()


def _audit(engine, event, resource_id=None):
    statement = select(audit_events).where(audit_events.c.org_id == ORG, audit_events.c.event == event)
    if resource_id is not None:
        statement = statement.where(audit_events.c.resource_id == resource_id)
    with engine.connect() as conn:
        return conn.execute(statement.order_by(audit_events.c.created_at)).all()


# --- §2 đường duyệt có quy tắc ---


def test_scoped_ask_first_sends_effect_to_requester_without_calling_the_reviewer(flow, engine):
    client, headers, start = flow
    rule = add_rule(client, headers, behavior="ask_first", text="Hỏi tôi trước khi giao việc", agent_id=ORCH,
                    action="assign_task")
    classifier = FakeClassifier()  # gọi tới sẽ lỗi: không còn kết luận nào
    processed, _, request_id, _ = start(TEXT, classifier)
    assert processed.status == "waiting_human", processed
    assert classifier.inputs == []
    review = _proposal(engine, processed.run_id).auto_review
    assert review == {"verdict": "ask", "reason": "Quy tắc Hỏi trước: Hỏi tôi trước khi giao việc",
                      "rule_id": rule["rule_id"]}
    assert _counters(engine, request_id) == (0, 0)  # Hỏi trước không phải lần chặn
    approval = _approval(client, headers, processed.run_id)
    assert approval["auto_review"] == {"verdict": "ask", "reason": "Quy tắc Hỏi trước: Hỏi tôi trước khi giao việc"}


def test_relevant_rules_go_into_the_reviewer_input(flow):
    client, headers, start = flow
    add_rule(client, headers, behavior="allow_auto", text="Giao việc rà soát kho thì cứ làm")
    add_rule(client, headers, behavior="allow_auto", text="Không liên quan", action="other_effect")
    add_rule(client, headers, ADMIN, scope="org", behavior="ask_first", text="Tổ chức: hỏi khi giao việc ngoài giờ")
    add_rule(client, headers, REVIEWER, behavior="ask_first", text="Quy tắc của người khác")
    classifier = FakeClassifier("approve")
    processed, *_ = start(TEXT, classifier)
    assert processed.status == "succeeded", processed
    (request,) = classifier.inputs
    assert request.mode == "normal"
    # Tổ chức trước, rồi của requester; quy tắc có phạm vi không khớp và của người khác không vào.
    assert [(rule.owner, rule.behavior, rule.text) for rule in request.rules] == [
        ("org", "ask_first", "Tổ chức: hỏi khi giao việc ngoài giờ"),
        ("requester", "allow_auto", "Giao việc rà soát kho thì cứ làm")]


def test_allow_rule_lowers_human_base_to_rule_only_review(flow, human_base, engine):
    client, headers, start = flow
    add_rule(client, headers, behavior="allow_auto", text="Cho phép giao việc rà soát", agent_id=ORCH,
             action="assign_task")
    classifier = FakeClassifier("approve")
    processed, *_ = start(TEXT, classifier)
    assert processed.status == "succeeded", processed
    (request,) = classifier.inputs
    assert request.mode == "rules_only" and request.rules[0].matches_scope is True
    assert _proposal(engine, processed.run_id).auto_review["verdict"] == "approve"


def test_human_base_without_rules_stays_with_requester(flow, human_base):
    _, _, start = flow
    classifier = FakeClassifier()
    processed, *_ = start(TEXT, classifier)
    assert processed.status == "waiting_human" and classifier.inputs == []


def test_template_human_and_org_switch_keep_effect_with_requester(flow, human_base, monkeypatch):
    client, headers, start = flow
    add_rule(client, headers, behavior="allow_auto", text="Cho phép giao việc rà soát", agent_id=ORCH)
    # Tổ chức tắt "Thành viên được thêm Tự cho phép": quy tắc vẫn lưu nhưng không áp.
    settings = client.put(f"{URL}/org-settings", headers=headers(ADMIN),
                          json={"members_can_allow": False, "expected_version": 0})
    assert settings.status_code == 200, settings.text
    view = client.get(URL, headers=headers()).json()
    assert view["members_can_allow"] is False and view["rules"][0]["applies"] is False
    classifier = FakeClassifier()
    processed, *_ = start(TEXT, classifier)
    assert processed.status == "waiting_human" and classifier.inputs == []

    # Bật lại, nhưng Template khai rõ `approval: human` (sàn của người quản trị): quy tắc không hạ được.
    version = client.get(URL, headers=headers()).json()["settings_version"]
    assert client.put(f"{URL}/org-settings", headers=headers(ADMIN),
                      json={"members_can_allow": True, "expected_version": version}).status_code == 200
    original = auto_approvals.pinned_effect
    monkeypatch.setattr(auto_approvals, "pinned_effect", lambda conn, run_id, effect_type: (
        lambda pinned: (pinned[0], pinned[1].model_copy(update={"approval": "human"})))(
            original(conn, run_id, effect_type)))
    processed, *_ = start(TEXT, classifier)
    assert processed.status == "waiting_human" and classifier.inputs == []


# --- §5, §6 thẻ duyệt: "Luôn cho phép" và sửa bản nháp ---


def test_card_offers_always_allow_and_editable_fields_to_the_approver_only(flow):
    client, headers, start = flow
    processed, *_ = start(TEXT, FakeClassifier("block"))
    approval = _approval(client, headers, processed.run_id)
    assert approval["rule_offer"] == {"text": "Cho phép Điều phối rà soát kho: Giao việc kiểm tra thực tế cho chuyên "
                                              "viên rà soát mà không cần hỏi lại",
                                      "agent_id": ORCH, "action": "assign_task", "connector_id": None}
    assert approval["rule_offer_blocked"] is None
    assert [item["path"] for item in approval["editable_fields"]] == ["title", "summary", "requested_followup",
                                                                     "fields.due_date"]
    assert approval["edited"] is None


def test_approve_with_edits_runs_the_edited_draft_and_remembers_the_rule(flow, engine):
    client, headers, start = flow
    processed, _, _, worker = start(TEXT, FakeClassifier("block"))
    approval = _approval(client, headers, processed.run_id)
    proposal_id = approval["proposal_id"]
    decide = {"proposal_revision": approval["revision"], "expected_version": approval["version"], "choice": "approve"}

    # Đường dẫn không sửa được / nội dung sai schema → 422, không ghi decision.
    bad = client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=headers(),
                      json=decide | {"edits": {"recipient_ref": REVIEWER}})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_approval_edit", bad.text
    empty = client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=headers(),
                        json=decide | {"edits": {"summary": ""}})
    assert empty.status_code == 422 and empty.json()["code"] == "invalid_approval_edit", empty.text

    edited_title = "Rà soát kho-a (gấp, trước thứ Sáu)"
    decided = client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=headers(), json=decide | {
        "edits": {"title": edited_title}, "always_allow": {"text": "Cho phép giao việc rà soát kho"}})
    assert decided.status_code == 202, decided.text
    assert worker.resume_decided_runs()[0].status == "succeeded"

    with engine.connect() as conn:
        decision = conn.execute(select(decisions).where(decisions.c.proposal_id == proposal_id)).one()
        rule = conn.execute(select(approval_rules).where(approval_rules.c.org_id == ORG)).one()
    assert decision.payload["effect_payload"]["title"] == edited_title
    assert decision.payload["edited_paths"] == ["title"]
    assert (rule.owner_id, rule.behavior, rule.origin, rule.agent_id, rule.action, rule.text) == (
        MANAGER, "allow_auto", "card", ORCH, "assign_task", "Cho phép giao việc rà soát kho")
    (edited_audit,) = _audit(engine, "approval.edited", proposal_id)
    assert edited_audit.payload_digest == decision.payload["edited_digest"] and edited_audit.reason_code == "r1"
    assert [row.reason_code for row in _audit(engine, "approval_rule.created", rule.rule_id)] == ["allow_auto_card"]

    # Effect chạy đúng bản đã sửa (gate binding so digest của bản sửa).
    effect = client.get(f"/api/v1/approvals/{proposal_id}/effect", params={"revision": 1}, headers=headers()).json()
    assert effect["status"] == "succeeded", effect
    with engine.connect() as conn:
        objective = conn.execute(select(tasks.c.objective).where(tasks.c.task_id == effect["task_ref"])).scalar_one()
    assert edited_title in objective
    view = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers()).json()
    assert view["edited"]["fields"] == [{"path": "title", "before": "Rà soát kho-a", "after": edited_title}]
    assert view["canonical_payload"]["title"] == "Rà soát kho-a"  # proposal giữ bản gốc
    assert view["rule_offer"] is None and view["editable_fields"] == []  # phiếu đã quyết định


def test_always_allow_is_refused_when_approval_mode_is_not_auto(flow, engine):
    client, headers, start = flow
    processed, *_ = start(TEXT, FakeClassifier("block"))
    preferences = client.get("/api/v1/me/preferences", headers=headers()).json()
    changed = client.put("/api/v1/me/preferences", headers=headers(),
                         json={"approval_mode": "plan_first", "expected_version": preferences["version"]})
    assert changed.status_code == 200, changed.text
    try:
        approval = _approval(client, headers, processed.run_id)
        assert approval["rule_offer"] is None and approval["rule_offer_blocked"] == "auto_disabled"
        refused = client.post(f"/api/v1/approvals/{approval['proposal_id']}/decisions", headers=headers(), json={
            "proposal_revision": approval["revision"], "expected_version": approval["version"], "choice": "approve",
            "always_allow": {}})
        assert refused.status_code == 422 and refused.json()["code"] == "always_allow_auto_disabled", refused.text
        with engine.connect() as conn:
            assert conn.execute(select(decisions).where(
                decisions.c.proposal_id == approval["proposal_id"])).all() == []
    finally:
        client.put("/api/v1/me/preferences", headers=headers(),
                   json={"approval_mode": "auto", "expected_version": changed.json()["version"]})


def test_edits_and_always_allow_only_with_approve(flow):
    client, headers, start = flow
    processed, *_ = start(TEXT, FakeClassifier("block"))
    approval = _approval(client, headers, processed.run_id)
    rejected = client.post(f"/api/v1/approvals/{approval['proposal_id']}/decisions", headers=headers(), json={
        "proposal_revision": approval["revision"], "expected_version": approval["version"], "choice": "reject",
        "edits": {"title": "x"}})
    assert rejected.status_code == 422, rejected.text


# --- §1, §3, §7, §8 API quy tắc ---


def test_own_rules_crud_with_versions_audit_and_privacy(sample, engine):
    client, _, headers = sample
    created = add_rule(client, headers, behavior="ask_first", text="  Hỏi tôi trước khi gửi email  ")
    assert (created["owner"], created["origin"], created["text"], created["version"]) == ("me", "settings",
                                                                                         "Hỏi tôi trước khi gửi email",
                                                                                         1)
    # Idempotency-Key: gửi lại cùng nội dung trả cùng quy tắc; khác nội dung → 409.
    key = {"X-Dev-User": MANAGER, "Idempotency-Key": "rule-key-1"}
    first = client.post(URL, headers=key, json={"behavior": "allow_auto", "text": "Cho phép tạo file Drive"})
    again = client.post(URL, headers=key, json={"behavior": "allow_auto", "text": "Cho phép tạo file Drive"})
    assert first.status_code == again.status_code == 201 and first.json()["rule_id"] == again.json()["rule_id"]
    assert client.post(URL, headers=key, json={"behavior": "ask_first", "text": "Khác"}).status_code == 409

    rule_id = created["rule_id"]
    updated = client.put(f"{URL}/{rule_id}", headers=headers(),
                         json={"behavior": "allow_auto", "text": "Cho phép gửi email nội bộ", "expected_version": 1})
    assert updated.status_code == 200 and updated.json()["version"] == 2, updated.text
    stale = client.put(f"{URL}/{rule_id}", headers=headers(),
                       json={"behavior": "ask_first", "text": "x", "expected_version": 1})
    assert stale.status_code == 409
    # Quy tắc của người khác: như không có.
    assert client.put(f"{URL}/{rule_id}", headers=headers(REVIEWER),
                      json={"behavior": "ask_first", "text": "x", "expected_version": 2}).status_code == 404
    assert client.delete(f"{URL}/{rule_id}", headers=headers(REVIEWER)).status_code == 404
    assert [rule["rule_id"] for rule in client.get(URL, headers=headers(REVIEWER)).json()["rules"]] == []
    assert client.post(URL, headers=headers(), json={"behavior": "ask_first", "text": "   "}).status_code == 422

    assert client.delete(f"{URL}/{rule_id}", headers=headers()).status_code == 204
    assert [rule["text"] for rule in client.get(URL, headers=headers()).json()["rules"]] == ["Cho phép tạo file Drive"]
    events = {row.event for row in _audit(engine, "approval_rule.created")} | {
        row.event for row in _audit(engine, "approval_rule.updated")} | {
        row.event for row in _audit(engine, "approval_rule.deleted")}
    assert events == {"approval_rule.created", "approval_rule.updated", "approval_rule.deleted"}


def test_org_rules_and_settings_need_the_org_admin(sample, engine):
    client, _, headers = sample
    member = client.get(URL, headers=headers()).json()
    admin = client.get(URL, headers=headers(ADMIN)).json()
    assert member["can_manage_org"] is False and admin["can_manage_org"] is True
    denied = client.post(URL, headers=headers(), json={"scope": "org", "behavior": "ask_first", "text": "x"})
    assert denied.status_code == 403
    assert client.put(f"{URL}/org-settings", headers=headers(),
                      json={"members_can_allow": False, "expected_version": 0}).status_code == 403
    org_rule = add_rule(client, headers, ADMIN, scope="org", behavior="ask_first", text="Hỏi trước mọi việc ngoài giờ")
    assert org_rule["owner"] == "org"
    # Thành viên thấy quy tắc của tổ chức (chỉ đọc) nhưng không sửa/xóa được.
    assert [rule["rule_id"] for rule in client.get(URL, headers=headers()).json()["org_rules"]] == [org_rule["rule_id"]]
    assert client.delete(f"{URL}/{org_rule['rule_id']}", headers=headers()).status_code == 403

    off = client.put(f"{URL}/org-settings", headers=headers(ADMIN),
                     json={"members_can_allow": False, "expected_version": 0})
    assert off.json() == {"members_can_allow": False, "settings_version": 1}
    assert client.put(f"{URL}/org-settings", headers=headers(ADMIN),
                      json={"members_can_allow": True, "expected_version": 0}).status_code == 409
    blocked = client.post(URL, headers=headers(), json={"behavior": "allow_auto", "text": "Cho phép mọi thứ"})
    assert blocked.status_code == 403 and blocked.json()["code"] == "members_cannot_allow", blocked.text
    # Hỏi trước của thành viên luôn được.
    add_rule(client, headers, behavior="ask_first", text="Hỏi tôi trước")
    audit = _audit(engine, "approval_settings.updated", ORG)[-1]
    assert audit.actor_id == ADMIN and audit.reason_code == "members_can_allow_false"


def test_app_levels_need_a_known_app(sample):
    client, _, headers = sample
    view = client.get(URL, headers=headers()).json()
    assert view["apps"] == []  # Template `_sample` không có tool ghi qua danh mục connector
    missing = client.put(f"{URL}/apps/google-drive", headers=headers(), json={"level": "ask"})
    assert missing.status_code == 404
    assert client.put(f"{URL}/apps/google-drive", headers=headers(),
                      json={"scope": "org", "level": "ask"}).status_code == 403
