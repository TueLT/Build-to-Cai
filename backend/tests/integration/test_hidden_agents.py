"""Agent ẩn khỏi thanh bên (Spec 140 §6, AG-4) trên PostgreSQL + HTTP thật.

Template `_sample` (org-sample). Ẩn chỉ đổi thanh bên của chính người đó. Dữ liệu tổng hợp.
"""
import pytest
from test_template_platform import (  # noqa: F401
    ANALYST,
    MANAGER,
    ORCH,
    READER,
    REVIEWER,
    sample,
)

URL = "/api/v1/hidden-agents"


@pytest.fixture
def hidden_api(sample):
    client, services, headers = sample
    yield client, services, headers
    # DB test dùng chung: hiện lại hết để test khác bắt đầu từ danh sách rỗng.
    for user in (MANAGER, REVIEWER):
        client.put(URL, headers=headers(user), json={"agent_ids": []})


def test_an_theo_tung_nguoi_giu_thu_tu_an(hidden_api):
    client, _, headers = hidden_api
    assert client.get(URL, headers=headers(MANAGER)).json() == {"agent_ids": [], "max_hidden": 100}

    saved = client.put(URL, headers=headers(MANAGER), json={"agent_ids": [READER]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["agent_ids"] == [READER]
    # Thêm một agent: agent ẩn trước vẫn đứng trước.
    added = client.put(URL, headers=headers(MANAGER), json={"agent_ids": [ANALYST, READER]})
    assert added.json()["agent_ids"] == [READER, ANALYST]
    assert client.get(URL, headers=headers(MANAGER)).json()["agent_ids"] == [READER, ANALYST]

    # Danh sách của người khác không lộ; người không chạy được agent vẫn ẩn được (chỉ là cách hiện).
    assert client.get(URL, headers=headers(REVIEWER)).json()["agent_ids"] == []
    assert client.put(URL, headers=headers(REVIEWER), json={"agent_ids": [ORCH]}).status_code == 200
    assert client.get(URL, headers=headers(MANAGER)).json()["agent_ids"] == [READER, ANALYST]

    assert client.put(URL, headers=headers(MANAGER), json={"agent_ids": []}).json()["agent_ids"] == []


def test_validation_toi_da_va_khong_trung(hidden_api):
    client, _, headers = hidden_api
    too_many = client.put(URL, headers=headers(MANAGER), json={"agent_ids": [f"agent-{i}" for i in range(101)]})
    assert too_many.status_code == 422, too_many.text
    duplicate = client.put(URL, headers=headers(MANAGER), json={"agent_ids": [ORCH, ORCH]})
    assert duplicate.status_code == 422, duplicate.text
    missing_key = client.put(URL, headers={"X-Dev-User": MANAGER}, json={"agent_ids": []})
    assert missing_key.status_code == 422, missing_key.text
