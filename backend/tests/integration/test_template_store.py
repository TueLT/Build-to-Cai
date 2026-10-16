"""Seed/export Template trên PostgreSQL (Spec 009 §1, §2, §9; acceptance 2 và 5)."""

import shutil
from pathlib import Path

import pytest
import yaml
from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import DBAPIError

from domain.canonical import content_digest
from persistence.schema import (
    member_profiles, orgs, principals, role_memberships, template_current, template_defs, template_versions,
)
from template.cli import main
from template.definition import render_content
from template.loader import load_definition_dir
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.store import (
    PrincipalConflict, TemplateAlreadySeeded, TemplateManagedByParent, TemplateStore, _insert_version, lock_org,
)
from tests.template_fixtures import FIXTURE_PEOPLE, FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
TEMPLATES = FIXTURE_TEMPLATES
PEOPLE = FIXTURE_PEOPLE


def _count(conn, table, org_id, version):
    return conn.execute(select(func.count()).select_from(table).where(
        table.c.org_id == org_id, table.c.template_version == version)).scalar_one()


def _latest(engine, org_id):
    """Version lớn nhất đã có; test khác trong cùng phiên DB có thể đã seed cùng org."""
    with engine.connect() as conn:
        return conn.execute(select(func.max(template_versions.c.version)).where(
            template_versions.c.org_id == org_id)).scalar_one() or 0


def test_seed_refuse_export_and_force_new_version(engine, tmp_path):
    template = load_template_dir(TEMPLATES / "_sample")
    profiles = bind_people(load_people_file(PEOPLE), template)
    store = TemplateStore(engine)

    base = _latest(engine, "org-sample")
    first = store.seed(template, profiles, created_by="test", force_new_version=base > 0)
    assert first.version == base + 1
    # DB là nguồn sự thật: seed lại bị từ chối nếu không chủ động tạo version mới.
    with pytest.raises(TemplateAlreadySeeded):
        store.seed(template, profiles, created_by="test")

    stored = store.export("org-sample", tmp_path / "export")
    assert (stored.version, stored.digest) == (base + 1, first.digest)
    reloaded = load_template_dir(tmp_path / "export")
    second = store.seed(reloaded, bind_people(load_people_file(PEOPLE), reloaded), created_by="test", force_new_version=True)
    assert (second.version, second.digest) == (base + 2, first.digest)
    latest = base + 2

    with engine.connect() as conn:
        assert conn.execute(select(template_current.c.version).where(template_current.c.org_id == "org-sample")).scalar_one() == latest
        assert _count(conn, member_profiles, "org-sample", latest) == len(profiles)
        roles = conn.execute(select(role_memberships.c.principal_id, role_memberships.c.role_id).where(
            role_memberships.c.org_id == "org-sample", role_memberships.c.template_version == latest)).all()
        assert ("user-sample-manager", "ops-manager") in roles
        assert not any(principal == "user-sample-no-role" for principal, _ in roles)
        agent = conn.execute(select(member_profiles).where(
            member_profiles.c.org_id == "org-sample", member_profiles.c.template_version == latest,
            member_profiles.c.principal_id == "stock-analyst")).one()
        assert (agent.supervisor_principal_id, agent.reports_to_principal_id) == ("user-sample-manager", "sample-orchestrator")
        kinds = dict(conn.execute(select(principals.c.principal_id, principals.c.kind).where(principals.c.org_id == "org-sample")).all())
        assert kinds["stock-analyst"] == "agent" and kinds["user-sample-reviewer-2"] == "user"

    # principal_id toàn cục: org khác không chiếm được principal đã thuộc org-sample; transaction rollback.
    other = template.model_copy(update={"org_id": "org-sample-conflict"})
    with pytest.raises(PrincipalConflict):
        store.seed(other, profiles, created_by="test")
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(template_versions).where(
            template_versions.c.org_id == "org-sample-conflict")).scalar_one() == 0


