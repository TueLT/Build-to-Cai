"""Mục dùng được của chính người dùng (Spec 140 §11, PR 8b) trên PostgreSQL + HTTP thật.

Template `_sample` (org-sample). Mỗi cờ của `GET /me/access` phải khớp với route nó đại diện: cờ true đúng khi route đó không trả
403 cho cùng người, để giao diện ẩn/hiện mục không lệch khỏi quyền thật. Dữ liệu tổng hợp.
"""
import pytest
from test_template_platform import (  # noqa: F401
    ADMIN,
    DIRECTOR,
    MANAGER,
    NO_ROLE,
    REVIEWER,
    sample,
)

URL = "/api/v1/me/access"
ROUTES = {
    "admin": "/api/v1/admin/overview",
    "model_settings": "/api/v1/settings/model",
    "provider_keys": "/api/v1/settings/provider-keys",
    "connectors_admin": "/api/v1/connectors",
    "data_export": "/api/v1/org/exports",
    "computer_policy": "/api/v1/computer/policy",
    "org_settings": "/api/v1/settings/organization",
}


@pytest.mark.parametrize("user", [ADMIN, DIRECTOR, MANAGER, REVIEWER, NO_ROLE])
def test_co_khop_voi_route_tuong_ung(sample, user):
    client, _, headers = sample
    response = client.get(URL, headers=headers(user))
    assert response.status_code == 200, response.text
    access = response.json()
    assert set(access) == {*ROUTES, "tickets"}

    for flag, route in ROUTES.items():
        # 503: qua được kiểm quyền nhưng thiếu dependency (vd. danh mục model trong test) — vẫn là "có quyền".
        status = client.get(route, headers=headers(user)).status_code
        assert status in (200, 403, 503), (flag, status)
        assert access[flag] is (status != 403), (user, flag, status)
    # Tickets: 403 khi không có `ticket.create` lẫn `ticket.manage`; 200 thì body nói người đó gửi hay xử lý được.
    tickets = client.get("/api/v1/tickets", headers=headers(user))
    assert tickets.status_code in (200, 403), tickets.text
    expected = tickets.status_code == 200 and (tickets.json()["can_create"] or tickets.json()["can_manage"])
    assert access["tickets"] is expected, (user, tickets.status_code)


def test_admin_va_member_khong_role(sample):
    client, _, headers = sample
    assert client.get(URL, headers=headers(ADMIN)).json()["admin"] is True
    # Member không role: không mục quản trị nào, và không lỗi (cờ false thay vì 403).
    assert client.get(URL, headers=headers(NO_ROLE)).json() == {
        "admin": False, "tickets": False, "model_settings": False, "provider_keys": False, "connectors_admin": False,
        "data_export": False, "computer_policy": False, "org_settings": False,
    }


def test_can_danh_tinh(sample):
    client, _, _ = sample
    assert client.get(URL).status_code == 401
