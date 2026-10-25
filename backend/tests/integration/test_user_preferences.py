"""Chế độ duyệt theo người dùng (Spec 054 §1, slice 2) trên PostgreSQL + HTTP thật.

- `GET/PUT /me/preferences`: mặc định `auto`; lưu theo người (đọc lại ở phiên khác thấy cùng giá trị); người khác không
  đọc/ghi được (owner rule S2); `expected_version` lệch → 409; Idempotency-Key; audit `preference.updated`.
- Spec 140 §5: ngôn ngữ và preference thông báo cùng route/version; mỗi trường tùy chọn; `allows` đọc bản đã lưu.
- Spec 140 §8c: múi giờ (IANA, chuỗi rỗng = bỏ), cùng route/version, audit `timezone`.
- Pin theo request: `turn_requests.approval_mode` lấy chế độ của requester lúc tạo request; đổi chế độ chỉ áp cho request
  kế tiếp; admin org tắt `auto` (Spec 033) → `plan_first` cho mọi người; routine luôn `auto`.

Template `_sample` (org-sample), dữ liệu tổng hợp; không gọi model/network thật.
"""

import pytest
from sqlalchemy import select, update

from governance.auth.actions import Action, ResourceType
from persistence.notification_preferences import DEFAULTS, allows, view as notification_view
from persistence.schema import turn_requests
from task_services.platform import Denied
from test_agent_lifecycle import audits, send
from test_model_settings import settings_api  # noqa: F401  (env trần của trang Cài đặt)
from test_template_platform import ADMIN, DIRECTOR, MANAGER, ORCH, ORG, REVIEWER, ROUTINE, sample  # noqa: F401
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
    current = client.get(SETTINGS, headers=headers(ADMIN)).json()
    if current.get("auto_mode_disabled"):
        body = {key: current[key] for key in ("max_output_tokens", "model_ref", "max_model_steps",
                                              "tree_max_model_steps", "reasoning_summary", "max_tokens",
                                              "tree_max_tokens", "tree_max_seconds")}
        client.put(SETTINGS, headers=headers(ADMIN),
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
                            "org_auto_mode_disabled": False, "calendar_freebusy_shared": True, "locale": None,
                            "timezone": None, "notification_preferences": notification_view(DEFAULTS), "version": 0, "updated_at": None}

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
    current = client.get(SETTINGS, headers=headers(ADMIN)).json()
    assert current["auto_mode_disabled"] is False
    body = {key: current[key] for key in ("max_output_tokens", "model_ref", "max_model_steps", "tree_max_model_steps",
                                          "reasoning_summary", "max_tokens", "tree_max_tokens", "tree_max_seconds")}
    disabled = client.put(SETTINGS, headers=headers(ADMIN),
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


def test_locale_and_notification_preferences_saved_with_version_audit_and_allows(prefs, engine):
    client, _, headers = prefs
    assert client.get(URL, headers=headers(MANAGER)).json()["version"] == 0
    with engine.connect() as conn:
        # Mặc định: email cho duyệt, không cho kết quả; trình duyệt tắt ở kênh; trong app luôn bật.
        assert allows(conn, ORG, MANAGER, "approval.requested", "email") is True
        assert allows(conn, ORG, MANAGER, "task.result", "email") is False
        assert allows(conn, ORG, MANAGER, "approval.requested", "browser") is False
        assert allows(conn, ORG, MANAGER, "routine.failed", "in_app") is True

    body = {"expected_version": 0, "locale": "en", "notification_preferences": {
        "channels": {"email": True, "browser": True},
        "categories": {"task_results": {"email": True, "browser": False}, "routines": {"email": False, "browser": True}}}}
    saved = client.put(URL, headers=headers(MANAGER) | {"Idempotency-Key": "pref-140-1"}, json=body)
    assert saved.status_code == 200, saved.text
    view = saved.json()
    # Chỉ đổi ngôn ngữ + thông báo: chế độ duyệt giữ mặc định.
    assert (view["locale"], view["approval_mode"], view["version"]) == ("en", "auto", 1)
    assert view["notification_preferences"]["channels"] == {"in_app": True, "email": True, "browser": True}
    assert view["notification_preferences"]["categories"]["task_results"] == {"email": True, "browser": False}
    # Nhóm không gửi giữ mặc định.
    assert view["notification_preferences"]["categories"]["approvals"] == DEFAULTS["categories"]["approvals"]
    with engine.connect() as conn:
        assert allows(conn, ORG, MANAGER, "task.result", "email") is True
        assert allows(conn, ORG, MANAGER, "task.result", "browser") is False
        assert allows(conn, ORG, MANAGER, "routine.failed", "browser") is True
        # Người khác vẫn theo mặc định.
        assert allows(conn, ORG, REVIEWER, "task.result", "email") is False

    events = audits(engine, "preference.updated")
    assert [row["reason_code"] for row in events[-2:]] == ["locale_en", "notification_preferences"]

    # Chỉ đổi chế độ duyệt: giữ ngôn ngữ và thông báo đã lưu.
    mode = client.put(URL, headers=headers(MANAGER) | {"Idempotency-Key": "pref-140-2"},
                      json={"approval_mode": "plan_first", "expected_version": 1}).json()
    assert (mode["approval_mode"], mode["locale"], mode["version"]) == ("plan_first", "en", 2)
    assert mode["notification_preferences"] == view["notification_preferences"]

    bad = [{"expected_version": 2, "locale": "fr"},
           {"expected_version": 2, "notification_preferences": {"channels": {"email": True}}},
           {"expected_version": 2, "notification_preferences": {"channels": {"email": True, "browser": False, "in_app": False}}},
           {"expected_version": 2, "notification_preferences": {"channels": {"email": True, "browser": False},
                                                                 "categories": {"marketing": {"email": True, "browser": True}}}}]
    for index, payload in enumerate(bad):
        response = client.put(URL, headers=headers(MANAGER) | {"Idempotency-Key": f"pref-140-bad-{index}"}, json=payload)
        assert response.status_code == 422, payload


def test_timezone_saved_cleared_and_validated(prefs, engine):
    """Spec 140 §8c (ST-3): múi giờ riêng lưu theo người; chuỗi rỗng = bỏ (theo trình duyệt / org); tên không phải IANA
    → 422; đổi múi giờ không đổi các trường khác."""
    from persistence.user_preferences import user_timezone

    client, _, headers = prefs
    saved = client.put(URL, headers=headers(MANAGER) | {"Idempotency-Key": "tz-1"},
                       json={"expected_version": 0, "timezone": "Asia/Tokyo"})
    assert saved.status_code == 200, saved.text
    assert (saved.json()["timezone"], saved.json()["approval_mode"], saved.json()["version"]) == ("Asia/Tokyo", "auto", 1)
    assert client.get(URL, headers=headers(MANAGER)).json()["timezone"] == "Asia/Tokyo"
    assert client.get(URL, headers=headers(REVIEWER)).json()["timezone"] is None
    with engine.connect() as conn:
        assert user_timezone(conn, ORG, MANAGER) == "Asia/Tokyo" and user_timezone(conn, ORG, REVIEWER) is None

    # Đổi ngôn ngữ giữ múi giờ; chuỗi rỗng bỏ múi giờ riêng.
    kept = client.put(URL, headers=headers(MANAGER) | {"Idempotency-Key": "tz-2"},
                      json={"expected_version": 1, "locale": "en"}).json()
    assert (kept["timezone"], kept["locale"]) == ("Asia/Tokyo", "en")
    cleared = client.put(URL, headers=headers(MANAGER) | {"Idempotency-Key": "tz-3"},
                         json={"expected_version": 2, "timezone": ""}).json()
    assert (cleared["timezone"], cleared["locale"], cleared["version"]) == (None, "en", 3)
    assert [row["reason_code"] for row in audits(engine, "preference.updated")[-3:]] == ["timezone", "locale_en", "timezone"]

    for index, value in enumerate(["Mars/Olympus", "../etc/passwd", "x" * 65]):
        response = client.put(URL, headers=headers(MANAGER) | {"Idempotency-Key": f"tz-bad-{index}"},
                              json={"expected_version": 3, "timezone": value})
        assert response.status_code == 422, value
