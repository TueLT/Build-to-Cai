"""Thư viện Template qua HTTP + PostgreSQL thật (Spec 162).

Dùng ba org gốc của test gói (`test_bundles.world`) cộng danh mục test (`tests/fixtures/catalog`: mục `content_team`
không có tool MCP, mục mẫu `ops_sample` có đủ phần trang chi tiết và connector MCP không có trong danh mục). Kiểm: thẻ danh mục và Template org giữ, trang chi tiết không có người, xem trước không ghi gì, thêm
là chép (định nghĩa mới, `source`, audit, idempotency, "không đổi"), danh mục đổi → báo có bản mới và thêm version mới,
Template org đang chạy chỉ thêm được thành bản sao, quyền (role.manage, chỉ org gốc). Không gọi model/network.
"""

import shutil
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from persistence.schema import template_defs
from template import catalog
from template.loader import load_definition_dir
from test_bundles import ADMIN_S, ADMIN_T, MEMBER, SPACES, TEACHER, audits, definitions, h, seed, world  # noqa: F401
from test_spaces import user

FIXTURE_CATALOG = Path(__file__).resolve().parents[1] / "fixtures" / "catalog"
LIBRARY = "/api/v1/admin/library"


@pytest.fixture
def library(world, monkeypatch, tmp_path):  # noqa: F811
    """Danh mục test chép ra thư mục tạm để test sửa được file của mục."""
    root = tmp_path / "catalog"
    shutil.copytree(FIXTURE_CATALOG, root)
    monkeypatch.setenv(catalog.CATALOG_DIRS_ENV, str(root))
    monkeypatch.setenv("CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS", "16000")
    catalog._cache.clear()
    return (*world, root)


def preview(client, principal, org, entry="content_team", **body):
    return client.post(f"{LIBRARY}/catalog/{entry}/preview", headers=h(principal, org), json=body)


def add(client, principal, org, entry="content_team", *, key=None, **body):
    return client.post(f"{LIBRARY}/catalog/{entry}/add", headers=h(principal, org, key), json=body)


def sources(engine, org, template_id):
    with engine.connect() as conn:
        return list(conn.execute(select(template_defs.c.source).where(
            template_defs.c.owner_org_id == org, template_defs.c.template_id == template_id)
            .order_by(template_defs.c.version)).scalars())


def test_library_lists_catalog_and_the_org_templates(library):
    client, s, _, _, _ = library
    view = client.get(LIBRARY, headers=h(ADMIN_S, s))
    assert view.status_code == 200, view.text[:400]
    body = view.json()
    cards = {card["entry_id"]: card for card in body["catalog"]}
    assert {"starter", "content_team", "ops_sample"} <= set(cards)
    assert [card["entry_id"] for card in body["catalog"]][:2] == ["starter", "content_team"]  # order 10, 20
    team = cards["content_team"]
    assert team["title"] == {"vi": "Đội nội dung (test)", "en": "Content team (test)"}
    assert team["category"] == "marketing" and team["signup"] and not team["sample"]
    assert team["counts"] == {"agents": 1, "skills": 1, "routines": 0, "apps": 0}
    assert team["in_org"] is None
    sample = cards["ops_sample"]
    assert sample["sample"] and not sample["signup"]
    assert sample["counts"] == {"agents": 2, "skills": 2, "routines": 2, "apps": 1}
    running = [card for card in body["templates"] if card["in_use"]]
    assert len(running) == 1 and running[0]["origin"] == "org" and running[0]["counts"]["agents"] >= 1


def test_detail_pages_list_what_a_template_carries_without_people(library):
    client, s, _, _, _ = library
    detail = client.get(f"{LIBRARY}/catalog/ops_sample", headers=h(ADMIN_S, s))
    assert detail.status_code == 200, detail.text[:400]
    body = detail.json()
    assert body["name"] == "Vận hành mẫu (test)"
    assert len(body["team"]) == 2 and all(agent["position"] for agent in body["team"])
    assert body["knowledge"]["conventions"]
    assert len(body["skills"]) == 2 and all(skill["description"] for skill in body["skills"])
    assert {item["target_name"] for item in body["routines"]} == {"Trưởng vận hành", "Phân tích vận hành"}
    assert all(item["timezone"] for item in body["routines"])
    assert [(app["kind"], app["writes"], len(app["tools"])) for app in body["apps"]] == [("mcp", 1, 2)]
    assert {slot["name"] for slot in body["slots"]} == {"kho_tai_lieu", "bao_cao"}
    assert "people" not in body and "slot_values" not in body
    running = client.get(LIBRARY, headers=h(ADMIN_S, s)).json()["templates"][0]["template_id"]
    own = client.get(f"{LIBRARY}/templates/{running}", headers=h(ADMIN_S, s)).json()
    assert own["in_use"] and own["team"] and "people" not in own
    assert client.get(f"{LIBRARY}/catalog/nope", headers=h(ADMIN_S, s)).status_code == 404
    assert client.get(f"{LIBRARY}/templates/nope", headers=h(ADMIN_S, s)).status_code == 404


