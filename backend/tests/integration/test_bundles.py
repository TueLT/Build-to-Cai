"""Xuất/nhập gói `cai-bundle` qua HTTP + PostgreSQL thật (ADR 030; Spec 160 skill, Spec 161 Template và space).

Ba org gốc dựng từ fixture: S chạy `_sample` có slot `kho` (như test Spaces) và mở một space; T chạy `_sample_b`; U chạy
bản sao `_sample_b` mà `org-admin` không có `connector.manage`, và có một người tên `policy-reader` (trùng id agent của
`_sample`). Kiểm: quyền, xem trước không ghi gì, áp tạo định nghĩa org sở hữu (mới / version mới / không đổi), Template
đang chạy không bị ghi đè, digest gói, idempotency, audit; skill theo chuẩn Agent Skills qua lại giữa hai org kể cả byte
`scripts/`; gói space mang tên, slot và người khi chọn, không có email. Không gọi model/network.
"""

import io
import shutil
import uuid
import zipfile
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from persistence.blobs import default_blob_store
from persistence.schema import audit_events, orgs, principals, template_defs
from task_services.platform import PlatformServices
from template.bundle import KIND_SKILLS, read_bundle, write_bundle
from template.loader import load_definition_dir
from template.people import MemberProfile
from template.repository import policy_repository
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_spaces import slotted_definition, user

REPO = Path(__file__).resolve().parents[3]
ADMIN_S, ADMIN_T, ADMIN_U = "user-bd-admin-s", "user-bd-admin-t", "user-bd-admin-u"
TEACHER, MEMBER = "user-bd-teacher", "user-bd-member"
CONFIG = "/api/v1/admin/template-config"
SPACES = "/api/v1/admin/spaces"


def h(principal: str, org: str, key: str | None = None) -> dict[str, str]:
    return {"X-Dev-User": principal, "X-CAI-Org": org, "Idempotency-Key": key or uuid.uuid4().hex}


def seed(engine, definition, org: str, people, slot_values=None) -> None:
    template = definition.render(org, slot_values or {})
    admin = people[0].principal_id
    agents = tuple(MemberProfile(principal_id=a.member_id, kind="agent", display_name=a.display_name,
                                 position=a.position, responsibilities="", reports_to_principal_id=None,
                                 supervisor_principal_id=admin, availability="available", role_ids=())
                   for a in template.agents)
    TemplateStore(engine).seed(template, tuple(people) + agents, created_by="test", definition=definition,
                               slot_values=slot_values or {})


