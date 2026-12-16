"""Org con (space) mở từ màn Spaces của org gốc (Spec 087 §6, §8, §9, giai đoạn 2) trên PostgreSQL + HTTP thật.

Org gốc dựng từ `_sample` có slot `kho` (phạm vi đọc Drive của stock-analyst và thư mục của corpus Drive `tai-lieu-lop`).
Admin (`org-admin`, có `space.manage` và `ticket.manage`) mở hai space từ cùng định nghĩa với giá trị slot khác nhau;
giảng viên là người của org gốc, ở space giữ `ops-manager` (có `ticket.create`). Không gọi Google/OpenAI.
"""

import json
import shutil
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from harness.coordination import runner
from harness.runtime.template_update_effect import template_update_proposal
from knowledge.chunking import Document
from knowledge.drive_corpus import LoadedCorpus, WorkspaceDriveLoader
from persistence.schema import (
    audit_events, corpus_states, feedback, notifications, orgs, principals, routines, template_defs, tickets,
)
from task_services.connectors import ConnectorServices
from task_services.org_context import acting_in_org
from task_services.platform import Conflict, PlatformServices
from task_services.template_update import problem_of
from template.cli import main
from template.definition import probe_values
from template.loader import load_definition_dir
from template.people import MemberProfile
from template.repository import current_pin, load_template, policy_repository
from template.store import TemplateStore
from tests.mcp_support import PERSONAL_ENTRY, PERSONAL_ID, use_directory
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
ADMIN, TEACHER_A, TEACHER_B, OUTSIDER = "user-sp-admin", "user-sp-teacher-a", "user-sp-teacher-b", "user-sp-outsider"
ANALYST = "stock-analyst"
V1 = "/api/v1/admin/spaces"
CONFIG = "/api/v1/admin/template-config"
CORPUS = "tai-lieu-lop"
CORPUS_YAML = f"""
  - corpus_id: {CORPUS}
    description: Tài liệu lớp trên Drive (tổng hợp)
    source:
      connector: workspace_drive
      params: {{server_ref: "directory:google-workspace", folder_id: "slot:kho"}}
    strategy: full_context
    max_tokens: 2000
    readers: [ops-manager, org-admin]
"""


def _grant(role_id: str, action: str):
    def change(data):
        role = next(item for item in data["roles"] if item["role_id"] == role_id)
        role["permissions"].append({"action": action, "resource": "org:self"})
    return change


def slotted_definition(tmp_path: Path):
    directory = tmp_path / "_sample"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    for name, change in (("template.yaml", lambda d: d.update(slots={"kho": {"type": "drive_folder"}})),
                         (f"agents/{ANALYST}.yaml",
                          lambda d: d.update(connector_scopes={"google-workspace": {"read": ["slot:kho"]}})),
                         ("roles.yaml", _grant("ops-manager", "ticket.create")),
                         ("roles.yaml", _grant("org-admin", "ticket.manage"))):
        data = yaml.safe_load((directory / name).read_text(encoding="utf-8"))
        change(data)
        (directory / name).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    corpora = directory / "corpora.yaml"
    corpora.write_text(corpora.read_text(encoding="utf-8") + CORPUS_YAML, encoding="utf-8")
    return load_definition_dir(directory)


def user(principal_id: str, name: str, roles: list[str]) -> MemberProfile:
    return MemberProfile(principal_id=principal_id, kind="user", display_name=name, position="Người mẫu",
                         responsibilities="", reports_to_principal_id=None, supervisor_principal_id=None,
                         availability="available", role_ids=tuple(roles))


@pytest.fixture
def root(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(REPO / "configs"))
    org = f"org-sp-{uuid.uuid4().hex[:8]}"
    definition = slotted_definition(tmp_path)
    template = definition.render(org, {"kho": "folder-root"})
    people = (user(ADMIN, "Quản trị trường", ["org-admin", "ops-manager"]), user(TEACHER_A, "Giảng viên A", []),
              user(TEACHER_B, "Giảng viên B", ["reviewer"]))
    agents = tuple(MemberProfile(principal_id=a.member_id, kind="agent", display_name=a.display_name,
                                 position=a.position, responsibilities="", reports_to_principal_id=None,
                                 supervisor_principal_id=ADMIN, availability="available", role_ids=())
                   for a in template.agents)
    TemplateStore(engine).seed(template, people + agents, created_by="test", definition=definition,
                               slot_values={"kho": "folder-root"})
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        yield client, org


def h(principal: str, org: str | None = None) -> dict[str, str]:
    return {"X-Dev-User": principal, "Idempotency-Key": uuid.uuid4().hex} | ({"X-CAI-Org": org} if org else {})


def template_id(engine, org: str) -> str:
    with engine.connect() as conn:
        return conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == org)).scalar_one()


@pytest.fixture
def two_spaces(root, engine):
    client, org = root
    tid = template_id(engine, org)
    spaces = []
    for name, kho, members in (("Lớp Đại cương A", "folder-a", [(TEACHER_A, ["ops-manager"])]),
                               ("Lớp B", "folder-b", [(TEACHER_A, ["ops-manager"]), (TEACHER_B, ["ops-manager"])])):
        response = client.post(V1, headers=h(ADMIN, org), json={
            "name": name, "template_id": tid, "slot_values": {"kho": kho},
            "members": [{"member_id": member, "role_ids": roles} for member, roles in members]})
        assert response.status_code == 201, response.text
        spaces.append(response.json())
    return client, org, spaces


def analyst_reads(engine, org: str) -> list[str]:
    with engine.connect() as conn:
        template = load_template(conn, org, current_pin(conn, org).version)
    agent = next(a for a in template.agents if a.member_id == ANALYST)
    return list(agent.connector_scopes["google-workspace"].read)


