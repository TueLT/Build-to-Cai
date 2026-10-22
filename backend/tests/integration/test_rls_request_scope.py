"""Phạm vi DB của request API (Spec 110) không mượn kết nối thứ hai từ pool.

Danh tính chưa biết org (người mẫu, phiên chọn org khác) tra org ở transaction đầu tiên của request. Bước tra đó từng mở
kết nối mới trong lúc request đang giữ kết nối của transaction: dưới tải mỗi request giữ một kết nối và chờ cái thứ hai,
pool cạn và mọi request chờ tới hết `pool_timeout` (kiểm tải A7, Spec 150). Test chạy API trên pool đúng một kết nối.

Dữ liệu tổng hợp; org dùng tiền tố `org-rlsreq` riêng của file này.
"""

import json

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from persistence.db import app_engine
from task_services.platform import PlatformServices
from tests.db_support import app_role_url

ORG = "org-rlsreq"
USER = "user-rlsreq-member"


@pytest.fixture(scope="module")
def one_connection_engine(database_url):
    engine = app_engine(app_role_url(database_url), pool_size=1, max_overflow=0, pool_timeout=2)
    yield engine
    engine.dispose()


@pytest.fixture
def client(one_connection_engine, tmp_path):
    own_identity = {"grant_id": "g-rlsreq-me", "principal_type": "user", "principal_id": USER, "action": "identity.read",
                    "resource_type": "identity", "resource_id": USER}
    (tmp_path / f"{ORG}.json").write_text(json.dumps({"org_id": ORG, "grants": [own_identity], "approval_rules": []}),
                                          encoding="utf-8")
    services = PlatformServices(one_connection_engine, policies=FilePolicyRepository(tmp_path))
    services.identities.ensure_principal(org_id=ORG, principal_id=USER, kind="user", display_name="Thành viên RLS")
    app = create_app()
    app.state.services = services
    with TestClient(app) as test_client:
        yield test_client


def test_dev_identity_request_resolves_its_org_on_its_own_connection(client, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    response = client.get("/api/v1/auth/me", headers={"X-Dev-User": USER})
    assert response.status_code == 200, response.text
    assert response.json()["org_id"] == ORG