def test_cli_seed_export_round_trip(engine, database_url, tmp_path, monkeypatch):
    monkeypatch.setenv("CAI_DATABASE_URL", database_url)
    monkeypatch.delenv("INIT_CWD", raising=False)
    seed = ["seed", str(TEMPLATES / "_sample_b"), "--org", "org-sample-b", "--people", str(PEOPLE)]
    base = _latest(engine, "org-sample-b")
    assert main(seed + (["--force-new-version"] if base else [])) == 0
    assert main(seed) == 1  # đã có version hiện hành
    assert main(seed + ["--skip-existing"]) == 0  # bỏ qua, không tạo version mới
    assert _latest(engine, "org-sample-b") == base + 1
    assert main(["seed", str(TEMPLATES / "_sample_b"), "--org", "org-sample", "--people", str(PEOPLE)]) == 1
    assert main(["export", "--org", "org-sample-b", str(tmp_path / "b")]) == 0
    assert main(["export", "--org", "org-sample-b", str(tmp_path / "b")]) == 1  # thư mục không rỗng
    assert main(["seed", str(tmp_path / "b"), "--org", "org-sample-b", "--people", str(PEOPLE), "--force-new-version"]) == 0
    with engine.connect() as conn:
        digests = conn.execute(select(template_versions.c.version, template_versions.c.digest).where(
            template_versions.c.org_id == "org-sample-b", template_versions.c.version > base)
            .order_by(template_versions.c.version)).all()
        assert [v for v, _ in digests] == [base + 1, base + 2] and digests[0].digest == digests[1].digest
        assert _count(conn, role_memberships, "org-sample-b", base + 2) == 6
        supervisor = conn.execute(select(member_profiles.c.supervisor_principal_id).where(
            member_profiles.c.org_id == "org-sample-b", member_profiles.c.template_version == base + 2,
            member_profiles.c.principal_id == "kb-researcher")).scalar_one()
        assert supervisor == "user-b-desk-deputy"


def test_template_versions_are_immutable(engine):
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO template_versions (org_id, version, template_id, content, digest, created_by)"
            " VALUES ('org-immutable', 1, 't', '{}', 'd', 'test')"))
    for statement in ("UPDATE template_versions SET digest = 'x' WHERE org_id = 'org-immutable'",
                      "DELETE FROM template_versions WHERE org_id = 'org-immutable'"):
        with pytest.raises(DBAPIError, match="template_versions is immutable"):
            with engine.begin() as conn:
                conn.execute(text(statement))


def test_member_profile_rejects_principal_of_other_org(engine):
    with pytest.raises(DBAPIError, match="foreign key"):
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO template_versions (org_id, version, template_id, content, digest, created_by)"
                " VALUES ('org-fk', 1, 't', '{}', 'd', 'test')"))
            conn.execute(text(
                "INSERT INTO principals (principal_id, org_id, kind, display_name) VALUES ('fk-user', 'org-fk-other', 'user', 'u')"))
            conn.execute(text(
                "INSERT INTO member_profiles (org_id, template_version, principal_id, position)"
                " VALUES ('org-fk', 1, 'fk-user', 'p')"))


# --- Spec 087 giai đoạn 1: định nghĩa Template ---


def _pin(engine, org_id):
    with engine.connect() as conn:
        org = conn.execute(select(orgs).where(orgs.c.org_id == org_id)).mappings().one()
        content = conn.execute(select(template_defs.c.content).where(
            template_defs.c.owner_org_id == org["template_owner_org_id"], template_defs.c.template_id == org["template_id"],
            template_defs.c.version == org["template_version"])).scalar_one()
    return org, content


def _def_versions(engine, org_id):
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(template_defs).where(
            template_defs.c.owner_org_id == org_id)).scalar_one()


def _edit(engine, template, **changes):
    """Đường sửa như config editor: version mới từ bản dựng đã sửa, member/role giữ như version hiện hành."""
    edited = template.model_copy(update={"agents": tuple(
        agent.model_copy(update=changes) if agent.member_id == "stock-analyst" else agent for agent in template.agents)})
    with engine.begin() as conn:
        lock_org(conn, template.org_id)
        current = conn.execute(select(template_current.c.version).where(
            template_current.c.org_id == template.org_id)).scalar_one()
        return TemplateStore.append_edited_version(conn, edited, base_version=current, created_by="test")


