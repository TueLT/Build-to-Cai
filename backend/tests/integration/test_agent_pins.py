"""Agent ghim của người dùng (Spec 040) trên PostgreSQL + HTTP thật.

Template `_sample` (org-sample): `ops-manager` (user-sample-manager) có `agent.execute` trên cả ba agent; reviewer không
chạy agent nào. Dữ liệu tổng hợp.
"""

import pytest
from sqlalchemy import insert, select

from persistence.schema import agent_pins
from test_template_platform import MANAGER, REVIEWER, sample  # noqa: F401

URL = "/api/v1/agent-pins"


@pytest.fixture
def pins_api(sample):
    client, services, headers = sample
    yield client, services, headers
    # DB test dùng chung: bỏ hết ghim của manager để test khác bắt đầu từ danh sách rỗng.
    client.put(URL, headers=headers(MANAGER), json={"agent_ids": []})


def test_pin_keeps_order_and_is_per_user(pins_api):
    client, _, headers = pins_api
    assert client.get(URL, headers=headers(MANAGER)).json() == {"agent_ids": [], "max_pins": 5}

    saved = client.put(URL, headers=headers(MANAGER), json={"agent_ids": ["stock-analyst", "sample-orchestrator"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["agent_ids"] == ["stock-analyst", "sample-orchestrator"]
    assert client.get(URL, headers=headers(MANAGER)).json()["agent_ids"] == ["stock-analyst", "sample-orchestrator"]

    # Danh sách của người khác không lộ: reviewer vẫn thấy rỗng.
    assert client.get(URL, headers=headers(REVIEWER)).json()["agent_ids"] == []

    # Lưu đè theo thứ tự mới; [] bỏ hết.
    reordered = client.put(URL, headers=headers(MANAGER), json={"agent_ids": ["sample-orchestrator"]})
    assert reordered.json()["agent_ids"] == ["sample-orchestrator"]
    assert client.put(URL, headers=headers(MANAGER), json={"agent_ids": []}).json()["agent_ids"] == []


def test_validation_max_five_and_unique(pins_api):
    client, _, headers = pins_api
    six = client.put(URL, headers=headers(MANAGER), json={"agent_ids": [f"agent-{i}" for i in range(6)]})
    assert six.status_code == 422, six.text
    duplicate = client.put(URL, headers=headers(MANAGER), json={"agent_ids": ["stock-analyst", "stock-analyst"]})
    assert duplicate.status_code == 422, duplicate.text
    missing_key = client.put(URL, headers={"X-Dev-User": MANAGER}, json={"agent_ids": []})
    assert missing_key.status_code == 422, missing_key.text


def test_cannot_pin_agent_without_execute(pins_api):
    client, _, headers = pins_api
    denied = client.put(URL, headers=headers(REVIEWER), json={"agent_ids": ["sample-orchestrator"]})
    assert denied.status_code == 403, denied.text
    # Một agent không dùng được thì không lưu gì (kể cả agent hợp lệ đi kèm).
    client.put(URL, headers=headers(MANAGER), json={"agent_ids": ["stock-analyst"]})
    mixed = client.put(URL, headers=headers(MANAGER), json={"agent_ids": ["stock-analyst", "agent-khong-ton-tai"]})
    assert mixed.status_code == 403, mixed.text
    assert client.get(URL, headers=headers(MANAGER)).json()["agent_ids"] == ["stock-analyst"]


def test_read_drops_agents_no_longer_usable(pins_api, engine):
    client, _, headers = pins_api
    client.put(URL, headers=headers(MANAGER), json={"agent_ids": ["stock-analyst"]})
    # Agent đã bị gỡ khỏi Template (không còn agent.execute) nhưng ghim cũ vẫn nằm trong DB.
    with engine.begin() as conn:
        conn.execute(insert(agent_pins).values(org_id="org-sample", principal_id=MANAGER, agent_id="agent-da-go",
                                               position=1))

    assert client.get(URL, headers=headers(MANAGER)).json()["agent_ids"] == ["stock-analyst"]
    with engine.connect() as conn:
        stored = conn.execute(select(agent_pins.c.agent_id).where(agent_pins.c.principal_id == MANAGER)).scalars().all()
    assert stored == ["stock-analyst"]