def test_two_spaces_from_one_template_each_with_own_slot_agents_and_routines(two_spaces, engine):
    client, org, (a, b) = two_spaces
    assert a["org_id"] == f"{org}-lop-dai-cuong-a" and b["org_id"] == f"{org}-lop-b" and a["disabled_agents"] == []
    assert (analyst_reads(engine, a["org_id"]), analyst_reads(engine, b["org_id"])) == (["folder-a"], ["folder-b"])
    with engine.connect() as conn:
        for space in (a, b):
            row = conn.execute(select(orgs).where(orgs.c.org_id == space["org_id"])).mappings().one()
            assert (row["parent_org_id"], row["template_owner_org_id"], row["slot_values"]) == (
                org, org, {"kho": "folder-a" if space is a else "folder-b"})
            statuses = dict(conn.execute(select(principals.c.principal_id, principals.c.status).where(
                principals.c.org_id == space["org_id"])).all())
            assert statuses[ANALYST] == "active" and statuses[TEACHER_A] == "active" and ADMIN not in statuses
            routine = conn.execute(select(routines.c.creator_id, routines.c.enabled).where(
                routines.c.org_id == space["org_id"])).one()
            # Lớp B có hai người giữ ops-manager: người có id nhỏ nhất giám sát agent. Routine từ Template bắt đầu tắt
            # (Spec 165 RT-6).
            assert routine == (TEACHER_A, False)
        # Org con không ghi định nghĩa: định nghĩa chỉ thuộc org cha.
        assert conn.execute(select(template_defs.c.owner_org_id).where(
            template_defs.c.owner_org_id.in_([a["org_id"], b["org_id"]]))).first() is None
        events = conn.execute(select(audit_events.c.org_id).where(
            audit_events.c.event == "space.opened", audit_events.c.resource_id == a["org_id"])).scalars().all()
    assert sorted(events) == sorted([org, a["org_id"]])

    listing = client.get(V1, headers=h(ADMIN, org)).json()
    items = {item["org_id"]: item for item in listing["items"]}
    assert set(items) == {a["org_id"], b["org_id"]}
    assert items[b["org_id"]]["members"] == [
        {"principal_id": TEACHER_A, "display_name": "Giảng viên A", "role_ids": ["ops-manager"]},
        {"principal_id": TEACHER_B, "display_name": "Giảng viên B", "role_ids": ["ops-manager"]}]
    assert items[a["org_id"]]["run_count"] == 0 and items[a["org_id"]]["version"] == 1
    assert {p["principal_id"]: p["blocked"] for p in listing["people"]} == {
        ADMIN: True, TEACHER_A: False, TEACHER_B: False}
    assert [t["slots"] for t in listing["templates"]] == [
        [{"name": "kho", "type": "drive_folder", "required": True, "description": ""}]]

    # Giảng viên A ở hai space, không giữ role ở org gốc (§11, 19/10/2026): bộ chuyển org chỉ có hai space, request không
    # header vào space đầu; header vẫn chọn được org gốc (vẫn là thành viên). Giảng viên B giữ role ở org gốc nên vào org
    # gốc trước; admin chỉ ở org gốc.
    memberships = client.get("/api/v1/auth/memberships", headers=h(TEACHER_A)).json()["items"]
    assert [(m["org_id"], m["parent_org_id"], m["current"]) for m in memberships] == [
        (a["org_id"], org, True), (b["org_id"], org, False)]
    assert client.get("/api/v1/auth/me", headers=h(TEACHER_A)).json()["org_id"] == a["org_id"]
    assert client.get("/api/v1/auth/me", headers=h(TEACHER_A, org)).json()["org_id"] == org
    assert [m["org_id"] for m in client.get("/api/v1/auth/memberships", headers=h(TEACHER_B)).json()["items"]] == [
        org, b["org_id"]]
    assert [m["org_id"] for m in client.get("/api/v1/auth/memberships", headers=h(ADMIN)).json()["items"]] == [org]
    agents = client.get("/api/v1/agents", headers=h(TEACHER_A))
    assert agents.status_code == 200 and ANALYST in {item["agent_id"] for item in agents.json()["items"]}


def test_dev_personas_show_roles_from_spaces_in_the_root_login_group(two_spaces, engine):
    client, root_org, spaces = two_spaces
    response = client.get("/api/v1/auth/dev-personas")
    assert response.status_code == 200
    groups = {item["org_id"]: item for item in response.json()["items"]}

    # Spec 087: chỉ org gốc là một nhóm đăng nhập; role của space vẫn phải hiện để người dùng không bị ghi sai là
    # "Chưa có role" trước khi đăng nhập và chuyển vào space.
    assert root_org in groups
    assert all(space["org_id"] not in groups for space in spaces)
    people = {item["principal_id"]: item for item in groups[root_org]["people"]}
    with engine.connect() as conn:
        reviewer_title = next(role.title for role in load_template(
            conn, root_org, current_pin(conn, root_org).version
        ).roles if role.role_id == "reviewer")
        space_labels = {}
        for space in spaces:
            space_id = space["org_id"]
            name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == space_id)).scalar_one()
            role_title = next(role.title for role in load_template(
                conn, space_id, current_pin(conn, space_id).version
            ).roles if role.role_id == "ops-manager")
            space_labels[space_id] = f"{name} · {role_title}"
    expected_a = {
        space_labels[space["org_id"]]
        for space in spaces
    }
    assert set(people[TEACHER_A]["roles"]) == expected_a
    assert people[TEACHER_B]["roles"][0] == reviewer_title
    assert set(people[TEACHER_B]["roles"][1:]) == {
        space_labels[spaces[1]["org_id"]]
    }


def test_missing_slot_is_422_and_writes_nothing(root, engine):
    client, org = root
    response = client.post(V1, headers=h(ADMIN, org), json={
        "name": "Thiếu slot", "template_id": template_id(engine, org), "members": [
            {"member_id": TEACHER_A, "role_ids": ["ops-manager"]}]})
    assert response.status_code == 422 and response.json()["code"] == "slot_missing"
    with engine.connect() as conn:
        assert conn.execute(select(orgs.c.org_id).where(orgs.c.parent_org_id == org)).first() is None


