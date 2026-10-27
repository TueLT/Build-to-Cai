"""Thiết lập của tổ chức (Spec 177 §3) trên PostgreSQL + HTTP thật: chỉ admin của org gốc đọc/sửa ở Cài đặt › Tổ chức;
`expected_version` lệch → 409, giá trị sai → 422 `invalid_org_setting`; audit ghi tên trường; space dùng giá trị của org
gốc; giờ họp, múi giờ viết cho model và hạn duyệt của đề xuất mới đọc qua nguồn đã gắn của process."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from persistence import org_settings as store
from persistence.schema import audit_events
from runtime_config import approval_ttl, meeting_settings, org_timezone, use_org_settings
from test_spaces import ADMIN, TEACHER_A, h, root, two_spaces  # noqa: F401

pytestmark = pytest.mark.goal("C3")

URL = "/api/v1/settings/organization"
ALL = ["timezone", "workday_start", "workday_end", "workdays", "approval_ttl_hours"]


@pytest.fixture
def installed(engine):
    """Nguồn đọc như API/worker thật dựng (`api.deps`, `build_worker`); test gắn `app.state.services` nên tự gắn."""
    store.install(engine)
    yield
    store.forget()
    use_org_settings(None)


def put(client, org, user=ADMIN, **body):
    return client.put(URL, headers=h(user, org), json=body)


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def test_admin_reads_defaults_and_saves_only_what_changed(root, engine, installed):
    client, org = root
    first = ok(client.get(URL, headers=h(ADMIN, org)))
    assert first == {"timezone": "Asia/Ho_Chi_Minh", "workday_start": "09:30", "workday_end": "17:30",
                     "workdays": [1, 2, 3, 4, 5], "approval_ttl_hours": 24, "defaults": {
                         "timezone": "Asia/Ho_Chi_Minh", "workday_start": "09:30", "workday_end": "17:30",
                         "workdays": [1, 2, 3, 4, 5], "approval_ttl_hours": 24},
                     "using_defaults": ALL, "version": 0}

    saved = ok(put(client, org, expected_version=0, timezone="Asia/Tokyo", workdays=[6, 1, 2, 1],
                   approval_ttl_hours=2))
    assert (saved["timezone"], saved["workdays"], saved["approval_ttl_hours"], saved["version"]) == (
        "Asia/Tokyo", [1, 2, 6], 2, 1)
    assert saved["using_defaults"] == ["workday_start", "workday_end"]

    # Gửi lại đúng giá trị đang có: không đổi gì, version giữ nguyên, không thêm audit.
    assert ok(put(client, org, expected_version=1, timezone="Asia/Tokyo"))["version"] == 1
    # `null` = về mặc định.
    reset = ok(put(client, org, expected_version=1, timezone=None))
    assert (reset["timezone"], reset["version"]) == ("Asia/Ho_Chi_Minh", 2)
    assert "timezone" in reset["using_defaults"]

    with engine.connect() as conn:
        events = conn.execute(select(audit_events.c.actor_id, audit_events.c.reason_code).where(
            audit_events.c.org_id == org, audit_events.c.event == "org_settings.updated")
            .order_by(audit_events.c.created_at)).all()
    assert events == [(ADMIN, "timezone,workdays,approval_ttl_hours"), (ADMIN, "timezone")]
    assert ok(client.get(URL, headers=h(ADMIN, org))) == reset


def test_members_cannot_read_or_change_and_stale_versions_conflict(root):
    client, org = root
    assert client.get(URL, headers=h(TEACHER_A, org)).status_code == 403
    assert put(client, org, TEACHER_A, expected_version=0, timezone="Asia/Tokyo").status_code == 403
    assert ok(client.get("/api/v1/me/access", headers=h(TEACHER_A, org)))["org_settings"] is False
    assert ok(client.get("/api/v1/me/access", headers=h(ADMIN, org)))["org_settings"] is True

    ok(put(client, org, expected_version=0, approval_ttl_hours=48))
    stale = put(client, org, expected_version=0, approval_ttl_hours=12)
    assert stale.status_code == 409, stale.text
    assert ok(client.get(URL, headers=h(ADMIN, org)))["approval_ttl_hours"] == 48


@pytest.mark.parametrize(("body", "field"), [
    ({"timezone": "Mars/Olympus"}, "timezone"),
    ({"workday_start": "9h30"}, "workday_start"),
    ({"workday_end": "24:00"}, "workday_end"),
    ({"workday_start": "18:00"}, "workday_start"),  # sau giờ kết thúc mặc định 17:30
    ({"workday_start": "10:00", "workday_end": "10:00"}, "workday_start"),
    ({"workdays": []}, "workdays"),
    ({"workdays": [0, 1]}, "workdays"),
    ({"approval_ttl_hours": 0}, "approval_ttl_hours"),
    ({"approval_ttl_hours": 169}, "approval_ttl_hours"),
])
def test_invalid_values_name_the_field_and_save_nothing(root, body, field):
    client, org = root
    response = put(client, org, expected_version=0, **body)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "invalid_org_setting" and response.json()["message"].startswith(f"{field}:")
    assert ok(client.get(URL, headers=h(ADMIN, org)))["version"] == 0


def test_spaces_use_the_root_settings_and_cannot_change_them(two_spaces, installed):  # noqa: F811
    client, org, (space, _) = two_spaces
    denied = client.get(URL, headers=h(TEACHER_A, space["org_id"]))
    assert denied.status_code == 403 and "org_settings_root_only" in denied.json()["message"]
    assert ok(client.get("/api/v1/me/access", headers=h(TEACHER_A, space["org_id"])))["org_settings"] is False

    assert approval_ttl(space["org_id"]) == timedelta(hours=24)
    ok(put(client, org, expected_version=0, timezone="Europe/Berlin", workday_start="08:00", workday_end="16:00",
           workdays=[1, 2, 3, 4], approval_ttl_hours=2))

    for target in (org, space["org_id"]):
        assert org_timezone(target) == "Europe/Berlin"
        meeting = meeting_settings(target)
        assert (meeting.timezone, meeting.workday_start_minutes, meeting.workday_end_minutes, meeting.workdays) == (
            "Europe/Berlin", 8 * 60, 16 * 60, frozenset({1, 2, 3, 4}))
        assert approval_ttl(target) == timedelta(hours=2)


def test_other_processes_see_a_change_after_the_cache_expires(root, engine):
    client, org = root
    now = [0.0]
    cache = store.OrgSettingsCache(engine, clock=lambda: now[0])
    assert cache.get(org) == {}
    ok(put(client, org, expected_version=0, approval_ttl_hours=6))
    assert cache.get(org) == {}  # process khác: còn giá trị cũ trong `CACHE_SECONDS`
    now[0] += store.CACHE_SECONDS + 1
    assert cache.get(org) == {"approval_ttl_hours": 6}