def no_connector_manage(tmp_path: Path):
    directory = tmp_path / "_sample_b"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_b", directory)
    roles = yaml.safe_load((directory / "roles.yaml").read_text(encoding="utf-8"))
    admin = next(role for role in roles["roles"] if role["role_id"] == "org-admin")
    admin["permissions"] = [p for p in admin["permissions"] if p["action"] != "connector.manage"]
    (directory / "roles.yaml").write_text(yaml.safe_dump(roles, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return load_definition_dir(directory)


@pytest.fixture
def world(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(REPO / "configs"))
    monkeypatch.setenv("CAI_DATA_DIR", str(tmp_path / "data"))
    suffix = uuid.uuid4().hex[:8]
    s, t, u = f"org-bd-s-{suffix}", f"org-bd-t-{suffix}", f"org-bd-u-{suffix}"
    seed(engine, slotted_definition(tmp_path / "s"), s,
         (user(ADMIN_S, "Quản trị S", ["org-admin", "ops-manager"]), user(TEACHER, "Giảng viên", []),
          user(MEMBER, "Thành viên S", [])), {"kho": "folder-root"})
    seed(engine, load_definition_dir(FIXTURE_TEMPLATES / "_sample_b"), t,
         (user(ADMIN_T, "Quản trị T", ["org-admin"]), user(MEMBER, "Thành viên T", [])))
    seed(engine, no_connector_manage(tmp_path / "u"), u,
         (user(ADMIN_U, "Quản trị U", ["org-admin"]), user("policy-reader", "Người tên trùng agent", [])))
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        yield client, s, t, u


def export(client, principal: str, org: str, path: str = "/export", **params) -> bytes:
    response = client.get(f"{CONFIG}{path}", headers=h(principal, org), params=params)
    assert response.status_code == 200, response.text[:400]
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    return response.content


def upload(client, path: str, principal: str, org: str, data: bytes, *, filename: str = "bundle.zip",
           key: str | None = None, **fields):
    return client.post(f"{CONFIG}{path}", headers=h(principal, org, key), data=fields,
                       files={"file": (filename, data, "application/zip")})


def options(**values) -> str:
    import json
    return json.dumps(values)


def audits(engine, org: str, event: str) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(select(audit_events.c.resource_id).where(
            audit_events.c.org_id == org, audit_events.c.event == event)).scalars())


def definitions(engine, org: str, template_id: str) -> list[int]:
    with engine.connect() as conn:
        return sorted(conn.execute(select(template_defs.c.version).where(
            template_defs.c.owner_org_id == org, template_defs.c.template_id == template_id)).scalars())


def rewrite(data: bytes, change) -> bytes:
    """Gói khác nội dung (như người sửa file sau khi giải nén) với manifest tính lại."""
    bundle = read_bundle(data)
    files = dict(bundle.files)
    change(files)
    meta = {key: value for key, value in bundle.manifest.items()
            if key not in ("format", "format_version", "kind", "created_at", "files")}
    return write_bundle(bundle.kind, files, meta)


# --- Template ---


def test_template_export_then_import_into_another_org(world, engine):
    client, s, t, _ = world
    response = client.get(f"{CONFIG}/export", headers=h(ADMIN_S, s))
    assert response.status_code == 200
    assert 'filename="_sample-v1.zip"' in response.headers["content-disposition"]
    data = response.content
    bundle = read_bundle(data)
    assert bundle.kind == "template" and bundle.manifest["template"]["template_id"] == "_sample"
    assert all(name.startswith("template/") for name in bundle.files)
    assert b"folder-root" not in b"".join(bundle.files.values())  # giá trị slot không đi theo Template
    assert audits(engine, s, "template.exported") == ["_sample"]

    preview = upload(client, "/import/preview", ADMIN_T, t, data)
    assert preview.status_code == 200, preview.text[:400]
    view = preview.json()
    assert (view["mode"], view["template_id"], view["kind"], view["issues"]) == ("new", "_sample", "template", [])
    assert view["next_version"] == 1 and view["bundle_digest"] == bundle.digest and not view["needs_connector_manage"]
    assert {a["agent_id"] for a in view["summary"]["agents"]} == {"policy-reader", "sample-orchestrator",
                                                                  "stock-analyst"}
    assert view["summary"]["skills"] == ["stock-review"]
    assert [slot["name"] for slot in view["summary"]["slots"]] == ["kho"]
    assert definitions(engine, t, "_sample") == []  # xem trước không ghi gì

    key = uuid.uuid4().hex
    applied = upload(client, "/import", ADMIN_T, t, data, key=key,
                     options=options(expected_bundle_digest=bundle.digest, expected_version=None))
    assert applied.status_code == 200, applied.text[:400]
    receipt = applied.json()
    assert (receipt["template_id"], receipt["version"], receipt["created"]) == ("_sample", 1, True)
    assert receipt["digest"] == bundle.manifest["template"]["digest"]
    assert definitions(engine, t, "_sample") == [1]
    assert audits(engine, t, "template.imported") == ["_sample"]
    with engine.connect() as conn:
        assert conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == t)).scalar_one() == "_sample_b"

    # Gửi lại cùng Idempotency-Key → đúng kết quả cũ; khóa mới → gói đã "không đổi".
    again = upload(client, "/import", ADMIN_T, t, data, key=key,
                   options=options(expected_bundle_digest=bundle.digest, expected_version=None))
    assert again.status_code == 200 and again.json() == receipt
    assert upload(client, "/import/preview", ADMIN_T, t, data).json()["mode"] == "unchanged"
    unchanged = upload(client, "/import", ADMIN_T, t, data,
                       options=options(expected_bundle_digest=bundle.digest, expected_version=1))
    assert unchanged.status_code == 422 and unchanged.json()["code"] == "no_changes"

    # Org T xuất lại định nghĩa vừa nhập (theo template_id) → cùng digest.
    back = read_bundle(export(client, ADMIN_T, t, template_id="_sample"))
    assert back.manifest["template"]["digest"] == receipt["digest"]