def test_spaces_file_opens_each_space_once(root, engine, tmp_path):
    """§11: `npm run space:open` mở space khai trong file bằng service của tab Spaces (dưới quyền `actor`, audit ở hai
    org); space cùng tên đã có → bỏ qua với `--skip-existing` (dev:all), không thì lỗi."""
    from scripts.open_spaces import load_spaces_file, open_spaces

    _, org = root
    (tmp_path / "slots.yaml").write_text("kho: folder-file\n", encoding="utf-8")
    path = tmp_path / "spaces.yaml"
    path.write_text(yaml.safe_dump({"parent": org, "actor": ADMIN, "spaces": [{
        "name": "Lớp từ file", "template_id": template_id(engine, org), "slots": "slots.yaml",
        "members": [{"member_id": TEACHER_A, "role_ids": ["ops-manager"]}]}]}, allow_unicode=True), encoding="utf-8")
    spec, slots = load_spaces_file(path)
    space = f"{org}-lop-tu-file"
    assert open_spaces(engine, spec, slots, skip_existing=True) == [space]
    assert analyst_reads(engine, space) == ["folder-file"]
    assert open_spaces(engine, spec, slots, skip_existing=True) == []
    with pytest.raises(Conflict):
        open_spaces(engine, spec, slots, skip_existing=False)
    with engine.connect() as conn:
        assert conn.execute(select(orgs.c.org_id).where(orgs.c.parent_org_id == org)).scalars().all() == [space]
        events = conn.execute(select(audit_events.c.org_id, audit_events.c.actor_id).where(
            audit_events.c.event == "space.opened", audit_events.c.resource_id == space)).all()
    assert sorted(events) == sorted([(org, ADMIN), (space, ADMIN)])


def test_upgrading_one_space_leaves_the_other_on_its_version(two_spaces, engine):
    client, org, (a, b) = two_spaces
    with engine.begin() as conn:
        template = load_template(conn, org, current_pin(conn, org).version)
        changed = template.model_copy(update={"name": "Bản sửa của trường"})
        TemplateStore.append_edited_version(conn, changed, base_version=current_pin(conn, org).version,
                                            created_by="test")
    items = {i["org_id"]: i for i in client.get(V1, headers=h(ADMIN, org)).json()["items"]}
    assert (items[a["org_id"]]["version"], items[a["org_id"]]["latest_version"]) == (1, 2)
    before = items[a["org_id"]]["template_version"]
    upgraded = client.patch(f"{V1}/{a['org_id']}", headers=h(ADMIN, org),
                            json={"version": 2, "expected_template_version": before})
    assert upgraded.status_code == 200, upgraded.text
    assert upgraded.json()["template_version"] == before + 1
    stale = client.patch(f"{V1}/{a['org_id']}", headers=h(ADMIN, org),
                         json={"name": "Đổi tên", "expected_template_version": before})
    assert stale.status_code == 409
    with engine.connect() as conn:
        names = dict(conn.execute(select(orgs.c.org_id, orgs.c.template_version).where(
            orgs.c.org_id.in_([a["org_id"], b["org_id"]]))).all())
        assert names == {a["org_id"]: 2, b["org_id"]: 1}
        assert load_template(conn, a["org_id"], current_pin(conn, a["org_id"]).version).name == "Bản sửa của trường"
    # Người giữ nguyên qua version mới; slot vẫn là của space.
    assert analyst_reads(engine, a["org_id"]) == ["folder-a"]
    assert client.get("/api/v1/agents", headers=h(TEACHER_A, a["org_id"])).status_code == 200


def test_space_cannot_write_the_template(two_spaces, engine):
    """Người giữ `org-admin` trong space đọc được cấu hình nhưng mọi đường ghi định nghĩa, người và email Google trả 409
    (cả đề xuất `template_update` của trợ lý quản trị, Spec 090 §3); không quản lý space."""
    client, org, (a, _) = two_spaces
    version = client.get(f"{V1}", headers=h(ADMIN, org)).json()["items"][0]["template_version"]
    granted = client.put(f"{V1}/{a['org_id']}/members", headers=h(ADMIN, org), json={
        "members": [{"member_id": TEACHER_A, "role_ids": ["ops-manager", "org-admin"]}],
        "expected_template_version": version})
    assert granted.status_code == 200, granted.text
    config = client.get("/api/v1/admin/template-config", headers=h(TEACHER_A, a["org_id"]))
    assert config.status_code == 200
    root_config = client.get("/api/v1/admin/template-config", headers=h(ADMIN, org)).json()
    assert config.json()["managed_by"] and root_config["managed_by"] is None
    # Bộ chọn Template của space chỉ có Template của chính nó; định nghĩa khác của org cha không đọc được.
    assert [item["in_use"] for item in config.json()["templates"]] == [True]
    other = client.get("/api/v1/admin/template-config", headers=h(TEACHER_A, a["org_id"]),
                       params={"template_id": "khac"})
    assert other.status_code == 404
    agents = config.json()["content"]["agents"]
    agents[0]["display_name"] = "Đổi tên trong space"
    saved = client.put("/api/v1/admin/template-config", headers=h(TEACHER_A, a["org_id"]), json={
        "expected_template_version": config.json()["template_version"], "agents": agents})
    assert saved.status_code == 409 and saved.json()["code"] == "template_managed_by_parent"
    # Người và email Google của space cũng chỉ đổi từ org gốc: không lách được hàng rào Q2 qua /admin/members.
    added = client.post("/api/v1/admin/members", headers=h(TEACHER_A, a["org_id"]), json={
        "member_id": ADMIN, "display_name": "Quản trị trường",
        "expected_template_version": config.json()["template_version"]})
    assert added.status_code == 409 and added.json()["code"] == "template_managed_by_parent", added.text
    email = client.put(f"/api/v1/members/{TEACHER_A}/google-identity", headers=h(TEACHER_A, a["org_id"]),
                       json={"email": "gv-a@example.test"})
    assert email.status_code == 409 and email.json()["code"] == "template_managed_by_parent", email.text
    fields = template_update_proposal({"edits": [
        {"path": "template.yaml", "old_str": "name:", "new_str": "name:"}]})["payload"]["fields"]
    assert problem_of(engine, a["org_id"], fields, TEACHER_A).startswith("template_managed_by_parent")
    nested = client.get(V1, headers=h(TEACHER_A, a["org_id"]))
    assert nested.status_code == 403 and "space_requires_root_org" in nested.json()["message"]


