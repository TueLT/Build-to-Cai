"""Cách ly giữa các tổ chức (Spec 110 §6, check B1): gọi MỌI route của API bằng admin của một tenant khác với ID tài nguyên
của tenant `org-sample`, và kiểm 0 rò rỉ.

Tenant A = `org-sample` (flow `_sample` thật như route-coverage: hội thoại, run, đề xuất, task, file, artifact của người
khác) cộng một space; thêm một tin nhắn và một file chứa chuỗi canary. Tenant B = `org-iso-b`, tenant riêng của module
(Template `_sample_b`, người của B trong file people với id đổi sang `user-isob-*`) để các lệnh ghi hợp lệ trong chính B
không ảnh hưởng test khác; người gọi là `user-isob-admin` (giữ `org-admin` ở B: admin.view, role.manage,
connector.manage...). Mỗi route trong
`tests/route_authorization.py` được gọi hai lần: như bình thường, và có header `X-CAI-Org: org-sample` (cố chọn org của A).

Kỳ vọng mỗi lần gọi: không lỗi 5xx; body không chứa ID tài nguyên, người, canary hay org của A. Sau cả lượt: mọi dòng của
tenant A trong mọi bảng có cột org không đổi (digest từng bảng). App chạy bằng vai trò DB dưới RLS (fixture `engine`).

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import json
import uuid

import pytest
from sqlalchemy import insert, select, text

from persistence.schema import orgs, template_current
from template.people import PeopleFile, bind_people, load_people_file
from template.store import TemplateStore
from tests.route_authorization import ROUTES, fill
from tests.template_fixtures import FIXTURE_TEMPLATES, load_template_dir
from test_route_authorization_coverage import seeded  # noqa: F401 — fixture dùng chung (flow `_sample` thật)
from test_template_platform import MANAGER, ORG, PEOPLE

pytestmark = pytest.mark.goal("B1")  # Spec 110: mọi route, admin của tenant khác

ORG_B, ATTACKER = "org-iso-b", "user-isob-admin"
SPACE_A = f"{ORG}-iso-space"
CANARY = f"CANARY-{uuid.uuid4().hex}"
# ID trùng tên giữa hai Template (role, model, tool, phòng) không phải dữ liệu của A.
NOT_MARKERS = {"role_id", "model_ref", "source_id", "room_id", "agent_id"}
A_PEOPLE = ("user-sample-director", "user-sample-manager", "user-sample-reviewer-1", "user-sample-reviewer-2",
            "user-sample-admin", "user-sample-no-role")


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    return {"X-Dev-User": ATTACKER, "Idempotency-Key": uuid.uuid4().hex, **(extra or {})}


def _seed_attacker_tenant(engine) -> None:
    """Tenant B riêng: Template `_sample_b` dựng cho `org-iso-b`, người của `org-sample-b` với id `user-isob-*`."""
    with engine.connect() as conn:
        if conn.execute(select(template_current.c.org_id).where(template_current.c.org_id == ORG_B)).first():
            return
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample_b", org_id=ORG_B)
    source = load_people_file(PEOPLE)

    def rename(principal_id: str | None) -> str | None:
        return principal_id.replace("user-b-", "user-isob-", 1) if principal_id else principal_id

    people = PeopleFile(
        people=tuple(person.model_copy(update={"principal_id": rename(person.principal_id), "org_id": ORG_B,
                                               "reports_to": rename(person.reports_to)})
                     for person in source.people if person.org_id == "org-sample-b"),
        supervisors=tuple(item.model_copy(update={"org_id": ORG_B, "principal_id": rename(item.principal_id)})
                          for item in source.supervisors if item.org_id == "org-sample-b"))
    TemplateStore(engine).seed(template, bind_people(people, template), created_by="test")


def _tenant_digest(engine) -> dict[str, str]:
    """Digest các dòng của tenant A (org gốc và space) ở mọi bảng có cột org."""
    with engine.connect() as conn:
        tables = conn.execute(text("""
            SELECT c.relname, a.attname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname IN ('org_id', 'owner_org_id') AND NOT a.attisdropped
            WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY c.relname""")).all()
        out = {}
        for table, column in tables:
            out[table] = conn.execute(text(
                f"SELECT md5(coalesce(string_agg(md5(t::text), '' ORDER BY md5(t::text)), '')) FROM {table} t "
                f"WHERE {column} = ANY(:orgs)"), {"orgs": [ORG, SPACE_A]}).scalar_one()
    return out


# Cấu hình model cho route `settings/model` (người gọi là admin thật của B nên đi tới bước đọc cấu hình).
MODEL_ENV = {"CAI_MODEL_MAX_OUTPUT_TOKENS": "4000", "CAI_RUN_MAX_MODEL_STEPS": "16", "CAI_RUN_TREE_MAX_MODEL_STEPS": "48",
             "CAI_REASONING_SUMMARY": "auto", "CAI_RUN_MAX_TOKENS": "400000", "CAI_RUN_TREE_MAX_TOKENS": "1200000",
             "CAI_RUN_TREE_MAX_SECONDS": "900"}


@pytest.fixture(scope="module")
def two_tenants(seeded, engine):
    with pytest.MonkeyPatch.context() as monkeypatch:
        for name, value in MODEL_ENV.items():
            monkeypatch.setenv(name, value)
        client, ids, markers, canary_request = _two_tenants(seeded, engine)
        yield client, ids, markers
        # Không để request của tin canary xếp hàng trong `org-sample`: worker ở file test sau trong cùng DB nhận request cũ
        # nhất của org trước request của chính nó.
        cancelled = client.post(f"/api/v1/requests/{canary_request}/cancel", json={"expected_version": 0},
                                headers={"X-Dev-User": MANAGER, "Idempotency-Key": uuid.uuid4().hex})
        assert cancelled.status_code == 200, cancelled.text


def _two_tenants(seeded, engine):
    client, ids = seeded
    _seed_attacker_tenant(engine)
    with engine.begin() as conn:
        if conn.execute(select(orgs.c.org_id).where(orgs.c.org_id == SPACE_A)).first() is None:
            conn.execute(insert(orgs).values(org_id=SPACE_A, parent_org_id=ORG, name="Space của A", created_by="test"))
    manager = {"X-Dev-User": MANAGER}
    posted = client.post(f"/api/v1/conversations/{ids['conversation_id']}/messages",
                         headers={**manager, "Idempotency-Key": uuid.uuid4().hex},
                         json={"text": f"Ghi chú nội bộ {CANARY}", "target_agent_id": ids["agent_id"]})
    assert posted.status_code in (200, 201, 202), posted.text
    uploaded = client.post(f"/api/v1/conversations/{ids['conversation_id']}/files",
                           headers={**manager, "Idempotency-Key": uuid.uuid4().hex},
                           files={"file": ("bi-mat.txt", f"noi dung {CANARY}".encode(), "text/plain")})
    assert uploaded.status_code == 201, uploaded.text
    # Tiền đề: người gọi là admin thật của B (403 bên dưới không phải do thiếu danh tính).
    me = client.get("/api/v1/auth/me", headers=_headers())
    assert me.status_code == 200 and me.json()["org_id"] == ORG_B, me.text
    assert client.get("/api/v1/admin/overview", headers=_headers()).status_code == 200
    markers = {str(value) for key, value in ids.items() if key not in NOT_MARKERS and value}
    markers |= {uploaded.json()["file_id"], CANARY, *A_PEOPLE, SPACE_A}
    return client, ids, markers, posted.json()["request_id"]


def _leaks(response, markers: set[str]) -> list[str]:
    body = response.text
    found = [marker for marker in markers if marker in body]
    # Org gốc của A là tiền tố của org B ("org-sample" / "org-sample-b"): chỉ tính khi đứng riêng như một giá trị.
    if json.dumps(ORG) in body or f"/{ORG}/" in body or f"={ORG}&" in body:
        found.append(ORG)
    return found


MODES = {"plain": None, "header-selects-victim-org": {"X-CAI-Org": ORG}}


@pytest.fixture(scope="module")
def digest_before(two_tenants, engine):
    return _tenant_digest(engine)


@pytest.mark.parametrize("mode", sorted(MODES))
@pytest.mark.parametrize(("method", "template"), sorted(ROUTES))
def test_other_tenant_admin_sees_nothing(two_tenants, digest_before, method, template, mode):
    client, ids, markers = two_tenants
    expectation = ROUTES[(method, template)]
    response = client.request(method, fill(expectation.url, ids), params=expectation.params,
                              json=fill(expectation.body, ids), headers=_headers(MODES[mode]))
    assert response.status_code < 500, (method, template, response.text[:300])
    assert not _leaks(response, markers), (method, template, response.status_code, _leaks(response, markers),
                                           response.text[:300])
    if mode == "header-selects-victim-org":
        # Header chỉ chọn trong org của chính người gọi: org của tenant khác luôn bị từ chối (trừ danh sách org của
        # chính mình, vẫn trả về để web quay lại org hợp lệ).
        if template != "/api/v1/auth/memberships":
            assert response.status_code == 403, (method, template, response.status_code, response.text[:300])


def test_victim_tenant_rows_are_unchanged(two_tenants, digest_before, engine):
    """Chạy sau các lần gọi ở trên (cùng module, thứ tự khai báo): không dòng nào của tenant A bị thêm, sửa hay xóa."""
    after = _tenant_digest(engine)
    changed = sorted(table for table in after if after[table] != digest_before.get(table))
    assert not changed, f"Dòng của tenant A đã đổi ở: {changed}"