def test_seed_and_edits_record_the_definition(engine, tmp_path):
    definition = load_definition_dir(TEMPLATES / "_sample")
    template = definition.render("org-sample")
    store = TemplateStore(engine)
    base = _latest(engine, "org-sample")
    store.seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
               force_new_version=base > 0, definition=definition)
    org, content = _pin(engine, "org-sample")
    assert (org["parent_org_id"], org["template_owner_org_id"], org["template_id"], org["slot_values"]) == (
        None, "org-sample", "_sample", {})
    assert content == definition.content and "org_id" not in content
    defs = _def_versions(engine, "org-sample")

    # Sửa không đổi nội dung: dùng lại định nghĩa mới nhất. Sửa có đổi: định nghĩa version mới, org ghim nó.
    _edit(engine, template)
    assert _def_versions(engine, "org-sample") == defs
    pin = _edit(engine, template, display_name="Phân tích tồn kho (sửa)")
    org, content = _pin(engine, "org-sample")
    assert _def_versions(engine, "org-sample") == defs + 1 and org["template_version"] == defs + 1
    assert next(a for a in content["agents"] if a["member_id"] == "stock-analyst")["display_name"] == \
        "Phân tích tồn kho (sửa)"
    assert content_digest(render_content(content, "org-sample", {})) == pin.digest == store.current("org-sample").digest

    # Dựng lại từ định nghĩa đang ghim: cùng nội dung thì không ghi version mới.
    with engine.begin() as conn:
        lock_org(conn, "org-sample")
        again = TemplateStore.render_org(conn, "org-sample", created_by="test")
    assert (again.version, again.digest) == (pin.version, pin.digest) and _latest(engine, "org-sample") == pin.version

    # Export ghi định nghĩa (định dạng 3); seed lại từ đó cho cùng bản dựng.
    store.export("org-sample", tmp_path / "export")
    meta = yaml.safe_load((tmp_path / "export" / "template.yaml").read_text(encoding="utf-8"))
    assert meta["format_version"] == 3 and "org_id" not in meta
    assert load_definition_dir(tmp_path / "export").digest == content_digest(content)


def test_slot_values_survive_seed_and_edits(engine, tmp_path):
    definition = load_definition_dir(TEMPLATES / "_sample")
    directory = tmp_path / "_sample"
    shutil.copytree(TEMPLATES / "_sample", directory)
    for name, change in (("template.yaml", lambda d: d.update(slots={"kho": {"type": "drive_folder"}})),
                         ("agents/stock-analyst.yaml",
                          lambda d: d.update(connector_scopes={"google-workspace": {"read": ["slot:kho"]}}))):
        data = yaml.safe_load((directory / name).read_text(encoding="utf-8"))
        change(data)
        (directory / name).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    slotted = load_definition_dir(directory)
    template = slotted.render("org-sample", {"kho": "folderA"})
    store = TemplateStore(engine)
    people = bind_people(load_people_file(PEOPLE), template)
    try:
        store.seed(template, people, created_by="test", force_new_version=True, definition=slotted,
                   slot_values={"kho": "folderA"})
        org, content = _pin(engine, "org-sample")
        assert org["slot_values"] == {"kho": "folderA"} and content == slotted.content
        _edit(engine, template, display_name="Có slot")
        org, content = _pin(engine, "org-sample")
        analyst = next(a for a in content["agents"] if a["member_id"] == "stock-analyst")
        assert analyst["connector_scopes"]["google-workspace"]["read"] == ["slot:kho"]
        assert analyst["display_name"] == "Có slot" and org["slot_values"] == {"kho": "folderA"}
    finally:
        plain = definition.render("org-sample")
        store.seed(plain, bind_people(load_people_file(PEOPLE), plain), created_by="test", force_new_version=True,
                   definition=definition)


def test_child_org_cannot_edit_its_definition(engine):
    template = load_template_dir(TEMPLATES / "_sample")
    with engine.begin() as conn:
        conn.execute(insert(orgs).values(org_id="org-087-parent", name="Cha", created_by="test"))
        conn.execute(insert(orgs).values(org_id="org-087-child", parent_org_id="org-087-parent", name="Con",
                                         created_by="test"))
    child = template.model_copy(update={"org_id": "org-087-child"})
    with pytest.raises(TemplateManagedByParent), engine.begin() as conn:
        _insert_version(conn, child, created_by="test")
    # Org gốc chỉ ghim định nghĩa của chính nó; org con chỉ ghim của cha (CHECK).
    with pytest.raises(DBAPIError, match="ck_orgs_template_owner"), engine.begin() as conn:
        conn.execute(text("UPDATE orgs SET template_owner_org_id = 'org-087-child', template_id = 't', "
                          "template_version = 1 WHERE org_id = 'org-087-child'"))
    with pytest.raises(DBAPIError, match="template_defs is immutable"), engine.begin() as conn:
        conn.execute(text("UPDATE template_defs SET note = 'x' WHERE owner_org_id = 'org-sample'"))