def test_changed_bundle_becomes_new_version_with_diff(world, engine):
    client, s, t, _ = world
    data = export(client, ADMIN_S, s)
    first = read_bundle(data)
    assert upload(client, "/import", ADMIN_T, t, data, options=options(
        expected_bundle_digest=first.digest)).status_code == 200

    def change(files):
        text = files["template/template.yaml"].decode()
        files["template/template.yaml"] = text.replace("name: ", "name: Bản sửa — ", 1).encode()

    changed = rewrite(data, change)
    view = upload(client, "/import/preview", ADMIN_T, t, changed).json()
    assert (view["mode"], view["current_version"], view["next_version"]) == ("new_version", 1, 2)
    assert [(item["path"], item["change"]) for item in view["files"]] == [("template.yaml", "update")]
    assert "+name: Bản sửa" in view["files"][0]["diff"]

    stale = upload(client, "/import", ADMIN_T, t, changed, options=options(
        expected_bundle_digest=view["bundle_digest"], expected_version=None))
    assert stale.status_code == 409
    other = upload(client, "/import", ADMIN_T, t, changed, options=options(expected_bundle_digest=first.digest,
                                                                           expected_version=1))
    assert other.status_code == 409 and other.json()["code"] == "bundle_changed"
    applied = upload(client, "/import", ADMIN_T, t, changed, options=options(
        expected_bundle_digest=view["bundle_digest"], expected_version=1, note="Cập nhật từ S"))
    assert applied.status_code == 200 and applied.json()["version"] == 2 and not applied.json()["created"]
    assert definitions(engine, t, "_sample") == [1, 2]


def test_running_template_is_never_overwritten_but_imports_as_copy(world, engine):
    client, s, _, _ = world
    data = export(client, ADMIN_S, s)
    digest = read_bundle(data).digest
    view = upload(client, "/import/preview", ADMIN_S, s, data).json()
    assert view["mode"] == "in_use"
    refused = upload(client, "/import", ADMIN_S, s, data, options=options(expected_bundle_digest=digest,
                                                                          expected_version=1))
    assert refused.status_code == 409 and refused.json()["code"] == "template_in_use"

    copy = upload(client, "/import/preview", ADMIN_S, s, data, as_template_id="sample-copy").json()
    assert (copy["mode"], copy["template_id"], copy["source_template_id"]) == ("new", "sample-copy", "_sample")
    applied = upload(client, "/import", ADMIN_S, s, data, options=options(
        expected_bundle_digest=digest, as_template_id="sample-copy"))
    assert applied.status_code == 200, applied.text[:400]
    assert definitions(engine, s, "sample-copy") == [1]
    bad = upload(client, "/import/preview", ADMIN_S, s, data, as_template_id="Bad Id")
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_template_id"


def test_agent_id_taken_and_connector_manage(world, engine):
    client, s, t, u = world
    view = upload(client, "/import/preview", ADMIN_U, u, export(client, ADMIN_S, s)).json()
    assert view["mode"] == "invalid"
    assert any("agent_id_taken" in issue["message"] and "policy-reader" in issue["message"] for issue in view["issues"])

    # Template có tool `mcp` cần thêm connector.manage; admin U chỉ có role.manage.
    data = export(client, ADMIN_T, t)
    view = upload(client, "/import/preview", ADMIN_U, u, data, as_template_id="desk-copy").json()
    assert view["needs_connector_manage"] and view["mode"] == "new"
    assert view["summary"]["connectors"] and all("server_ref" in item for item in view["summary"]["connectors"])
    denied = upload(client, "/import", ADMIN_U, u, data, options=options(
        expected_bundle_digest=view["bundle_digest"], as_template_id="desk-copy"))
    assert denied.status_code == 403
    assert definitions(engine, u, "desk-copy") == []
    allowed = upload(client, "/import", ADMIN_S, s, data, options=options(expected_bundle_digest=view["bundle_digest"]))
    assert allowed.status_code == 200, allowed.text[:400]


