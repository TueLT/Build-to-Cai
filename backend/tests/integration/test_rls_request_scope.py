"""Phạm vi DB của request API (Spec 110) không mượn kết nối thứ hai từ pool.

Danh tính chưa biết org (người mẫu, phiên chọn org khác) tra org ở transaction đầu tiên của request. Bước tra đó từng mở
kết nối mới trong lúc request đang giữ kết nối của transaction: dưới tải mỗi request giữ một kết nối và chờ cái thứ hai,
pool cạn và mọi request chờ tới hết `pool_timeout` (kiểm tải A7, Spec 150). Test chạy API trên pool đúng một kết nối.

Dữ liệu tổng hợp; org dùng tiền tố `org-rlsreq` riêng của file này.
"""

import json

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from api.dev_identity import verified_user_id
from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from persistence.db import app_engine
from persistence.schema import principals
from task_services.platform import PlatformServices
from tests.db_support import app_role_url

ORG = "org-rlsreq"
OTHER_ORG = "org-rlsreq-other"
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
    services.identities.ensure_principal(org_id=OTHER_ORG, principal_id="user-rlsreq-other", kind="user",
                                         display_name="Người của tenant khác")
    app = create_app()
    app.state.services = services

    @app.get("/test/rls-request-scope")
    def scope_probe(_: str = Depends(verified_user_id)) -> dict:
        # Transaction đầu của request: bước tra org chạy trong phạm vi system trên chính kết nối này, rồi phải trả về
        # phạm vi tenant trước truy vấn của route.
        with one_connection_engine.begin() as conn:
            scope, org = conn.execute(
                text("SELECT current_setting('cai.scope', true), current_setting('cai.org', true)")).one()
            visible = conn.execute(select(principals.c.org_id).distinct()).scalars().all()
        return {"scope": scope, "org": org, "visible_orgs": sorted(visible)}

    with TestClient(app) as test_client:
        yield test_client


def test_dev_identity_request_resolves_its_org_on_its_own_connection(client, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    response = client.get("/api/v1/auth/me", headers={"X-Dev-User": USER})
    assert response.status_code == 200, response.text
    assert response.json()["org_id"] == ORG


def test_request_query_runs_in_tenant_scope_after_org_lookup(client, monkeypatch):
    """Bước tra org đi qua mọi tenant chỉ trong chính nó: truy vấn của route chạy với `cai.scope` rỗng, `cai.org` là org
    của người gọi, và không thấy dòng của tenant khác."""
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    response = client.get("/test/rls-request-scope", headers={"X-Dev-User": USER})
    assert response.status_code == 200, response.text
    assert response.json() == {"scope": "", "org": ORG, "visible_orgs": [ORG]}