def test_admin_is_walled_off_from_space_content_and_membership(two_spaces):
    client, org, (a, _) = two_spaces
    denied = client.get("/api/v1/conversations", headers=h(ADMIN, a["org_id"]))
    assert denied.status_code == 403 and "org_not_member" in denied.json()["message"]
    version = client.get(V1, headers=h(ADMIN, org)).json()["items"][0]["template_version"]
    walled = client.put(f"{V1}/{a['org_id']}/members", headers=h(ADMIN, org), json={
        "members": [{"member_id": TEACHER_A, "role_ids": ["ops-manager"]}, {"member_id": ADMIN, "role_ids": []}],
        "expected_template_version": version})
    assert walled.status_code == 409 and ADMIN in walled.json()["message"]
    outsider = client.put(f"{V1}/{a['org_id']}/members", headers=h(ADMIN, org), json={
        "members": [{"member_id": OUTSIDER, "role_ids": []}], "expected_template_version": version})
    assert outsider.status_code == 422
    assert client.get(V1, headers=h(TEACHER_A, org)).status_code == 403


def test_members_change_and_disabling_a_space(two_spaces, engine):
    client, org, (a, _) = two_spaces
    version = {i["org_id"]: i for i in client.get(V1, headers=h(ADMIN, org)).json()["items"]}[a["org_id"]][
        "template_version"]
    # Bỏ người giữ ops-manager: agent không còn người giám sát nên tắt trong space; người bị bỏ không vào được nữa.
    changed = client.put(f"{V1}/{a['org_id']}/members", headers=h(ADMIN, org), json={
        "members": [{"member_id": TEACHER_B, "role_ids": ["reviewer"]}], "expected_template_version": version})
    assert changed.status_code == 200, changed.text
    assert changed.json()["disabled_agents"] == sorted(["policy-reader", "sample-orchestrator", ANALYST])
    assert client.get("/api/v1/agents", headers=h(TEACHER_A, a["org_id"])).status_code == 403
    with engine.connect() as conn:
        assert conn.execute(select(routines.c.enabled).where(routines.c.org_id == a["org_id"])).scalar_one() is False

    disabled = client.patch(f"{V1}/{a['org_id']}", headers=h(ADMIN, org), json={
        "status": "disabled", "expected_template_version": changed.json()["template_version"]})
    assert disabled.status_code == 200, disabled.text
    memberships = client.get("/api/v1/auth/memberships", headers=h(TEACHER_B)).json()["items"]
    assert a["org_id"] not in {m["org_id"] for m in memberships}
    assert client.get("/api/v1/agents", headers=h(TEACHER_B, a["org_id"])).status_code == 403


def test_space_ticket_goes_to_the_parent_queue(two_spaces, engine):
    """§9: ticket tạo trong space nằm ở hàng đợi org cha; người gửi xem/bình luận trong space, admin xử lý ở org gốc."""
    client, org, (a, b) = two_spaces
    created = client.post("/api/v1/tickets", headers=h(TEACHER_A, a["org_id"]), json={
        "title": "Agent phân tích đọc sai thư mục", "type": "wrong_answer", "description": "Cần đọc thư mục lớp.",
        "area": f"agent:{ANALYST}"})
    assert created.status_code == 201, created.text
    ticket = created.json()
    assert (ticket["ref"], ticket["source_org_id"], ticket["source_org_name"]) == ("T-1", a["org_id"], "Lớp Đại cương A")
    other = client.post("/api/v1/tickets", headers=h(TEACHER_A, b["org_id"]), json={
        "title": "Xin thêm tài liệu", "type": "other", "description": "Lớp B cần tài liệu mới."})
    assert other.status_code == 201 and other.json()["ref"] == "T-2"  # cùng bộ đếm của org cha
    with engine.connect() as conn:
        rows = conn.execute(select(tickets.c.number, tickets.c.org_id, tickets.c.source_org_id)
                            .where(tickets.c.org_id.in_([org, a["org_id"], b["org_id"]]))
                            .order_by(tickets.c.number)).all()
        bell = conn.execute(select(notifications.c.org_id).where(
            notifications.c.org_id.in_([org, a["org_id"], b["org_id"]]), notifications.c.recipient_id == ADMIN,
            notifications.c.kind == "ticket.created")).scalars().all()
    assert rows == [(1, org, a["org_id"]), (2, org, b["org_id"])]
    assert bell == [org, org]

    # Space A chỉ thấy ticket space A gửi; số của ticket space khác → 404.
    mine = client.get("/api/v1/tickets", headers=h(TEACHER_A, a["org_id"])).json()
    assert [item["ref"] for item in mine["items"]] == ["T-1"] and mine["can_manage"] is False
    assert client.get("/api/v1/tickets/2", headers=h(TEACHER_A, a["org_id"])).status_code == 404
    # Admin ở org gốc thấy cả hai, kèm space gửi; trong space không ai đổi trạng thái.
    queue = client.get("/api/v1/tickets", headers=h(ADMIN, org)).json()
    assert {item["ref"]: item["source_org_name"] for item in queue["items"]} == {"T-1": "Lớp Đại cương A", "T-2": "Lớp B"}
    assert client.put("/api/v1/tickets/1/status", headers=h(TEACHER_A, a["org_id"]),
                      json={"status": "resolved"}).status_code == 403

    # Admin bình luận → người gửi nhận chuông trong space; người gửi trả lời trong space → admin nhận ở org gốc.
    assert client.post("/api/v1/tickets/1/comments", headers=h(ADMIN, org), json={"text": "Đã sửa slot."}).status_code == 201
    assert client.post("/api/v1/tickets/1/comments", headers=h(TEACHER_A, a["org_id"]),
                       json={"text": "Cảm ơn."}).status_code == 201
    assert client.put("/api/v1/tickets/1/status", headers=h(ADMIN, org), json={"status": "resolved"}).status_code == 200
    with engine.connect() as conn:
        updates = conn.execute(select(notifications.c.recipient_id, notifications.c.org_id).where(
            notifications.c.org_id.in_([org, a["org_id"], b["org_id"]]), notifications.c.kind == "ticket.updated")
            .order_by(notifications.c.created_at)).all()
    assert updates == [(TEACHER_A, a["org_id"]), (ADMIN, org), (TEACHER_A, a["org_id"])]
    detail = client.get("/api/v1/tickets/1", headers=h(TEACHER_A, a["org_id"])).json()
    assert detail["status"] == "resolved" and [c["author_name"] for c in detail["comments"]][:2] == [
        "Quản trị trường", "Giảng viên A"]