def test_bad_uploads_are_rejected_cleanly(world):
    client, s, _, _ = world
    for data, code in ((b"not a zip", "bundle_invalid"),
                       (write_bundle(KIND_SKILLS, {"a/SKILL.md": b"x"}, {}), "bundle_kind_mismatch")):
        response = upload(client, "/import/preview", ADMIN_S, s, data)
        assert response.status_code == 422 and response.json()["code"] == code
    missing = client.post(f"{CONFIG}/import/preview", headers=h(ADMIN_S, s), data={"x": "1"},
                          files={"other": ("a.zip", b"PK", "application/zip")})
    assert missing.status_code == 422 and missing.json()["code"] == "file_missing"
    bad_options = upload(client, "/import", ADMIN_S, s, export(client, ADMIN_S, s), options="{")
    assert bad_options.status_code == 422 and bad_options.json()["code"] == "invalid_options"


@pytest.mark.parametrize("path", ["/export", "/skills/export?skill_ids=stock-review"])
def test_exports_need_role_manage(world, path):
    client, s, _, _ = world
    assert client.get(f"{CONFIG}{path}", headers=h(MEMBER, s)).status_code == 403


@pytest.mark.parametrize("path", ["/import/preview", "/import", "/skills/import/preview", "/skills/import"])
def test_imports_need_role_manage(world, path):
    client, s, _, _ = world
    data = write_bundle(KIND_SKILLS, {"a/SKILL.md": b"x"}, {})
    assert upload(client, path, MEMBER, s, data, options=options(expected_bundle_digest="x")).status_code == 403


# --- Skill ---


