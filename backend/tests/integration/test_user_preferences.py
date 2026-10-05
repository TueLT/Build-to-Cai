"""Chế độ duyệt theo người dùng (Spec 054 §1, slice 2) trên PostgreSQL + HTTP thật.

- `GET/PUT /me/preferences`: mặc định `auto`; lưu theo người (đọc lại ở phiên khác thấy cùng giá trị); người khác không
  đọc/ghi được (owner rule S2); `expected_version` lệch → 409; Idempotency-Key; audit `preference.updated`.
- Pin theo request: `turn_requests.approval_mode` lấy chế độ của requester lúc tạo request; đổi chế độ chỉ áp cho request
  kế tiếp; admin org tắt `auto` (Spec 033) → `plan_first` cho mọi người; routine luôn `auto`.

Template `_sample` (org-sample), dữ liệu tổng hợp; không gọi model/network thật.
"""

import pytest
from sqlalchemy import select, update

from governance.auth.actions import Action, ResourceType
from persistence.schema import turn_requests
from task_services.platform import Denied
from test_agent_lifecycle import audits, send
from test_model_settings import settings_api  # noqa: F401  (env trần của trang Cài đặt)
from test_template_platform import DIRECTOR, MANAGER, ORCH, ORG, REVIEWER, ROUTINE, sample  # noqa: F401
from tests.db_support import set_approval_mode

URL = "/api/v1/me/preferences"
SETTINGS = "/api/v1/settings/model"


@pytest.fixture
def prefs(settings_api, engine):
    client, services, headers = settings_api
    for user in (MANAGER, REVIEWER, DIRECTOR):
        set_approval_mode(engine, ORG, user, None)
    yield client, services, headers
    # DB test dùng chung: request test này xếp hàng (không chạy worker) không được để test khác claim; về mặc định,
    # bật lại `auto` cho org nếu test đã tắt.
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.org_id == ORG, turn_requests.c.status == "queued")
                     .values(status="cancelled"))
    for user in (MANAGER, REVIEWER, DIRECTOR):
        set_approval_mode(engine, ORG, user, None)
    current = client.get(SETTINGS, headers=headers(MANAGER)).json()
    if current.get("auto_mode_disabled"):
        body = {key: current[key] for key in ("max_output_tokens", "model_ref", "max_model_steps",
                                              "tree_max_model_steps", "reasoning_summary", "max_tokens",
                                              "tree_max_tokens", "tree_max_seconds")}
        client.put(SETTINGS, headers=headers(MANAGER),
                   json=body | {"expected_version": current["version"], "auto_mode_disabled": False})


def put(client, headers, mode, version, user=MANAGER, key=None):
    return client.put(URL, headers=headers(user) | ({"Idempotency-Key": key} if key else {}),
                      json={"approval_mode": mode, "expected_version": version})


def latest_mode(engine, conversation_id):
    with engine.connect() as conn:
        return conn.execute(select(turn_requests.c.approval_mode).where(
            turn_requests.c.conversation_id == conversation_id).order_by(turn_requests.c.created_seq.desc())
            .limit(1)).scalar_one()


def test_default_auto_saved_per_user_with_version_idempotency_and_audit(prefs, engine):
    client, _, headers = prefs
    first = client.get(URL, headers=headers(MANAGER))
    assert first.status_code == 200, first.text
    assert first.json() == {"approval_mode": "auto", "effective_approval_mode": "auto",
                            "org_auto_mode_disabled": False, "calendar_freebusy_shared": True, "version": 0,
                            "updated_at": None}

    saved = put(client, headers, "plan_first", 0, key="pref-1")
    assert saved.status_code == 200, saved.text
    assert (saved.json()["approval_mode"], saved.json()["version"]) == ("plan_first", 1)
    # Phiên/thiết bị khác của cùng người đọc thấy cùng giá trị; người khác vẫn ở mặc định.
    again = client.get(URL, headers=headers(MANAGER)).json()
    assert (again["approval_mode"], again["version"]) == ("plan_first", 1) and again["updated_at"]
    assert client.get(URL, headers=headers(REVIEWER)).json()["approval_mode"] == "auto"

    replay = put(client, headers, "plan_first", 0, key="pref-1")
    assert (replay.status_code, replay.json()["version"]) == (200, 1)
    reused = put(client, headers, "auto", 0, key="pref-1")
    assert reused.status_code == 409
    stale = put(client, headers, "auto", 0)
    assert stale.status_code == 409
    assert put(client, headers, "auto", 1).json()["version"] == 2

    events = audits(engine, "preference.updated")
    assert [(row["actor_id"], row["resource_id"], row["reason_code"]) for row in events[-2:]] == [
        (MANAGER, MANAGER, "approval_mode_plan_first"), (MANAGER, MANAGER, "approval_mode_auto")]

    invalid = client.put(URL, headers=headers(MANAGER), json={"approval_mode": "manual", "expected_version": 2})
    assert invalid.status_code == 422
    missing_key = client.put(URL, headers={"X-Dev-User": MANAGER}, json={"approval_mode": "auto", "expected_version": 2})
    assert missing_key.status_code == 422