def test_space_uses_the_root_org_connection_and_refreshes_its_corpus(two_spaces, engine, monkeypatch):
    """§8: MCP của space gửi org gốc (token org và token cá nhân ở org gốc); corpus Drive của space đọc thư mục của slot.
    Spec 176: route làm mới corpus của space không còn (404); `refresh_corpora` legacy gọi thẳng service."""
    from task_services.spaces import SpaceServices

    client, org, (a, _) = two_spaces
    loads: list[tuple[str, str | None]] = []

    def fake_load(self, org_id, params):
        loads.append((org_id, params.folder_id))
        return LoadedCorpus(documents=[Document(document_id="doc-1", title="Đề cương", text="Nội dung tổng hợp.",
                                                version="v1")],
                            entries=[{"name": "Đề cương"}], skipped=[])

    monkeypatch.setattr(WorkspaceDriveLoader, "load", fake_load)
    assert client.post(f"{V1}/{a['org_id']}/corpora/refresh", headers=h(ADMIN, org)).status_code == 404
    with acting_in_org(org):
        refreshed = SpaceServices(client.app.state.services).refresh_corpora(ADMIN, a["org_id"])
    assert [(item["corpus_id"], item["ok"], item["documents"]) for item in refreshed["items"]] == [(CORPUS, True, 1)]
    assert loads == [(org, "folder-a")]
    with engine.connect() as conn:
        assert conn.execute(select(corpus_states.c.status).where(
            corpus_states.c.org_id == a["org_id"], corpus_states.c.corpus_id == CORPUS)).scalar_one() == "ready"
        template = load_template(conn, a["org_id"], current_pin(conn, a["org_id"]).version)
    gateway = runner.tool_gateway(engine, template, SimpleNamespace(permits=lambda *args: True))
    assert (template.org_id, gateway._connection_org) == (a["org_id"], org)
    services = PlatformServices(engine, policies=policy_repository(engine))
    assert ConnectorServices(services)._connection_org(a["org_id"]) == org


def unused_definition(tmp_path: Path):
    """Template thứ hai org gốc sở hữu mà không dùng (Spec 087 §5): `_sample_b` có slot `so_tay` ở phạm vi đọc Drive của
    kb-researcher."""
    directory = tmp_path / "_sample_b"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_b", directory)
    for name, change in (("template.yaml", lambda d: d.update(slots={"so_tay": {"type": "drive_folder",
                                                                              "description": "Sổ tay của lớp"}})),
                         ("agents/kb-researcher.yaml",
                          lambda d: d.update(connector_scopes={"google-workspace": {"read": ["slot:so_tay"]}}))):
        data = yaml.safe_load((directory / name).read_text(encoding="utf-8"))
        change(data)
        (directory / name).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    # Byte của skill (kho blob của org sở hữu) đi theo định nghĩa không dùng.
    (directory / "skills" / "ticket-triage" / "scripts").mkdir()
    (directory / "skills" / "ticket-triage" / "scripts" / "dem.py").write_text(
        "print('dem ticket')\n", encoding="utf-8", newline="\n")
    return directory


@pytest.mark.usefixtures("legacy_knowledge")  # Spec 176: cảnh báo corpus chỉ còn ở kho tri thức legacy
def test_space_template_change_warns_about_access_gaps(root, engine, tmp_path):
    """Spec 095 AC4: đề xuất cho định nghĩa org gốc sở hữu mà không dùng (`template_id`) cũng có cảnh báo: field-tech
    chạy được kb-researcher nhưng chưa đọc được service-handbook (đã là reader của service-glossary)."""
    from task_services.template_update import plan_update, read_file

    client, org = root
    definition = load_definition_dir(unused_definition(tmp_path))
    TemplateStore(engine).add_definition(definition.render(org, probe_values(definition.slots)), definition,
                                         created_by="test")
    with acting_in_org(org):
        roles = read_file(client.app.state.services, ADMIN, "roles.yaml", template_id="_sample_b").split("\n", 1)[1]
    data = yaml.safe_load(roles)
    next(item for item in data["roles"] if item["role_id"] == "field-tech").setdefault("permissions", []).append(
        {"action": "agent.execute", "resource": "agent:kb-researcher"})
    fields = _update({"path": "roles.yaml", "old_str": roles,
                      "new_str": yaml.safe_dump(data, allow_unicode=True, sort_keys=False)})
    preview = plan_update(engine, org, fields, ADMIN).preview()
    assert preview["template_id"] == "_sample_b"
    assert [(item["role_id"], item["agent_id"], item["corpus_id"]) for item in preview["access_warnings"]] == [
        ("field-tech", "kb-researcher", "service-handbook")]


def test_cli_adds_a_template_the_root_does_not_use_and_exports_it(root, engine, database_url, tmp_path, monkeypatch):
    """`template:seed --definition-only` ghi định nghĩa mà không ghim hay dựng; seed lại cùng nội dung không ghi gì;
    Template org đang dùng bị từ chối; `template:export --template` ghi lại đúng định nghĩa."""
    _, org = root
    monkeypatch.setenv("CAI_DATABASE_URL", database_url)
    monkeypatch.delenv("INIT_CWD", raising=False)
    directory = unused_definition(tmp_path)
    with engine.connect() as conn:
        before = current_pin(conn, org)
    assert main(["seed", str(directory), "--org", org, "--definition-only"]) == 0
    assert main(["seed", str(directory), "--org", org, "--definition-only"]) == 0
    assert main(["seed", str(tmp_path / "_sample"), "--org", org, "--definition-only"]) == 1  # Template org đang dùng
    with engine.connect() as conn:
        assert current_pin(conn, org) == before and template_id(engine, org) == "_sample"
        versions = conn.execute(select(template_defs.c.version, template_defs.c.content).where(
            template_defs.c.owner_org_id == org, template_defs.c.template_id == "_sample_b")).all()
    assert [row.version for row in versions] == [1]
    researcher = next(a for a in versions[0].content["agents"] if a["member_id"] == "kb-researcher")
    assert researcher["connector_scopes"]["google-workspace"]["read"] == ["slot:so_tay"]
    assert main(["export", "--org", org, "--template", "_sample_b", str(tmp_path / "out")]) == 0
    assert load_definition_dir(tmp_path / "out").digest == load_definition_dir(directory).digest