def test_add_copies_the_entry_into_the_org(library, engine):
    client, s, _, _, _ = library
    first = preview(client, ADMIN_S, s)
    assert first.status_code == 200, first.text[:400]
    plan = first.json()
    assert (plan["mode"], plan["template_id"], plan["next_version"], plan["issues"]) == ("new", "content_team", 1, [])
    assert definitions(engine, s, "content_team") == []  # xem trước không ghi gì

    key = uuid.uuid4().hex
    added = add(client, ADMIN_S, s, key=key, expected_digest=plan["bundle_digest"])
    assert added.status_code == 200, added.text[:400]
    receipt = added.json()
    assert (receipt["template_id"], receipt["version"], receipt["created"]) == ("content_team", 1, True)
    again = add(client, ADMIN_S, s, key=key, expected_digest=plan["bundle_digest"])
    assert again.json() == receipt
    assert definitions(engine, s, "content_team") == [1]
    entry = catalog.get_entry("content_team")
    assert sources(engine, s, "content_team") == [entry.source]
    assert audits(engine, s, "template.added_from_library") == ["content_team"]

    cards = {card["entry_id"]: card for card in client.get(LIBRARY, headers=h(ADMIN_S, s)).json()["catalog"]}
    assert cards["content_team"]["in_org"] == {"template_id": "content_team", "version": 1, "current": True}
    own = {card["template_id"]: card for card in client.get(LIBRARY, headers=h(ADMIN_S, s)).json()["templates"]}
    assert own["content_team"]["origin"] == "catalog:content_team" and not own["content_team"]["in_use"]

    unchanged = preview(client, ADMIN_S, s).json()
    assert unchanged["mode"] == "unchanged" and unchanged["current_version"] == 1
    refused = add(client, ADMIN_S, s, expected_digest=unchanged["bundle_digest"], expected_version=1)
    assert refused.status_code == 422 and refused.json()["code"] == "no_changes"


def test_catalog_update_offers_a_new_version(library, engine):
    client, s, _, _, root = library
    plan = preview(client, ADMIN_S, s).json()
    assert add(client, ADMIN_S, s, expected_digest=plan["bundle_digest"]).status_code == 200
    (root / "content_team" / "AGENTS.md").write_text("# Quy ước chung\n\n- Viết ngắn hơn nữa.\n", encoding="utf-8")

    card = next(card for card in client.get(LIBRARY, headers=h(ADMIN_S, s)).json()["catalog"]
                if card["entry_id"] == "content_team")
    assert card["in_org"]["current"] is False
    newer = preview(client, ADMIN_S, s).json()
    assert (newer["mode"], newer["current_version"], newer["next_version"]) == ("new_version", 1, 2)
    assert [item["path"] for item in newer["files"]] == ["AGENTS.md"]
    stale = add(client, ADMIN_S, s, expected_digest=plan["bundle_digest"], expected_version=1)
    assert stale.status_code == 409 and stale.json()["code"] == "catalog_changed"
    behind = add(client, ADMIN_S, s, expected_digest=newer["bundle_digest"])
    assert behind.status_code == 409  # bản xem trước nói đã có v1
    updated = add(client, ADMIN_S, s, expected_digest=newer["bundle_digest"], expected_version=1)
    assert updated.status_code == 200 and updated.json()["version"] == 2
    card = next(card for card in client.get(LIBRARY, headers=h(ADMIN_S, s)).json()["catalog"]
                if card["entry_id"] == "content_team")
    assert card["in_org"] == {"template_id": "content_team", "version": 2, "current": True}


def test_running_template_is_only_added_as_a_copy(library, engine):
    client, *_ = library
    org = f"org-lib-{uuid.uuid4().hex[:8]}"
    admin = f"user-lib-admin-{uuid.uuid4().hex[:6]}"
    seed(engine, load_definition_dir(FIXTURE_CATALOG / "content_team"), org, (user(admin, "Quản trị", ["org-admin"]),))
    plan = preview(client, admin, org).json()
    assert plan["mode"] == "in_use"
    refused = add(client, admin, org, expected_digest=plan["bundle_digest"])
    assert refused.status_code == 409 and refused.json()["code"] == "template_in_use"
    copy = preview(client, admin, org, as_template_id="team-copy").json()
    assert (copy["mode"], copy["template_id"], copy["source_template_id"]) == ("new", "team-copy", "content_team")
    added = add(client, admin, org, expected_digest=copy["bundle_digest"], as_template_id="team-copy")
    assert added.status_code == 200 and added.json()["template_id"] == "team-copy"
    card = next(card for card in client.get(LIBRARY, headers=h(admin, org)).json()["catalog"]
                if card["entry_id"] == "content_team")
    assert card["in_org"]["template_id"] == "team-copy"
    bad = preview(client, admin, org, as_template_id="Bad Id")
    assert bad.status_code == 422


def test_entry_whose_connectors_cannot_be_discovered_is_invalid(library, engine):
    client, s, _, _, _ = library
    plan = preview(client, ADMIN_S, s, entry="ops_sample").json()
    assert plan["mode"] == "invalid" and plan["issues"]
    refused = add(client, ADMIN_S, s, entry="ops_sample", expected_digest=plan["bundle_digest"])
    assert refused.status_code == 422 and refused.json()["code"] == "invalid_configuration"
    assert definitions(engine, s, "ops_sample") == []


def test_library_needs_role_manage_in_a_root_org(library):
    client, s, t, _, _ = library
    assert client.get(LIBRARY, headers=h(MEMBER, s)).status_code == 403
    assert preview(client, MEMBER, s).status_code == 403
    assert client.get(LIBRARY, headers=h(ADMIN_T, t)).status_code == 200
    with_engine = client.get(LIBRARY, headers=h(ADMIN_S, s)).json()["templates"]
    tid = next(card["template_id"] for card in with_engine if card["in_use"])
    created = client.post(SPACES, headers=h(ADMIN_S, s), json={
        "name": "Lớp thư viện", "template_id": tid, "slot_values": {"kho": "folder-lib"},
        "members": [{"member_id": TEACHER, "role_ids": ["org-admin"]}]})
    assert created.status_code == 201, created.text[:400]
    space = created.json()["org_id"]
    walled = client.get(LIBRARY, headers=h(TEACHER, space))
    assert walled.status_code == 403 and walled.json()["code"] == "library_root_only"