def test_owner_rule_denies_other_principals_preferences(prefs):
    _, services, _ = prefs
    reviewer = services.viewer(REVIEWER)
    for action in (Action.PREFERENCE_READ, Action.PREFERENCE_WRITE):
        with pytest.raises(Denied):
            services.authorize(reviewer, action, ResourceType.PREFERENCE, MANAGER, payload_digest="fixture-digest")
        # Của chính mình: được.
        services.authorize(reviewer, action, ResourceType.PREFERENCE, REVIEWER, payload_digest="fixture-digest")


def test_request_pins_requester_mode_and_change_applies_to_next_request(prefs, engine):
    client, _, headers = prefs
    conversation = send(client, headers, ORCH, "Câu hỏi tổng hợp 1")
    assert latest_mode(engine, conversation) == "auto"
    assert put(client, headers, "plan_first", 0).status_code == 200
    # Request đã tạo giữ chế độ đã pin; request kế tiếp lấy chế độ mới.
    with engine.connect() as conn:
        modes = conn.execute(select(turn_requests.c.approval_mode).where(
            turn_requests.c.conversation_id == conversation)).scalars().all()
    assert modes == ["auto"]
    second = send(client, headers, ORCH, "Câu hỏi tổng hợp 2")
    assert latest_mode(engine, second) == "plan_first"
    requests = client.get(f"/api/v1/conversations/{second}/requests", headers=headers(MANAGER)).json()["items"]
    assert [item["approval_mode"] for item in requests] == ["plan_first"]


def test_org_switch_forces_plan_first_for_everyone(prefs, engine):
    client, _, headers = prefs
    current = client.get(SETTINGS, headers=headers(MANAGER)).json()
    assert current["auto_mode_disabled"] is False
    body = {key: current[key] for key in ("max_output_tokens", "model_ref", "max_model_steps", "tree_max_model_steps",
                                          "reasoning_summary", "max_tokens", "tree_max_tokens", "tree_max_seconds")}
    disabled = client.put(SETTINGS, headers=headers(MANAGER),
                          json=body | {"expected_version": current["version"], "auto_mode_disabled": True})
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["auto_mode_disabled"] is True
    for user in (MANAGER, DIRECTOR):
        view = client.get(URL, headers=headers(user)).json()
        assert (view["approval_mode"], view["effective_approval_mode"], view["org_auto_mode_disabled"]) == (
            "auto", "plan_first", True)
    conversation = send(client, headers, ORCH, "Câu hỏi khi org tắt auto")
    assert latest_mode(engine, conversation) == "plan_first"


def test_routine_always_runs_auto(prefs, engine):
    client, _, headers = prefs
    assert put(client, headers, "plan_first", 0).status_code == 200
    triggered = client.post(f"/api/v1/routines/{ROUTINE}/trigger", headers=headers(MANAGER))
    assert triggered.status_code in {200, 201, 202}, triggered.text
    request_id = triggered.json()["request_id"]
    with engine.connect() as conn:
        mode = conn.execute(select(turn_requests.c.approval_mode).where(
            turn_requests.c.request_id == request_id)).scalar_one()
    assert mode == "auto"