def test_template_picker_edits_a_template_the_root_does_not_use(root, engine, tmp_path):
    """Bộ chọn Template (§5): editor liệt kê Template org đang dùng và định nghĩa org sở hữu; sửa định nghĩa không dùng
    tạo version định nghĩa mới (slot giữ `slot:NAME`), không đổi Template của org; space mở từ version đó."""
    client, org = root
    definition = load_definition_dir(unused_definition(tmp_path))
    TemplateStore(engine).add_definition(definition.render(org, probe_values(definition.slots)), definition,
                                         created_by="test")
    config = client.get(CONFIG, headers=h(ADMIN, org)).json()
    assert config["in_use"] is True and config["template_id"] == "_sample"
    assert [(item["template_id"], item["in_use"], item["spaces"]) for item in config["templates"]] == [
        ("_sample", True, 0), ("_sample_b", False, 0)]
    assert [(slot["name"], slot["value"]) for slot in config["slots"]] == [("kho", "folder-root")]

    other = client.get(CONFIG, headers=h(ADMIN, org), params={"template_id": "_sample_b"})
    assert other.status_code == 200, other.text
    view = other.json()
    assert (view["in_use"], view["template_version"], view["content"]["people"]) == (
        False, 1, {"people": [], "supervisors": []})
    assert [(slot["name"], slot["value"]) for slot in view["slots"]] == [("so_tay", "cai-slot-so_tay")]
    agents = view["content"]["agents"]
    researcher = next(a for a in agents if a["member_id"] == "kb-researcher")
    assert researcher["connector_scopes"]["google-workspace"]["read"] == ["cai-slot-so_tay"]
    assert client.get(CONFIG, headers=h(ADMIN, org), params={"template_id": "khong-co"}).status_code == 404
    skill = client.get(f"{CONFIG}/skill-file", headers=h(ADMIN, org),
                       params={"template_id": "_sample_b", "skill_id": "ticket-triage", "path": "scripts/dem.py"})
    assert skill.status_code == 200 and skill.json()["text"] == "print('dem ticket')\n", skill.text

    researcher["display_name"] = "Tra cứu sổ tay (sửa)"
    with engine.connect() as conn:
        pin = current_pin(conn, org)
    saved = client.put(CONFIG, headers=h(ADMIN, org), json={
        "template_id": "_sample_b", "expected_template_version": 1, "note": "Đổi tên agent", "agents": agents})
    assert saved.status_code == 200, saved.text
    assert (saved.json()["template_version"], saved.json()["changed_sections"]) == (2, ["agents"])
    stale = client.put(CONFIG, headers=h(ADMIN, org), json={
        "template_id": "_sample_b", "expected_template_version": 1, "agents": agents})
    assert stale.status_code == 409
    people = client.put(CONFIG, headers=h(ADMIN, org), json={
        "template_id": "_sample_b", "expected_template_version": 2,
        "people": {"people": [], "supervisors": []}})
    assert people.status_code == 422 and people.json()["code"] == "invalid_configuration"
    with engine.connect() as conn:
        assert current_pin(conn, org) == pin and template_id(engine, org) == "_sample"
        content = conn.execute(select(template_defs.c.content).where(
            template_defs.c.owner_org_id == org, template_defs.c.template_id == "_sample_b",
            template_defs.c.version == 2)).scalar_one()
        events = conn.execute(select(audit_events.c.event, audit_events.c.resource_id).where(
            audit_events.c.org_id == org, audit_events.c.event == "template_definition.saved")).all()
    saved_agent = next(a for a in content["agents"] if a["member_id"] == "kb-researcher")
    assert saved_agent["display_name"] == "Tra cứu sổ tay (sửa)" and "org_id" not in content
    assert saved_agent["connector_scopes"]["google-workspace"]["read"] == ["slot:so_tay"]
    assert [tuple(row) for row in events] == [("template_definition.saved", "_sample_b")]

    opened = client.post(V1, headers=h(ADMIN, org), json={
        "name": "Bàn dịch vụ", "template_id": "_sample_b", "slot_values": {"so_tay": "folder-desk"},
        "members": [{"member_id": TEACHER_B, "role_ids": []}]})
    assert opened.status_code == 201, opened.text
    with engine.connect() as conn:
        space = load_template(conn, opened.json()["org_id"], current_pin(conn, opened.json()["org_id"]).version)
    assert next(a for a in space.agents if a.member_id == "kb-researcher").display_name == "Tra cứu sổ tay (sửa)"
    choices = client.get(CONFIG, headers=h(ADMIN, org)).json()["templates"]
    assert [(item["template_id"], item["spaces"]) for item in choices] == [("_sample", 0), ("_sample_b", 1)]


