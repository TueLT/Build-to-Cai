"""Route memory của agent (F16): RBAC positive-path qua HTTP thật trên Template `_sample`.

Route-coverage (`route_authorization.py`) chỉ chốt 403 cho member không role; file này kiểm chiều
cho phép — user có `memory.write` tạo được `MEMORY.md` từ PUT (action effect, service tự tính
payload_digest), user chỉ có `memory.read` đọc được, member không role vẫn 403, và mọi decision
(allow lẫn deny) được ghi audit. Dữ liệu tổng hợp; kho memory của org được dọn trước mỗi test.
"""

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from api.main import create_app
from persistence.schema import audit_events, memory_file_revisions, memory_files
from task_services.platform import PlatformServices
from template.repository import policy_repository
from tests.template_fixtures import FIXTURE_PEOPLE, FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
CONFIG = REPO / "configs"
PEOPLE = FIXTURE_PEOPLE
ORG = "org-sample"
MANAGER, ADMIN, DIRECTOR, NO_ROLE = ("user-sample-manager", "user-sample-admin", "user-sample-director",
                                     "user-sample-no-role")
ORCH = "sample-orchestrator"
INDEX = "/memories/shared/MEMORY.md"  # Spec 063 §3: kho chung của agent


def seed(engine):
    from tests.template_fixtures import load_template_dir
    from template.people import bind_people, load_people_file
    from template.store import TemplateStore
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    profiles = bind_people(load_people_file(PEOPLE), template)
    return TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=True).version


@pytest.fixture
def memory_api(engine, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    seed(engine)
    with engine.begin() as conn:  # kho memory là runtime data: dọn để test độc lập với thứ tự chạy
        conn.execute(delete(memory_file_revisions).where(memory_file_revisions.c.org_id == ORG))
        conn.execute(delete(memory_files).where(memory_files.c.org_id == ORG))
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        def headers(user=MANAGER):
            return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}
        yield client, engine, headers


def test_admin_creates_index_manager_reads_and_writes_denied_without_grant(memory_api):
    client, engine, headers = memory_api
    # Admin (org-admin: memory.read + memory.write) tạo MEMORY.md — chính là luồng "tạo trên UI".
    created = client.put(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN),
                         json={"path": INDEX, "content": "- chỉ mục khởi tạo"})
    assert created.status_code == 200, created.text
    assert created.json()["revision"] >= 1 and created.json()["path"] == INDEX
    listed = client.get(f"/api/v1/agents/{ORCH}/memory", headers=headers(ADMIN))
    assert listed.status_code == 200
    page = listed.json()
    assert [item["path"] for item in page["items"]] == [INDEX]
    assert page["limits"]["index_path"] == INDEX
    # Manager (ops-manager: memory.read + memory.write theo Template) đọc và sửa được.
    read = client.get(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(MANAGER),
                      params={"path": INDEX})
    assert read.status_code == 200 and read.json()["content"] == "- chỉ mục khởi tạo"
    updated = client.put(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(MANAGER),
                         json={"path": INDEX, "content": "- bản sửa của manager"})
    assert updated.status_code == 200 and updated.json()["revision"] == created.json()["revision"] + 1
    # Director (area-director) thiếu memory.read/write → không thấy kho chung. Spec 063 §3: director dùng được agent
    # (agent.execute) nên danh sách chỉ gồm kho riêng của chính mình (đang rỗng) — không lộ file kho chung.
    director = client.get(f"/api/v1/agents/{ORCH}/memory", headers=headers(DIRECTOR))
    assert director.status_code == 200 and director.json()["items"] == []
    assert client.put(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(DIRECTOR),
                      json={"path": INDEX, "content": "x"}).status_code == 403
    assert client.get(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(NO_ROLE),
                      params={"path": INDEX}).status_code == 403
    # Path sai hình dạng (traversal) → 404 nghiệp vụ, không 500.
    assert client.get(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN),
                      params={"path": "/memories/../x"}).status_code == 404
    # Admin xóa; đọc lại 404.
    removed = client.delete(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN),
                            params={"path": INDEX})
    assert removed.status_code == 200 and removed.json()["deleted"] == [INDEX]
    assert client.get(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN),
                      params={"path": INDEX}).status_code == 404
    # Mọi decision (allow lẫn deny) của route memory được ghi audit.
    with engine.connect() as conn:
        rows = conn.execute(
            select(audit_events.c.event, audit_events.c.decision)
            .where(audit_events.c.org_id == ORG, audit_events.c.resource_type == "memory")
            .order_by(audit_events.c.created_at)).all()
    events = {(row.event, row.decision) for row in rows}
    assert ("authorization:memory.write", "allow") in events
    assert ("authorization:memory.read", "allow") in events
    assert ("authorization:memory.read", "deny") in events


def test_write_by_grant_keeps_revision_history_for_audit(memory_api):
    client, engine, headers = memory_api
    for content in ("- v1", "- v2"):
        response = client.put(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN),
                              json={"path": INDEX, "content": content})
        assert response.status_code == 200
    with engine.connect() as conn:
        rows = conn.execute(
            select(memory_file_revisions.c.revision, memory_file_revisions.c.operation,
                   memory_file_revisions.c.edited_by)
            .where(memory_file_revisions.c.org_id == ORG, memory_file_revisions.c.path == INDEX)
            .order_by(memory_file_revisions.c.revision)).all()
    assert [(row.revision, row.operation, row.edited_by) for row in rows] == [
        (1, "create", ADMIN), (2, "create", ADMIN)]