def skill_zip(instructions: str, script: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("report-writer/SKILL.md", "---\nname: report-writer\ndescription: Write a weekly report\n"
                         f"license: MIT\nallowed-tools: Bash\n---\n\n{instructions}\n")
        archive.writestr("report-writer/scripts/build.py", script)
        archive.writestr("report-writer/reference.md", "# Mẫu báo cáo\n")
    return buffer.getvalue()


def test_skill_export_import_between_orgs(world, engine):
    client, s, t, _ = world
    response = client.get(f"{CONFIG}/skills/export", headers=h(ADMIN_S, s), params={"skill_ids": "stock-review"})
    assert response.status_code == 200 and 'filename="stock-review.zip"' in response.headers["content-disposition"]
    stock = response.content
    bundle = read_bundle(stock)
    assert bundle.kind == "skills" and list(bundle.files) == ["stock-review/SKILL.md"]
    assert bundle.files["stock-review/SKILL.md"].startswith(b"---\nname: stock-review\n")
    assert audits(engine, s, "skill.exported") == ["stock-review"]
    assert client.get(f"{CONFIG}/skills/export", headers=h(ADMIN_S, s), params={"skill_ids": "nope"}).status_code == 404

    # T không binding metrics_query → skill không hợp lệ ở T, nói rõ lý do; áp bị chặn.
    view = upload(client, "/skills/import/preview", ADMIN_T, t, stock).json()
    [item] = view["skills"]
    assert item["status"] == "invalid" and "metrics_query" in item["issues"][0]["message"]
    blocked = upload(client, "/skills/import", ADMIN_T, t, stock, options=options(
        expected_bundle_digest=bundle.digest, expected_template_version=view["template_version"],
        skills=[{"source_id": "stock-review", "action": "add"}]))
    assert blocked.status_code == 422 and blocked.json()["code"] == "invalid_configuration"

    # Chiều ngược lại: ticket-triage của T vào S, gắn cho stock-analyst.
    triage = export(client, ADMIN_T, t, "/skills/export", skill_ids="ticket-triage")
    view = upload(client, "/skills/import/preview", ADMIN_S, s, triage).json()
    [item] = view["skills"]
    assert (item["skill_id"], item["status"], item["issues"]) == ("ticket-triage", "new", [])
    assert view["template_id"] == "_sample" and "stock-analyst" in {a["agent_id"] for a in view["agents"]}
    version = view["template_version"]
    unknown = upload(client, "/skills/import", ADMIN_S, s, triage, options=options(
        expected_bundle_digest=view["bundle_digest"], expected_template_version=version,
        skills=[{"source_id": "ticket-triage", "action": "add", "bind_agents": ["nobody"]}]))
    assert unknown.status_code == 422 and unknown.json()["code"] == "invalid_options"

    key = uuid.uuid4().hex
    body = options(expected_bundle_digest=view["bundle_digest"], expected_template_version=version,
                   skills=[{"source_id": "ticket-triage", "action": "add", "bind_agents": ["stock-analyst"]}])
    applied = upload(client, "/skills/import", ADMIN_S, s, triage, key=key, options=body)
    assert applied.status_code == 200, applied.text[:400]
    receipt = applied.json()
    assert receipt["template_version"] == version + 1 and receipt["skills"] == ["ticket-triage"]
    assert sorted(receipt["changed_sections"]) == ["agents", "skills"]
    assert upload(client, "/skills/import", ADMIN_S, s, triage, key=key, options=body).json() == receipt
    assert audits(engine, s, "skill.imported") == ["ticket-triage"]
    content = client.get(CONFIG, headers=h(ADMIN_S, s)).json()["content"]
    analyst = next(agent for agent in content["agents"] if agent["member_id"] == "stock-analyst")
    assert analyst["skills"] == ["stock-review", "ticket-triage"]
    again = upload(client, "/skills/import/preview", ADMIN_S, s, triage).json()["skills"][0]
    assert again["status"] == "unchanged" and again["bound_agents"] == ["stock-analyst"]
    stale = upload(client, "/skills/import", ADMIN_S, s, triage, options=body)
    assert stale.status_code == 409


def test_skill_conflict_overwrite_rename_skip_and_scripts(world, engine):
    import hashlib

    client, _, t, _ = world
    script = b"print('report')\n"
    data = skill_zip("Write the report.", script)
    view = upload(client, "/skills/import/preview", ADMIN_T, t, data, filename="report-writer.zip").json()
    [item] = view["skills"]
    assert item["status"] == "new" and item["has_scripts"]
    assert {f["path"] for f in item["files"]} == {"scripts/build.py", "reference.md", "LICENSE.txt"}
    assert any("allowed-tools" in note for note in item["notes"])
    receipt = upload(client, "/skills/import", ADMIN_T, t, data, filename="report-writer.zip", options=options(
        expected_bundle_digest=view["bundle_digest"], expected_template_version=view["template_version"],
        skills=[{"source_id": "report-writer", "action": "add"}])).json()
    assert default_blob_store().get(t, hashlib.sha256(script).hexdigest()) == script
    exported = read_bundle(export(client, ADMIN_T, t, "/skills/export", skill_ids="report-writer"))
    assert exported.files["report-writer/scripts/build.py"] == script

    changed = skill_zip("Write the report in Vietnamese.", b"print('bao cao')\n")
    view = upload(client, "/skills/import/preview", ADMIN_T, t, changed).json()
    item = view["skills"][0]
    assert item["status"] == "conflict" and "+Write the report in Vietnamese." in item["diff"]
    common = {"expected_bundle_digest": view["bundle_digest"], "expected_template_version": receipt["template_version"]}
    add_again = upload(client, "/skills/import", ADMIN_T, t, changed, options=options(
        **common, skills=[{"source_id": "report-writer", "action": "add"}]))
    assert add_again.status_code == 409
    skipped = upload(client, "/skills/import", ADMIN_T, t, changed, options=options(
        **common, skills=[{"source_id": "report-writer", "action": "skip"}]))
    assert skipped.status_code == 422 and skipped.json()["code"] == "no_changes"
    renamed = upload(client, "/skills/import", ADMIN_T, t, changed, options=options(
        **common, skills=[{"source_id": "report-writer", "action": "rename", "skill_id": "report-writer-vi"}]))
    assert renamed.status_code == 200, renamed.text[:400]
    overwrite = upload(client, "/skills/import", ADMIN_T, t, changed, options=options(
        expected_bundle_digest=view["bundle_digest"], expected_template_version=renamed.json()["template_version"],
        skills=[{"source_id": "report-writer", "action": "overwrite"}]))
    assert overwrite.status_code == 200, overwrite.text[:400]
    by_id = {entry["skill_id"]: entry for entry in client.get(CONFIG, headers=h(ADMIN_T, t)).json()["content"]["skills"]}
    assert "in Vietnamese" in by_id["report-writer"]["instructions"]
    assert "in Vietnamese" in by_id["report-writer-vi"]["instructions"]
    replaced = read_bundle(export(client, ADMIN_T, t, "/skills/export", skill_ids="report-writer"))
    assert replaced.files["report-writer/scripts/build.py"] == b"print('bao cao')\n"


def test_single_skill_md_upload(world):
    client, _, t, _ = world
    text = b"---\nname: daily-note\ndescription: Keep a daily note\n---\nWrite one line per day.\n"
    view = upload(client, "/skills/import/preview", ADMIN_T, t, text, filename="SKILL.md")
    assert view.status_code == 200, view.text[:400]
    assert view.json()["skills"][0]["skill_id"] == "daily-note"


# --- Space ---


def test_space_export_and_import_with_prefill(world, engine):
    client, s, t, _ = world
    with engine.connect() as conn:
        tid = conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == s)).scalar_one()
    created = client.post(SPACES, headers=h(ADMIN_S, s), json={
        "name": "Lớp Đại cương A", "template_id": tid, "slot_values": {"kho": "folder-a"},
        "members": [{"member_id": TEACHER, "role_ids": ["ops-manager"]}]})
    assert created.status_code == 201, created.text[:400]
    space = created.json()["org_id"]

    plain = client.get(f"{SPACES}/{space}/export", headers=h(ADMIN_S, s))
    assert plain.status_code == 200
    bundle = read_bundle(plain.content)
    manifest = yaml.safe_load(bundle.files["space.yaml"])
    assert bundle.kind == "space" and manifest["name"] == "Lớp Đại cương A"
    assert "slot_values" not in manifest and "members" not in manifest
    assert audits(engine, s, "space.exported") == [space]

    full_data = client.get(f"{SPACES}/{space}/export", headers=h(ADMIN_S, s),
                           params={"include_slot_values": "true", "include_people": "true"}).content
    full = read_bundle(full_data)
    manifest = yaml.safe_load(full.files["space.yaml"])
    assert manifest["slot_values"] == {"kho": "folder-a"}
    assert manifest["members"] == [{"principal_id": TEACHER, "display_name": "Giảng viên",
                                    "role_ids": ["ops-manager"]}]
    assert b"@" not in full.files["space.yaml"]
    assert client.get(f"{SPACES}/{space}/export", headers=h(MEMBER, s)).status_code == 403
    assert client.get(f"{SPACES}/{s}/export", headers=h(ADMIN_S, s)).status_code == 404

    view = upload(client, "/import/preview", ADMIN_T, t, full_data).json()
    assert view["kind"] == "space" and view["mode"] == "new" and view["issues"] == []
    assert view["space"]["name"] == "Lớp Đại cương A" and view["space"]["slot_values"] == {"kho": "folder-a"}
    assert view["space"]["members"] == [{"principal_id": TEACHER, "display_name": "Giảng viên",
                                         "role_ids": ["ops-manager"], "match": "not_in_org"}]
    receipt = upload(client, "/import", ADMIN_T, t, full_data, options=options(expected_bundle_digest=view["bundle_digest"]))
    assert receipt.status_code == 200, receipt.text[:400]
    assert receipt.json()["space"] == view["space"] and receipt.json()["template_id"] == "_sample"
    with engine.connect() as conn:
        members = set(conn.execute(select(principals.c.principal_id).where(principals.c.org_id == t)).scalars())
    assert TEACHER not in members  # nhập space chỉ điền sẵn form Mở space, không thêm người