def test_connections_page_lists_templates_and_spaces_using_a_connector(root, engine, tmp_path, monkeypatch,
                                                                       mcp_fixture_server):
    """Spec 092 §1: trang Kết nối của org gốc liệt kê định nghĩa khác org sở hữu có binding của connector (agent dùng
    tool hoặc effect của nó, space đang chạy định nghĩa); Template org đang chạy không tính; space không có danh sách."""
    client, org = root
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url})
    definition = load_definition_dir(unused_definition(tmp_path))
    TemplateStore(engine).add_definition(definition.render(org, probe_values(definition.slots)), definition,
                                         created_by="test")
    opened = client.post(V1, headers=h(ADMIN, org), json={
        "name": "Bàn dịch vụ", "template_id": "_sample_b", "slot_values": {"so_tay": "folder-desk"},
        "members": [{"member_id": TEACHER_B, "role_ids": []}]})
    assert opened.status_code == 201, opened.text
    listing = client.get("/api/v1/connectors", headers=h(ADMIN, org))
    assert listing.status_code == 200, listing.text
    items = {item["connector_id"]: item for item in listing.json()["items"]}
    assert items["servicedesk"]["enabled"] is False  # _sample (org đang chạy) không bind servicedesk
    assert items["servicedesk"]["used_elsewhere"] == [{
        "template_id": "_sample_b", "name": "Mẫu bàn dịch vụ kỹ thuật (test)", "version": 1,
        "agents": [{"agent_id": "kb-researcher", "name": "Tra cứu sổ tay dịch vụ"}], "spaces": ["Bàn dịch vụ"]}]
    services = PlatformServices(engine, policies=policy_repository(engine))
    assert ConnectorServices(services)._other_definitions(opened.json()["org_id"], "_sample_b") == []


def _update(*edits, template_id="_sample_b", note="Sửa Template của space"):
    return {"edits": json.dumps(list(edits)), "note": note, "ticket_ids": "", "template_id": template_id}


def test_admin_assistant_edits_and_adds_agents_to_the_space_template(root, engine, tmp_path):
    """§11 (sửa 19/10/2026): org gốc chỉ chạy Template quản trị, Template làm việc là định nghĩa cho space. Trợ lý quản trị
    đọc/sửa định nghĩa đó bằng `template_id` (không có people.yaml), tạo được agent; áp = version định nghĩa mới, org gốc
    không đổi, space đổi khi admin nâng version, người giám sát lấy từ người của space."""
    from task_services.template_update import UpdateError, apply_update, plan_update, read_file

    client, org = root
    definition = load_definition_dir(unused_definition(tmp_path))
    TemplateStore(engine).add_definition(definition.render(org, probe_values(definition.slots)), definition,
                                         created_by="test")
    services = client.app.state.services
    with acting_in_org(org):  # ngoài request HTTP (worker): org của lượt chọn org của requester
        listing = read_file(services, ADMIN, None)
        tree = read_file(services, ADMIN, None, template_id="_sample_b")
        text = read_file(services, ADMIN, "agents/kb-researcher.yaml", template_id="_sample_b").split("\n", 1)[1]
    assert "- _sample_b (" in listing  # danh sách file ghi Template khác của org
    assert tree.startswith("Template _sample_b") and "people.yaml" not in tree and "agents/kb-researcher.yaml" in tree
    assert "slot:so_tay" in text
    line = next(item for item in text.splitlines() if item.startswith("display_name:"))
    new_agent = ("member_id: desk-helper\ndisplay_name: Trợ lý bàn dịch vụ\nposition: Hỗ trợ ca\n"
                 "supervisor_role: desk-manager\ninstructions: Trả lời ngắn gọn.\n")
    fields = _update({"path": "agents/kb-researcher.yaml", "old_str": line, "new_str": "display_name: Tra cứu (sửa)"},
                     {"path": "agents/desk-helper.yaml", "create": new_agent})
    with engine.connect() as conn:
        pin = current_pin(conn, org)
    plan = plan_update(engine, org, fields, ADMIN)
    preview = plan.preview()
    assert (preview["template_id"], preview["base_version"], preview["agents_created"]) == ("_sample_b", 1, ["desk-helper"])
    assert {item["path"]: item["change"] for item in preview["files"]} == {
        "agents/kb-researcher.yaml": "update", "agents/desk-helper.yaml": "create", "roles.yaml": "update"}

    with acting_in_org(org):
        receipt = apply_update(services, ADMIN, fields, idempotency_key=uuid.uuid4().hex, base_version=1)
    assert (receipt["template_id"], receipt["template_version"], receipt["agents_created"]) == (
        "_sample_b", 2, ["desk-helper"])
    with engine.connect() as conn:
        assert current_pin(conn, org) == pin and template_id(engine, org) == "_sample"
        content = conn.execute(select(template_defs.c.content).where(
            template_defs.c.owner_org_id == org, template_defs.c.template_id == "_sample_b",
            template_defs.c.version == 2)).scalar_one()
    agents = {agent["member_id"]: agent for agent in content["agents"]}
    assert agents["kb-researcher"]["connector_scopes"]["google-workspace"]["read"] == ["slot:so_tay"]
    assert agents["desk-helper"]["display_name"] == "Trợ lý bàn dịch vụ"
    desk = next(role for role in content["roles"] if role["role_id"] == "desk-manager")
    assert {"action": "agent.execute", "resource": "agent:desk-helper"} in desk["permissions"]

    with pytest.raises(UpdateError, match="people.yaml"):
        plan_update(engine, org, _update({"path": "people.yaml", "create": "people: []\nsupervisors: []\n"}), ADMIN)
    with pytest.raises(UpdateError, match="template_not_found"):
        plan_update(engine, org, _update({"path": "AGENTS.md", "create": "x"}, template_id="khong-co"), ADMIN)
    taken = _update({"path": "agents/user-sp-teacher-b.yaml", "create": new_agent.replace("desk-helper",
                                                                                         TEACHER_B)}, note="Trùng id")
    with pytest.raises(UpdateError, match="id đã được dùng"):
        plan_update(engine, org, taken, ADMIN)

    opened = client.post(V1, headers=h(ADMIN, org), json={
        "name": "Bàn dịch vụ", "template_id": "_sample_b", "slot_values": {"so_tay": "folder-desk"},
        "members": [{"member_id": TEACHER_B, "role_ids": ["desk-manager"]}]})
    assert opened.status_code == 201, opened.text
    with engine.connect() as conn:
        space = load_template(conn, opened.json()["org_id"], current_pin(conn, opened.json()["org_id"]).version)
        supervisor = conn.execute(select(principals.c.status).where(
            principals.c.org_id == opened.json()["org_id"], principals.c.principal_id == "desk-helper")).scalar_one()
    assert next(a for a in space.agents if a.member_id == "kb-researcher").display_name == "Tra cứu (sửa)"
    assert supervisor == "active" and "desk-helper" not in opened.json()["disabled_agents"]


