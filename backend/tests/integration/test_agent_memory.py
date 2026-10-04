"""Route memory của agent (F16): RBAC positive-path qua HTTP thật trên Template `_sample`.

Route-coverage (`route_authorization.py`) chỉ chốt 403 cho member không role; file này kiểm chiều
cho phép — memory là **một file duy nhất, tự tạo** (GET tự tạo nếu thiếu, PUT ghi đè nguyên file —
action effect, service tự tính payload_digest, DELETE reset về stub), user chỉ có `memory.read` đọc
được, member không role vẫn 403, và mọi decision (allow lẫn deny) được ghi audit. Dữ liệu tổng hợp;
kho memory của org được dọn trước mỗi test.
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

REPO = Path(__file__).resolve().parents[3]
CONFIG = REPO / "configs"
PEOPLE = CONFIG / "environments" / "local" / "people.yaml"
ORG = "org-sample"
MANAGER, ADMIN, DIRECTOR, NO_ROLE = ("user-sample-manager", "user-sample-admin", "user-sample-director",
                                     "user-sample-no-role")
ORCH = "sample-orchestrator"
MEMORY_PATH = "/memories/MEMORY.md"


def seed(engine):
    from template.loader import load_template_dir
    from template.people import bind_people, load_people_file
    from template.store import TemplateStore
    template = load_template_dir(REPO / "templates" / "_sample")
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


def test_memory_is_single_file_auto_created_and_editable(memory_api):
    client, engine, headers = memory_api
    # GET đầu tiên tự tạo file với stub — người dùng không phải tạo.
    view = client.get(f"/api/v1/agents/{ORCH}/memory", headers=headers(ADMIN))
    assert view.status_code == 200, view.text
    page = view.json()
    assert page["path"] == MEMORY_PATH and page["revision"] >= 1
    assert page["limits"]["memory_path"] == MEMORY_PATH
    read = client.get(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN))
    assert read.status_code == 200
    assert "Persistent memory" in read.json()["content"]  # stub
    # Manager (ops-manager: memory.read + memory.write theo Template) đọc và sửa được.
    read = client.get(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(MANAGER))
    assert read.status_code == 200
    updated = client.put(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(MANAGER),
                         json={"content": "- bản sửa của manager"})
    assert updated.status_code == 200
    assert updated.json()["path"] == MEMORY_PATH and updated.json()["revision"] == read.json()["revision"] + 1
    # GET sau PUT trả đúng nội dung mới; vẫn đúng một file trong kho.
    assert client.get(f"/api/v1/agents/{ORCH}/memory/content",
                      headers=headers(MANAGER)).json()["content"] == "- bản sửa của manager"
    with engine.connect() as conn:
        rows = conn.execute(select(memory_files.c.path)
                            .where(memory_files.c.org_id == ORG, memory_files.c.agent_id == ORCH)).all()
    assert [row.path for row in rows] == [MEMORY_PATH]


def test_director_and_no_role_are_denied(memory_api):
    client, engine, headers = memory_api
    # Director (area-director: chỉ agent.read) thiếu cả hai action → 403, không lộ dữ liệu.
    assert client.get(f"/api/v1/agents/{ORCH}/memory", headers=headers(DIRECTOR)).status_code == 403
    assert client.put(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(DIRECTOR),
                      json={"content": "x"}).status_code == 403
    assert client.get(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(NO_ROLE)).status_code == 403


def test_reset_recreates_stub_and_every_decision_is_audited(memory_api):
    client, engine, headers = memory_api
    assert client.put(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN),
                      json={"content": "- dữ liệu cần reset"}).status_code == 200
    reset = client.delete(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN))
    assert reset.status_code == 200
    receipt = reset.json()
    assert receipt["path"] == MEMORY_PATH and receipt["revision"] >= 3
    # Sau reset file vẫn tồn tại với stub (file không bao giờ biến mất).
    content = client.get(f"/api/v1/agents/{ORCH}/memory/content", headers=headers(ADMIN)).json()
    assert "Persistent memory" in content["content"] and "dữ liệu cần reset" not in content["content"]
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
                              json={"content": content})
        assert response.status_code == 200
    with engine.connect() as conn:
        rows = conn.execute(
            select(memory_file_revisions.c.revision, memory_file_revisions.c.operation,
                   memory_file_revisions.c.edited_by)
            .where(memory_file_revisions.c.org_id == ORG, memory_file_revisions.c.path == MEMORY_PATH)
            .order_by(memory_file_revisions.c.revision)).all()
    assert [(row.revision, row.operation, row.edited_by) for row in rows] == [
        (1, "create", ADMIN), (2, "create", ADMIN)]