def test_root_switches_to_the_admin_template_and_spaces_file_upgrades(root, engine, database_url, tmp_path, monkeypatch,
                                                                      google_fake_server):
    """§11 (sửa 19/10/2026): `org:create --replace-template` chuyển org gốc đang chạy Template làm việc sang Template khởi
    đầu (Template cũ ở lại làm định nghĩa, mở space được); org đã chạy Template khác thì bỏ qua. `space:open --upgrade` nâng
    space đã có lên version định nghĩa mới nhất."""
    from scripts.open_spaces import load_spaces_file, open_spaces

    _, org = root
    use_directory(monkeypatch, tmp_path, {"google-workspace": google_fake_server.url, PERSONAL_ID: google_fake_server.url},
                  **{PERSONAL_ID: PERSONAL_ENTRY})
    monkeypatch.setenv("CAI_DATABASE_URL", database_url)
    monkeypatch.delenv("INIT_CWD", raising=False)
    people = tmp_path / "people.yaml"
    people.write_text(yaml.safe_dump({"people": [
        {"principal_id": ADMIN, "display_name": "Quản trị trường", "org_id": org, "role_ids": ["org-admin"]},
        {"principal_id": TEACHER_A, "display_name": "Giảng viên A", "org_id": org, "role_ids": []},
        {"principal_id": TEACHER_B, "display_name": "Giảng viên B", "org_id": org, "role_ids": []}]},
        allow_unicode=True), encoding="utf-8")
    args = ["create-org", "--org", org, "--name", "Trường", "--people", str(people), "--skip-existing"]
    assert main([*args, "--replace-template", "khac"]) == 0  # org chạy _sample, không phải "khac": bỏ qua
    assert template_id(engine, org) == "_sample"
    assert main([*args, "--replace-template", "_sample"]) == 0
    admin_template = org.removeprefix("org-")
    assert template_id(engine, org) == admin_template
    assert main([*args, "--replace-template", "_sample"]) == 0  # đã chạy Template quản trị: không đổi gì
    with engine.connect() as conn:
        versions = conn.execute(select(template_defs.c.template_id).where(
            template_defs.c.owner_org_id == org).distinct()).scalars().all()
        statuses = dict(conn.execute(select(principals.c.principal_id, principals.c.status).where(
            principals.c.org_id == org)).all())
    assert sorted(versions) == sorted(["_sample", admin_template])
    assert statuses[ANALYST] == "disabled" and statuses["admin-assistant"] == "active"

    (tmp_path / "slots.yaml").write_text("kho: folder-file\n", encoding="utf-8")
    spaces = tmp_path / "spaces.yaml"
    spaces.write_text(yaml.safe_dump({"parent": org, "actor": ADMIN, "spaces": [{
        "name": "Lớp từ file", "template_id": "_sample", "slots": "slots.yaml",
        "members": [{"member_id": TEACHER_A, "role_ids": ["ops-manager"]}]}]}, allow_unicode=True), encoding="utf-8")
    spec, slots = load_spaces_file(spaces)
    (space,) = open_spaces(engine, spec, slots, skip_existing=True)
    # Người không giữ role ở org gốc chỉ thấy space (org của test khác có thể còn trong danh sách).
    listed = [m["org_id"] for m in root[0].get("/api/v1/auth/memberships", headers=h(TEACHER_A)).json()["items"]]
    assert space in listed and org not in listed
    with engine.begin() as conn:
        latest = conn.execute(select(template_defs.c.content).where(
            template_defs.c.owner_org_id == org, template_defs.c.template_id == "_sample")).scalars().first()
        conn.execute(template_defs.insert().values(owner_org_id=org, template_id="_sample", version=2,
                                                   content={**latest, "name": "Bản 2"}, digest="sha256:test-v2",
                                                   created_by="test"))
    assert open_spaces(engine, spec, slots, skip_existing=True) == []
    with engine.connect() as conn:
        assert conn.execute(select(orgs.c.template_version).where(orgs.c.org_id == space)).scalar_one() == 1
    assert open_spaces(engine, spec, slots, skip_existing=True, upgrade=True) == []
    with engine.connect() as conn:
        assert conn.execute(select(orgs.c.template_version).where(orgs.c.org_id == space)).scalar_one() == 2
        assert load_template(conn, space, current_pin(conn, space).version).name == "Bản 2"


def test_space_feedback_is_read_by_the_root_admin(two_spaces, engine):
    """Spec 140 §7: góp ý gửi trong space lưu ở org gốc (như ticket §9); admin org gốc đọc cả hai space kèm tên space."""
    client, org, (a, b) = two_spaces
    for space, message in ((a, "Lớp A cần thêm mẫu báo cáo"), (b, "Lớp B: nút tải về chậm")):
        sent = client.post("/api/v1/feedback", headers=h(TEACHER_A, space["org_id"]),
                           json={"category": "idea", "message": message, "page_path": "/workspace"})
        assert sent.status_code == 201, sent.text
    with engine.connect() as conn:
        stored = conn.execute(select(feedback.c.org_id, feedback.c.source_org_id).where(
            feedback.c.org_id.in_([org, a["org_id"], b["org_id"]])).order_by(feedback.c.created_seq)).all()
        audited = conn.execute(select(audit_events.c.org_id).where(
            audit_events.c.org_id.in_([org, a["org_id"], b["org_id"]]), audit_events.c.event == "feedback.submitted")
            ).scalars().all()
    assert stored == [(org, a["org_id"]), (org, b["org_id"])]
    assert sorted(audited) == sorted([org, a["org_id"], org, b["org_id"]])
    listed = client.get("/api/v1/admin/feedback", headers=h(ADMIN, org)).json()["items"]
    assert [(item["space_name"], item["author_name"], item["message"]) for item in listed] == [
        ("Lớp B", "Giảng viên A", "Lớp B: nút tải về chậm"), ("Lớp Đại cương A", "Giảng viên A", "Lớp A cần thêm mẫu báo cáo")]
